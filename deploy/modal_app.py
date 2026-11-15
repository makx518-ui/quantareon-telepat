from __future__ import annotations

import modal

from deploy.runtime import app, cpu_image, provider_secrets


@app.function(
    image=cpu_image,
    secrets=provider_secrets,
    min_containers=0,
    max_containers=1,
    scaledown_window=600,
    # 07.11 (owner): Modal must not stop and move the server in the middle of a talk (it did once,
    # 17:44 UTC - the avatar went silent). Costs 3x the CPU price; the server is small (~$0.80/month).
    nonpreemptible=True,
    # 15.11 (owner's first booked talk froze at 5:00): without this Modal's default 300 s limit applies to every
    # request, and the live voice line (a websocket held for the whole consultation) was cut at exactly 5 minutes.
    # A consultation is 15 or 30 minutes; one hour leaves room for the owner's longer tests.
    timeout=3600,
)
@modal.asgi_app()
def web():
    from deploy.avatar_remote import build_modal_avatar_adapter
    from telepat.avatar.service import avatar_service

    avatar_service.set_adapter(build_modal_avatar_adapter())

    from telepat.api.main import app as fastapi_app

    return fastapi_app


@app.function(image=cpu_image, secrets=provider_secrets, timeout=900)
async def read_entry_chart(key: list, moment_iso: str, place: dict, from_page: bool) -> dict:
    """14.11 (owner): the entry chart reading as its own job - a talk that ends no longer kills it."""
    from telepat.astro import entry_notes

    return await entry_notes.read_alone(key, moment_iso, place, from_page)


@app.function(
    image=cpu_image,
    secrets=provider_secrets,
    timeout=240,
)
async def provider_probe() -> dict[str, object]:
    from telepat.diagnostics.provider_probe import run_provider_probe

    return await run_provider_probe()


@app.function(
    image=cpu_image,
    secrets=provider_secrets,
    timeout=60,
)
async def voice_smoke_audio() -> bytes:
    """Generate provider-backed PCM used only by the deploy voice smoke."""
    from telepat.voice.yandex_tts import yandex_tts

    audio = await yandex_tts.synthesize_lpcm(
        "Привет, Телепат. Скажи коротко, что ты меня слышишь.",
        language="ru",
        sample_rate_hertz=16000,
    )
    if not audio:
        raise RuntimeError("Yandex voice smoke audio is empty")
    return audio



@app.function(
    image=cpu_image,
    secrets=provider_secrets,
    timeout=60,
)
async def avatar_benchmark_audio() -> bytes:
    """Generate the fixed Ermil MP3 used by avatar engine benchmarks."""
    from telepat.voice.yandex_tts import yandex_tts

    audio = await yandex_tts.synthesize(
        (
            "Телепат готов к разговору. "
            "Я слышу тебя и отвечаю спокойно, точно и по существу."
        ),
        language="ru",
    )
    if not audio:
        raise RuntimeError("Yandex avatar benchmark audio is empty")
    return audio
