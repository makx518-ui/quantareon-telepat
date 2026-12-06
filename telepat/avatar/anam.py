"""Anam live avatar: the server hands the browser a short-lived session token.

The API key never leaves the server. The avatar is the one approved by the owner on 31.10.2026:
created from the sharpened last frame of the greeting clip (imageProcessing=preserve), rendered by
Cara 4 at 1152x768 with the high bitrate profile. Speech comes from TELEPAT (Ermil) through
Anam's audio passthrough, so Anam only draws the face.
"""
from __future__ import annotations

import os

import httpx

API = "https://api.anam.ai/v1"
DEFAULT_AVATAR_ID = "4a93b9fe-b7c0-4a88-84b7-1478de27bf2d"
# 01.11.2026: the same man on a green background (the site removes the green, so the site's own live
# wheel stays behind his head instead of a wheel baked into the picture that moves with the hat)
GREEN_AVATAR_ID = "125ff214-527a-40c2-8b66-be43dbb2c06e"
# the same on green with room above the hat (the clip's region x 600..1320, y -80..640)
GREEN_WIDE_AVATAR_ID = "270faa2f-ff5c-40c8-aaed-6cee3b326241"
# the same, cut out cleanly (no leftover background beside the hair that moved with him)
GREEN_CLEAN_AVATAR_ID = "20bb643c-bf0d-42e0-a841-c616b2516d5d"
# 01.11: natural again (Anam draws the whole picture, as the first avatar), with room above the hat and
# plain night sky right around his head, so no wheel lines move with the hat (clip x 600..1320, y -80..640)
NATURAL_AVATAR_ID = "d21999ba-c075-41b7-8f22-b18ff2515444"
# 02.11: BASE approved by the owner - the calm first avatar, aspects cleaned inside the aspect circle, the
# picture moved 48 px down so the whole hat is inside Anam's live rows (no second crown); see
# docs/AVATAR_LOOK_JOURNAL.md on branch anam-test
CALM_AVATAR_ID = "f28f802d-dac3-4535-9aad-5279f5b8dff7"   # 07.11: same approved calm photo, chair from the clean greeting (was 4efa1f3c)
# 07.11: the wide frame (owner test link ?liveWide=1) - the same calm man, framed so Anam's live picture covers
# clip x 615..1305, y 30..490: the whole man down to the laptop lid, so the seams fall on the still sleeves and
# behind the still laptop (the lapels are fully live, nothing is glued)
# 08.11 (owner): yesterday's photo (his best likeness), upper lip tinted a little pinker, the lower lip
# raised a touch so the mouth is closed (the reference is his resting face in the pauses).
# Before today: 6857bd97 (lip tint only), c22f3c4b-6942-44b6-870c-295bead9107b (yesterday)
# 13.11 (owner): the 09.11 avatar from his approved live frame - lips firmly closed, a serious calm face, calm
# idle eyes - was made but never put on the page (it still had 08.11 «ctint» with a slight smile and an idle
# reference that squinted). Same framing. Before: d8d70535-95d1-45bc-88ac-fc03ca728955 (08.11 ctint)
WIDE_AVATAR_ID = "eea104cb-a45b-465e-9795-ba5a7641ec93"
# 29.11 (owner): the NEW avatar - the short-neck photo on a plain dark-blue sky, no wheel, gold collar triangle
# with QUANTAREON; uploaded with imageProcessing=preserve (the 1152x1152 square, our 3:2 frame in rows 128..896).
# The site draws its twinkling stars and the circling zodiac figures over the sky (cabinet-avatar-stars.js).
# On 28.11 all the older avatars above were deleted in Anam (their IDs stay here only as history).
# 02.12 (owner): the same source and framing, with the collar lettering removed.
STARS_AVATAR_ID = "e56aed6d-635e-40b8-b24e-5cef4a360ad6"   # 06.12 (owner): b7fe83ac re-made from the same picture and settings (Codex had deleted it)
OWNER_STARS_AVATAR_ID = "6b1d3b16-5ddd-4b45-91ec-d4d460cc9724"
LOOKS = {"stars": STARS_AVATAR_ID, "default": DEFAULT_AVATAR_ID, "calm": CALM_AVATAR_ID, "green": GREEN_AVATAR_ID, "green-wide": GREEN_WIDE_AVATAR_ID,
         "green-clean": GREEN_CLEAN_AVATAR_ID, "natural": NATURAL_AVATAR_ID, "wide": WIDE_AVATAR_ID}
DEFAULT_MODEL = "cara-4"


def api_key() -> str:
    key = os.getenv("ANAM_API_KEY", "").strip().strip('"').strip("'")
    if key.startswith("ANAM_API_KEY="):          # saved together with its name in the secret
        key = key.split("=", 1)[1].strip()
    return key


def configured() -> bool:
    return bool(api_key())


def avatar_for(look: str | None, *, owner: bool = False) -> str:
    if look == "stars":                       # 06.12 (owner): the old card back for everyone (Codex's new card 6b1d3b16 not used)
        return STARS_AVATAR_ID
    if look and look in LOOKS and look != "default":
        return os.getenv("TELEPAT_ANAM_AVATAR_ID_" + look.upper().replace("-", "_"), LOOKS[look])
    return os.getenv("TELEPAT_ANAM_AVATAR_ID", DEFAULT_AVATAR_ID)


# 07.11.2026: OFF by default - measured: with these notes the chest swayed more (12.8 vs 10.2).
# Head and neck live, chest and shoulders still (the still jacket below the live
# window must not slide). Anam Director Notes for Cara 4; the idle note keeps him still while he listens.
STILL_BODY_NOTES = {
    "customStylePrompt": (
        "You are seated deep in a leather armchair with your back and both shoulders pressed firmly against "
        "the backrest. Your shoulders, collar, chest and torso stay completely still: no leaning, swaying, "
        "rocking, shrugging, breathing movement of the chest, tilting or shifting forward, back or sideways, "
        "even while speaking. Only the head, neck and face move: natural head turns and nods, facial "
        "expressions, eyes and mouth."),
    "customIdlingStylePrompt": (
        "While listening you sit perfectly still in the armchair, back and shoulders pressed against the "
        "backrest, chest and shoulders motionless. Only small natural movements of the head and eyes, "
        "occasional slow blinks and a calm attentive face. No swaying, no leaning, no shoulder movement."),
    "expressivity": 0.0,                      # 06.12 (owner): zero everywhere
}


# 13.11.2026 (owner): «договорил - и всё: рот закрыт, лицо спокойное, глаза не таращит и не щурит» - in the
# pauses and while he listens Anam played a «listener» on its own (open mouth, grimaces). A short note about
# the face only (the long body note of 07.11 made the chest sway; Anam: long and gesture-specific prompts are
# followed worse), low expressivity. An experiment behind the owner's test link (?liveCalm=1).
# 13.11 (owner, after the first test «уже лучше»): stricter - expressivity 0.1, a note for speaking too
CALM_FACE_IDLE = (
    "While not speaking: mouth fully closed at all times, lips gently pressed together and relaxed, jaw "
    "still. Calm, neutral, composed face - no smiling, no grimacing, no lip, cheek or jaw movement, eyebrows "
    "still. Eyes calm and naturally open, never wide, never squinting, never narrowing; slow soft blinks only. "
    "Head almost still, only a very slight natural movement.")
CALM_FACE_SPEAKING = (
    "Restrained, calm delivery. Eyes calm and naturally open - never squinting or narrowing, never wide. "
    "Eyebrows mostly still. Minimal facial expression: no grimaces, no smirks, no frowning. Lips move only "
    "as the speech needs. Head movement small and slow.")
CALM_EXPRESSIVITY = 0.0       # 02.12 (owner): use zero expressivity for the calm mode by default


def calm_face_notes(expressivity: float | None = None) -> dict:
    value = CALM_EXPRESSIVITY                 # 06.12 (owner): expressivity 0 everywhere, no page can raise it
    return {"customStylePrompt": CALM_FACE_SPEAKING, "customIdlingStylePrompt": CALM_FACE_IDLE,
            "expressivity": value}


def session_token_request(look: str | None = None, notes: str | None = None,
                          expressivity: float | None = None, *, owner: bool = False) -> dict:
    recording = os.getenv("TELEPAT_ANAM_RECORDING", "1").strip().lower() not in {"0", "false", "no"}
    persona = {
        "avatarId": avatar_for(look, owner=owner),
        "avatarModel": os.getenv("TELEPAT_ANAM_MODEL", DEFAULT_MODEL),
        "enableAudioPassthrough": True,
    }
    if os.getenv("TELEPAT_ANAM_STILL_BODY", "0").strip().lower() not in {"0", "false", "no"}:
        persona["directorNotes"] = dict(STILL_BODY_NOTES)
    if notes == "calm" or look == "stars":     # 06.12 (owner): the calm face, expressivity 0, always on the new card
        persona["directorNotes"] = calm_face_notes(expressivity)
    return {
        "personaConfig": persona,
        "sessionOptions": {
            "dataRetention": {"recording": recording, "transcripts": False},
            "videoWidth": 1152,
            "videoHeight": 768,
            "videoQuality": "high",
        },
    }


async def create_session_token(look: str | None = None, notes: str | None = None,
                               expressivity: float | None = None, *, owner: bool = False) -> dict:
    key = api_key()
    if not key:
        raise RuntimeError("ANAM_API_KEY is not configured")
    body = session_token_request(look, notes, expressivity, owner=owner)
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            f"{API}/auth/session-token",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=body,
        )
        response.raise_for_status()
        token = response.json().get("sessionToken")
    if not token:
        raise RuntimeError("Anam returned no session token")
    return {
        "sessionToken": token,
        "avatarId": body["personaConfig"]["avatarId"],
        "avatarModel": body["personaConfig"]["avatarModel"],
        "look": look if look in LOOKS else "default",
        "notes": body["personaConfig"].get("directorNotes"),
        "videoWidth": 1152,
        "videoHeight": 768,
        "audio": {"encoding": "pcm_s16le", "sampleRate": 24000, "channels": 1},
    }


# 07.11.2026 (owner): the test board shows how many Anam minutes this month are spent and left.
# Anam has no usage endpoint (the figure lives only on the Lab billing page), and its count is lower
# than the plain sum of session lengths. So the board starts from the owner's reading of that page
# (the anchor: "time=minutes") and adds only the sessions started after it; from the next billing
# period (the 1st of the month) it simply sums that period's sessions.
MONTHLY_MINUTES = float(os.getenv("TELEPAT_ANAM_MONTHLY_MINUTES", "250"))
ANCHOR = os.getenv("TELEPAT_ANAM_USAGE_ANCHOR", "2026-11-07T06:31:00+00:00=28")
_usage_cache: dict = {"at": 0.0, "value": None}


async def usage_this_month() -> dict:
    import time
    from datetime import datetime, timezone

    now = time.time()
    if _usage_cache["value"] is not None and now - _usage_cache["at"] < 30:
        return _usage_cache["value"]
    key = api_key()
    if not key:
        raise RuntimeError("ANAM_API_KEY is not configured")
    start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    base_minutes = 0.0
    try:
        a_time, a_min = ANCHOR.split("=", 1)
        anchor_at = datetime.fromisoformat(a_time.replace("Z", "+00:00"))
        if anchor_at >= start:                       # the reading belongs to this billing period
            start, base_minutes = anchor_at, float(a_min)
    except ValueError:
        pass
    total_ms, count, page = 0, 0, 1
    async with httpx.AsyncClient(timeout=20.0) as client:
        while page and page <= 20:
            r = await client.get(f"{API}/sessions", params={"page": page, "perPage": 100},
                                 headers={"Authorization": f"Bearer {key}"})
            r.raise_for_status()
            body = r.json()
            older = False
            for s in body.get("data") or []:
                t = s.get("startTime") or s.get("createdAt") or ""
                try:
                    when = datetime.fromisoformat(t.replace("Z", "+00:00"))
                except ValueError:
                    continue
                if when < start:
                    older = True
                    continue
                count += 1
                total_ms += int(s.get("sessionLengthMs") or 0)
            meta = body.get("meta") or {}
            page = None if older else meta.get("next")
    used = round(base_minutes + total_ms / 60000, 1)
    value = {"counted_from": start.isoformat(), "sessions": count, "used_minutes": used,
             "limit_minutes": MONTHLY_MINUTES, "left_minutes": round(max(0.0, MONTHLY_MINUTES - used), 1)}
    _usage_cache.update(at=now, value=value)
    return value
