from __future__ import annotations

from typing import Any


def _trim_text(value: Any, limit: int, session_id: str | None = None) -> str:
    # 05.12 (owner: «все цифры машинные»): the memory of earlier talks keeps no sky of their charts - the brain
    # retold an old chart's times and degrees in a new talk
    from telepat.astro.machine_numbers import scrub
    text = scrub(str(value or ""), session_id)
    return text if len(text) <= limit else text[:limit] + "…"


def compact_memory(data: dict[str, Any], session_id: str | None = None) -> dict[str, Any]:
    """Bound memory context before it reaches the conversational model."""
    if not data:
        return {}

    facts = []
    for fact in (data.get("facts") or [])[:30]:
        if isinstance(fact, dict):
            facts.append(
                {
                    "key": _trim_text(fact.get("key"), 120, session_id),
                    "value": _trim_text(fact.get("value"), 500, session_id),
                }
            )

    semantic = []
    for item in (data.get("semantic_context") or [])[:5]:
        if isinstance(item, dict):
            semantic.append(
                {
                    "text": _trim_text(item.get("text"), 800, session_id),
                    "score": item.get("score"),
                }
            )
        else:
            semantic.append({"text": _trim_text(item, 800, session_id)})

    recent = []
    for item in (data.get("recent_messages") or [])[-10:]:
        if isinstance(item, dict):
            recent.append(
                {
                    "role": _trim_text(item.get("role"), 20, session_id),
                    "content": _trim_text(item.get("content"), 800, session_id),
                }
            )

    return {
        "context_text": _trim_text(data.get("context_text"), 5000, session_id),
        "facts": facts,
        "emotion": data.get("emotion"),
        "insights": (data.get("insights") or [])[:4],
        "semantic_context": semantic,
        "resonance_context": _trim_text(data.get("resonance_context"), 1200, session_id),
        "pattern_summary": _trim_text(data.get("pattern_summary"), 1200, session_id),
        "recent_messages": recent,
    }
