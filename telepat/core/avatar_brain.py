"""12.11 (owner): which brain the live avatar talks with - one switch for everyone.

The owner presses «GPT» or «Сонет» on his admin page; the choice holds for every talk (his and the
visitors') until he presses the other one - it is kept on the server (a Modal Dict), so it survives
leaving the site, another device and a new deploy. Nothing automatic chooses the brain any more.

Only the owner can switch: the request carries his admin key, and the key is checked by the site's own
server (voice.quantareon.com/stats answers 200 to the owner's key and 403 to any other). The key is
never stored or logged - only a hash of an accepted key, in memory, so it is not re-checked each press.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time

import httpx

logger = logging.getLogger(__name__)

BRAINS = ("gpt", "qwen", "sonnet")
OFF = "off"                 # 12.11 (owner): the pressed button pressed again - no live avatar at all
DEFAULT = os.getenv("TELEPAT_AVATAR_BRAIN_DEFAULT", "gpt")      # nothing chosen yet: tests go on GPT
KEY_CHECK_URL = os.getenv("TELEPAT_ADMIN_KEY_CHECK_URL", "https://voice.quantareon.com/stats")
VOICE_OWNER_URL = os.getenv("TELEPAT_VOICE_OWNER_CHECK_URL", "https://voice.quantareon.com/api/voice-model")
_STORE_NAME = "telepat-settings"
_FIELD = "avatar_brain"
_CACHE_SECONDS = 3.0

_memory: dict[str, str] = {}          # outside Modal (tests, local runs)
_cached: tuple[float, str] | None = None
_good_keys: dict[str, float] = {}     # hash of an accepted key -> when it was checked


def _store():
    if not os.getenv("MODAL_TASK_ID"):
        return None
    try:
        import modal
        return modal.Dict.from_name(_STORE_NAME, create_if_missing=True)
    except Exception as exc:              # the switch must never break a talk
        logger.warning("Avatar brain store unavailable: %s", type(exc).__name__)
        return None


async def get_brain() -> str:
    """The brain chosen by the owner (a few seconds' cache, so a turn does not wait for the store)."""
    global _cached
    if _cached and time.monotonic() - _cached[0] < _CACHE_SECONDS:
        return _cached[1]
    brain = None
    store = _store()
    if store is not None:
        try:
            brain = await store.get.aio(_FIELD)
        except Exception as exc:
            logger.warning("Avatar brain read failed: %s", type(exc).__name__)
            brain = _cached[1] if _cached else None
    else:
        brain = _memory.get(_FIELD)
    brain = brain if brain in (*BRAINS, OFF) else (DEFAULT if DEFAULT in BRAINS else "gpt")
    _cached = (time.monotonic(), brain)
    return brain


async def is_owner_key(key: str) -> bool:
    key = (key or "").strip()
    if not key or len(key) > 300:
        return False
    digest = hashlib.sha256(key.encode()).hexdigest()
    if time.monotonic() - _good_keys.get(digest, -1e9) < 12 * 3600:
        return True
    # 21.11 (owner): one owner - any of his keys: the admin key (engine /stats) or the engine password
    # (engine /api/voice-model answers owner: true), so a phone that kept the other one still works
    ok = False
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            response = await client.get(KEY_CHECK_URL, params={"key": key})
            ok = response.status_code == 200
            if not ok:
                second = await client.get(VOICE_OWNER_URL, params={"key": key})
                ok = second.status_code == 200 and second.json().get("owner") is True
    except Exception as exc:
        logger.warning("Admin key check unavailable: %s", type(exc).__name__)
        return False
    if ok:
        _good_keys[digest] = time.monotonic()
    return ok


async def set_brain(brain: str) -> str:
    global _cached
    brain = (brain or "").lower()
    if brain not in (*BRAINS, OFF):
        raise ValueError("unknown brain")
    store = _store()
    if store is not None:
        await store.put.aio(_FIELD, brain)
    else:
        _memory[_FIELD] = brain
    _cached = (time.monotonic(), brain)
    logger.warning("Avatar brain switched by the owner: %s", brain)
    return brain
