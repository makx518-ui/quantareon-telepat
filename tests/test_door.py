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

    async def fake_token(*a):
        return {"sessionToken": "t"}
    monkeypatch.setattr(main.anam, "create_session_token", fake_token)
    c = _client(monkeypatch)
    assert c.post("/avatar/anam/session", json={"look": "x"}).status_code == 403
    assert c.post("/avatar/anam/session", json={"pass": "made-up"}).status_code == 403
    good = door.issue("owner")
    assert c.post("/avatar/anam/session", json={"pass": good}).json() == {"sessionToken": "t"}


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
