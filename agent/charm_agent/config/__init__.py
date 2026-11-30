"""Layer 2: config. Settings read from the environment. Imports: types."""

import os
from pathlib import Path

from dotenv import load_dotenv

from ..types import ChatRequest, ErrorEvent, Event, Settings, TextEvent, ToolEvent, ToolResultEvent

# The key lives in the repo-root .env.local, shared with the web app.
_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(_ROOT / ".env.local")
load_dotenv(_ROOT / ".env")

DEFAULT_PROMPT = (
    "You are Charm, a general-purpose agent used to test an agent interface. "
    "Use your tools when they help. Keep replies short unless asked for detail."
)

settings = Settings(
    model=os.environ.get("CHARM_AGENT_MODEL", "anthropic:claude-opus-5-5"),
    system_prompt=os.environ.get("CHARM_AGENT_SYSTEM_PROMPT", DEFAULT_PROMPT),
    host=os.environ.get("CHARM_AGENT_HOST", "127.0.0.1"),
    port=int(os.environ.get("CHARM_AGENT_PORT", "8123")),
    has_api_key=bool(os.environ.get("ANTHROPIC_API_KEY")),
)

__all__ = [
    "ChatRequest",
    "ErrorEvent",
    "Event",
    "Settings",
    "TextEvent",
    "ToolEvent",
    "ToolResultEvent",
    "settings",
]
