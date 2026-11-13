from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator

import httpx

from telepat.config.settings import settings
from telepat.core.models import ContextPacket

from .base import ConversationProvider, ConversationResult, ProviderUsage
from .prompt import build_chat_messages


def _normalize_groq_usage(usage: dict) -> ProviderUsage:
    prompt_details = usage.get("prompt_tokens_details") or {}
    total_input = int(usage.get("prompt_tokens") or 0)
    cached_input = int(prompt_details.get("cached_tokens") or 0)
    cached_input = min(max(0, cached_input), max(0, total_input))

    return ProviderUsage(
        input_tokens=max(0, total_input - cached_input),
        output_tokens=int(usage.get("completion_tokens") or 0),
        cached_input_tokens=cached_input,
    )


class GroqConversationProvider(ConversationProvider):
    name = "groq"
    endpoint = "https://api.groq.com/openai/v1/chat/completions"

    @property
    def configured(self) -> bool:
        return bool(os.getenv("GROQ_API_KEY"))

    def _payload(self, context: ContextPacket, *, stream: bool = False) -> dict:
        model = settings.model_for("groq", settings.groq_model)
        if (context.response_style or {}).get("spoken"):
            # 07.11 (owner): the live avatar answers on the faster model; the site voice
            # assistant and text chat keep their own model.
            model = os.getenv("TELEPAT_AVATAR_GROQ_MODEL", "openai/gpt-oss-120b")   # 08.11 owner: test the smarter 120B
        payload = {
            "model": model,
            "messages": build_chat_messages(context),
            "temperature": 0.55,
            "max_completion_tokens": 2500,      # 13.11: GPT thinks before a long data block - room to answer
        }
        if (context.response_style or {}).get("spoken"):
            # Spoken turns (live avatar): like the site voice assistant - the model
            # thinks briefly (reasoning_effort=low) so the first words come fast.
            payload["reasoning_effort"] = os.getenv("TELEPAT_VOICE_REASONING_EFFORT", "low")
        if stream:
            payload["stream"] = True
        # 12.11 (owner): an answer with exact data (weather / time / rates / the sky) - calm, not inventive:
        # Qwen rounded «восемьдесят два шестьдесят шесть» to «восемьдесят два с половиной»
        style = context.response_style or {}
        found = style.get("found") if isinstance(style.get("found"), list) else []
        if any(isinstance(f, dict) and f.get("kind") in ("weather", "time", "rate", "sky") and f.get("text")
               for f in found):
            payload["temperature"] = float(os.getenv("TELEPAT_DATA_TEMPERATURE", "0.2"))
        return payload

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {os.environ['GROQ_API_KEY']}",
            "Content-Type": "application/json",
        }

    async def generate(self, context: ContextPacket) -> ConversationResult:
        if not self.configured:
            raise RuntimeError("GROQ_API_KEY is not configured")

        payload = self._payload(context)
        model = payload["model"]

        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.post(
                self.endpoint,
                headers=self._headers(),
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("Groq returned no choices")

        text = ((choices[0].get("message") or {}).get("content") or "").strip()
        if not text:
            raise RuntimeError("Groq returned an empty response")

        usage = data.get("usage") or {}

        return ConversationResult(
            text=text,
            model=model,
            usage=_normalize_groq_usage(usage),
        )

    async def stream(self, context: ContextPacket, usage_sink: dict | None = None) -> AsyncIterator[str]:
        """Reply text piece by piece as Groq writes it (the live avatar speaks the first sentence at once)."""
        if not self.configured:
            raise RuntimeError("GROQ_API_KEY is not configured")
        payload = self._payload(context, stream=True)
        timeout = httpx.Timeout(30.0, connect=5.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", self.endpoint, headers=self._headers(), json=payload) as response:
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
                    usage = (chunk.get("x_groq") or {}).get("usage") or chunk.get("usage")
                    if usage and usage_sink is not None:
                        usage_sink["usage"] = _normalize_groq_usage(usage)
                        usage_sink["model"] = payload["model"]
                    for choice in chunk.get("choices") or []:
                        piece = (choice.get("delta") or {}).get("content")
                        if piece:
                            yield piece


class QwenConversationProvider(GroqConversationProvider):
    """12.11 (owner): Qwen 3.6 on Groq - the third brain of the live avatar (his switch: GPT / Qwen /
    Сонет). Compared on his phrases it answered the most like a person, as fast as GPT-120."""
    name = "qwen"

    def _payload(self, context: ContextPacket, *, stream: bool = False) -> dict:
        payload = super()._payload(context, stream=stream)
        payload["model"] = os.getenv("TELEPAT_AVATAR_QWEN_MODEL", "qwen/qwen3.6-27b")
        payload["reasoning_effort"] = "none"       # no thinking aloud: the first word comes at once
        return payload

