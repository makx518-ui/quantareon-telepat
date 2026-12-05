"""05.12 (owner): «сколько стоит 10-минутный разговор с картой» - the meter on his board."""
import asyncio
import time

from telepat.llm.base import ProviderUsage
from telepat.observability import talk_cost as T


def test_the_cost_of_a_talk_and_of_ten_minutes(monkeypatch):
    async def fake_rate():
        return 80.0
    monkeypatch.setattr(T, "usd_rub", fake_rate)
    c = T.TalkCost("s-cost")
    asyncio.run(c.begin())
    c.started = time.monotonic() - 5 * 60                       # five minutes of talk
    T.add_openrouter("s-cost", 0.15)                            # an answer of Sonnet
    T.add_openrouter("s-cost", 0.10)                            # the psychologist
    T.add_openrouter("other-talk", 5.0)                         # another talk is not counted here
    T.note_tokens("s-cost", "qwen/qwen3.6-27b", ProviderUsage(input_tokens=100_000, output_tokens=10_000))
    for _ in range(40):
        c.said("Фраза аватара средней длины, около семидесяти букв, как в живом разговоре.")
    c.chart_usd = 0.34
    p = c.parts()
    assert abs(p["openrouter"] - 0.25) < 1e-9 and c.openrouter_calls == 2
    assert abs(p["groq"] - (100_000 * 0.80 + 10_000 * 4.00) / 1e6) < 1e-9
    assert c.yandex_requests == 40 and abs(p["yandex_rub"] - 6.4) < 1e-9
    line = c.line()
    assert line.startswith("Цена разговора за 5,0 мин: Сонет и всё в OpenRouter 20,0 ₽")
    assert "карта 27,2 ₽" in line and "За 10 минут в этом темпе ≈" in line and "из 500 ₽" in line
    c.close()
    T.add_openrouter("s-cost", 1.0)                             # after the talk - nothing
    assert abs(c.openrouter_usd - 0.25) < 1e-9
