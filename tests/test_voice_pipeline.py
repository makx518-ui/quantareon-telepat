import asyncio
import json

import pytest

from telepat.avatar.models import AvatarRenderResult
from telepat.core.models import ChatResponse
from telepat.llm.router import ConversationUnavailableError, llm_router
from telepat.voice.deepgram import DeepgramStreamingSTT, normalize_deepgram_language
from telepat.voice.microsoft_tts import microsoft_tts
from telepat.voice.session import VoiceIdleTimeout, VoiceSession
from telepat.voice.tts_router import TTSRouter
from telepat.voice.yandex_tts import yandex_tts


def test_deepgram_emits_interim_and_final_transcripts() -> None:
    events: list[tuple[str, str]] = []

    stt = DeepgramStreamingSTT(
        language="ru",
        on_interim=lambda text: events.append(("interim", text)),
        on_transcript=lambda text: events.append(("final", text)),
    )

    interim = {
        "type": "Results",
        "is_final": False,
        "speech_final": False,
        "channel": {
            "alternatives": [
                {"transcript": "Приве", "confidence": 0.55}
            ]
        },
    }
    final = {
        "type": "Results",
        "is_final": True,
        "speech_final": True,
        "channel": {
            "alternatives": [
                {"transcript": "Привет", "confidence": 0.96}
            ]
        },
    }

    asyncio.run(stt._handle_message(json.dumps(interim)))
    asyncio.run(stt._handle_message(json.dumps(final)))

    assert events == [
        ("interim", "Приве"),
        ("final", "Привет"),
    ]




def test_deepgram_waits_for_complete_utterance_across_final_segments() -> None:
    events: list[tuple[str, str]] = []

    stt = DeepgramStreamingSTT(
        language="ru",
        on_interim=lambda text: events.append(("interim", text)),
        on_transcript=lambda text: events.append(("final", text)),
    )

    first_final_segment = {
        "type": "Results",
        "is_final": True,
        "speech_final": False,
        "channel": {
            "alternatives": [
                {"transcript": "Это длинная", "confidence": 0.95}
            ]
        },
    }
    interim_next_segment = {
        "type": "Results",
        "is_final": False,
        "speech_final": False,
        "channel": {
            "alternatives": [
                {"transcript": "фраза пользователя", "confidence": 0.80}
            ]
        },
    }
    last_final_segment = {
        "type": "Results",
        "is_final": True,
        "speech_final": True,
        "channel": {
            "alternatives": [
                {"transcript": "фраза пользователя", "confidence": 0.97}
            ]
        },
    }

    asyncio.run(stt._handle_message(json.dumps(first_final_segment)))
    assert events == []

    asyncio.run(stt._handle_message(json.dumps(interim_next_segment)))
    assert events == [
        ("interim", "Это длинная фраза пользователя"),
    ]

    asyncio.run(stt._handle_message(json.dumps(last_final_segment)))
    assert events[-1] == (
        "final",
        "Это длинная фраза пользователя",
    )
    assert [kind for kind, _ in events].count("final") == 1


def test_deepgram_utterance_end_flushes_accumulated_final_segment() -> None:
    final: list[str] = []

    stt = DeepgramStreamingSTT(
        language="ru",
        on_transcript=final.append,
    )

    segment = {
        "type": "Results",
        "is_final": True,
        "speech_final": False,
        "channel": {
            "alternatives": [
                {"transcript": "Готовая реплика", "confidence": 0.91}
            ]
        },
    }

    asyncio.run(stt._handle_message(json.dumps(segment)))
    assert final == []

    asyncio.run(
        stt._handle_message(json.dumps({"type": "UtteranceEnd"}))
    )
    assert final == ["Готовая реплика"]



def test_deepgram_tracks_detected_language_from_result() -> None:
    stt = DeepgramStreamingSTT(language="auto")

    payload = {
        "type": "Results",
        "is_final": True,
        "speech_final": True,
        "channel": {
            "alternatives": [
                {
                    "transcript": "Guten Tag",
                    "confidence": 0.99,
                    "languages": ["de-DE"],
                    "words": [
                        {"word": "Guten", "language": "de-DE"},
                        {"word": "Tag", "language": "de-DE"},
                    ],
                }
            ]
        },
    }

    asyncio.run(stt._handle_message(json.dumps(payload)))

    assert stt.detected_language == "de-DE"


def test_deepgram_detects_majority_word_language() -> None:
    best = {
        "words": [
            {"word": "one", "language": "en-US"},
            {"word": "два", "language": "ru"},
            {"word": "три", "language": "ru"},
        ]
    }

    assert DeepgramStreamingSTT._detect_result_language(best) == "ru"


def test_voice_auto_language_uses_detected_language() -> None:
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="auto",
    )
    session.stt.detected_language = "ja-JP"

    asyncio.run(session._on_transcript("こんにちは"))

    assert session._transcripts.get_nowait() == (
        "こんにちは",
        "ja-JP",
        1,
    )


def test_andrew_locale_mapping_covers_nova3_multilingual_core() -> None:
    assert microsoft_tts._locale("ru") == "ru-RU"
    assert microsoft_tts._locale("hi") == "hi-IN"
    assert microsoft_tts._locale("ja") == "ja-JP"
    assert microsoft_tts._locale("nl") == "nl-NL"

def test_deepgram_ru_uses_nova3_streaming_options() -> None:
    stt = DeepgramStreamingSTT(language="ru")
    url = stt._url()

    assert "model=nova-3" in url
    assert "language=ru" in url
    assert "interim_results=true" in url
    assert "vad_events=true" in url




def test_deepgram_preserves_supported_languages() -> None:
    assert normalize_deepgram_language("de") == "de"
    assert normalize_deepgram_language("uk-UA") == "uk"
    assert normalize_deepgram_language("pt_BR") == "pt-BR"
    assert normalize_deepgram_language("zh-HK") == "zh-HK"


def test_deepgram_unknown_language_uses_multilingual() -> None:
    assert normalize_deepgram_language("xx-YY") == "multi"
    assert normalize_deepgram_language("auto") == "multi"

def test_ru_tts_falls_back_to_microsoft(monkeypatch) -> None:
    monkeypatch.setattr(yandex_tts, "api_key", "test-key")
    monkeypatch.setattr(yandex_tts, "iam_token", "")
    monkeypatch.setattr(microsoft_tts, "key", "test-key")
    monkeypatch.setattr(microsoft_tts, "region", "test-region")

    async def fail_yandex(text: str, *, language: str = "ru") -> bytes:
        raise RuntimeError("temporary yandex failure")

    async def microsoft_ok(text: str, *, language: str = "en") -> bytes:
        return b"mp3-audio"

    monkeypatch.setattr(yandex_tts, "synthesize", fail_yandex)
    monkeypatch.setattr(microsoft_tts, "synthesize", microsoft_ok)

    audio, provider = asyncio.run(
        TTSRouter().synthesize("Привет", language="ru")
    )

    assert audio == b"mp3-audio"
    assert provider == "microsoft-andrew"


class _FakeVoiceWebSocket:
    def __init__(self) -> None:
        self.messages: list[dict] = []
        self.binary: list[bytes] = []
        self.closed: tuple[int, str] | None = None

    async def send_json(self, payload: dict) -> None:
        self.messages.append(payload)

    async def send_bytes(self, payload: bytes) -> None:
        self.binary.append(payload)

    async def close(
        self,
        code: int = 1000,
        reason: str = "",
    ) -> None:
        self.closed = (code, reason)


def test_barge_in_stops_browser_playback_after_response_task_finished() -> None:
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )
    session._audio_playback_active = True
    session._playback_turn_id = 7

    asyncio.run(session._on_speech_start())

    assert session._audio_playback_active is False
    assert session._playback_turn_id is None
    assert websocket.messages == [
        {"type": "barge_in", "turn_id": 7}
    ]


def test_playback_end_control_clears_server_flag() -> None:
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )
    session._audio_playback_active = True

    asyncio.run(session._handle_control('{"type":"playback_end"}'))

    assert session._audio_playback_active is False



def test_playback_end_for_old_turn_does_not_clear_current_playback() -> None:
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )
    session._audio_playback_active = True
    session._playback_turn_id = 9

    asyncio.run(
        session._handle_control(
            '{"type":"playback_end","turn_id":8}'
        )
    )

    assert session._audio_playback_active is True
    assert session._playback_turn_id == 9

    asyncio.run(
        session._handle_control(
            '{"type":"playback_end","turn_id":9}'
        )
    )

    assert session._audio_playback_active is False
    assert session._playback_turn_id is None


def test_voice_turn_ids_are_monotonic() -> None:
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )

    asyncio.run(session._on_transcript("one"))
    asyncio.run(session._on_transcript("two"))

    first = session._transcripts.get_nowait()
    second = session._transcripts.get_nowait()

    assert first[2] == 1
    assert second[2] == 2


class _BrokenDeepgramSocket:
    def __aiter__(self):
        return self

    async def __anext__(self):
        raise RuntimeError("upstream disconnected")


def test_unexpected_deepgram_disconnect_calls_callback() -> None:
    events: list[str] = []

    stt = DeepgramStreamingSTT(
        language="ru",
        on_disconnect=lambda: events.append("disconnected"),
    )
    stt._ws = _BrokenDeepgramSocket()
    stt._connected = True
    stt._closing = False

    asyncio.run(stt._receive_loop())

    assert events == ["disconnected"]
    assert stt._connected is False


def _no_sleep(monkeypatch) -> None:
    import telepat.voice.session as voice_session

    async def instant(_seconds):
        return None

    monkeypatch.setattr(voice_session.asyncio, "sleep", instant)


def test_voice_session_closes_browser_when_stt_cannot_reconnect(monkeypatch) -> None:
    _no_sleep(monkeypatch)
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )

    async def fail():
        raise RuntimeError("deepgram down")

    session.stt.connect = fail
    asyncio.run(session._on_stt_disconnect())

    assert websocket.messages == [
        {"type": "stt", "state": "lost"},
        {
            "type": "error",
            "stage": "stt",
            "message": "Deepgram disconnected",
        },
    ]
    assert websocket.closed == (
        1011,
        "upstream stt disconnected",
    )


def test_voice_session_reconnects_stt_and_keeps_the_talk(monkeypatch) -> None:
    """22.11 (owner's launch log): a dropped recognizer no longer ends the talk."""
    _no_sleep(monkeypatch)
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )
    tries = []

    async def flaky():
        tries.append(1)
        if len(tries) == 1:
            raise RuntimeError("still down")

    session.stt.connect = flaky
    asyncio.run(session._on_stt_disconnect())

    assert websocket.messages[0] == {"type": "stt", "state": "lost"}
    assert websocket.messages[1]["type"] == "stt" and websocket.messages[1]["state"] == "back"
    assert websocket.messages[1]["attempt"] == 2
    assert websocket.closed is None



@pytest.mark.asyncio
async def test_voice_session_close_awaits_background_tasks() -> None:
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )

    response_task = asyncio.create_task(asyncio.sleep(60))
    processor_task = asyncio.create_task(asyncio.sleep(60))
    session._response_task = response_task
    session._processor_task = processor_task
    session._audio_playback_active = True

    await asyncio.sleep(0)
    await session.close()

    assert response_task.done()
    assert processor_task.done()
    assert session._response_task is None
    assert session._processor_task is None
    assert session._audio_playback_active is False
    assert websocket.closed is not None



@pytest.mark.asyncio
async def test_voice_reports_llm_provider_outage(monkeypatch) -> None:
    async def unavailable(*args, **kwargs):
        raise ConversationUnavailableError("provider outage")

    monkeypatch.setattr(llm_router, "generate", unavailable)

    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="voice-outage-user",
        session_id="voice-outage-session",
        language="ru",
    )

    await session._respond("Проверка")

    assert websocket.messages[-1] == {
        "type": "error",
        "stage": "llm",
        "message": "conversation_provider_unavailable",
        "turn_id": 1,
    }



class _IdleVoiceWebSocket(_FakeVoiceWebSocket):
    async def receive(self):
        await asyncio.sleep(60)
        return {"type": "websocket.receive"}


@pytest.mark.asyncio
async def test_voice_idle_timeout_raises_policy_signal() -> None:
    websocket = _IdleVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )
    session.idle_timeout_seconds = 0.01

    with pytest.raises(VoiceIdleTimeout):
        await session._browser_receive_loop()


@pytest.mark.asyncio
async def test_voice_policy_end_sends_clean_session_end() -> None:
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )

    await session._end_by_policy("max_duration")

    assert websocket.messages[-1] == {
        "type": "session_end",
        "reason": "max_duration",
    }
    assert websocket.closed == (1000, "max_duration")



def test_voice_audio_policy_accepts_normal_pcm_pacing() -> None:
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )
    session.max_frame_bytes = 65536
    session.audio_burst_seconds = 1.0
    session.max_audio_realtime_factor = 1.5

    assert session._audio_policy_violation(
        8192,
        now=100.0,
    ) is None
    assert session._audio_policy_violation(
        8192,
        now=100.25,
    ) is None


def test_voice_audio_policy_rejects_oversized_frame() -> None:
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )
    session.max_frame_bytes = 1024

    assert session._audio_policy_violation(
        1025,
        now=0.0,
    ) == "frame_too_large"


def test_voice_audio_policy_rejects_faster_than_realtime_flood() -> None:
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )
    session.max_frame_bytes = 65536
    session.audio_burst_seconds = 0.1
    session.max_audio_realtime_factor = 1.0

    assert session._audio_policy_violation(
        4000,
        now=0.0,
    ) == "audio_rate_limit"


@pytest.mark.asyncio
async def test_voice_policy_end_supports_policy_close_code() -> None:
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )

    await session._end_by_policy(
        "audio_rate_limit",
        code=1008,
    )

    assert websocket.messages[-1] == {
        "type": "session_end",
        "reason": "audio_rate_limit",
    }
    assert websocket.closed == (1008, "audio_rate_limit")



@pytest.mark.asyncio
async def test_successful_voice_turn_uses_one_turn_id_end_to_end(
    monkeypatch,
) -> None:
    captured_request_ids: list[str] = []

    class _FakeOrchestrator:
        async def handle_chat(self, request):
            captured_request_ids.append(request.request_id or "")
            return ChatResponse(
                reply="Ответ",
                request_id=request.request_id,
                user_id=request.user_id or "u",
                session_id=request.session_id or "s",
                intent="casual_conversation",
                avatar_state="soft_smile",
                provider="mock",
            )

    class _FakeTTSRouter:
        async def synthesize(self, text: str, *, language: str):
            return b"mp3", "fake-tts"

    monkeypatch.setattr(
        "telepat.voice.session.orchestrator",
        _FakeOrchestrator(),
    )
    monkeypatch.setattr(
        "telepat.voice.session.tts_router",
        _FakeTTSRouter(),
    )

    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )
    session._active_turn_id = 4

    await session._respond(
        "Привет",
        turn_language="ru",
        turn_id=4,
    )

    turn_messages = [
        message
        for message in websocket.messages
        if message.get("type") in {
            "transcript",
            "state",
            "reply",
            "audio_start",
            "audio_end",
        }
    ]

    assert [message["type"] for message in turn_messages] == [
        "transcript",
        "state",
        "reply",
        "audio_start",
        "audio_end",
    ]
    assert all(
        message.get("turn_id") == 4
        for message in turn_messages
    )
    assert websocket.binary == [b"mp3"]
    assert captured_request_ids == [
        f"voice-{session._connection_id}-4"
    ]
    assert session._playback_turn_id == 4



class _PreAcceptDisconnectWebSocket(_FakeVoiceWebSocket):
    async def accept(self) -> None:
        raise RuntimeError(
            'Expected ASGI message "websocket.connect", '
            "but got 'websocket.disconnect'"
        )


@pytest.mark.asyncio
async def test_voice_pre_accept_disconnect_is_clean() -> None:
    websocket = _PreAcceptDisconnectWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )

    await session.run()

    assert websocket.messages == []



@pytest.mark.asyncio
async def test_voice_turn_delivers_avatar_media_before_audio(
    monkeypatch,
) -> None:
    class _FakeOrchestrator:
        async def handle_chat(self, request):
            return ChatResponse(
                reply="Ответ",
                request_id=request.request_id,
                user_id=request.user_id or "u",
                session_id=request.session_id or "s",
                intent="casual_conversation",
                avatar_state="soft_smile",
                provider="mock",
            )

    class _FakeTTSRouter:
        async def synthesize(self, text: str, *, language: str):
            return b"mp3", "fake-tts"

    class _FakeAvatarService:
        configured = True

        async def render(self, *, audio: bytes, request):
            assert audio == b"mp3"
            assert request.turn_id == 6
            assert request.state == "soft_smile"
            return AvatarRenderResult(
                turn_id=6,
                media_type="video/mp4",
                engine="fake-avatar",
                latency_ms=12.5,
                data=b"video",
            )

    monkeypatch.setattr(
        "telepat.voice.session.orchestrator",
        _FakeOrchestrator(),
    )
    monkeypatch.setattr(
        "telepat.voice.session.tts_router",
        _FakeTTSRouter(),
    )
    monkeypatch.setattr(
        "telepat.voice.session.avatar_service",
        _FakeAvatarService(),
    )

    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )
    session._active_turn_id = 6

    await session._respond(
        "Привет",
        turn_language="ru",
        turn_id=6,
    )

    frame_types = [
        message["type"]
        for message in websocket.messages
        if message.get("type") in {
            "avatar_start",
            "avatar_end",
            "audio_start",
            "audio_end",
        }
    ]
    assert frame_types == [
        "avatar_start",
        "avatar_end",
        "audio_start",
        "audio_end",
    ]
    assert websocket.binary == [b"video", b"mp3"]

    avatar_start = next(
        message
        for message in websocket.messages
        if message.get("type") == "avatar_start"
    )
    assert avatar_start["turn_id"] == 6
    assert avatar_start["engine"] == "fake-avatar"
    assert avatar_start["media_type"] == "video/mp4"


@pytest.mark.asyncio
async def test_avatar_render_failure_keeps_audio_fallback(
    monkeypatch,
) -> None:
    class _FakeOrchestrator:
        async def handle_chat(self, request):
            return ChatResponse(
                reply="Ответ",
                request_id=request.request_id,
                user_id=request.user_id or "u",
                session_id=request.session_id or "s",
                intent="casual_conversation",
                avatar_state="speaking",
                provider="mock",
            )

    class _FakeTTSRouter:
        async def synthesize(self, text: str, *, language: str):
            return b"mp3", "fake-tts"

    class _FailAvatarService:
        configured = True

        async def render(self, *, audio: bytes, request):
            raise RuntimeError("gpu unavailable")

    monkeypatch.setattr(
        "telepat.voice.session.orchestrator",
        _FakeOrchestrator(),
    )
    monkeypatch.setattr(
        "telepat.voice.session.tts_router",
        _FakeTTSRouter(),
    )
    monkeypatch.setattr(
        "telepat.voice.session.avatar_service",
        _FailAvatarService(),
    )

    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(
        websocket,
        user_id="u",
        session_id="s",
        language="ru",
    )
    session._active_turn_id = 8

    await session._respond(
        "Привет",
        turn_language="ru",
        turn_id=8,
    )

    unavailable = next(
        message
        for message in websocket.messages
        if message.get("type") == "avatar_unavailable"
    )
    assert unavailable["turn_id"] == 8
    assert websocket.binary == [b"mp3"]
    assert any(
        message.get("type") == "audio_start"
        for message in websocket.messages
    )



def test_yandex_lpcm_requests_16khz_raw_audio(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def fake_synthesize_format(
        text: str,
        *,
        language: str,
        audio_format: str,
        sample_rate_hertz: int | None = None,
    ) -> bytes:
        captured.update(
            {
                "text": text,
                "language": language,
                "audio_format": audio_format,
                "sample_rate_hertz": sample_rate_hertz,
            }
        )
        return b"pcm"

    monkeypatch.setattr(
        yandex_tts,
        "_synthesize_format",
        fake_synthesize_format,
    )

    audio = asyncio.run(
        yandex_tts.synthesize_lpcm(
            "Привет",
            language="ru",
            sample_rate_hertz=16000,
        )
    )

    assert audio == b"pcm"
    assert captured == {
        "text": "Привет",
        "language": "ru",
        "audio_format": "lpcm",
        "sample_rate_hertz": 16000,
    }


def test_voice_waits_for_a_slow_yandex_as_the_old_avatar(monkeypatch) -> None:
    """23.11 (owner: «верни, как было раньше»): a slow Yandex voice is waited for, on the kept-open connection."""
    import telepat.voice.session as voice_session

    calls = []

    async def stream(phrase, *, language, sample_rate_hertz, client, pitch_shift=None):
        calls.append(client)
        await asyncio.sleep(0.1)
        yield b"\x01\x00" * 4
        yield b"\x02\x00" * 4

    monkeypatch.setattr(voice_session.yandex_tts, "stream_lpcm", stream)
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(websocket, user_id="u", session_id="s", language="ru")
    session._active_turn_id = 4

    async def run():
        out = asyncio.Queue()
        await session._voice_of("Привет.", "ru", out, 4)
        got = []
        while not out.empty():
            got.append(out.get_nowait())
        await session._http.aclose()
        return got

    assert asyncio.run(run()) == [b"\x01\x00" * 4, b"\x02\x00" * 4]
    assert len(calls) == 1 and not [m for m in websocket.messages if m.get("type") == "tts"]


def test_only_clear_stop_words_stop_the_avatar() -> None:
    """23.11 (owner's test): «Скажи,», «Брат,», «брат, подожди» over the avatar stop him; «Верно, брат» is a nod."""
    from telepat.voice.speech_text import STOP_WORDS, is_backchannel, is_stop_only, speech_words
    # 29.11 (owner): only «стоп, стой, подожди, погоди, остановись, дай подумать» - «Посмотри.», «Скажи,»,
    # «Брат,», «Хватит» are plain words
    assert is_stop_only("брат, подожди.") and is_stop_only("Стоп.") and is_stop_only("Дай подумать, брат")
    assert not is_stop_only("Посмотри.") and not is_stop_only("Скажи,") and not is_stop_only("Брат,")
    assert not is_stop_only("Хватит") and not is_stop_only("Смотри, дружище.")
    assert not any(w in STOP_WORDS for w in speech_words("Скажи, брат, что у меня вечером?"))
    assert not is_stop_only("Скажи, что у меня вечером?")
    assert is_backchannel("Верно, брат") and not is_stop_only("Верно, брат")


def test_heard_enough_and_the_rest_from_the_sentence_start() -> None:
    """24.11 (owner's test): «Понял» - he waits; after «угу» the rest starts at the cut sentence, not a scrap."""
    from telepat.voice.session import _unsaid_part
    from telepat.voice.speech_text import is_ack_enough
    assert is_ack_enough("Понял.") and is_ack_enough("Понял, брат.") and is_ack_enough("Хорошо")
    assert not is_ack_enough("угу") and not is_ack_enough("Понял. А что вечером?")
    planned = ["Раздражение к вечеру ложится на картину.", "Если заметишь, что цепляешься к мелочам, отойди в тишину."]
    rest = _unsaid_part(planned, "", "Раздражение к вечеру ложится на картину. Если заметишь, что цепляешься к")
    assert rest.startswith("Если заметишь")


def test_voice_cues_hear_pace_absolutes_and_returns() -> None:
    """24.11 (owner): the avatar hears only words - the server tells it how he speaks."""
    from telepat.voice.session import voice_cues
    h = ["Опять на работе завал, всё на мне", "Не знаю, наверное устал. На работе опять",
         "Работа меня выматывает, я должен всё тянуть"]
    cues = voice_cues(h[-1], 6.0, h)
    assert "медленно" in cues and "должен" in cues and "работ" in cues
    assert "коротко" in voice_cues("Да", 1.2, h) and "медленно" not in voice_cues("Да", 1.2, h)


def test_the_talk_waits_for_the_whole_chart_and_the_clock_moves(monkeypatch) -> None:
    monkeypatch.setenv("TELEPAT_WAIT_FOR_CHART", "1")   # 06.12: the wait is off by default, its rule kept
    """24.11 (owner): the avatar starts when intention, karma and Moon are written; the paid time starts then."""
    import telepat.voice.session as voice_session
    from datetime import datetime, timedelta, timezone

    class Chart:
        state, done = "reading", 0

    monkeypatch.setattr(voice_session, "CHART_START_SECTIONS", 3)
    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(websocket, user_id="u", session_id="s", language="ru")
    session._entry = Chart()
    end = datetime.now(timezone.utc) + timedelta(minutes=10)
    session.talk_until = end

    async def run():
        async def write():
            for _ in range(3):
                await asyncio.sleep(0.4)
                session._entry.done += 1
            session._entry.state = "ready"
        writer = asyncio.create_task(write())
        holding_seen = []
        waiter = asyncio.create_task(session._wait_for_chart_start())
        await asyncio.sleep(0.2)
        holding_seen.append(session._holding)
        await waiter
        await writer
        return holding_seen

    holding = asyncio.run(run())
    assert holding == [True] and session._holding is False
    assert session.talk_until > end                       # the paid time moved by the wait
    kinds = [m.get("state") for m in websocket.messages if m.get("type") == "chart_wait"]
    assert kinds == ["start", "done"]


def test_a_ready_chart_does_not_wait() -> None:
    import telepat.voice.session as voice_session

    class Chart:
        state, done = "ready", 12

    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(websocket, user_id="u", session_id="s", language="ru")
    session._entry = Chart()
    asyncio.run(session._wait_for_chart_start())
    assert not [m for m in websocket.messages if m.get("type") == "chart_wait"]


def test_half_a_chart_is_not_enough(monkeypatch) -> None:
    monkeypatch.setenv("TELEPAT_WAIT_FOR_CHART", "1")   # 06.12: the wait is off by default, its rule kept
    """30.11 (owner): with half a chart the avatar talked nonsense - he waits for the whole one."""
    class Chart:
        state, done = "reading", 6

    websocket = _FakeVoiceWebSocket()
    session = VoiceSession(websocket, user_id="u", session_id="s", language="ru")
    session._entry = Chart()

    async def run():
        async def finish():
            await asyncio.sleep(0.3)
            session._entry.state = "ready"
        t = asyncio.create_task(finish())
        await session._wait_for_chart_start()
        await t
    asyncio.run(run())
    assert [m.get("state") for m in websocket.messages if m.get("type") == "chart_wait"] == ["start", "done"]


def _resume_session(monkeypatch):
    monkeypatch.setenv("TELEPAT_RESUME_AFTER_QUIET", "0.3")
    session = VoiceSession(_FakeVoiceWebSocket(), user_id="u", session_id="s", language="ru")
    said = []

    async def respond(transcript, **kw):
        said.append(kw.get("fixed"))
    monkeypatch.setattr(session, "_respond_streaming", respond)
    return session, said


def test_stopped_avatar_goes_on_after_quiet(monkeypatch) -> None:
    # 05.12 (owner): «стоп, подожди - если тишина больше 5 сек, продолжает сам, с того же места»
    from time import monotonic
    session, said = _resume_session(monkeypatch)

    async def run():
        cut = {"question": "Что по карте?", "spoken": "Асцендент в Стрельце.", "unsaid": "Луна в Скорпионе.",
               "at": monotonic()}
        session._pending_interrupt = cut
        await asyncio.wait_for(session._resume_when_quiet(cut), timeout=3)
        await session._response_task
    asyncio.run(run())
    assert said == ["Продолжаю. Луна в Скорпионе."]
    assert session._pending_interrupt is None


def test_his_new_words_win_over_the_resume(monkeypatch) -> None:
    from time import monotonic
    session, said = _resume_session(monkeypatch)

    async def run():
        cut = {"question": "q", "spoken": "a", "unsaid": "b", "at": monotonic()}
        session._pending_interrupt = cut
        watcher = asyncio.create_task(session._resume_when_quiet(cut))
        await asyncio.sleep(0.1)
        session._pending_interrupt = None                # a new turn took it (he spoke)
        await asyncio.wait_for(watcher, timeout=2)
    asyncio.run(run())
    assert said == []



def test_the_avatar_does_not_wait_for_the_chart_by_default() -> None:
    # 06.12 (owner: no «Ожидайте»): the greeting goes at once, the chart is read meanwhile
    import asyncio
    from types import SimpleNamespace
    from telepat.voice.session import VoiceSession
    v = object.__new__(VoiceSession)
    v._entry = SimpleNamespace(state="reading")
    v._closed = False
    sent = []

    async def send(m):
        sent.append(m)
    v._send_quiet = send
    asyncio.run(asyncio.wait_for(v._wait_for_chart_start(), 1.0))
    assert sent == []


def test_greetings_sit_at_natural_pitch():
    # 06.12 (owner): the greetings at ~81 Hz, as his natural voice; answers keep -4
    from telepat.voice import openers
    from telepat.voice.yandex_tts import yandex_tts

    assert [openers.pitch_for(g) for g in openers.OPENERS] == [2, 1]
    assert openers.pitch_for("Рад тебя слышать.") is None
    hints = yandex_tts.request_body("x", audio_format="lpcm", sample_rate_hertz=24000, pitch_shift=9)["hints"]
    assert {"pitchShift": 9} in hints
    assert {"pitchShift": -4} in yandex_tts.request_body("x", audio_format="lpcm")["hints"]



def test_greeting_is_voiced_sentence_by_sentence_with_even_pauses(monkeypatch):
    # 06.12 evening (owner): each sentence on its own, an even 0.33 s pause between them, the chosen pitch
    import asyncio
    from telepat.voice import openers
    from telepat.voice.yandex_tts import yandex_tts

    said = []

    async def stream(phrase, *, language, sample_rate_hertz, client=None, pitch_shift=None):
        said.append((phrase, pitch_shift))
        yield b"\x00\x00" * 10 + b"\x10\x27" * 100 + b"\x00\x00" * 10

    monkeypatch.setattr(yandex_tts, "stream_lpcm", stream)
    chunks = asyncio.run(openers._even_greeting(openers.OPENERS[0], 3, 24000, None))
    assert [p for p, _ in said] == ["Приветствую тебя, путник!", "Я Квантареон.",
                                    "Неважно, кто ты и с чем пришёл, — здесь можно говорить открыто.",
                                    "Спрашивай, что тебя волнует."]
    assert {p for _, p in said} == {3}
    assert len(chunks) == 7 and len(chunks[1]) == int(24000 * 0.33) * 2


def test_first_haiku_on_anthropic_second_on_google_and_warm_up_works_for_haiku(monkeypatch):
    # 06.12 (owner): the first Haiku pinned to Anthropic (its cache always there), the second to Google; the warm-up
    # must not send Sonnet's thinking settings (Haiku answered 400 and the warm-up did nothing)
    import asyncio, json
    from telepat.llm import openrouter
    from telepat.voice import session as voice_session

    p = openrouter.OpenRouterConversationProvider()
    assert openrouter.FIRST_SERVERS == {"order": ["anthropic"], "allow_fallbacks": False}
    assert p.second()._servers == {"order": ["google-vertex"], "allow_fallbacks": False}
    sent = {}

    class R:
        status_code = 200
        async def aiter_lines(self):
            yield 'data: {"id": "x", "provider": "Anthropic", "choices": [{"delta": {"content": "П"}}]}'
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

    class H:
        def stream(self, method, url, headers=None, json=None):
            sent.update(json); return R()

    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    monkeypatch.setattr(openrouter, "_http", lambda: H())
    res = asyncio.run(openrouter.warm(owner=False))
    assert res == {"ok": True, "server": "Anthropic"}
    assert sent["provider"] == openrouter.FIRST_SERVERS and "thinking" not in sent and "reasoning" not in sent
    assert openrouter.server_ru("Anthropic") == "Anthropic" and openrouter.server_ru("Google") == "Google"
    assert voice_session.FIRST_PIECE_WORDS == 0       # the first sentence is not cut with a made-up comma


def test_glue_says_the_shared_words_once():
    # 06.12 (owner's log): «Да, пока все так же. Пока все так же. Жду перемен…»
    from telepat.voice.speech_text import glue_text
    assert glue_text("Да, пока все так же.", "Пока все так же. Жду перемен, напряжение большое.") == \
        "Да, пока все так же. Жду перемен, напряжение большое."
    assert glue_text("Ну, не знаю пока.", "Пытаюсь, не совсем получается.") == "Ну, не знаю пока. Пытаюсь, не совсем получается."


def test_a_barge_in_about_the_old_answer_keeps_the_new_one():
    # 06.12 (owner's log 20:45): «хочется» over the answer; his next words were answered, then the page's late
    # «he speaks over it» cancelled that new answer - 13 s of silence
    import asyncio
    from types import SimpleNamespace
    from telepat.voice.session import VoiceSession

    s = VoiceSession.__new__(VoiceSession)
    async def never():
        await asyncio.sleep(10)
    loop = asyncio.new_event_loop()
    try:
        task = loop.create_task(never())
        s._response_task, s._active_turn_id = task, 9
        s._audio_playback_active, s._playback_turn_id = True, 8      # the old answer (#8) still sounds
        assert s._new_answer_thinking() is True
        s._playback_turn_id = 9                                     # the new answer is already speaking
        assert s._new_answer_thinking() is False
        task.cancel()
    finally:
        loop.close()
