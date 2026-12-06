from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from telepat import __version__
from telepat.api.session import (
    SessionBootstrapRequest,
    SessionBootstrapResponse,
    bootstrap_session,
    prepare_session_astro,
)
from telepat.api.status import (
    launch_summary_status,
    privacy_status,
    production_readiness_status,
    provider_contract,
    provider_status,
    readiness_status,
)
from telepat.astro.models import AstroSummary, BirthData
from telepat.config.preflight import configuration_preflight
from telepat.config.settings import settings
from telepat.core.models import ChatRequest, ChatResponse
from telepat.core.orchestrator import orchestrator
from telepat.core.session_service import session_store
from telepat.core.session_store import IdempotencyConflictError
from telepat.llm.router import ConversationUnavailableError
from telepat.observability.metrics import runtime_metrics
from telepat.observability.usage import usage_registry
from telepat.security.rate_limit import (
    astro_limit,
    chat_limit,
    rate_limiter,
    voice_connect_limit,
)
from telepat.voice.session import VoiceSession
from telepat.avatar import anam
from telepat.core import door, seans

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    await orchestrator.drain_background()


app = FastAPI(
    lifespan=lifespan,
    title="QUANTAREON TELEPAT",
    version=__version__,
    description="Live AI astropsychologist integration backend.",
    # 15.11.2026 (защита, этап 5): служебные страницы со списком всех адресов сервера закрыты
    docs_url=None, redoc_url=None, openapi_url=None,
)

# 21.11 (security, stage 5): browsers may call this server only from our sites - quantareon.com (and www),
# the Amvera copy, the Russian domain and the site's Cloudflare previews; an explicit TELEPAT_CORS_ORIGINS list wins
OUR_SITES = r"^https://(?:[a-z0-9-]+\.)*(?:quantareon\.com|quantareon\.ru|quantareon-site\.pages\.dev)$|^https://quantareon-ru-vladm\.msk1\.amvera\.tech$"
_any_site = list(settings.cors_origins) in ([], ["*"])
app.add_middleware(
    CORSMiddleware,
    allow_origins=[] if _any_site else list(settings.cors_origins),
    allow_origin_regex=OUR_SITES if _any_site else None,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


class AstroSessionRequest(BaseModel):
    birth: BirthData
    user_id: str | None = None
    session_id: str | None = None
    language: str = "ru"


class AstroSessionResponse(BaseModel):
    user_id: str
    session_id: str
    summary: AstroSummary


@app.get("/health")
async def health() -> dict[str, object]:
    return {
        "ok": True,
        "service": "quantareon-telepat",
        "version": __version__,
        "build_sha": os.getenv("TELEPAT_BUILD_SHA", "local"),
        "phase": 5,
        # 23.11 (owner's test: Yandex silent): where this server stands - the way to Yandex depends on it
        "where": {"cloud": os.getenv("MODAL_CLOUD_PROVIDER", ""), "region": os.getenv("MODAL_REGION", "")},
        "features": {
            "chat": True,
            "astrofractal": True,
            "memory_adapter": True,
            "voice_websocket": True,
            "avatar_gpu": False,
        },
    }


@app.get("/health/providers")
async def health_providers() -> dict[str, bool]:
    return provider_status()


async def _owner_page(request: Request) -> None:
    """21.11 (security, stage 5): the server's inside pages - only with the owner key (X-Owner-Key or ?key=)."""
    from telepat.core import avatar_brain
    key = request.headers.get("x-owner-key") or request.query_params.get("key") or ""
    if not await avatar_brain.owner_check(key, _ip(request)):
        raise HTTPException(status_code=404, detail="Not Found")


@app.get("/health/provider-contract")
async def health_provider_contract(request: Request) -> dict[str, object]:
    await _owner_page(request)
    return provider_contract()


@app.get("/health/config-preflight")
async def health_config_preflight(request: Request) -> dict[str, object]:
    await _owner_page(request)
    return configuration_preflight()


@app.get("/health/readiness")
async def health_readiness() -> dict[str, object]:
    return readiness_status()


@app.get("/health/production-readiness")
async def health_production_readiness(request: Request) -> dict[str, object]:
    await _owner_page(request)
    return production_readiness_status()


@app.get("/health/launch-summary")
async def health_launch_summary(request: Request) -> dict[str, object]:
    await _owner_page(request)
    return launch_summary_status()


@app.get("/health/metrics")
async def health_metrics(request: Request) -> dict[str, object]:
    await _owner_page(request)
    return {
        "privacy": "no_user_content",
        "stages": runtime_metrics.snapshot(),
    }


@app.get("/health/privacy")
async def health_privacy(request: Request) -> dict[str, object]:
    await _owner_page(request)
    return privacy_status()


@app.get("/session/usage")
async def session_usage(
    session_id: str,
    user_id: str,
) -> dict[str, object]:
    session = session_store.get(session_id)
    if session is None or session.user_id != user_id:
        raise HTTPException(
            status_code=404,
            detail="session_not_found",
        )

    usage = usage_registry.snapshot(session_id)
    if usage is None:
        usage = {
            "calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cached_input_tokens": 0,
            "cache_write_input_tokens": 0,
            "thought_tokens": 0,
            "total_tokens": 0,
            "providers": {},
            "models": {},
            "priced_calls": 0,
            "unpriced_calls": 0,
            "fully_priced": True,
            "priced_cost_usd": 0.0,
        }

    return {
        "session_id": session_id,
        "usage": usage,
    }


@app.post("/session/bootstrap", response_model=SessionBootstrapResponse)
async def session_bootstrap(
    request: SessionBootstrapRequest,
    http: Request,
    x_telepat_pass: str | None = Header(default=None),
) -> SessionBootstrapResponse:
    # 15.11 (security stage 3): open to every page (it only wakes the session and memory), but a birth date in it
    # started a paid Gemini reading with no pass and no limit. Now: birth only with a pass; a limit per address.
    if not rate_limiter.allow("bootstrap", _ip(http), limit=voice_connect_limit() * 2):
        raise HTTPException(status_code=429, detail="rate_limited", headers={"Retry-After": "60"})
    if request.birth is not None and door.locked() and not door.check(x_telepat_pass):
        request = request.model_copy(update={"birth": None})
    return await bootstrap_session(request)


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, x_telepat_pass: str | None = Header(default=None)) -> ChatResponse:
    if door.locked() and not door.check(x_telepat_pass):          # 14.11: the server's own lock
        raise HTTPException(status_code=403, detail="pass_required")
    identity = request.user_id or request.session_id or "anonymous-chat"
    if not rate_limiter.allow(
        "chat",
        identity,
        limit=chat_limit(),
    ):
        raise HTTPException(
            status_code=429,
            detail="chat_rate_limited",
            headers={"Retry-After": "60"},
        )

    try:
        return await orchestrator.handle_chat(request)
    except IdempotencyConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail="idempotency_key_conflict",
        ) from exc
    except ConversationUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail="conversation_provider_unavailable",
        ) from exc


@app.post("/avatar/anam/session")
async def anam_session(request: Request) -> dict:
    """Short-lived Anam session token for the live avatar (the API key stays on the server)."""
    identity = request.client.host if request.client else "anonymous-avatar"
    if not rate_limiter.allow("anam_session", identity, limit=voice_connect_limit()):
        raise HTTPException(status_code=429, detail="avatar_rate_limited", headers={"Retry-After": "60"})
    if not anam.configured():
        raise HTTPException(status_code=503, detail="avatar_not_configured")
    look = notes = expressivity = None
    try:
        body = await request.json()
    except Exception:
        body = None
    who = door.check(body.get("pass") if isinstance(body, dict) else None)
    if door.locked() and not who:
        raise HTTPException(status_code=403, detail="pass_required")      # 14.11: no pass - no face
    if who and who.startswith("seans:") and await seans.talk_of(who.split(":", 1)[1]) is None:
        raise HTTPException(status_code=403, detail="talk_over")          # the paid minutes are over
    try:
        if isinstance(body, dict) and isinstance(body.get("look"), str):
            look = body["look"][:20]
        if isinstance(body, dict) and body.get("notes") == "calm":      # 13.11: the calm-face experiment
            notes = "calm"
            if isinstance(body.get("expressivity"), (int, float)) and 0 <= body["expressivity"] <= 1:
                expressivity = float(body["expressivity"])
    except Exception:
        pass
    try:
        return await anam.create_session_token(look, notes, expressivity, owner=who == "owner")
    except Exception as exc:
        raise HTTPException(status_code=502, detail="avatar_provider_unavailable") from exc


@app.get("/avatar/anam/usage")
async def anam_usage(request: Request) -> dict:
    """Anam minutes this month: spent and left (for the owner's test board)."""
    identity = request.client.host if request.client else "anonymous-avatar"
    if not rate_limiter.allow("anam_usage", identity, limit=voice_connect_limit()):
        raise HTTPException(status_code=429, detail="avatar_rate_limited", headers={"Retry-After": "60"})
    if not anam.configured():
        raise HTTPException(status_code=503, detail="avatar_not_configured")
    try:
        return await anam.usage_this_month()
    except Exception as exc:
        raise HTTPException(status_code=502, detail="avatar_usage_unavailable") from exc


class AvatarPassRequest(BaseModel):
    key: str


@app.post("/avatar/pass")
async def avatar_pass(body: AvatarPassRequest, request: Request) -> dict:
    """14.11 (owner): his page shows the admin key once and gets a pass for the face and the voice."""
    from telepat.core import avatar_brain
    identity = request.client.host if request.client else "anonymous-avatar"
    if not rate_limiter.allow("avatar_pass", identity, limit=voice_connect_limit()):
        raise HTTPException(status_code=429, detail="avatar_rate_limited", headers={"Retry-After": "60"})
    if not await avatar_brain.owner_check(body.key, _ip(request)):
        raise HTTPException(status_code=403, detail="owner_key_required")
    return {"pass": door.issue("owner"), "seconds": door.PASS_SECONDS}


# ── 30.11 (owner): разговор с аватаром по оплате и коду (telepat/core/seans.py)
def _ip(request: Request) -> str:
    return request.client.host if request.client else "anonymous"


def _seans_fail(exc: "seans.SeansError"):
    raise HTTPException(status_code=exc.status, detail=exc.reason)


async def _owner_of(body: dict) -> bool:
    return door.check(body.get("pass")) == "owner"


# ── 30.11 (owner): разговор с аватаром без записи (telepat/core/seans.py)
@app.post("/seans/zakaz")
async def seans_order(request: Request) -> dict:
    """«Оплатить»: «от кого» обязательно; номер и банк для перевода (Влад - сразу оплачено)."""
    if not rate_limiter.allow("seans", _ip(request), limit=voice_connect_limit()):
        raise HTTPException(status_code=429, detail="rate_limited", headers={"Retry-After": "60"})
    body = await _json(request)
    try:
        out = await seans.order(str(body.get("ot_kogo") or ""), owner=await _owner_of(body), ip=_ip(request),
                                place=_start_place(body), name=str(body.get("imya") or ""))
    except seans.SeansError as exc:
        _seans_fail(exc)
    # 06.12 (owner): «пока он оплатит, карта уже будет готова»: the chart of the second he pressed «Оплатить», at the
    # place of the wheel on the wall, starts now - while he transfers the money
    ref = out.pop("chart_ref", None)
    if ref:
        from telepat.astro import entry_notes
        if entry_notes.enabled():
            try:
                await entry_notes.paid_chart(ref, start=True)
            except Exception as exc:
                logger.warning("The chart at «Оплатить» did not start: %s", type(exc).__name__)
    return out


@app.post("/seans/status")
async def seans_status(request: Request) -> dict:
    """The window asks while he pays; paid - his code and the talk's pass."""
    if not rate_limiter.allow("seans_status", _ip(request), limit=voice_connect_limit() * 10):
        raise HTTPException(status_code=429, detail="rate_limited", headers={"Retry-After": "60"})
    body = await _json(request)
    try:
        out = await seans.status(str(body.get("id") or ""), body.get("kluch"))
    except seans.SeansError as exc:
        _seans_fail(exc)
    if out.get("status") == "oplachen" and out.get("sek", 0) > 0:
        out["pass"] = door.issue("seans:" + out["kod"])
    return out


@app.post("/seans/kod")
async def seans_code(request: Request) -> dict:
    """«У меня есть код» or the browser's own code: how much is left, and the talk's pass."""
    if not rate_limiter.allow("seans_kod", _ip(request), limit=voice_connect_limit() * 4):
        raise HTTPException(status_code=429, detail="rate_limited", headers={"Retry-After": "60"})
    if seans.blocked(_ip(request)):
        raise HTTPException(status_code=429, detail="too_many_tries", headers={"Retry-After": "3600"})
    body = await _json(request)
    try:
        out = await seans.by_code(str(body.get("kod") or ""))
    except seans.SeansError as exc:
        if exc.reason == "unknown":
            seans.note_bad(_ip(request))
        _seans_fail(exc)
    out["pass"] = door.issue("seans:" + out["kod"])
    return out


@app.post("/seans/start")
async def seans_start(request: Request) -> dict:
    """Start or recover the chart attached to the paid code."""
    from telepat.astro import entry_notes
    if not rate_limiter.allow("seans_start", _ip(request), limit=voice_connect_limit()):
        raise HTTPException(status_code=429, detail="rate_limited", headers={"Retry-After": "60"})
    body = await _json(request)
    kod = seans.clean_code(body.get("kod"))
    if not entry_notes.enabled():
        raise HTTPException(status_code=503, detail="chart_unavailable")
    try:
        ref = await seans.chart_ref(kod, _start_place(body))
    except seans.SeansError as exc:
        _seans_fail(exc)
    if ref is None:
        raise HTTPException(status_code=422, detail="browser_place_required")
    chart = await entry_notes.paid_chart(ref, start=True)
    elapsed = (datetime.now(timezone.utc) - chart.moment).total_seconds()
    return {"ok": True, "karta": True, "state": "ready" if chart.state == "ready" else "counting",
            "waiting": max(0, int(elapsed))}


@app.post("/seans/gorod")
@app.post("/seans/en/gorod")
async def seans_city(request: Request) -> dict:
    """05.12 (owner): «Ваш город Ижевск? Верно / Изменить» before the paid chart - the city he typed, found by name.
    The chart is read for the city the visitor confirmed, never for the network's guess (a VPN shows another one)."""
    from telepat.llm import world
    if not rate_limiter.allow("seans_gorod", _ip(request), limit=voice_connect_limit() * 2):
        raise HTTPException(status_code=429, detail="rate_limited", headers={"Retry-After": "60"})
    body = await _json(request)
    found = await world.place(str(body.get("gorod") or "")[:60])
    if not found:
        raise HTTPException(status_code=404, detail="city_not_found")
    return {"ok": True, "city": found["city"], "region": found.get("region") or "", "country": found.get("country") or "",
            "lat": found["lat"], "lon": found["lon"], "tz": found.get("tz") or ""}


@app.post("/seans/karta")
async def seans_chart(request: Request) -> dict:
    """«Ожидайте. Ваша карта готовится.»: is the WHOLE chart read. 30.11 (owner): «Квантареон появляется, когда уже
    всё готово» - with half a chart the avatar talked nonsense. Влад (his key or pass): his own press chart."""
    from telepat.astro import entry_notes
    from telepat.core import avatar_brain
    if not rate_limiter.allow("seans_karta", _ip(request), limit=voice_connect_limit() * 20):
        raise HTTPException(status_code=429, detail="rate_limited", headers={"Retry-After": "60"})
    body = await _json(request)
    if body.get("key") or body.get("pass"):
        if not await _owner_of(body) and not await avatar_brain.owner_check(str(body.get("key") or ""), _ip(request)):
            raise HTTPException(status_code=403, detail="owner_key_required")
        chart = await entry_notes.owner_test_chart()
    else:
        try:
            ref = await seans.chart_ref(seans.clean_code(body.get("kod")))
        except seans.SeansError as exc:
            _seans_fail(exc)
        chart = await entry_notes.paid_chart(ref) if ref else None
    if chart is None:
        return {"gotovo": True, "state": "none"}
    if chart.state not in ("ready", "failed"):
        snap = await entry_notes._snap_get(chart.key) if chart.key else None
        if snap:
            chart.apply(snap)
    return {"gotovo": chart.state in ("ready", "failed"), "state": chart.state, "done": chart.done,
            "iz": len(entry_notes._SECTIONS)}


def _start_place(body: dict) -> dict | None:
    try:
        lat, lon = float(body.get("lat")), float(body.get("lon"))
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return {"city": str(body.get("place") or "")[:60], "lat": lat, "lon": lon,
            "tz": str(body.get("tz") or "")[:60] or None}


@app.post("/seans/vlad")
async def seans_owner(request: Request) -> dict:
    """Влад: the switch «Аватар для посетителей: вкл/выкл», the talks and the sums."""
    from telepat.core import avatar_brain
    if not rate_limiter.allow("seans_vlad", _ip(request), limit=voice_connect_limit() * 4):
        raise HTTPException(status_code=429, detail="rate_limited", headers={"Retry-After": "60"})
    body = await _json(request)
    if not await _owner_of(body) and not await avatar_brain.owner_check(str(body.get("key") or ""), _ip(request)):
        raise HTTPException(status_code=403, detail="owner_key_required")
    if "on" in body:
        return await seans.owner_set(on=bool(body["on"]))
    return await seans.owner_view()


@app.post("/avatar/karta")
async def avatar_chart_view(request: Request) -> dict:
    """14.11 (owner): the entry charts the server holds now, with Sonnet's notes - only with his admin key."""
    from telepat.astro import entry_notes
    from telepat.core import avatar_brain
    if not rate_limiter.allow("avatar_karta", _ip(request), limit=voice_connect_limit()):
        raise HTTPException(status_code=429, detail="rate_limited", headers={"Retry-After": "60"})
    body = await _json(request)
    if not await _owner_of(body) and not await avatar_brain.owner_check(str(body.get("key") or ""), _ip(request)):
        raise HTTPException(status_code=403, detail="owner_key_required")
    return {"karty": await entry_notes.owner_view()}


@app.post("/owner/test-chart")
async def owner_test_chart(request: Request) -> dict:
    """23.11 (owner): «Тест» on his panel - the entry chart of this second at the browser's place (no payment)."""
    from telepat.astro import entry_notes
    from telepat.core import avatar_brain
    if not rate_limiter.allow("owner_test_chart", _ip(request), limit=10):
        raise HTTPException(status_code=429, detail="rate_limited", headers={"Retry-After": "60"})
    body = await _json(request)
    if not await avatar_brain.owner_check(str(body.get("key") or ""), _ip(request)):
        raise HTTPException(status_code=403, detail="owner_key_required")
    if body.get("off"):                       # 23.11 (owner): pressed again - off (red)
        await entry_notes.owner_test_off()
        return {"ok": True, "off": True}
    if not entry_notes.enabled():
        raise HTTPException(status_code=503, detail="entry_chart_off")
    # 05.12 (owner): «я могу тоже уехать» - his test chart is read for the city he confirmed in «Ваш город … ?»,
    # like a visitor's; Izhevsk only when the page sent no city (an old page)
    from telepat.voice.session import OWNER_HOME
    place = _start_place(body) or {"city": OWNER_HOME["city"], "lat": OWNER_HOME["lat"], "lon": OWNER_HOME["lon"],
                                   "tz": OWNER_HOME["tz"]}
    lat, lon = place["lat"], place["lon"]
    chart = await entry_notes.owner_test_start(place)
    if chart is None:
        raise HTTPException(status_code=422, detail="browser_place_required")
    return {"ok": True, "moment": chart.moment.isoformat(), "lat": lat, "lon": lon, "city": place["city"],
            "state": chart.state}


@app.get("/seans/vkl")
async def seans_is_on() -> dict:
    return {"on": await seans.is_on(), "checkout": 2}


async def _json(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


class AvatarBrainRequest(BaseModel):
    brain: str
    key: str


@app.get("/avatar/brain")
async def avatar_brain_get() -> dict:
    """12.11 (owner): which brain the live avatar talks with now (GPT or Sonnet) - for his switch."""
    from telepat.core import avatar_brain
    return {"brain": await avatar_brain.get_brain()}


@app.post("/avatar/brain")
async def avatar_brain_set(body: AvatarBrainRequest, request: Request) -> dict:
    """12.11 (owner): the switch - GPT or Sonnet for every talk; only with the owner's admin key."""
    from telepat.core import avatar_brain
    identity = request.client.host if request.client else "anonymous-avatar"
    if not rate_limiter.allow("avatar_brain", identity, limit=voice_connect_limit()):
        raise HTTPException(status_code=429, detail="avatar_rate_limited", headers={"Retry-After": "60"})
    if body.brain.lower() not in (*avatar_brain.BRAINS, avatar_brain.OFF):
        raise HTTPException(status_code=400, detail="unknown_brain")
    if not await avatar_brain.owner_check(body.key, _ip(request)):
        raise HTTPException(status_code=403, detail="owner_key_required")
    return {"brain": await avatar_brain.set_brain(body.brain)}


class GhostSwitchRequest(BaseModel):
    on: bool
    key: str


@app.get("/ghost")
async def ghost_get() -> dict:
    """13.11 (owner): is the site's ghost on for visitors (21:00-09:00 by their clock, once a night)."""
    from telepat.core import ghost_switch
    return {"on": await ghost_switch.get_on()}


@app.post("/ghost")
async def ghost_set(body: GhostSwitchRequest, request: Request) -> dict:
    """13.11 (owner): «вкл»/«выкл» of the ghost for every visitor; only with the owner's admin key."""
    from telepat.core import avatar_brain, ghost_switch
    identity = request.client.host if request.client else "anonymous-ghost"
    if not rate_limiter.allow("ghost_switch", identity, limit=voice_connect_limit()):
        raise HTTPException(status_code=429, detail="ghost_rate_limited", headers={"Retry-After": "60"})
    if not await avatar_brain.owner_check(body.key, _ip(request)):
        raise HTTPException(status_code=403, detail="owner_key_required")
    return {"on": await ghost_switch.set_on(body.on)}


class PultRequest(BaseModel):
    key: str
    music: int | None = None
    ghost: bool | None = None
    scenes: bool | None = None


@app.get("/pult")
async def pult_get() -> dict:
    """20.11 (owner): his remote for every copy of the site - the song to play now, the ghost now."""
    from telepat.core import owner_pult
    return await owner_pult.get()


@app.post("/pult")
async def pult_set(body: PultRequest, request: Request) -> dict:
    """20.11 (owner): change the remote; only with the owner's admin key. Absent fields stay as they are."""
    from telepat.core import avatar_brain, owner_pult
    identity = request.client.host if request.client else "anonymous-pult"
    # 21.11: his phone and computer share one home address; the key is checked below - 60 presses a minute
    if not rate_limiter.allow("owner_pult", identity, limit=60):
        raise HTTPException(status_code=429, detail="pult_rate_limited", headers={"Retry-After": "60"})
    if not await avatar_brain.owner_check(body.key, _ip(request)):
        raise HTTPException(status_code=403, detail="owner_key_required")
    given = body.model_fields_set
    music = body.music if "music" in given else owner_pult.KEEP
    if music is not owner_pult.KEEP and music is not None and not 0 <= music < 200:
        raise HTTPException(status_code=400, detail="bad_song")
    ghost = bool(body.ghost) if "ghost" in given else owner_pult.KEEP
    scenes = bool(body.scenes) if "scenes" in given else owner_pult.KEEP
    return await owner_pult.set(music=music, ghost=ghost, scenes=scenes)


@app.post("/session/astro", response_model=AstroSessionResponse)
async def prepare_astro_session(
    request: AstroSessionRequest,
    x_telepat_pass: str | None = Header(default=None),
) -> AstroSessionResponse:
    """Precompute Astrofractal context once while the greeting can play."""
    if door.locked() and not door.check(x_telepat_pass):          # 14.11: the server's own lock
        raise HTTPException(status_code=403, detail="pass_required")
    identity = request.user_id or request.session_id or "anonymous-astro"
    if not rate_limiter.allow(
        "astro",
        identity,
        limit=astro_limit(),
    ):
        raise HTTPException(
            status_code=429,
            detail="astro_rate_limited",
            headers={"Retry-After": "60"},
        )

    session = session_store.get_or_create(
        session_id=request.session_id,
        user_id=request.user_id,
        language=request.language,
    )

    try:
        summary, _cached = await prepare_session_astro(
            session_id=session.session_id,
            birth=request.birth,
            language=session.language,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="Astrofractal preparation failed",
        ) from exc

    return AstroSessionResponse(
        user_id=session.user_id,
        session_id=session.session_id,
        summary=summary,
    )


def _entry_point(params) -> tuple[float, float] | None:
    """13.11 (owner): the coordinates the site's day card was built on (with the entry second)."""
    try:
        lat, lon = float(params.get("vlat")), float(params.get("vlon"))
    except (TypeError, ValueError):
        return None
    return (round(lat, 2), round(lon, 2)) if -90 <= lat <= 90 and -180 <= lon <= 180 else None


def _voice_place(params) -> dict | None:
    """12.11 (owner): the visitor's place from the site's wheel (city, coordinates, country, time zone)."""
    import re as _re
    from zoneinfo import ZoneInfo
    city = _re.sub(r"[^\w\s\-.,()'’]", "", str(params.get("place") or ""))[:60].strip()
    try:
        lat, lon = float(params.get("lat")), float(params.get("lon"))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError
    except (TypeError, ValueError):
        lat = lon = None
    tz = str(params.get("tz") or "")[:64]
    try:
        ZoneInfo(tz)
    except Exception:
        tz = ""
    country = str(params.get("country") or "")[:2].upper()
    if not city and lat is None and not tz:
        return None
    return {"city": city, "lat": None if lat is None else round(lat, 2), "lon": None if lon is None else round(lon, 2),
            "tz": tz, "country_code": country if country.isalpha() else ""}


@app.websocket("/ws/voice")
async def voice_socket(websocket: WebSocket) -> None:
    params = websocket.query_params
    identity = (
        params.get("user_id")
        or params.get("session_id")
        or "anonymous-voice"
    )
    if not rate_limiter.allow(
        "voice_connect",
        identity,
        limit=voice_connect_limit(),
    ):
        await websocket.accept()
        await websocket.send_json(
            {
                "type": "error",
                "stage": "rate_limit",
                "message": "voice_connect_rate_limited",
            }
        )
        await websocket.close(
            code=1008,
            reason="voice connect rate limited",
        )
        return

    owner = (params.get("owner") or "") == "1"
    talk_until = None
    talk_minutes = None
    talk_name = ""
    talk_kod = ""
    paid_chart = None
    if door.locked():                     # 14.11: the server's own lock - the «owner=1» mark alone is not enough
        who = door.check(params.get("pass"))
        if who is None:
            await websocket.accept()
            await websocket.send_json({"type": "error", "stage": "pass", "message": "pass_required"})
            await websocket.close(code=1008, reason="pass required")
            return
        owner = who == "owner"
        if who.startswith("seans:"):      # 30.11: a paid talk - minutes must still be left
            from telepat.astro import entry_notes
            talk = await seans.talk_of(who.split(":", 1)[1])
            if talk is None:
                await websocket.accept()
                await websocket.send_json({"type": "error", "stage": "pass", "message": "talk_over"})
                await websocket.close(code=1008, reason="talk over")
                return
            talk_kod = talk["kod"]
            talk_name = str(talk.get("imya") or "")     # 06.12 (owner): «как к вам обращаться», if he wrote it
            try:
                ref = await seans.chart_ref(talk_kod)
            except seans.SeansError:
                ref = None
            paid_chart = await entry_notes.paid_chart(ref) if ref else None
            # 05.12 (owner): the page connects again by itself after a dropped line - the old connection may not have
            # noticed yet and still holds the code; the same talk takes it over
            if (params.get("resume") or "") == "1" and paid_chart is not None and paid_chart.state == "ready":
                seans.release(talk_kod)
            if paid_chart is None or paid_chart.state != "ready" or not seans.claim(talk_kod):
                await websocket.accept()
                await websocket.send_json({"type": "error", "stage": "pass", "message": "paid_talk_unavailable"})
                await websocket.close(code=1008, reason="paid talk unavailable")
                return
            talk_until = datetime.now(timezone.utc) + timedelta(seconds=int(talk["sek"]))
            talk_minutes = max(1, -(-int(talk["sek"]) // 60))

    voice_session = None
    try:
        voice_session = VoiceSession(
            websocket,
            user_id=params.get("user_id") or None,
            session_id=params.get("session_id") or None,
            language=params.get("language") or "ru",
            audio_mode=params.get("audio"),
            browser_vad=(params.get("vad") or "").lower() == "browser",
            owner=owner,
            talk_until=talk_until,
            talk_minutes=talk_minutes,
            talk_name=talk_name,
            paid_chart=paid_chart,
            paid_seconds=int(talk["sek"]) if talk_kod else 0,
            paid_code=talk_kod or None,
            place=_voice_place(params),
            entry_iso=None,
            entry_at=_entry_point(params),
            # 05.12 (owner): «без суеты — на админке он говорит со мной как с посетителем»: always; his board and his
            # free test chart stay (TELEPAT_OWNER_AS_VISITOR=0 brings back the test talk with numbers)
            as_visitor=bool(owner) and os.getenv("TELEPAT_OWNER_AS_VISITOR", "1") != "0",
        )
        await voice_session.run()
    finally:
        # 30.11 (owner): his minutes go only while the talk goes - what is left stays on his code
        if talk_kod:
            try:
                if voice_session is not None and voice_session.clock_started:
                    await seans.set_left(talk_kod, voice_session.seconds_left())
            finally:
                seans.release(talk_kod)
