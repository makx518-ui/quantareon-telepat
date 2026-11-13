"""Сколько потрачено по ключу OpenRouter аватара и цена Сонета. Только чтение."""
import json, os
import modal

app = modal.App("telepat-usage-check")
image = modal.Image.debian_slim(python_version="3.12").pip_install("httpx")


@app.function(image=image, secrets=[modal.Secret.from_name("telepat-openrouter")], timeout=120)
def check() -> dict:
    import httpx
    h = {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"].strip()}
    key = httpx.get("https://openrouter.ai/api/v1/key", headers=h, timeout=30).json().get("data", {})
    models = httpx.get("https://openrouter.ai/api/v1/models", timeout=30).json().get("data", [])
    price = next(({"id": m["id"], "pricing": m.get("pricing")} for m in models
                  if m["id"] == "anthropic/claude-sonnet-5.5"), None)
    keep = {k: key.get(k) for k in ("usage", "usage_daily", "usage_weekly", "usage_monthly", "limit",
                                     "limit_remaining", "is_free_tier")}
    return {"key": keep, "sonnet": price}


@app.local_entrypoint()
def main() -> None:
    print("RESULT " + json.dumps(check.remote(), ensure_ascii=False))
