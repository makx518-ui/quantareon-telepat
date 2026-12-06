from __future__ import annotations

import base64
import json
import os

import httpx


class YandexSpeechKitTTS:
    """Russian TELEPAT voice through Yandex SpeechKit API v3.

    The avatar's voice is pinned to the owner's approved SpeechKit Playground settings
    (31.10.2026): Ermil, role "neutral", speed 0.96, pitch -4 Hz. API v1 cannot shift the
    pitch, so v3 is used. Environment variables no longer change these four values.
    """

    name = "yandex-ermil"
    endpoint = "https://tts.api.cloud.yandex.net/tts/v3/utteranceSynthesis"

    VOICE = "ermil"
    ROLE = "neutral"
    SPEED = 0.96
    PITCH_SHIFT_HZ = -4

    def __init__(self) -> None:
        self.api_key = os.getenv("YANDEX_SPEECHKIT_API_KEY", "")
        self.iam_token = os.getenv("YANDEX_IAM_TOKEN", "")
        self.folder_id = os.getenv("YANDEX_FOLDER_ID", "")
        self.voice = self.VOICE
        self.emotion = self.ROLE
        self.speed = self.SPEED
        self.pitch_shift = self.PITCH_SHIFT_HZ

    @property
    def configured(self) -> bool:
        return bool(
            self.api_key
            or (self.iam_token and self.folder_id)
        )

    def _authorization(self) -> str:
        if self.api_key:
            return f"Api-Key {self.api_key}"
        if self.iam_token:
            return f"Bearer {self.iam_token}"
        raise RuntimeError("Yandex SpeechKit credentials are not configured")

    def request_body(
        self,
        text: str,
        *,
        audio_format: str,
        sample_rate_hertz: int | None = None,
        pitch_shift: int | None = None,
    ) -> dict:
        if audio_format == "mp3":
            spec = {"containerAudio": {"containerAudioType": "MP3"}}
        elif audio_format == "lpcm":
            spec = {
                "rawAudio": {
                    "audioEncoding": "LINEAR16_PCM",
                    "sampleRateHertz": str(sample_rate_hertz or 16000),
                }
            }
        else:
            raise ValueError(f"Unsupported Yandex audio format: {audio_format}")
        return {
            "text": text,
            "hints": [
                {"voice": self.voice},
                {"role": self.emotion},
                {"speed": self.speed},
                {"pitchShift": self.pitch_shift if pitch_shift is None else pitch_shift},
            ],
            "outputAudioSpec": spec,
            "loudnessNormalizationType": "LUFS",
        }

    @staticmethod
    def collect_audio(body: str) -> bytes:
        """v3 answers with one JSON object per line; each carries a base64 audio chunk."""
        audio = bytearray()
        for line in body.splitlines():
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            if "error" in item:
                raise RuntimeError(f"Yandex SpeechKit v3 error: {item['error']}")
            chunk = (item.get("result") or item).get("audioChunk") or {}
            data = chunk.get("data")
            if data:
                audio.extend(base64.b64decode(data))
        return bytes(audio)

    async def _synthesize_format(
        self,
        text: str,
        *,
        language: str,
        audio_format: str,
        sample_rate_hertz: int | None = None,
    ) -> bytes:
        if not self.configured:
            raise RuntimeError("Yandex SpeechKit is not configured")
        if not language.lower().startswith("ru"):
            raise ValueError("Ermil provider supports Russian output only")

        clean = text.strip()
        if not clean:
            return b""
        if len(clean) > 5000:
            clean = clean[:5000]

        headers = {"Authorization": self._authorization()}
        # API-key authentication uses the service-account folder automatically.
        if not self.api_key and self.folder_id:
            headers["x-folder-id"] = self.folder_id

        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.post(
                self.endpoint,
                headers=headers,
                json=self.request_body(
                    clean,
                    audio_format=audio_format,
                    sample_rate_hertz=sample_rate_hertz,
                ),
            )
            response.raise_for_status()
            audio = self.collect_audio(response.text)
        if not audio:
            raise RuntimeError("Yandex SpeechKit v3 returned no audio")
        return audio

    async def stream_lpcm(
        self,
        text: str,
        *,
        language: str = "ru",
        sample_rate_hertz: int = 24000,
        client: httpx.AsyncClient | None = None,
        pitch_shift: int | None = None,
    ):
        """Raw PCM pieces as SpeechKit v3 sends them (the live avatar starts on the first piece).
        Pass a kept-open client to skip a new TLS handshake for every phrase."""
        if not self.configured:
            raise RuntimeError("Yandex SpeechKit is not configured")
        if not language.lower().startswith("ru"):
            raise ValueError("Ermil provider supports Russian output only")
        clean = text.strip()[:5000]
        if not clean:
            return
        headers = {"Authorization": self._authorization()}
        if not self.api_key and self.folder_id:
            headers["x-folder-id"] = self.folder_id
        body = self.request_body(clean, audio_format="lpcm", sample_rate_hertz=sample_rate_hertz, pitch_shift=pitch_shift)
        own = client is None
        http = client or httpx.AsyncClient(timeout=45.0)
        try:
            async with http.stream("POST", self.endpoint, headers=headers, json=body) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    line = line.strip()
                    if not line:
                        continue
                    item = json.loads(line)
                    if "error" in item:
                        raise RuntimeError(f"Yandex SpeechKit v3 error: {item['error']}")
                    data = ((item.get("result") or item).get("audioChunk") or {}).get("data")
                    if data:
                        yield base64.b64decode(data)
        finally:
            if own:
                await http.aclose()

    async def synthesize(
        self,
        text: str,
        *,
        language: str = "ru",
    ) -> bytes:
        return await self._synthesize_format(
            text,
            language=language,
            audio_format="mp3",
        )

    async def synthesize_lpcm(
        self,
        text: str,
        *,
        language: str = "ru",
        sample_rate_hertz: int = 16000,
    ) -> bytes:
        if sample_rate_hertz not in {8000, 16000, 22050, 24000, 48000}:
            raise ValueError("Unsupported Yandex LPCM sample rate")
        return await self._synthesize_format(
            text,
            language=language,
            audio_format="lpcm",
            sample_rate_hertz=sample_rate_hertz,
        )


yandex_tts = YandexSpeechKitTTS()
