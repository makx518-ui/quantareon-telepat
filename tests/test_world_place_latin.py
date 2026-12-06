"""06.12 (the English page): «London» was found as a village in Pakistan, «Moscow» in Peru - a Latin name is looked up
in English, as it is, and the biggest town with exactly that name wins."""
import asyncio

from telepat.llm import world


def test_a_latin_city_name_is_looked_up_in_english_and_the_big_city_wins(monkeypatch):
    asked = []

    async def fake(name, count=5, language="ru"):
        asked.append((name, language))
        return [{"name": "London", "country": "Canada", "feature_code": "PPL", "population": 383822,
                 "latitude": 42.98, "longitude": -81.23, "timezone": "America/Toronto"},
                {"name": "London", "country": "United Kingdom", "feature_code": "PPLC", "population": 7556900,
                 "latitude": 51.51, "longitude": -0.13, "timezone": "Europe/London"},
                {"name": "Londonderry", "country": "United Kingdom", "feature_code": "PPL", "population": 83652,
                 "latitude": 55.0, "longitude": -7.3, "timezone": "Europe/London"}]
    monkeypatch.setattr(world, "_geocode", fake)
    monkeypatch.setattr(world, "_cached", lambda *a, **k: None)
    got = asyncio.run(world.place("London"))
    assert asked == [("london", "en")]
    assert got["country"] == "United Kingdom" and got["tz"] == "Europe/London"
