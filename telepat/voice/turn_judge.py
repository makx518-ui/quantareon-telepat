"""09.11 (owner): did he finish his thought? The pause is decided by meaning, time is only a safety net.

The order of seniority (so that nothing contradicts):
1. His own word - «подожди», «дай подумать», «надо подумать» at the end: he waits up to 20 s,
   the judges are not asked.
2. An obvious break - the phrase ends on «и», «что», «потому что», a comma: wait up to 3 s.
3. Otherwise two judges together, by one table:
     both «finished»              -> answer about 0.5 s after he stopped
     meaning «not finished»       -> up to 3 s (whatever the voice says)
     otherwise (voice unsure/late) -> up to 1.5 s
   The voice judge is Smart Turn v3 (Pipecat, BSD): it hears the voice itself - intonation, pace,
   how the voice falls at the end. The meaning judge is a fast model on Groq: it reads the words.
   A judge that fails or is late counts as «not sure» - the answer is never blocked by a judge.
4. He speaks again - everything starts over (the pieces are glued into one thought).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import httpx

from .speech_text import _CONFIRM, speech_words, thought_unfinished, thought_wait

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
MODEL_PATH = Path(__file__).with_name("models") / "smart-turn-v3.2-cpu.onnx"


def _seconds(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


# the table (seconds after he stopped speaking)
WAIT_BOTH_DONE = _seconds("TELEPAT_TURN_WAIT_DONE", 0.5)
WAIT_SPLIT = _seconds("TELEPAT_TURN_WAIT_SPLIT", 1.5)
# 09.11 evening (owner): «чтобы не путались - важно по смыслу». On his live voice the voice judge
# called finished phrases unfinished («Согласен, брат.» 0.19, «Я рад тебя видеть» 0.34) and slowed
# every answer by a second. The pause is decided by meaning only; the voice judge is off.
VOICE_JUDGE_ON = os.getenv("TELEPAT_TURN_VOICE_JUDGE", "0") == "1"
WAIT_MEANING_LATE = _seconds("TELEPAT_TURN_WAIT_MEANING_LATE", 1.0)   # the meaning judge did not answer
WAIT_BOTH_NOT = _seconds("TELEPAT_TURN_WAIT_NOT_DONE", 3.0)
# 12.11 (owner): «Чтобы довести до идеала.» - the judge said «not finished» and he waited 3 s; a phrase
# that ends with a sentence end (and is not cut off by the words) waits 2 s when the judge says «not yet»
WAIT_NOT_DONE_DOT = _seconds("TELEPAT_TURN_WAIT_NOT_DONE_DOT", 2.0)
WAIT_BROKEN = _seconds("TELEPAT_TURN_WAIT_BROKEN", 3.0)
WAIT_THINK = _seconds("TELEPAT_TURN_WAIT_THINK", 20.0)
# how long the judges may take (they work while he is silent anyway)
# 12.11 (owner: «чтобы он попадал»): measured on 30 phrases - median 0.2 s, but Groq now and then thinks
# 1.0-1.2 s (with the depth judge at the same moment, after a pause in the talk) and 0.9 s was missed in
# 2 of 30 / 2 of 8. Now: no answer in 0.5 s -> the same question once more, the first answer wins; 1.3 s cap
JUDGE_TIMEOUT = _seconds("TELEPAT_TURN_JUDGE_TIMEOUT", 1.3)
JUDGE_HEDGE_AFTER = _seconds("TELEPAT_TURN_JUDGE_HEDGE_AFTER", 0.5)

# 1. his own word: he asked for time
_THINK_PHRASES = (
    "дай подумать", "дай подумаю", "надо подумать", "нужно подумать", "сейчас подумаю", "я подумаю",
    "дай соображу", "дай сообразить", "сейчас соображу", "дай вспомнить", "сейчас вспомню",
    "подожди", "подождите", "погоди", "погодите", "постой", "постойте", "секунду", "секундочку",
    "минутку", "минуточку", "одну минуту", "слушай", "послушай", "послушайте", "смотри",
)
# words after the request that do not change it («Подожди, брат», «Дай подумать, пожалуйста»)
_THINK_TAIL_SKIP = {"брат", "дружище", "пожалуйста", "ну", "так", "ка", "меня", "немного",
                    "немножко", "чуть", "а"}


def asks_for_time(text: str) -> bool:
    """«Подожди.», «Дай подумать.», «Так, секунду, брат.» - at the end of what he said."""
    words = speech_words(text)
    while words and words[-1] in _THINK_TAIL_SKIP and len(words) > 1:
        words = words[:-1]
    tail = " ".join(words[-3:])
    return any(tail == p or tail.endswith(" " + p) for p in _THINK_PHRASES) or \
        (bool(words) and words[-1] == "минуту" and len(words) <= 3)


def obviously_broken(text: str) -> bool:
    """2. The phrase is cut off in the middle: «...и», «...что», «потому что», a comma."""
    t = (text or "").strip()
    if not t or not thought_unfinished(t):
        return False
    words = speech_words(t)
    # a confirmation at the end («Понял, да», «Хорошо») is not a break - the judges decide
    if words and words[-1] in _CONFIRM and t[-1] not in ",-—–:;":
        return False
    return True


def meaning_wait(meaning_done: bool | None) -> float:
    """3. By meaning only (09.11 evening, owner): finished -> 0.5 s; not finished -> 3 s;
    the judge did not answer in time -> a short wait by the clock (1 s)."""
    if meaning_done is True:
        return WAIT_BOTH_DONE
    if meaning_done is False:
        return WAIT_BOTH_NOT
    return WAIT_MEANING_LATE


def table_wait(voice_done: bool | None, meaning_done: bool | None) -> float:
    """The old two judges' table - only if the voice judge is switched back on
    (TELEPAT_TURN_VOICE_JUDGE=1)."""
    if voice_done is True and meaning_done is True:
        return WAIT_BOTH_DONE
    if meaning_done is False:
        return WAIT_BOTH_NOT
    return WAIT_SPLIT


@dataclass
class TurnVerdict:
    mode: str                 # "think" | "broken" | "judges" | "rules" (the meaning judge was late)
    wait: float               # seconds after he stopped
    voice: float | None = None    # Smart Turn probability that he finished
    meaning: bool | None = None   # the meaning judge: finished?

    def board(self) -> dict:
        return {"mode": self.mode, "wait": round(self.wait, 2),
                "voice": None if self.voice is None else round(self.voice, 2), "meaning": self.meaning}


# ---------------------------------------------------------------- the voice judge (Smart Turn v3)

def _trim_trailing_silence(audio, keep: float = 0.2):
    """Smart Turn is used right after the speech detector says «silence» - keep ~0.2 s of it."""
    import numpy as np

    frame = SAMPLE_RATE // 50                       # 20 ms
    n = len(audio) // frame
    if n == 0:
        return audio
    rms = np.sqrt((audio[: n * frame].reshape(n, frame) ** 2).mean(axis=1))
    thr = max(0.004, 0.1 * float(np.percentile(rms, 95)))
    loud = np.nonzero(rms > thr)[0]
    if len(loud) == 0:
        return audio
    end = min(len(audio), (int(loud[-1]) + 1) * frame + int(keep * SAMPLE_RATE))
    return audio[:end]


class VoiceJudge:
    def __init__(self, model_path: Path = MODEL_PATH) -> None:
        self.model_path = model_path
        self._session = None
        self._failed = False
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="smart-turn")

    @property
    def available(self) -> bool:
        return not self._failed and self.model_path.exists()

    def _load(self):
        if self._session is None:
            import onnxruntime as ort

            so = ort.SessionOptions()
            so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            so.inter_op_num_threads = 1
            so.intra_op_num_threads = 1
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._session = ort.InferenceSession(str(self.model_path), sess_options=so)
        return self._session

    def predict(self, pcm16: bytes) -> float:
        """Probability (0..1) that the speech in this audio is a finished turn. 16 kHz mono int16."""
        import numpy as np

        from ._whisper_features import compute_whisper_log_mel_features

        audio = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        audio = _trim_trailing_silence(audio)
        size = 8 * SAMPLE_RATE
        audio = audio[-size:] if len(audio) > size else np.pad(audio, (size - len(audio), 0))
        features = compute_whisper_log_mel_features(audio, do_normalize=True)
        out = self._load().run(None, {"input_features": np.expand_dims(features, 0)})
        return float(np.asarray(out[0]).reshape(-1)[0])

    def warm_up(self) -> None:
        try:
            self.predict(b"\x00\x00" * SAMPLE_RATE)
        except Exception as exc:          # no onnxruntime / no model: the meaning judge works alone
            self._failed = True
            logger.warning("Smart Turn unavailable: %s", exc)

    async def probability(self, pcm16: bytes) -> float | None:
        if not self.available or len(pcm16) < SAMPLE_RATE // 2:    # under 0.25 s of audio
            return None
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(self._pool, self.predict, pcm16)
        except Exception as exc:
            logger.warning("Smart Turn failed: %s", type(exc).__name__)
            return None


# ---------------------------------------------------------------- the meaning judge (Groq)

# 09.11 check on Modal: gpt-oss-120b 24/24 right, ~0.15 s (gpt-oss-20b 24/24, ~0.22 s; llama 8b is gone)
MEANING_MODEL = os.getenv("TELEPAT_TURN_JUDGE_MODEL", "openai/gpt-oss-120b")
_MEANING_PROMPT = (
    "Ты следишь за живым голосовым разговором и решаешь одно: договорил ли человек свою мысль "
    "или сейчас продолжит. Тебе дают распознанную речь человека и последние слова собеседника перед ней. "
    # 09.11 (owner's test): «Привет, дружище, рад. Тебя видеть.» was judged «not finished»
    "Точки и запятые ставит распознаватель, и часто посреди фразы: «Привет, дружище, рад. Тебя видеть.» — "
    "это одна законченная фраза «рад тебя видеть». Поэтому суди по смыслу всего сказанного целиком, "
    "а не по точкам. Но если всё сказанное обрывается на полуслове («Я думаю. Что это», «Ну вот. "
    "Сейчас главное. Понять») — он не договорил. "
    "Мысль закончена, если это законченный вопрос, просьба, ответ, согласие или мнение - "
    "на это уже можно отвечать. Мысль не закончена, если фраза оборвана на середине, человек "
    "начал перечислять, рассуждать или подбирать слова и явно ещё не сказал главного. "
    "Ответь одной буквой: Д - договорил, Н - не договорил."
)


class MeaningJudge:
    endpoint = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, model: str = MEANING_MODEL) -> None:
        self.model = model
        self._client: httpx.AsyncClient | None = None

    @property
    def available(self) -> bool:
        return bool(os.getenv("GROQ_API_KEY"))

    def _payload(self, text: str, before: str) -> dict:
        user = (f"Собеседник перед этим сказал: «{before.strip()[-300:]}»\n" if before.strip() else "") + \
            f"Человек сказал: «{text.strip()[-600:]}»\nДоговорил? Д или Н."
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": _MEANING_PROMPT}, {"role": "user", "content": user}],
            "temperature": 0,
            "max_completion_tokens": 3,
        }
        if "gpt-oss" in self.model:       # a thinking model: think briefly, room for the answer
            payload["reasoning_effort"] = "low"
            payload["max_completion_tokens"] = 600     # 09.11: with 300 it sometimes ran out before the letter
        return payload

    async def finished(self, text: str, *, before: str = "") -> bool | None:
        if not self.available or not (text or "").strip():
            return None
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(JUDGE_TIMEOUT + 1.0))
        try:
            response = await self._client.post(
                self.endpoint, json=self._payload(text, before),
                headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"})
            response.raise_for_status()
            answer = (response.json()["choices"][0]["message"].get("content") or "").strip().lower()
        except Exception as exc:
            logger.warning("Meaning judge failed: %s", type(exc).__name__)
            return None
        letter = re.sub(r"[^a-zа-я]", "", answer)[:1]
        if letter in {"д", "y"}:
            return True
        if letter in {"н", "n"}:
            return False
        return None


voice_judge = VoiceJudge()
meaning_judge = MeaningJudge()


async def _meaning_hedged(text: str, before: str) -> bool | None:
    """The meaning judge, asked a second time if the first answer is slow; the first answer wins."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + JUDGE_TIMEOUT
    tasks = {asyncio.ensure_future(meaning_judge.finished(text, before=before))}
    hedged = False
    try:
        while tasks:
            wait = deadline - loop.time()
            if not hedged:
                wait = min(wait, JUDGE_HEDGE_AFTER)
            if wait <= 0:
                return None
            done, tasks = await asyncio.wait(tasks, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if not task.cancelled() and task.exception() is None and task.result() is not None:
                    return task.result()
            if not hedged and loop.time() < deadline:       # slow or failed: ask once more
                hedged = True
                tasks.add(asyncio.ensure_future(meaning_judge.finished(text, before=before)))
            elif not tasks or not done and loop.time() >= deadline:
                return None
        return None
    finally:
        for task in tasks:
            task.cancel()


async def judge_turn(text: str, pcm16: bytes, *, before: str = "") -> TurnVerdict:
    """Decide how long to wait after he stopped (see the order at the top of the file)."""
    if asks_for_time(text):
        return TurnVerdict("think", WAIT_THINK)
    if obviously_broken(text):
        return TurnVerdict("broken", WAIT_BROKEN)
    if not VOICE_JUDGE_ON:
        meaning = await _meaning_hedged(text, before)
        if meaning is None:
            # 12.11 (owner's test): Groq was late twice and he waited a blind second each time - the
            # words decide instead: a phrase that ends like a sentence and is not cut off -> 0.5 s
            done = thought_wait(text) == 0 and (text or "").rstrip()[-1:] in ".!?…"
            return TurnVerdict("rules", WAIT_BOTH_DONE if done else WAIT_MEANING_LATE, meaning=None)
        wait = meaning_wait(meaning)
        if meaning is False and (text or "").rstrip()[-1:] in ".!?…" and thought_wait(text) == 0:
            wait = WAIT_NOT_DONE_DOT
        return TurnVerdict("judges", wait, meaning=meaning)
    voice_task = asyncio.ensure_future(voice_judge.probability(pcm16))
    meaning_task = asyncio.ensure_future(meaning_judge.finished(text, before=before))
    done, pending = await asyncio.wait({voice_task, meaning_task}, timeout=JUDGE_TIMEOUT)
    for task in pending:                  # late = not sure; the answer is not held up
        task.cancel()
    voice = voice_task.result() if voice_task in done else None
    meaning = meaning_task.result() if meaning_task in done else None
    voice_done = None if voice is None else voice >= 0.5
    return TurnVerdict("judges", table_wait(voice_done, meaning), voice=voice, meaning=meaning)
