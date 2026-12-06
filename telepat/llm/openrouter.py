"""09.11 (owner): Sonnet for the live avatar, through OpenRouter.

The 9.11 check (same avatar prompt, same questions): Sonnet 5.5 with the least thinking - the first
phrase in ~1.4 s (GPT-120B on Groq ~0.2 s), but it talks like a living person. On OpenRouter Sonnet
5.5 must think before answering - «low» keeps it short. GPT on Groq stays the fallback (router.py).
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator

import httpx

from telepat.core.models import ContextPacket

from .base import ConversationProvider, ConversationResult, ProviderUsage
from .prompt import build_chat_messages, system_prompt

# 09.11 (owner): «максимально ускорить» - one connection kept open for every answer (no new
# handshake each time), and the long avatar description is cached at Anthropic: it is sent once
# while the greeting plays (warm), later answers read it from the cache - faster and ~10x cheaper.
_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0),
                                    limits=httpx.Limits(max_keepalive_connections=4, keepalive_expiry=600))
    return _client


def _no_upfront_thinking() -> dict:
    """12.11 (owner, measured): at «low» Sonnet 5.5 still thought 200-400 tokens before 2 answers in 10
    (3.6-3.9 s to the first word); Anthropic's lowest setting «between_tools» - no thinking before the answer:
    10 of 10 answers began in 0.7-1.2 s. Off: TELEPAT_AVATAR_SONNET_UPFRONT_THINKING=1."""
    if os.getenv("TELEPAT_AVATAR_SONNET_UPFRONT_THINKING", "0") == "1":
        return {}
    return {"thinking": {"type": "between_tools"}}


def _cached(messages: list[dict]) -> list[dict]:
    """The avatar description (the first system message) is marked for the Anthropic cache.
    13.11: the entry-chart notes right after it are marked too - the same for the whole talk."""
    def mark(m: dict) -> dict:
        return {"role": "system", "content": [
            {"type": "text", "text": m["content"], "cache_control": {"type": "ephemeral"}}]}
    if messages and messages[0].get("role") == "system" and isinstance(messages[0].get("content"), str):
        rest = list(messages[1:])
        if (rest and rest[0].get("role") == "system" and isinstance(rest[0].get("content"), str)
                and rest[0]["content"].startswith("ЗНАНИЕ О СОБЕСЕДНИКЕ")):
            rest[0] = mark(rest[0])
        messages = [mark(messages[0]), *rest]
    return messages


class OpenRouterConversationProvider(ConversationProvider):
    name = "openrouter"
    endpoint = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(self, servers: dict | None = None) -> None:
        self._servers = servers          # which OpenRouter servers; None - the fastest one now

    def second(self) -> "OpenRouterConversationProvider":
        """12.11 (owner): the second Sonnet, asked when the first one is stuck - on other servers
        (the first one usually lands on Azure; a stuck server is a random hiccup on their side)."""
        return OpenRouterConversationProvider(servers={"order": ["google-vertex", "anthropic", "amazon-bedrock"]})

    @property
    def configured(self) -> bool:
        return bool(self._key())

    @staticmethod
    def _key() -> str:
        return os.getenv("OPENROUTER_API_KEY", "").strip()    # the pasted key had a trailing newline

    @property
    def model(self) -> str:
        # 06.12 (owner): «Хайку основная модель и на трактовке, и на голосе» - the OpenRouter brain of the talk is Haiku 5.5
        return os.getenv("TELEPAT_AVATAR_OPENROUTER_MODEL", "anthropic/claude-haiku-5.5")

    def _payload(self, context: ContextPacket, *, stream: bool) -> dict:
        body = {
            "model": self.model,
            "messages": _cached(build_chat_messages(context)),
            "temperature": 0.55,
            "max_tokens": 1500,   # 15.11 (owner): a full answer must fit, not be cut at ~700 tokens
            "reasoning": {"effort": os.getenv("TELEPAT_AVATAR_OPENROUTER_REASONING", "low")},
            "provider": self._servers or {"sort": "latency"},
            "usage": {"include": True},
            "stream": stream,
            **_no_upfront_thinking(),
        }
        if "haiku" in self.model:
            # 06.12 (probe on Modal: HTTP 400 «Thinking.type between_tools is not supported on claude-haiku-5.5»):
            # Haiku answers without thinking at all - no thinking settings are sent
            body.pop("thinking", None)
            body.pop("reasoning", None)
        return body

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._key()}", "X-Title": "Quantareon live avatar",
                "HTTP-Referer": "https://quantareon.com"}

    async def generate(self, context: ContextPacket) -> ConversationResult:
        parts = [piece async for piece in self.stream(context)]
        return ConversationResult(text="".join(parts).strip(), model=self.model)

    async def stream(self, context: ContextPacket, usage_sink: dict | None = None) -> AsyncIterator[str]:
        if not self.configured:
            raise RuntimeError("OPENROUTER_API_KEY is not configured")
        payload = self._payload(context, stream=True)
        from telepat.observability import talk_cost
        session_id = getattr(context, "session_id", None)
        seen = {"id": None, "cost": False}
        try:
            async with _http().stream("POST", self.endpoint, headers=self._headers(), json=payload) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("error"):
                        raise RuntimeError(str(chunk["error"])[:200])
                    seen["id"] = seen["id"] or chunk.get("id")
                    usage = chunk.get("usage")
                    if usage and usage.get("cost") is not None and not seen["cost"]:
                        seen["cost"] = True              # 05.12 (owner): the talk's cost on his board
                        talk_cost.add_openrouter(session_id, usage.get("cost"))
                    if usage and usage_sink is not None:
                        cached = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
                        total = int(usage.get("prompt_tokens") or 0)
                        usage_sink["usage"] = ProviderUsage(
                            input_tokens=max(0, total - cached),
                            output_tokens=int(usage.get("completion_tokens") or 0),
                            cached_input_tokens=cached)
                        usage_sink["model"] = payload["model"]
                        usage_sink["cached_tokens"] = cached
                    for choice in chunk.get("choices") or []:
                        piece = (choice.get("delta") or {}).get("content")   # its thinking is not spoken
                        if piece:
                            yield piece
        finally:
            if not seen["cost"]:
                talk_cost.later(session_id, seen["id"])


async def warm(*, owner: bool, session_id: str | None = None) -> dict:
    """While the greeting plays: open the connection and put the avatar description into the cache.
    Only the description is read (the answer is cut at its first piece) - about 0.5 ₽ once per talk."""
    key = OpenRouterConversationProvider._key()
    if not key:
        return {"ok": False}
    provider = OpenRouterConversationProvider()
    from types import SimpleNamespace

    text = system_prompt(SimpleNamespace(response_style={"spoken": True, "owner": owner}))
    payload = {
        "model": provider.model,
        "messages": _cached([{"role": "system", "content": text}, {"role": "user", "content": "Привет."}]),
        "max_tokens": 1200, "reasoning": {"effort": "low"}, "provider": {"sort": "latency"},
        "usage": {"include": True}, "stream": True, **_no_upfront_thinking(),
    }
    try:
        async with _http().stream("POST", provider.endpoint, headers=provider._headers(), json=payload) as r:
            if r.status_code != 200:
                return {"ok": False, "status": r.status_code}
            async for line in r.aiter_lines():
                if line.startswith("data:") and '"choices"' in line:
                    try:
                        from telepat.observability import talk_cost
                        talk_cost.later(session_id, json.loads(line[5:]).get("id"))
                    except Exception:
                        pass
                    break                    # the description is read and cached - enough
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}
