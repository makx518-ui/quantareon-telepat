"""20.11.2026 (owner): his remote control over every copy of the site (quantareon.com, Amvera, phones).

Two commands from his admin page, kept in the same Modal Dict as the brain and ghost switches:
  * music - «play this gramophone song now» ({idx, id}); cleared by «Снять выбор» -> the usual rotation;
  * ghost - «show the ghost now» ({id}); cleared by pressing the green dot again;
  * scenes - 21.11: the cabinet scenes after the greeting (smoker, Ksyu, the starry sky) on/off for everyone.
Every page reads GET /pult every few seconds and runs a command once (by its id). Only the owner can change it:
the request carries his admin key, checked exactly like the brain and ghost switches.
"""

from __future__ import annotations

import logging
import time

from telepat.core import avatar_brain

logger = logging.getLogger(__name__)

_FIELD = "owner_pult"
_CACHE_SECONDS = 2.0
_cached: tuple[float, dict] | None = None
KEEP = object()


def _empty() -> dict:
    return {"music": None, "ghost": None, "scenes": False}


def _clean(value) -> dict:
    out = _empty()
    if isinstance(value, dict):
        m, g = value.get("music"), value.get("ghost")
        if isinstance(m, dict) and isinstance(m.get("idx"), int) and isinstance(m.get("id"), int):
            out["music"] = {"idx": m["idx"], "id": m["id"]}
        if isinstance(g, dict) and isinstance(g.get("id"), int):
            out["ghost"] = {"id": g["id"]}
        if value.get("scenes") is True:           # 21.11: the cabinet scenes after the greeting - off unless he turns them on
            out["scenes"] = True
    return out


async def _read() -> dict:
    store = avatar_brain._store()
    if store is None:
        return _clean(avatar_brain._memory.get(_FIELD))
    return _clean(await store.get.aio(_FIELD))


async def get() -> dict:
    global _cached
    if _cached and time.monotonic() - _cached[0] < _CACHE_SECONDS:
        return dict(_cached[1])
    try:
        state = await _read()
    except Exception as exc:                      # the remote must never break the site
        logger.warning("Owner pult read failed: %s", type(exc).__name__)
        state = _cached[1] if _cached else _empty()
    _cached = (time.monotonic(), state)
    return dict(state)


async def set(*, music=KEEP, ghost=KEEP, scenes=KEEP) -> dict:
    """music: song index (int) or None to clear; ghost: True to show now, False to clear."""
    global _cached
    try:
        state = await _read()
    except Exception:
        state = _empty()
    now = int(time.time() * 1000)
    if music is not KEEP:
        state["music"] = None if music is None else {"idx": int(music), "id": now}
    if ghost is not KEEP:
        state["ghost"] = {"id": now} if ghost else None
    if scenes is not KEEP:
        state["scenes"] = bool(scenes)
    store = avatar_brain._store()
    if store is not None:
        await store.put.aio(_FIELD, state)
    else:
        avatar_brain._memory[_FIELD] = state
    _cached = (time.monotonic(), state)
    logger.warning("Owner pult: %s", state)
    return dict(state)
