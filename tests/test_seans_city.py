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
