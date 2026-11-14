"""13.11 (owner): the ghost («привидение») switch on quantareon.com - on or off for every visitor.

The owner presses «вкл» or «выкл» in the row of his admin chat window. The choice is kept on this server
in the same Modal Dict as the avatar brain, so it holds for everyone, on every device and after a deploy.
Only the owner can switch: the request carries his admin key, checked exactly like the brain switch.
When it is on, visitors see the ghost from 21:00 to 09:00 (14.11; was 06:00) by their own clock, once a night
(the site decides the time; the server only says on/off).
"""

from __future__ import annotations

import logging
import time

from telepat.core import avatar_brain

logger = logging.getLogger(__name__)

_FIELD = "ghost_on"
_CACHE_SECONDS = 3.0
_cached: tuple[float, bool] | None = None


async def get_on() -> bool:
    global _cached
    if _cached and time.monotonic() - _cached[0] < _CACHE_SECONDS:
        return _cached[1]
    value = None
    store = avatar_brain._store()
    if store is not None:
        try:
            value = await store.get.aio(_FIELD)
        except Exception as exc:             # the switch must never break the site
            logger.warning("Ghost switch read failed: %s", type(exc).__name__)
            value = _cached[1] if _cached else None
    else:
        value = avatar_brain._memory.get(_FIELD)
    on = value is True or value == "on"
    _cached = (time.monotonic(), on)
    return on


async def set_on(on: bool) -> bool:
    global _cached
    on = bool(on)
    store = avatar_brain._store()
    if store is not None:
        await store.put.aio(_FIELD, on)
    else:
        avatar_brain._memory[_FIELD] = on
    _cached = (time.monotonic(), on)
    logger.warning("Ghost switched by the owner: %s", "on" if on else "off")
    return on
