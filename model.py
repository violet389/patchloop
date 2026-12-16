"""Optional Chat Completions adapter. No provider is contacted unless explicitly enabled."""

import json
import os

import httpx


def provider_options(name):
    return {"thinking": {"type": "disabled"}} if name.lower().startswith("glm-") else {}


def ask(system, payload, budget=500):
    endpoint = os.environ["AGENT_BASE_URL"].rstrip("/")
    name = os.environ["AGENT_MODEL"]
    result = httpx.post(
        endpoint + "/chat/completions",
        headers={"Authorization": "Bearer " + os.environ["AGENT_API_KEY"]},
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
