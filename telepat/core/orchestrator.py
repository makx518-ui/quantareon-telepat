from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import weakref
from collections.abc import AsyncIterator, Coroutine
from dataclasses import dataclass, field
from typing import Any
from time import perf_counter
from datetime import timezone

from telepat.avatar.director import select_speaking_state
from telepat.avatar.state_selector import select_avatar_state
from telepat.llm.router import ConversationUnavailableError, llm_router
from telepat.memory.compact import compact_memory
from telepat.memory.service import memory_adapter
from telepat.observability.metrics import runtime_metrics

from . import talk_summary
from .context_builder import build_context_packet, classify_intent
from .models import ChatRequest, ChatResponse
from .plan import OrchestrationPlan, build_plan
from .response_policy import ResponsePolicyError, apply_response_policy
from .session_service import session_store



logger = logging.getLogger(__name__)

def _parse_time(raw):
    from datetime import datetime, timezone
    if not raw:
        return None
    try:
        when = datetime.fromisoformat(str(raw))
    except Exception:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


@dataclass(slots=True)

class Orchestrator:
    """Central TELEPAT control plane.

    The orchestrator plans and coordinates. It does not implement astrology,
    memory storage, TTS, STT or avatar rendering itself.
    """

    _background_tasks: set[asyncio.Task[Any]] = field(
        default_factory=set,
        init=False,
        repr=False,
    )
    _session_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = field(
        default_factory=weakref.WeakValueDictionary,
        init=False,
        repr=False,
    )
    _session_locks_guard: asyncio.Lock = field(
        default_factory=asyncio.Lock,
        init=False,
        repr=False,
    )

    def _spawn_background(
        self,
        coroutine: Coroutine[Any, Any, Any],
    ) -> asyncio.Task[Any]:
        task = asyncio.create_task(coroutine)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    async def drain_background(self) -> None:
        if not self._background_tasks:
            return
        await asyncio.gather(
            *tuple(self._background_tasks),
            return_exceptions=True,
        )

    async def _turn_lock(self, session_id: str) -> asyncio.Lock:
        async with self._session_locks_guard:
            lock = self._session_locks.get(session_id)
            if lock is None:
                lock = asyncio.Lock()
                self._session_locks[session_id] = lock
            return lock

    @staticmethod
    def _request_fingerprint(request: ChatRequest) -> str:
        payload = json.dumps(
            {
                "message": request.message,
                "language": request.language,
                "metadata": request.metadata,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            default=str,
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    async def handle_chat(self, request: ChatRequest) -> ChatResponse:
        session = session_store.get_or_create(
            session_id=request.session_id,
            user_id=request.user_id,
            language=request.language,
        )
        lock = await self._turn_lock(session.session_id)

        async with lock:
            return await self._handle_chat_locked(session, request)

    async def _handle_chat_locked(
        self,
        session,
        request: ChatRequest,
    ) -> ChatResponse:
        request_fingerprint = (
            self._request_fingerprint(request)
            if request.request_id
            else None
        )

        if request.request_id and request_fingerprint:
            cached = session_store.get_idempotent_response(
                session.session_id,
                request.request_id,
                request_fingerprint,
            )
            if cached is not None:
                return cached

        started = perf_counter()

        intent = classify_intent(
            request.message,
            has_astro=session.astro_summary is not None,
        )
        plan = build_plan(intent)

        if plan.use_memory and memory_adapter.configured:
            recalled = await memory_adapter.recall(
                user_id=session.user_id,
                message=request.message,
                level=self._memory_level(plan),
            )
            if recalled:
                session_store.set_user_memory(
                    session.session_id,
                    compact_memory(recalled, session.session_id),
                )

        context = build_context_packet(
            session,
            request.message,
            plan,
        )
        spoken = bool((request.metadata or {}).get("spoken"))
        if spoken:
            context.response_style["spoken"] = True
            context.response_style["verbosity"] = "short, spoken aloud"

        try:
            reply, provider_name = await llm_router.generate(context)
            reply = apply_response_policy(
                reply,
                max_chars=1500 if spoken else None,
            ).text
        except ResponsePolicyError as exc:
            runtime_metrics.record(
                "turn_total",
                (perf_counter() - started) * 1000,
                ok=False,
            )
            raise ConversationUnavailableError(
                "Conversation response failed TELEPAT response policy"
            ) from exc
        except Exception:
            runtime_metrics.record(
                "turn_total",
                (perf_counter() - started) * 1000,
                ok=False,
            )
            raise

        # Commit the exchange only after a real response succeeds. This keeps
        # retries idempotent at the session-history level when a provider is
        # temporarily unavailable.
        session_store.append(
            session.session_id,
            "user",
            request.message,
        )
        session_store.append(
            session.session_id,
            "assistant",
            reply,
        )

        if memory_adapter.configured:
            # Persistence is intentionally off the critical response path.
            self._spawn_background(
                memory_adapter.store_exchange(
                    user_id=session.user_id,
                    message=request.message,
                    response_text=reply,
                )
            )

        speaking_state = select_speaking_state(
            intent=plan.intent,
            user_message=request.message,
            reply=reply,
            session_id=session.session_id,
        )

        runtime_metrics.record(
            "turn_total",
            (perf_counter() - started) * 1000,
            ok=True,
            provider=provider_name,
        )

        response = ChatResponse(
            reply=reply,
            request_id=request.request_id,
            user_id=session.user_id,
            session_id=session.session_id,
            intent=plan.intent,
            avatar_state=speaking_state,
            provider=provider_name,
        )

        if request.request_id and request_fingerprint:
            session_store.set_idempotent_response(
                session.session_id,
                request.request_id,
                request_fingerprint,
                response,
            )

        return response

    @contextlib.asynccontextmanager
    async def _spoken_turn_slot(self, lock: asyncio.Lock, meta: dict):
        """05.12 (owner): «он никогда не должен молчать» - a spoken answer waits for the previous one at most
        SLOT_WAIT s; a previous answer that still holds the session (interrupted, not yet closed) never keeps the
        new one silent. Told on the board either way."""
        wait = float(os.getenv("TELEPAT_SPOKEN_SLOT_WAIT", "2.0"))
        hook = meta.get("on_event")
        if lock.locked() and hook is not None:
            with contextlib.suppress(Exception):
                hook("Очередь: прошлый ответ ещё не отпустил — жду до " + f"{wait:.0f}" + " с")
        got = False
        try:
            await asyncio.wait_for(lock.acquire(), timeout=wait)
            got = True
        except asyncio.TimeoutError:
            logger.warning("Spoken turn: the previous answer still holds the session - going on without waiting")
            if hook is not None:
                with contextlib.suppress(Exception):
                    hook("Очередь: прошлый ответ не отпустил за " + f"{wait:.0f}" + " с — отвечаю без ожидания")
        try:
            yield
        finally:
            if got:
                lock.release()

    async def stream_chat(self, request: ChatRequest, meta: dict) -> AsyncIterator[str]:
        """Spoken (live avatar) turn: reply text piece by piece, so the voice starts on the
        first sentence. History and memory are written only when the reply finished
        (an interrupted reply is not committed). `meta` gets user/session ids, intent,
        provider, avatar_state and stage timings (memory_ms, first_token_ms, llm_ms)."""
        session = session_store.get_or_create(
            session_id=request.session_id,
            user_id=request.user_id,
            language=request.language,
        )
        meta["user_id"] = session.user_id
        meta["session_id"] = session.session_id
        lock = await self._turn_lock(session.session_id)
        async with self._spoken_turn_slot(lock, meta):
            started = perf_counter()
            intent = classify_intent(request.message, has_astro=session.astro_summary is not None)
            plan = build_plan(intent)
            meta["intent"] = plan.intent

            if plan.use_memory and memory_adapter.configured:
                # Memory must not hold the voice. 07.11 (owner): the live avatar does not wait
                # at all - memory is fetched alongside the answer and lands in the session for
                # the next turn (what was recalled at session start is already there).
                budget = float(os.getenv("TELEPAT_AVATAR_MEMORY_BUDGET_SECONDS", "0"))
                t0 = perf_counter()
                task = asyncio.create_task(memory_adapter.recall(
                    user_id=session.user_id, message=request.message, level=self._memory_level(plan)))
                sid = session.session_id

                def _keep(done: asyncio.Task) -> None:
                    try:
                        recalled = done.result()
                    except BaseException:
                        return
                    if recalled:
                        session_store.set_user_memory(sid, compact_memory(recalled, sid))

                finished = set()
                if budget > 0:
                    finished, _ = await asyncio.wait({task}, timeout=budget)
                if task in finished:
                    _keep(task)
                else:
                    task.add_done_callback(_keep)
                    self._background_tasks.add(task)
                    task.add_done_callback(self._background_tasks.discard)
                    meta["memory_late"] = True
                meta["memory_ms"] = round((perf_counter() - t0) * 1000)

            context = build_context_packet(session, request.message, plan)
            context.response_style["spoken"] = True
            context.response_style["verbosity"] = "short, spoken aloud"
            if (request.metadata or {}).get("brain"):     # 09.11: GPT or Sonnet for this turn (brain_route.py)
                context.response_style["brain"] = request.metadata["brain"]
            if (request.metadata or {}).get("owner"):     # 09.11: his admin page - «с тобой говорит Влад»
                context.response_style["owner"] = True
            # 12.11 (owner): facts found on the internet in the background, and the avatar going on by itself
            if isinstance((request.metadata or {}).get("found"), list):
                context.response_style["found"] = request.metadata["found"]
            for key in ("place", "weather_here", "known",    # 12.11 (owner): where he is, the weather there
                        "astro_notes", "astro_days", "astro_now", "day_ready"):            # 13.11 (owner): the entry chart, quiet knowledge
                if (request.metadata or {}).get(key):
                    context.response_style[key] = request.metadata[key]
            if (request.metadata or {}).get("proactive"):
                context.response_style["proactive"] = True
            if (request.metadata or {}).get("itog"):      # 14.11: the last minute of a paid consultation
                context.response_style["itog"] = True
            if session.metadata.get("talk_started_at"):    # 12.11 (owner): where this talk began
                context.response_style["talk_started_at"] = session.metadata["talk_started_at"]
                if session.metadata.get("past_summary_for") == session.metadata["talk_started_at"]:
                    context.response_style["past_summary"] = session.metadata.get("past_summary")
            if session.metadata.get("talk_summary"):       # 09.11 (owner): the thread of a long talk
                context.response_style["talk_summary"] = session.metadata["talk_summary"]
            interrupted = (request.metadata or {}).get("interrupted")
            if isinstance(interrupted, dict) and interrupted.get("question"):
                context.response_style["interrupted"] = {
                    "question": str(interrupted.get("question"))[:600],
                    "spoken": str(interrupted.get("spoken") or "")[:900],
                    "unsaid": str(interrupted.get("unsaid") or "")[:900],
                }

            parts: list[str] = []
            t_llm = perf_counter()
            async for piece in llm_router.stream(context, meta):
                piece = piece.replace("\x00", "")          # 09.11: a stray NUL from the model
                if not piece:
                    continue
                parts.append(piece)
                yield piece
            meta["llm_ms"] = round((perf_counter() - t_llm) * 1000)

            reply = "".join(parts).strip()
            if (request.metadata or {}).get("spoken"):
                from telepat.llm.web_lookup import strip_marks
                reply = strip_marks(reply) or reply      # 12.11: the hidden «look it up» mark is not kept
            if not reply:
                raise ConversationUnavailableError("Conversation provider returned an empty reply")
            proactive = bool((request.metadata or {}).get("proactive"))
            if not proactive:                             # 12.11: he said nothing - no «user» line for it
                session_store.append(session.session_id, "user", request.message)
            session_store.append(session.session_id, "assistant", reply)
            if memory_adapter.configured and not proactive:
                self._spawn_background(memory_adapter.store_exchange(
                    user_id=session.user_id, message=request.message, response_text=reply))
            self._keep_talk_thread(session)
            meta["avatar_state"] = select_speaking_state(
                intent=plan.intent, user_message=request.message, reply=reply, session_id=session.session_id)
            meta["reply"] = reply
            runtime_metrics.record("turn_total", (perf_counter() - started) * 1000, ok=True,
                                   provider=meta.get("provider"))

    def _keep_talk_thread(self, session) -> None:
        """09.11 (owner): refresh the «о чём говорим» summary of a long live talk in the background."""
        session_id = session.session_id
        exchanges = int(session.metadata.get("talk_exchanges") or 0) + 1
        session_store.update_metadata(session_id, talk_exchanges=exchanges)
        if not talk_summary.due(exchanges):
            return
        began = _parse_time(session.metadata.get("talk_started_at"))     # 12.11: only this talk's lines
        mine = [t for t in session.history
                if began is None or t.created_at.replace(tzinfo=t.created_at.tzinfo or timezone.utc) >= began]
        older = [(t.role, t.content) for t in mine[:-talk_summary.VISIBLE_LINES]]
        if not older:
            return
        previous = str(session.metadata.get("talk_summary") or "")

        async def job() -> None:
            fresh = await talk_summary.refresh(previous, older)
            if fresh:
                session_store.update_metadata(session_id, talk_summary=fresh)

        self._spawn_background(job())

    def note_opener(self, *, session_id: str | None, user_id: str | None, language: str, text: str) -> None:
        """09.11: the live avatar opened the talk himself - the talk history starts with his phrase,
        so the model knows he already greeted (and what he asked)."""
        if not session_id or not text:
            return
        session = session_store.get_or_create(session_id=session_id, user_id=user_id, language=language)
        # 12.11 (owner): the same tab keeps the session - a new talk starts here; the last talk becomes a
        # memory, retold in the background while the greeting plays (prompt.py shows it, not its lines)
        from datetime import datetime, timezone
        started = datetime.now(timezone.utc).isoformat()
        last_began = _parse_time(session.metadata.get("talk_started_at"))
        past = [(t.role, t.content) for t in session.history
                if last_began is None or (t.created_at.replace(tzinfo=t.created_at.tzinfo or timezone.utc) >= last_began)]
        previous = " ".join(str(session.metadata.get(k) or "") for k in ("past_summary", "talk_summary")).strip()
        session_store.update_metadata(session.session_id, talk_started_at=started, talk_summary="",
                                      talk_exchanges=0, past_summary="", past_summary_for="")
        session_store.append(session.session_id, "assistant", text)
        if past:
            sid = session.session_id

            async def remember() -> None:
                memory = await talk_summary.past_talk(previous, past[-40:])
                state = session_store.get(sid)
                if memory and state and state.metadata.get("talk_started_at") == started:
                    session_store.update_metadata(sid, past_summary=memory, past_summary_for=started)
            try:
                self._spawn_background(remember())
            except RuntimeError:                 # no running loop (a plain call in tests)
                pass

    def note_checked_reply(self, *, session_id: str | None, user_id: str | None, language: str,
                           written: str, checked: str) -> None:
        """05.12 (owner): the server corrected numbers in the avatar's answer by the machine - the history keeps the
        corrected answer, so no brain picks up the wrong number again."""
        if not session_id or not written or written == checked:
            return
        session = session_store.get_or_create(session_id=session_id, user_id=user_id, language=language)
        history = session.history
        if history and history[-1].role == "assistant" and history[-1].content.strip() == written.strip():
            history[-1].content = checked

    def note_interrupted(self, *, session_id: str | None, user_id: str | None, language: str,
                         question: str, spoken: str, cut_off: bool = True) -> None:
        """Live avatar was interrupted: history keeps only what he really said aloud,
        so the next answer knows where he stopped and does not repeat it."""
        if not session_id or not question:
            return
        session = session_store.get_or_create(session_id=session_id, user_id=user_id, language=language)
        if cut_off:
            heard = (spoken.strip() + " …") if spoken.strip() else "…"
        else:                                    # 08.11: answer shortened on purpose - he said exactly this
            heard = spoken.strip() or "…"
        history = session.history
        if (len(history) >= 2 and history[-1].role == "assistant" and history[-2].role == "user"
                and history[-2].content == question):
            history[-1].content = heard          # the full reply was written, he heard only this part
        else:
            session_store.append(session.session_id, "user", question)
            session_store.append(session.session_id, "assistant", heard)
        # 09.11 (owner): an interrupted exchange is part of the talk too - the long memory keeps his
        # question and what was really said aloud (a shortened answer was already filed in full)
        if cut_off and memory_adapter.configured:
            try:
                self._spawn_background(memory_adapter.store_exchange(
                    user_id=session.user_id, message=question, response_text=heard))
            except RuntimeError:                 # no running loop (called outside a talk)
                pass

    @staticmethod
    def _memory_level(plan: OrchestrationPlan) -> str:
        if plan.intent == "factual_user_memory":
            return "deep"
        if plan.intent in {
            "personal_reflection",
            "astropsychology",
            "follow_up_astro",
        }:
            return "medium"
        return "simple"


orchestrator = Orchestrator()
