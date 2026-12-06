"""06.12 (owner: «проверь, Google и Amazon вообще работают?»): Haiku 5.5 on each OpenRouter server, three times each,
a neutral question; status, which server answered and the time to the first word. Nothing personal - logs are public."""
from __future__ import annotations

import modal

from deploy.runtime import cpu_image, provider_secrets

app = modal.App("quantareon-servers-probe")


@app.function(image=cpu_image, secrets=provider_secrets, timeout=600)
async def probe() -> list[str]:
    import json, os, time
    import httpx
    key = os.environ["OPENROUTER_API_KEY"].strip()
    out = []
    async with httpx.AsyncClient(timeout=30.0) as client:
        for server in ("anthropic", "google-vertex", "amazon-bedrock", "azure", "claude-on-aws"):
            for i in range(3):
                body = {"model": "anthropic/claude-haiku-5.5", "stream": True, "max_tokens": 30,
                        "provider": {"order": [server], "allow_fallbacks": False},
                        "messages": [{"role": "user", "content": "Скажи одно короткое предложение о погоде."}]}
                t0 = time.time(); first = None; who = None; status = None; err = ""
                try:
                    async with client.stream("POST", "https://openrouter.ai/api/v1/chat/completions",
                                             headers={"Authorization": "Bearer " + key}, json=body) as r:
                        status = r.status_code
                        if r.status_code != 200:
                            err = (await r.aread()).decode()[:160]
                        else:
                            async for line in r.aiter_lines():
                                if line.startswith("data:") and '"choices"' in line:
                                    d = json.loads(line[5:]); who = who or d.get("provider")
                                    if first is None and (d["choices"][0].get("delta") or {}).get("content"):
                                        first = time.time() - t0
                except Exception as e:
                    err = type(e).__name__ + " " + str(e)[:120]
                out.append(f"{server:15} #{i+1}: HTTP {status} ответил={who} первое слово={'%.2f с' % first if first else '—'} {err}")
    return out


@app.local_entrypoint()
def main():
    for line in probe.remote():
        print("SRV", line)
