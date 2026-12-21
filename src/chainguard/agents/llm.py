"""Optional LLM backend for the negotiator.

When ``OPENAI_API_KEY`` (and optionally ``OPENAI_BASE_URL``) is configured, the
negotiator uses a real chat model for dialogue. Without a key, ChainGuard uses
its deterministic negotiation simulator, so the whole system runs offline and
the evaluation is reproducible.
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx


class OpenAICompatibleLLM:
    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 model: str | None = None):
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.base_url = (base_url or os.environ.get("OPENAI_BASE_URL")
                         or "https://api.openai.com/v1").rstrip("/")
        self.model = model or os.environ.get("CHAINGUARD_LLM_MODEL", "gpt-4o-mini")

    def complete_json(self, system: str, user: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": user}]
        if payload:
            messages.append({"role": "user",
                             "content": "Structured context:\n" + json.dumps(payload, default=str)})
        resp = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "messages": messages, "temperature": 0.4,
                  "response_format": {"type": "json_object"}},
            timeout=30.0,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        try:
            return json.loads(content)
        except ValueError:
            start, end = content.find("{"), content.rfind("}")
            if start >= 0 and end > start:
                return json.loads(content[start:end + 1])
            raise


def get_llm() -> OpenAICompatibleLLM | None:
    if os.environ.get("OPENAI_API_KEY"):
        return OpenAICompatibleLLM()
    return None
