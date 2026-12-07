"""Chat completions with tool calling through OpenRouter (an OpenAI-compatible API).

Only the portal's chatbot uses this, to talk with passengers. It never decides whether a plan is
feasible: every booking goes through the exchange's hold, verifier and controller.
"""

from __future__ import annotations

import time
from typing import Protocol

import httpx

from .config import PortalSettings


class LLMError(Exception):
    pass


class ChatModel(Protocol):
    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        """Return the assistant message: {"content": str | None, "tool_calls": [...] | None}."""


class OpenRouterModel:
    def __init__(self, cfg: PortalSettings, http: httpx.Client | None = None) -> None:
        if not cfg.openrouter_api_key:
            raise LLMError("OPENROUTER_API_KEY is not set")
        self.cfg = cfg
        self.http = http or httpx.Client(timeout=cfg.llm_timeout_seconds)
        self.usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "seconds": 0.0}

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        body = {
            "model": self.cfg.llm_model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0.2,
            "max_tokens": 600,
        }
        headers = {
            "Authorization": f"Bearer {self.cfg.openrouter_api_key}",
            "HTTP-Referer": "http://localhost",
            "X-Title": "Nexus Air portal (FlightRescue demo)",
        }
        last = None
        for attempt in range(2):  # one retry
            start = time.monotonic()
            try:
                r = self.http.post(f"{self.cfg.llm_base_url}/chat/completions", json=body, headers=headers)
                if r.status_code >= 500 or r.status_code == 429:
                    last = LLMError(f"model service answered {r.status_code}")
                    time.sleep(1.0 + attempt)
                    continue
                if r.status_code >= 400:
                    raise LLMError(f"model service refused the request ({r.status_code}): {r.text[:200]}")
                data = r.json()
                self.usage["calls"] += 1
                self.usage["seconds"] += time.monotonic() - start
                u = data.get("usage") or {}
                self.usage["prompt_tokens"] += u.get("prompt_tokens", 0)
                self.usage["completion_tokens"] += u.get("completion_tokens", 0)
                msg = data["choices"][0]["message"]
                return {"content": msg.get("content"), "tool_calls": msg.get("tool_calls") or None}
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                last = LLMError(f"model service error: {exc.__class__.__name__}")
        raise last or LLMError("model service unavailable")


def make_model(cfg: PortalSettings) -> ChatModel | None:
    """The configured model, or None (guided mode) when no key is set."""
    try:
        return OpenRouterModel(cfg)
    except LLMError:
        return None
