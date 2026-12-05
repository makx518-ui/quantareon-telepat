"""05.12 (owner): «Ваш город Ижевск? Верно / Изменить» - the city the visitor typed is found by name on the server."""
from fastapi.testclient import TestClient

from telepat.api.main import app
from telepat.llm import world

client = TestClient(app)


def test_city_found_with_coordinates_and_zone(monkeypatch):
    async def place(name):
        assert name == "Казань"
        return {"city": "Казань", "region": "Татарстан", "country": "Россия", "country_code": "RU",
                "lat": 55.79, "lon": 49.12, "tz": "Europe/Moscow"}
    monkeypatch.setattr(world, "place", place)
    r = client.post("/seans/gorod", json={"gorod": "Казань"})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "city": "Казань", "region": "Татарстан", "country": "Россия",
                        "lat": 55.79, "lon": 49.12, "tz": "Europe/Moscow"}


def test_unknown_city_is_404(monkeypatch):
    async def place(name):
        return None
    monkeypatch.setattr(world, "place", place)
    r = client.post("/seans/gorod", json={"gorod": "Нетакогогорода"})
    assert r.status_code == 404 and r.json()["detail"] == "city_not_found"


def _owner_chart(monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from telepat.astro import entry_notes
    from telepat.core import avatar_brain
    got = {}

    async def owner_check(key, ip):
        return True

    async def start(place, now=None):
        got.update(place)
        return SimpleNamespace(moment=datetime.now(timezone.utc), state="counting")
    monkeypatch.setattr(avatar_brain, "owner_check", owner_check)
    monkeypatch.setattr(entry_notes, "enabled", lambda: True)
    monkeypatch.setattr(entry_notes, "owner_test_start", start)
    return got


def test_owner_test_chart_is_read_for_the_confirmed_city(monkeypatch):
    got = _owner_chart(monkeypatch)
    r = client.post("/owner/test-chart", json={"key": "k", "place": "Казань", "lat": 55.79, "lon": 49.12,
                                               "tz": "Europe/Moscow"})
    assert r.status_code == 200 and r.json()["city"] == "Казань"
    assert got == {"city": "Казань", "lat": 55.79, "lon": 49.12, "tz": "Europe/Moscow"}


def test_owner_test_chart_without_a_city_stays_at_home(monkeypatch):
    got = _owner_chart(monkeypatch)
    r = client.post("/owner/test-chart", json={"key": "k"})
    assert r.status_code == 200 and got["city"] == "Ижевск" and got["tz"] == "Europe/Samara"
