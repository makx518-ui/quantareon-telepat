from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator
from time import perf_counter

from telepat.config.settings import settings
from telepat.core.models import ContextPacket
from telepat.observability.metrics import runtime_metrics
from telepat.observability.usage import usage_registry

from .base import ConversationProvider, ConversationResult
from .claude import ClaudeConversationProvider
from .gemini import GeminiConversationProvider
from .groq import GroqConversationProvider, QwenConversationProvider
from .mock import MockConversationProvider
from .openai import OpenAIConversationProvider
from .openrouter import OpenRouterConversationProvider


logger = logging.getLogger(__name__)


class ConversationUnavailableError(RuntimeError):
    """Configured conversation providers exist but none can answer."""


class LLMRouter:
    """Select a provider and return the real provider name used."""

    def __init__(self) -> None:
        providers: list[ConversationProvider] = [
            GroqConversationProvider(),
            QwenConversationProvider(),
            GeminiConversationProvider(),
            OpenAIConversationProvider(),
            ClaudeConversationProvider(),
            MockConversationProvider(),
            OpenRouterConversationProvider(),
        ]
        self._providers = {provider.name: provider for provider in providers}

    def register(self, provider: ConversationProvider) -> None:
        self._providers[provider.name] = provider

    def get(self, name: str) -> ConversationProvider | None:
        return self._providers.get(name.lower())

    def _order(self, requested: str | None = None) -> list[str]:
        name = (requested or settings.conversation_provider or "auto").lower()
        if name != "auto":
            fallbacks = [
                item for item in settings.conversation_fallbacks
                if item != name
            ]
            return [name, *fallbacks]
        return list(settings.conversation_fallbacks)

    async def generate(
        self,
        context: ContextPacket,
        *,
        provider: str | None = None,
    ) -> tuple[str, str]:
        errors: list[str] = []
        order = self._order(provider)

        explicit_name = (
            provider
            or settings.conversation_provider
            or "auto"
        ).lower()
        explicit_mock = explicit_name == "mock"

        configured_real = {
            name
            for name in order
            if name != "mock"
            and (candidate := self.get(name)) is not None
            and candidate.configured
        }

        for name in order:
            candidate = self.get(name)
            if candidate is None:
                continue
            if not candidate.configured:
                continue

            # A configured real provider failing must surface as a real error,
            # not silently turn TELEPAT into the development mock persona.
            if (
                candidate.name == "mock"
                and configured_real
                and not explicit_mock
            ):
                continue

            started = perf_counter()
            try:
                result = await candidate.generate(context)
                if isinstance(result, str):
                    # Backward-compatible bridge for diagnostic/custom
                    # providers. Production providers return ConversationResult.
                    result = ConversationResult(
                        text=result,
                        model=candidate.name,
                    )

                runtime_metrics.record(
                    "llm",
                    (perf_counter() - started) * 1000,
                    ok=True,
                    provider=candidate.name,
                )
                usage_registry.record(
                    context.session_id,
                    provider=candidate.name,
                    model=result.model,
                    usage=result.usage,
                )
                return result.text, candidate.name
            except Exception as exc:
                runtime_metrics.record(
                    "llm",
                    (perf_counter() - started) * 1000,
                    ok=False,
                    provider=candidate.name,
                )
                logger.warning(
                    "LLM provider %s failed: %s",
                    candidate.name,
                    type(exc).__name__,
                )
                errors.append(f"{candidate.name}:{type(exc).__name__}")

        raise ConversationUnavailableError(
            "No conversation provider succeeded"
            + (f" ({', '.join(errors)})" if errors else "")
        )

    def _stream_order(self, context: ContextPacket) -> list[str]:
        order = self._order()
        style = getattr(context, "response_style", None) or {}
        # 12.11 (owner): the live avatar answers with the brain chosen on his switch (GPT or Sonnet,
        # telepat/core/avatar_brain.py); GPT-120 on Groq is Sonnet's backup
        brain = str(style.get("brain") or "gpt").lower()
        base = [n for n in order if n not in ("openrouter", "qwen")]
        if not style.get("spoken"):
            return base
        rest = [n for n in base if n != "groq"]
        # 12.11 (owner): Sonnet -> (a second Sonnet, in the race) -> Qwen -> GPT-120; Qwen -> GPT-120;
        # GPT -> Qwen
        if brain == "sonnet":
            # 06.12 (owner): «Хайку основная, GPT-120 на Groq — запасная: если отвалилось, подключается Groq, это
            # разные сервисы» - Haiku (OpenRouter) -> GPT-120 (Groq) -> Qwen (Groq)
            return ["openrouter", "groq", "qwen", *rest]
        # 05.12 (owner's log 10:01: 22 s of silence at «думает», then a normal answer): Qwen, its second try and
        # GPT are all on Groq - when Groq hangs they hang together. Sonnet on OpenRouter (another service) is the
        # race's backup after 5 s; the other Groq brain stays behind it.
        if brain == "qwen":
            return ["qwen", "openrouter", "groq", *rest]
        return ["groq", "openrouter", "qwen", *rest]

    def _stream_race(self, context: ContextPacket, meta: dict, order: list[str]) -> AsyncIterator[str]:
        return _race_stream_impl(self, context, meta, order)

    async def stream(self, context: ContextPacket, meta: dict) -> AsyncIterator[str]:
        """Reply pieces as they are written. Streams from the first configured provider that can
        stream; if it fails (or is silent too long) before any text, the next one streams instead
        (09.11: Sonnet first for the live avatar, GPT on Groq behind it), at last generate()."""
        # 12.11 (live test): Sonnet once waited 4.5 s for its first word (the answer came after 6 s) -
        # silent more than 2 s, GPT answers instead
        first_wait = float(os.getenv("TELEPAT_AVATAR_FIRST_WORD_TIMEOUT", "6.0"))
        order = self._stream_order(context)
        # 13.11 (owner's board 06:09): Qwen on Groq now and then hung before its first word and the avatar was
        # silent until he spoke again - Qwen gets Sonnet's insurance too (a second Qwen, then GPT)
        if order and order[0] in ("openrouter", "qwen", "groq") and os.getenv("TELEPAT_AVATAR_HEDGE", "1") != "0":
            won = False
            async for piece in self._stream_race(context, meta, order):
                won = True
                yield piece
            if won:
                return
            order = [n for n in order if n != order[0]]       # both failed before a word: the old way
        for name in order:
            candidate = self.get(name)
            if candidate is None or not candidate.configured or name == "mock":
                continue
            if not hasattr(candidate, "stream"):
                break
            started = perf_counter()
            sent = False
            sink: dict = {}
            pieces = candidate.stream(context, sink).__aiter__()
            try:
                try:
                    # no brain holds the voice: silent too long -> the next one answers instead
                    # (12.11 Sonnet; 13.11 every brain - Qwen once hung on Groq)
                    piece = await asyncio.wait_for(pieces.__anext__(), timeout=first_wait)
                except StopAsyncIteration:
                    piece = None
                if piece is not None:
                    sent = True
                    meta["first_token_ms"] = round((perf_counter() - started) * 1000)
                    yield piece
                    async for piece in _rest_with_rescue(self, context, meta, name, pieces, [piece]):
                        yield piece
            except Exception as exc:
                runtime_metrics.record("llm", (perf_counter() - started) * 1000, ok=False, provider=name)
                logger.warning("LLM stream %s failed: %s", name, type(exc).__name__)
                with contextlib.suppress(Exception):
                    await pieces.aclose()
                if sent:
                    raise
                meta.setdefault("fallback_from", name)
                meta["fallback_reason"] = "timeout" if isinstance(exc, asyncio.TimeoutError) else type(exc).__name__
                _tell(meta, f"Мозг: {_BRAIN_RU.get(name, name)} не ответил ({meta['fallback_reason']}) — следующий")
                continue
            runtime_metrics.record("llm", (perf_counter() - started) * 1000, ok=True, provider=name)
            if sink.get("usage") is not None:
                usage_registry.record(context.session_id, provider=name, model=sink.get("model") or name,
                                      usage=sink["usage"])
            meta["provider"] = name
            meta["model"] = sink.get("model") or getattr(candidate, "model", None) or name
            if "cached_tokens" in sink:
                meta["cached_tokens"] = sink["cached_tokens"]      # 09.11: the description came from the cache
            if sent:
                return
            break
        started = perf_counter()
        text, provider_name = await self.generate(context)
        meta["provider"] = provider_name
        meta["first_token_ms"] = round((perf_counter() - started) * 1000)
        yield text


_GROQ_FAMILY = {"qwen", "groq"}


def _service(name: str) -> str:
    return "groq" if name in _GROQ_FAMILY else name


async def _rest_with_rescue(router: "LLMRouter", context: ContextPacket, meta: dict, name: str, pieces,
                            said: list[str]):
    """05.12 (owner): «если он замолчал посреди ответа, через 5 сек продолжает с того же момента». The rest of a
    started answer; its brain silent MID_STALL s (or broken) - another brain, on another service first, goes on
    from the very word it stopped at (prompt: continue_from)."""
    stall = float(os.getenv("TELEPAT_AVATAR_MID_STALL", "5.0"))
    first_wait = float(os.getenv("TELEPAT_AVATAR_FIRST_WORD_TIMEOUT", "6.0"))
    while True:
        try:
            piece = await asyncio.wait_for(pieces.__anext__(), timeout=stall)
        except StopAsyncIteration:
            return
        except Exception as exc:
            reason = "молчал " + f"{stall:.0f}".replace(".", ",") + " сек" if isinstance(exc, asyncio.TimeoutError) \
                else type(exc).__name__
            logger.warning("LLM stream %s stalled mid-answer: %s", name, reason)
            _tell(meta, f"Мозг: {_BRAIN_RU.get(name, name)} замолчал посреди ответа ({reason}) — передаю другому")
            with contextlib.suppress(Exception):
                await pieces.aclose()
            break
        said.append(piece)
        yield piece
    style = dict(context.response_style or {})
    style["continue_from"] = "".join(said)
    rescue_context = context.model_copy(update={"response_style": style})
    order = [n for n in router._stream_order(context) if n != name]
    order = [n for n in order if _service(n) != _service(name)] + [n for n in order if _service(n) == _service(name)]
    for other in order:
        candidate = router.get(other)
        if candidate is None or not candidate.configured or other == "mock" or not hasattr(candidate, "stream"):
            continue
        more = candidate.stream(rescue_context, {}).__aiter__()
        try:
            piece = await asyncio.wait_for(more.__anext__(), timeout=first_wait)
        except BaseException as exc:
            with contextlib.suppress(Exception):
                await more.aclose()
            if isinstance(exc, asyncio.CancelledError):
                raise
            continue
        meta["route"] = f"{name} замолчал посреди ответа — продолжил {other} с того же места"
        meta["mid_answer_rescue"] = other
        yield (" " if said and not said[-1][-1:].isspace() and not piece[:1].isspace() else "") + piece
        async for piece in more:
            yield piece
        return
    raise TimeoutError("the answer stopped in the middle and no brain could go on")


_OR = "Хайку" if "haiku" in os.getenv("TELEPAT_AVATAR_OPENROUTER_MODEL", "anthropic/claude-haiku-5.5") else "Сонет"
_BRAIN_RU = {"qwen": "Квин", "qwen2": "второй Квин", "groq": "GPT", "groq2": "второй GPT", "openrouter": _OR,
             "openrouter2": "второй " + _OR, "gemini": "Gemini", "openai": "OpenAI", "claude": "Claude"}


def _tell(meta: dict, text: str) -> None:
    """05.12 (owner): every step of choosing the brain on the board - where an answer waits is seen, not guessed."""
    hook = meta.get("on_event") if isinstance(meta, dict) else None
    if hook is not None:
        with contextlib.suppress(Exception):
            hook(text)


async def _first_piece(name: str, candidate, context: ContextPacket):
    sink: dict = {}
    pieces = candidate.stream(context, sink).__aiter__()
    try:
        piece = await pieces.__anext__()
    except BaseException:
        with contextlib.suppress(Exception):
            await pieces.aclose()
        raise
    return name, candidate, sink, pieces, piece


async def _race_stream_impl(router: "LLMRouter", context: ContextPacket, meta: dict, order: list[str]):
    """Sonnet answers. 12.11 (owner, measured): Sonnet's first word comes in ~1 s, but now and then an
    OpenRouter server gets stuck (4 s, once 11 s) - a random hiccup on their side. So:
    - Sonnet silent SECOND_AFTER s (1.5) -> the same question to a second Sonnet on other servers;
    - both silent (or failed) GPT_AFTER s (6) -> GPT-120 answers (the last backup);
    the first to speak wins, the others are stopped."""
    first = order[0] if order else "openrouter"
    if first in ("qwen", "groq"):   # 13.11: Qwen / GPT on Groq speak in 0.5-0.9 s - a second try after 2 s,
        # the other brain after 5 (Qwen → GPT, GPT → Qwen)
        second_after = float(os.getenv("TELEPAT_AVATAR_QWEN_SECOND_AFTER", "2.0"))
        gpt_after = float(os.getenv("TELEPAT_AVATAR_QWEN_HEDGE_AFTER", "5.0"))
    else:
        # 06.12 (owner): «второй Хайку через 2 секунды; если и он не сработал — сразу GPT на Groq»: Haiku silent 2 s ->
        # a second Haiku on other servers; both silent at 4 s (or both failed earlier) -> GPT-120 on Groq
        second_after = float(os.getenv("TELEPAT_AVATAR_SONNET_SECOND_AFTER", "2.0"))
        gpt_after = float(os.getenv("TELEPAT_AVATAR_HEDGE_AFTER", "4.0"))
    give_up = float(os.getenv("TELEPAT_AVATAR_RACE_GIVE_UP", "14.0"))
    sonnet = router.get(first)
    if sonnet is None or not sonnet.configured:
        return
    second = sonnet.second() if hasattr(sonnet, "second") else sonnet
    backup_name = next((n for n in order[1:] if (c := router.get(n)) is not None and c.configured
                        and n != "mock" and hasattr(c, "stream")), None)
    started = perf_counter()
    one, two = ("openrouter", "openrouter2") if first == "openrouter" else (first, first + "2")
    tasks: dict[asyncio.Task, str] = {asyncio.ensure_future(_first_piece(one, sonnet, context)): one}
    launched = {one}
    failures: dict[str, str] = {}
    winner = None
    while winner is None:
        elapsed = perf_counter() - started
        if two not in launched and (elapsed >= second_after or one in failures):
            launched.add(two)                                # the first one is stuck (or failed)
            _tell(meta, f"Мозг: {_BRAIN_RU.get(one, one)} " + (f"ошибка ({failures[one]})" if one in failures else
                  f"молчит {elapsed:.1f} с") + f" — спрашиваю {_BRAIN_RU.get(two, two)}")
            tasks[asyncio.ensure_future(_first_piece(two, second, context))] = two
            continue
        sonnets_failed = {one, two} <= set(failures)
        if backup_name and backup_name not in launched and (elapsed >= gpt_after or sonnets_failed):
            launched.add(backup_name)                        # both Sonnets silent or failed: Qwen (then GPT-120)
            _tell(meta, f"Мозг: {_BRAIN_RU.get(one, one)} молчит {elapsed:.1f} с — подключаю "
                        f"{_BRAIN_RU.get(backup_name, backup_name)}")
            tasks[asyncio.ensure_future(_first_piece(backup_name, router.get(backup_name), context))] = backup_name
            continue
        if not tasks or elapsed >= give_up:
            break
        next_at = [give_up]
        if two not in launched:
            next_at.append(second_after)
        if backup_name and backup_name not in launched:
            next_at.append(gpt_after)
        timeout = max(0.0, min(next_at) - elapsed)
        done, _ = await asyncio.wait(set(tasks), timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        ok = [t for t in done if not t.cancelled() and t.exception() is None]
        for t in done:
            name = tasks.pop(t)
            if t.cancelled() or t.exception() is not None:
                failures[name] = "cancelled" if t.cancelled() else type(t.exception()).__name__
        if ok:
            ok.sort(key=lambda t: {one: 0, two: 1}.get(t.result()[0], 2))
            winner = ok[0].result()
            for t in ok[1:]:
                with contextlib.suppress(Exception):
                    await t.result()[3].aclose()
    for t in list(tasks):
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    if winner is None:
        for name, why in failures.items():
            logger.warning("LLM race: %s failed: %s", name, why)
        _tell(meta, f"Мозг: никто не ответил за {perf_counter() - started:.0f} с" +
              (" (" + ", ".join(f"{_BRAIN_RU.get(n, n)}: {w}" for n, w in failures.items()) + ")" if failures else ""))
        return
    name, candidate, sink, pieces, piece = winner
    meta["first_token_ms"] = round((perf_counter() - started) * 1000)
    # 06.12 (owner): «всё написать в табло» - every answer: which brain, on which server, how fast
    where = ""
    if name in ("openrouter", "openrouter2"):
        from telepat.llm.openrouter import server_ru
        where = f" ({server_ru(sink.get('server'))})" if sink.get("server") else ""
    _tell(meta, f"Мозг: ответил {_BRAIN_RU.get(name, name)}{where} через {meta['first_token_ms'] / 1000:.1f} с")
    if name == two:
        meta["route"] = {"openrouter": "первый Хайку молчал — ответил второй",
                         "qwen": "первый Квин залип — ответил второй"}.get(one, "первый GPT залип — ответил второй")
        name = one
    elif name != one:
        meta.setdefault("fallback_from", one)
        meta["fallback_reason"] = failures.get(one) or "slow"
    yield piece
    try:
        async for piece in _rest_with_rescue(router, context, meta, name, pieces, [piece]):
            yield piece
    except Exception as exc:
        runtime_metrics.record("llm", (perf_counter() - started) * 1000, ok=False, provider=name)
        raise
    runtime_metrics.record("llm", (perf_counter() - started) * 1000, ok=True, provider=name)
    if sink.get("usage") is not None:
        usage_registry.record(context.session_id, provider=name, model=sink.get("model") or name, usage=sink["usage"])
    meta["provider"] = name
    meta["model"] = sink.get("model") or getattr(candidate, "model", None) or name
    if "cached_tokens" in sink:
        meta["cached_tokens"] = sink["cached_tokens"]


llm_router = LLMRouter()
