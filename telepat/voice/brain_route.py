"""12.11 (owner): who answers - GPT or Sonnet - is chosen by hand, one switch for everyone.

The automatic choice (the depth judge, «a question about him», «Astro-Fractal», «a long thought»,
«warm talk», GPT racing a slow Sonnet) is gone: the owner presses «GPT» or «Сонет» on his admin page and
that brain answers every talk, his and the visitors', until he presses the other one
(telepat/core/avatar_brain.py keeps the choice on the server).

Backups (telepat/llm/router.py): Sonnet stuck -> a second Sonnet -> Qwen 3.6 -> GPT-120; Qwen -> GPT-120;
GPT -> Qwen. The board shows who answered.
"""

from __future__ import annotations

from dataclasses import dataclass

from telepat.core import avatar_brain


@dataclass
class Route:
    brain: str            # "sonnet" | "gpt"
    reason: str           # for the board
    deep: bool | None = None


class BrainRouter:
    """One per talk; asks the owner's switch each turn (so a press works from the next answer on)."""

    def __init__(self) -> None:
        self.last_brain = "gpt"

    def start(self, text: str, **context) -> None:
        """Nothing to prepare any more (kept so the talk code stays the same)."""

    async def decide(self, text: str = "", **context) -> Route:
        brain = await avatar_brain.get_brain()
        if brain not in avatar_brain.BRAINS:      # switched off during a talk: this talk ends on GPT
            brain = "gpt"
        self.last_brain = brain
        return Route(brain, "")      # chosen by hand: nothing to explain on the board
