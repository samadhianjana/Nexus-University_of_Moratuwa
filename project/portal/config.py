"""Portal settings, read from the environment (project/.env). Keys are never committed."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


@dataclass
class PortalSettings:
    # Where the FlightRescue exchange API runs (python main.py serve)
    flightrescue_url: str = field(default_factory=lambda: os.getenv("FLIGHTRESCUE_URL", "http://127.0.0.1:8000"))
    host: str = field(default_factory=lambda: os.getenv("PORTAL_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.getenv("PORTAL_PORT", "8100")))
    # Chatbot model through OpenRouter (OpenAI-compatible API). No key: the chat runs in guided mode.
    openrouter_api_key: str | None = field(default_factory=lambda: os.getenv("OPENROUTER_API_KEY") or None)
    llm_model: str = field(default_factory=lambda: os.getenv("PORTAL_LLM_MODEL", "anthropic/claude-haiku-5.5"))
    llm_base_url: str = field(default_factory=lambda: os.getenv("PORTAL_LLM_BASE_URL", "https://openrouter.ai/api/v1"))
    llm_timeout_seconds: float = field(default_factory=lambda: float(os.getenv("PORTAL_LLM_TIMEOUT", "30")))


settings = PortalSettings()
