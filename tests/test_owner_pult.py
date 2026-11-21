"""20.11 (owner): the remote for every copy of the site - song now, ghost now; only with the owner key."""
from fastapi.testclient import TestClient

from telepat.api.main import app
from telepat.core import avatar_brain, owner_pult


def _setup(monkeypatch):
    monkeypatch.setattr(avatar_brain, "_store", lambda: None)
    avatar_brain._memory.pop("owner_pult", None)
    owner_pult._cached = None

    async def owner(key):
        return key == "vlad-key-123"
    monkeypatch.setattr(avatar_brain, "is_owner_key", owner)
    return TestClient(app)


def test_pult_needs_owner_key(monkeypatch):
    c = _setup(monkeypatch)
    assert c.get("/pult").json() == {"music": None, "ghost": None, "scenes": False}
    assert c.post("/pult", json={"key": "chuzhoy-klyuch", "music": 2}).status_code == 403
    assert c.get("/pult").json()["music"] is None


def test_song_and_ghost_set_and_cleared(monkeypatch):
    c = _setup(monkeypatch)
    r = c.post("/pult", json={"key": "vlad-key-123", "music": 3}).json()
    assert r["music"]["idx"] == 3 and r["ghost"] is None
    owner_pult._cached = None
    r = c.post("/pult", json={"key": "vlad-key-123", "ghost": True}).json()
    assert r["music"]["idx"] == 3 and r["ghost"]["id"] > 0           # the song is kept
    owner_pult._cached = None
    assert c.get("/pult").json()["ghost"] is not None
    r = c.post("/pult", json={"key": "vlad-key-123", "music": None}).json()
    assert r["music"] is None and r["ghost"] is not None
    owner_pult._cached = None
    r = c.post("/pult", json={"key": "vlad-key-123", "ghost": False}).json()
    assert r == {"music": None, "ghost": None, "scenes": False}
    assert c.post("/pult", json={"key": "vlad-key-123", "music": 999}).status_code == 400


def test_scenes_switch(monkeypatch):
    c = _setup(monkeypatch)
    assert c.get("/pult").json()["scenes"] is False                  # off by default
    assert c.post("/pult", json={"key": "chuzhoy-klyuch", "scenes": True}).status_code == 403
    r = c.post("/pult", json={"key": "vlad-key-123", "scenes": True}).json()
    assert r["scenes"] is True
    owner_pult._cached = None
    r = c.post("/pult", json={"key": "vlad-key-123", "music": 2}).json()
    assert r["scenes"] is True and r["music"]["idx"] == 2           # other commands keep the switch
    owner_pult._cached = None
    assert c.post("/pult", json={"key": "vlad-key-123", "scenes": False}).json()["scenes"] is False


def test_wrong_keys_lock_the_address(monkeypatch):
    c = _setup(monkeypatch)
    avatar_brain._wrong.clear()
    for _ in range(avatar_brain.WRONG_PER_HOUR):
        assert c.post("/pult", json={"key": "podbor-klyucha", "scenes": True}).status_code == 403
    assert c.post("/pult", json={"key": "podbor-klyucha-2", "scenes": True}).status_code == 403   # locked for guessing
    avatar_brain._good_keys[__import__("hashlib").sha256(b"vlad-key-123").hexdigest()] = __import__("time").monotonic()
    assert c.post("/pult", json={"key": "vlad-key-123", "scenes": True}).status_code == 200      # his key always passes
