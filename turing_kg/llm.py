from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any

import requests


class LLMUnavailable(RuntimeError):
    pass


class BaseLLMClient:
    name = "base"

    @property
    def available(self) -> bool:
        return False

    def complete_json(self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 1200) -> dict[str, Any]:
        raise LLMUnavailable("No LLM client is configured")


class NoopLLMClient(BaseLLMClient):
    name = "noop"


@dataclass
class OpenAICompatibleClient(BaseLLMClient):
    """Small OpenAI-compatible JSON chat client.

    It is intentionally optional. The default pipeline remains deterministic and
    does not require network access or an API key.
    """

    endpoint: str
    api_key: str
    model: str
    name: str = "openai_compatible"

    @property
    def available(self) -> bool:
        return bool(self.endpoint and self.api_key and self.model)

    def complete_json(self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 1200) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": prompt}],
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        response = requests.post(self.endpoint, headers=headers, json=payload, timeout=60)
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        return json.loads(content)


def llm_from_env(prefix: str = "TURING_KG_LLM") -> BaseLLMClient:
    endpoint = os.getenv(f"{prefix}_ENDPOINT")
    api_key = os.getenv(f"{prefix}_API_KEY")
    model = os.getenv(f"{prefix}_MODEL")
    if endpoint and api_key and model:
        return OpenAICompatibleClient(endpoint=endpoint, api_key=api_key, model=model)
    return NoopLLMClient()
