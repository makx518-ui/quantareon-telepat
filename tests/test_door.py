"""14.11 (owner): the server's own lock - no valid pass, no face, no voice, no paid brain."""
from fastapi.testclient import TestClient

from telepat.api import main
from telepat.core import avatar_brain, door


def _client(monkeypatch, locked=True):
    monkeypatch.setenv("TELEPAT_LOCK", "1" if locked else "0")
    return TestClient(main.app)


def test_pass_only_for_the_owner_key(monkeypatch):
    async def fake_check(key):
        return key == "right"
    monkeypatch.setattr(avatar_brain, "is_owner_key", fake_check)
    c = _client(monkeypatch)
    assert c.post("/avatar/pass", json={"key": "wrong"}).status_code == 403
    r = c.post("/avatar/pass", json={"key": "right"})
    assert r.status_code == 200 and door.check(r.json()["pass"]) == "owner"


def test_face_needs_a_pass(monkeypatch):
    monkeypatch.setattr(main.anam, "configured", lambda: True)

    async def fake_token(*a, **kwargs):
        return {"sessionToken": "t"}
    monkeypatch.setattr(main.anam, "create_session_token", fake_token)
    c = _client(monkeypatch)
    assert c.post("/avatar/anam/session", json={"look": "x"}).status_code == 403
    assert c.post("/avatar/anam/session", json={"pass": "made-up"}).status_code == 403
    good = door.issue("owner")
    assert c.post("/avatar/anam/session", json={"pass": good}).json() == {"sessionToken": "t"}


def test_new_stars_avatar_requires_an_owner_pass(monkeypatch):
    monkeypatch.setattr(main.anam, "configured", lambda: True)
    monkeypatch.setenv("TELEPAT_ANAM_AVATAR_ID_STARS", "public-stars-id")
    monkeypatch.setenv("TELEPAT_ANAM_AVATAR_ID_CALM", "calm-id")

    async def fake_token(look, notes, expressivity, *, owner):
        persona = main.anam.session_token_request(look, notes, expressivity, owner=owner)["personaConfig"]
        return {"avatarId": persona["avatarId"]}

    async def active_talk(code):
        assert code == "paid"
        return {"active": True}

    monkeypatch.setattr(main.anam, "create_session_token", fake_token)
    monkeypatch.setattr(main.seans, "talk_of", active_talk)
    client = _client(monkeypatch, locked=False)
    path = "/avatar/anam/session"
    owner_pass = door.issue("owner")
    paid_pass = door.issue("seans:paid")

    assert client.post(path, json={"look": "stars", "pass": owner_pass}).json() == {
        "avatarId": "6b1d3b16-5ddd-4b45-91ec-d4d460cc9724"
    }
    assert client.post(path, json={"look": "stars", "pass": paid_pass, "owner": True}).json() == {
        "avatarId": "public-stars-id"
    }
    assert client.post(path, json={"look": "stars", "owner": True}).json() == {"avatarId": "public-stars-id"}
    assert client.post(path, json={"look": "calm", "pass": owner_pass}).json() == {"avatarId": "calm-id"}


def test_voice_with_owner_mark_but_no_pass_is_closed(monkeypatch):
    c = _client(monkeypatch)
    with c.websocket_connect("/ws/voice?owner=1&audio=pcm") as ws:
        msg = ws.receive_json()
    assert msg["stage"] == "pass" and msg["message"] == "pass_required"


def test_chat_needs_a_pass_when_locked(monkeypatch):
    c = _client(monkeypatch)
    assert c.post("/chat", json={"message": "привет"}).status_code == 403


def test_old_passes_expire(monkeypatch):
    token = door.issue("owner")
    monkeypatch.setattr(door, "PASS_SECONDS", -1)
    assert door.check(token) is None
    assert door.check(None) is None and door.check("nope") is None
