"""14.11 (owner): the lock on the avatar's server.

The page that runs the live avatar is served to every visitor (the owner check was only in the browser),
and it carries the server's address and the «owner=1» mark - anyone who read it could talk to the avatar
at the owner's cost (Anam face, Sonnet, the entry chart). Now the server itself decides who may come in.

How: the owner's page shows his admin key once (POST /avatar/pass); the server checks it with the site's
own server (avatar_brain.is_owner_key) and gives back a short-lived pass. The face (/avatar/anam/session),
the voice (/ws/voice) and the paid brains (/chat, /session/astro) take only a valid pass. Later the
booking (a paid consultation) will give visitors their own passes the same way.

On only where TELEPAT_LOCK=1 (the Modal image sets it); tests and local runs keep the old open door.
The pass lives in the server's memory (one container); after a restart the page simply asks again.
"""

from __future__ import annotations

import os
import secrets
import time

PASS_SECONDS = 6 * 3600
_passes: dict[str, tuple[str, float]] = {}       # pass -> (who: "owner", issued at)


def locked() -> bool:
    return os.getenv("TELEPAT_LOCK", "0") == "1"


def issue(who: str = "owner") -> str:
    now = time.time()
    for k in [k for k, (_, at) in _passes.items() if now - at > PASS_SECONDS]:
        _passes.pop(k, None)
    token = secrets.token_urlsafe(24)
    _passes[token] = (who, now)
    return token


def check(token: str | None) -> str | None:
    """Who holds this pass ("owner"), or None when it is unknown or old."""
    if not token:
        return None
    found = _passes.get(str(token)[:100])
    if not found or time.time() - found[1] > PASS_SECONDS:
        return None
    return found[0]
