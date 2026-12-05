import pytest

from telepat.core.models import ContextPacket
from telepat.llm.base import (
    ConversationProvider,
    ConversationResult,
    ProviderUsage,
)
from telepat.llm.router import (
    ConversationUnavailableError,
    LLMRouter,
    llm_router,
)
from telepat.observability.usage import usage_registry


@pytest.mark.asyncio
async def test_auto_router_falls_back_to_mock_without_keys(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    context = ContextPacket(
        session_id="s",
        user_id="u",
        language="ru",
        current_message="Привет",
        intent="casual_conversation",
    )

    text, provider = await llm_router.generate(context, provider="auto")
    assert text
    assert provider == "mock"


def test_router_registers_all_conversation_candidates() -> None:
    assert llm_router.get("groq") is not None
    assert llm_router.get("gemini") is not None
    assert llm_router.get("openai") is not None
    assert llm_router.get("claude") is not None
    assert llm_router.get("mock") is not None



class _BrokenProvider(ConversationProvider):
    name = "broken"

    @property
    def configured(self) -> bool:
        return True

    async def generate(self, context: ContextPacket) -> str:
        raise RuntimeError("provider outage")


@pytest.mark.asyncio
async def test_real_provider_failure_does_not_fall_back_to_mock(
    monkeypatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    router = LLMRouter()
    router.register(_BrokenProvider())

    context = ContextPacket(
        session_id="s",
        user_id="u",
        language="ru",
        current_message="Привет",
        intent="casual_conversation",
    )

    with pytest.raises(
        ConversationUnavailableError,
        match="broken:RuntimeError",
    ):
        await router.generate(context, provider="broken")


@pytest.mark.asyncio
async def test_explicit_mock_remains_available_for_diagnostics() -> None:
    router = LLMRouter()
    router.register(_BrokenProvider())

    context = ContextPacket(
        session_id="s",
        user_id="u",
        language="ru",
        current_message="Привет",
        intent="casual_conversation",
    )

    text, provider = await router.generate(context, provider="mock")

    assert text
    assert provider == "mock"



class _UsageProvider(ConversationProvider):
    name = "usage-provider"

    @property
    def configured(self) -> bool:
        return True

    async def generate(
        self,
        context: ContextPacket,
    ) -> ConversationResult:
        return ConversationResult(
            text="usage reply",
            model="usage-model",
            usage=ProviderUsage(
                input_tokens=120,
                output_tokens=30,
                cached_input_tokens=20,
            ),
        )


@pytest.mark.asyncio
async def test_router_records_provider_usage_per_session() -> None:
    usage_registry.reset()
    router = LLMRouter()
    router.register(_UsageProvider())

    context = ContextPacket(
        session_id="usage-router-session",
        user_id="usage-router-user",
        language="ru",
        current_message="Привет",
        intent="casual_conversation",
    )

    text, provider = await router.generate(
        context,
        provider="usage-provider",
    )

    assert text == "usage reply"
    assert provider == "usage-provider"

    usage = usage_registry.snapshot("usage-router-session")
    assert usage is not None
    assert usage["input_tokens"] == 120
    assert usage["output_tokens"] == 30
    assert usage["cached_input_tokens"] == 20
    assert usage["models"] == {"usage-model": 1}


class _Streamer(ConversationProvider):
    """05.12: a live-avatar brain that either hangs before its first word or answers at once."""

    def __init__(self, name: str, text: str | None) -> None:
        self.name, self._text = name, text

    @property
    def configured(self) -> bool:
        return True

    async def generate(self, context: ContextPacket) -> str:
        raise RuntimeError("not used")

    def second(self):
        return self

    async def stream(self, context: ContextPacket, usage_sink: dict | None = None):
        import asyncio
        if self._text is None:
            await asyncio.sleep(60)                 # Groq hung
        yield self._text


@pytest.mark.asyncio
@pytest.mark.parametrize("brain,first", [("qwen", "qwen"), ("gpt", "groq")])
async def test_groq_hanging_is_answered_by_sonnet_on_another_service(monkeypatch, brain, first) -> None:
    # 05.12 (owner's log 10:01): Qwen, its second try and GPT are all on Groq - 22 s of silence when Groq hung
    import asyncio
    monkeypatch.setenv("TELEPAT_AVATAR_QWEN_SECOND_AFTER", "0.05")
    monkeypatch.setenv("TELEPAT_AVATAR_QWEN_HEDGE_AFTER", "0.1")
    router = LLMRouter()
    for p in (_Streamer("qwen", None), _Streamer("groq", None), _Streamer("openrouter", "Отвечаю."),
              _Streamer("gemini", None)):
        router.register(p)
    monkeypatch.setattr(router, "_order", lambda requested=None: ["groq", "gemini"])
    context = ContextPacket(session_id="s", user_id="u", language="ru", current_message="Что ты молчишь?",
                            intent="casual_conversation", response_style={"spoken": True, "brain": brain})
    assert router._stream_order(context)[:2] == [first, "openrouter"]
    meta: dict = {}

    async def first_words():
        return [p async for p in router.stream(context, meta)]
    assert await asyncio.wait_for(first_words(), timeout=2) == ["Отвечаю."]
    assert meta["provider"] == "openrouter" and meta["fallback_from"] == first


class _StopsMidway(_Streamer):
    """05.12: starts the answer, then goes silent (Groq hung in the middle)."""

    async def stream(self, context: ContextPacket, usage_sink: dict | None = None):
        import asyncio
        yield "Асцендент в Стрельце,"
        await asyncio.sleep(60)
        yield "никогда"


class _GoesOn(_Streamer):
    seen: dict = {}

    async def stream(self, context: ContextPacket, usage_sink: dict | None = None):
        _GoesOn.seen = dict(context.response_style)
        yield "а Луна в Скорпионе."


@pytest.mark.asyncio
async def test_answer_stopped_midway_goes_on_from_the_same_word_on_another_service(monkeypatch) -> None:
    # 05.12 (owner): «если он замолчал посреди ответа - через 5 сек продолжает с того же момента»
    import asyncio
    monkeypatch.setenv("TELEPAT_AVATAR_MID_STALL", "0.1")
    router = LLMRouter()
    for p in (_StopsMidway("qwen", "x"), _Streamer("groq", None), _GoesOn("openrouter", "x"), _Streamer("gemini", None)):
        router.register(p)
    monkeypatch.setattr(router, "_order", lambda requested=None: ["groq", "gemini"])
    context = ContextPacket(session_id="s", user_id="u", language="ru", current_message="Что по карте?",
                            intent="casual_conversation", response_style={"spoken": True, "brain": "qwen"})
    meta: dict = {}

    async def whole():
        return [p async for p in router.stream(context, meta)]
    pieces = await asyncio.wait_for(whole(), timeout=3)
    assert "".join(pieces) == "Асцендент в Стрельце, а Луна в Скорпионе."
    assert _GoesOn.seen["continue_from"] == "Асцендент в Стрельце,"
    assert meta["mid_answer_rescue"] == "openrouter"


def test_prompt_tells_the_rescuer_to_go_on_without_repeating() -> None:
    from telepat.llm.prompt import build_chat_messages
    context = ContextPacket(session_id="s", user_id="u", language="ru", current_message="Что по карте?",
                            intent="casual_conversation", response_style={"spoken": True,
                                                                           "continue_from": "Асцендент в Стрельце,"})
    last = build_chat_messages(context)[-1]
    assert last["role"] == "system" and "«Асцендент в Стрельце,»" in last["content"]
    assert "Не повторяй сказанное" in last["content"]
