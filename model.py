"""Optional Chat Completions adapter. No provider is contacted unless explicitly enabled."""

import json
import os

import httpx


def settings():
    """Never send the dedicated DeepSeek key to a configurable host."""
    provider = os.getenv("AGENT_PROVIDER", "compatible")
    if provider == "deepseek":
        return (
            "https://api.deepseek.com",
            "deepseek-flash",
            os.environ["DEEPSEEK_API_KEY"],
        )
    if provider != "compatible":
        raise ValueError("Unsupported AGENT_PROVIDER")
    return (
        os.environ["AGENT_BASE_URL"].rstrip("/"),
        os.environ["AGENT_MODEL"],
        os.environ["AGENT_API_KEY"],
    )


def provider_options(name):
    return (
        {"thinking": {"type": "disabled"}}
        if name.lower().startswith(("glm-", "deepseek-flash", "deepseek-v4"))
        else {}
    )


def ask(system, payload, budget=500):
    endpoint, name, key = settings()
    result = httpx.post(
        endpoint + "/chat/completions",
        headers={"Authorization": "Bearer " + key},
        json={
            "model": name,
            **provider_options(name),
            "temperature": 0,
            "max_tokens": budget,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
        },
        timeout=60,
    )
    result.raise_for_status()
    body = result.json()
    data = json.loads(body["choices"][0]["message"]["content"])
    if not isinstance(data, dict):
        raise ValueError("Expected an object")
    return data, body.get("usage", {})
