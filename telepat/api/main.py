from __future__ import annotations

import os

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
from telepat.core import door


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    await orchestrator.drain_background()


app = FastAPI(
    lifespan=lifespan,
    title="QUANTAREON TELEPAT",
    version=__version__,
    description="Live AI astropsychologist integration backend.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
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


@app.get("/health/provider-contract")
async def health_provider_contract() -> dict[str, object]:
    return provider_contract()


@app.get("/health/config-preflight")
async def health_config_preflight() -> dict[str, object]:
    return configuration_preflight()


@app.get("/health/readiness")
async def health_readiness() -> dict[str, object]:
    return readiness_status()


@app.get("/health/production-readiness")
async def health_production_readiness() -> dict[str, object]:
    return production_readiness_status()


@app.get("/health/launch-summary")
async def health_launch_summary() -> dict[str, object]:
    return launch_summary_status()


@app.get("/health/metrics")
async def health_metrics() -> dict[str, object]:
    return {
        "privacy": "no_user_content",
        "stages": runtime_metrics.snapshot(),
    }


@app.get("/health/privacy")
async def health_privacy() -> dict[str, object]:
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
) -> SessionBootstrapResponse:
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
    if door.locked() and not door.check(body.get("pass") if isinstance(body, dict) else None):
        raise HTTPException(status_code=403, detail="pass_required")      # 14.11: no pass - no face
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
        return await anam.create_session_token(look, notes, expressivity)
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
    if not await avatar_brain.is_owner_key(body.key):
        raise HTTPException(status_code=403, detail="owner_key_required")
    return {"pass": door.issue("owner"), "seconds": door.PASS_SECONDS}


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
    if not await avatar_brain.is_owner_key(body.key):
        raise HTTPException(status_code=403, detail="owner_key_required")
    return {"brain": await avatar_brain.set_brain(body.brain)}


class GhostSwitchRequest(BaseModel):
    on: bool
    key: str


@app.get("/ghost")
async def ghost_get() -> dict:
    """13.11 (owner): is the site's ghost on for visitors (21:00-06:00 by their clock, once a night)."""
    from telepat.core import ghost_switch
    return {"on": await ghost_switch.get_on()}


@app.post("/ghost")
async def ghost_set(body: GhostSwitchRequest, request: Request) -> dict:
    """13.11 (owner): «вкл»/«выкл» of the ghost for every visitor; only with the owner's admin key."""
    from telepat.core import avatar_brain, ghost_switch
    identity = request.client.host if request.client else "anonymous-ghost"
    if not rate_limiter.allow("ghost_switch", identity, limit=voice_connect_limit()):
        raise HTTPException(status_code=429, detail="ghost_rate_limited", headers={"Retry-After": "60"})
    if not await avatar_brain.is_owner_key(body.key):
        raise HTTPException(status_code=403, detail="owner_key_required")
    return {"on": await ghost_switch.set_on(body.on)}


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
    if door.locked():                     # 14.11: the server's own lock - the «owner=1» mark alone is not enough
        who = door.check(params.get("pass"))
        if who is None:
            await websocket.accept()
            await websocket.send_json({"type": "error", "stage": "pass", "message": "pass_required"})
            await websocket.close(code=1008, reason="pass required")
            return
        owner = who == "owner"

    voice_session = VoiceSession(
        websocket,
        user_id=params.get("user_id") or None,
        session_id=params.get("session_id") or None,
        language=params.get("language") or "ru",
        audio_mode=params.get("audio"),
        browser_vad=(params.get("vad") or "").lower() == "browser",
        owner=owner,
        place=_voice_place(params),
        entry_iso=(params.get("vhod") or "")[:40] or None,   # 13.11: the second he entered the site
        entry_at=_entry_point(params),                         # 13.11: where the day card was built
    )
    await voice_session.run()
