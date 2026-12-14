"""Pluggable LLM providers returning JSON. Only used to *extract* and *interpret*;
never to calculate money or decide access.

Provider is chosen by LLM_PROVIDER. If its key is missing or the call fails, callers fall
back to the deterministic rule-based path, and the provider actually used is recorded.
"""
import json
import logging
import re

import httpx

from app.config import get_settings

log = logging.getLogger("vyaparai.llm")

DEFAULT_MODELS = {
    "gemini": "gemini-3.5-flash-lite",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-5-5",
    "ollama": "qwen2.5:7b-instruct",
}


class LLMUnavailable(RuntimeError):
    pass


def _extract_json(text: str) -> dict:
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("model did not return JSON")
    return json.loads(m.group(0))


def active_provider() -> str:
    s = get_settings()
    p = s.llm_provider
    if p == "ollama":
        return p
    keys = {"gemini": s.gemini_api_key, "openai": s.openai_api_key, "anthropic": s.anthropic_api_key}
    return p if keys.get(p) else "rules"


def complete_json(system: str, user: str, schema: dict) -> tuple[dict, str]:
    """Return (parsed_json, provider_name). Raises LLMUnavailable if no provider is usable."""
    s = get_settings()
    provider = active_provider()
    if provider == "rules":
        raise LLMUnavailable("No LLM provider configured")
    model = s.llm_model or DEFAULT_MODELS[provider]
    schema_txt = json.dumps(schema)
    timeout = s.llm_timeout_seconds
    try:
        if provider == "gemini":
            r = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": s.gemini_api_key},
                json={
                    "systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"text": f"{user}\n\nReturn JSON matching this JSON Schema:\n{schema_txt}"}]}],
                    "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
                },
                timeout=timeout,
            )
            r.raise_for_status()
            text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"] if not p.get("thought"))
        elif provider == "openai":
            r = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {s.openai_api_key}"},
                json={"model": model, "temperature": 0,
                      "response_format": {"type": "json_schema", "json_schema": {"name": "result", "schema": schema}},
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                timeout=timeout,
            )
            r.raise_for_status()
            text = r.json()["choices"][0]["message"]["content"]
        elif provider == "anthropic":
            r = httpx.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": s.anthropic_api_key, "anthropic-version": "2023-06-01"},
                json={"model": model, "max_tokens": 4096, "temperature": 0, "system": system,
                      "messages": [{"role": "user", "content": f"{user}\n\nRespond with only JSON matching this JSON Schema:\n{schema_txt}"}]},
                timeout=timeout,
            )
            r.raise_for_status()
            text = "".join(b.get("text", "") for b in r.json()["content"])
        else:  # ollama
            r = httpx.post(
                f"{s.ollama_url}/api/chat",
                json={"model": model, "stream": False, "format": schema, "options": {"temperature": 0},
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                timeout=timeout,
            )
            r.raise_for_status()
            text = r.json()["message"]["content"]
        return _extract_json(text), f"{provider}:{model}"
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        # Do not log the response body: it may contain invoice contents.
        status = getattr(getattr(e, "response", None), "status_code", None)
        log.warning("LLM call failed (%s): %s %s", provider, type(e).__name__, status or "")
        raise LLMUnavailable(f"{provider} call failed") from e
