"""Layer 2: config. Settings read from the environment. Imports: types."""

import os
from pathlib import Path

from ..types import *  # noqa: F403
from ..types import Settings
from ..types import __all__ as _types

_ROOT = Path(__file__).resolve().parents[3]


def _load(path: Path) -> None:
    """Read KEY=value lines into the environment. Values already set win."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.split(" #")[0].strip().strip("\"'"))


# The same repo-root files the agent and the web app read.
_load(_ROOT / ".env.local")
_load(_ROOT / ".env")


def number(raw: str) -> str:
    """A phone number in the form the provider sends: +15551234567."""
    digits = "".join(ch for ch in raw if ch.isdigit())
    return f"+{digits}" if digits else ""


settings = Settings(
    agent_url=os.environ.get("CHARM_AGENT_URL", f"http://127.0.0.1:{os.environ.get('CHARM_AGENT_PORT', '8123')}").rstrip("/"),
    host=os.environ.get("CHARM_IMESSAGE_HOST", "127.0.0.1"),
    port=int(os.environ.get("CHARM_IMESSAGE_PORT", "8124")),
    api_base=os.environ.get("SENDBLUE_API_BASE", "https://api.sendblue.com/api").rstrip("/"),
    api_key_id=os.environ.get("SENDBLUE_API_KEY_ID", ""),
    api_secret=os.environ.get("SENDBLUE_API_SECRET_KEY", ""),
    from_number=number(os.environ.get("SENDBLUE_FROM_NUMBER", "")),
    webhook_secret=os.environ.get("CHARM_IMESSAGE_WEBHOOK_SECRET", ""),
    allowed_numbers=frozenset(filter(None, (number(n) for n in os.environ.get("CHARM_IMESSAGE_ALLOWED", "").split(",")))),
)

_REQUIRED = {
    "SENDBLUE_API_KEY_ID": settings.api_key_id,
    "SENDBLUE_API_SECRET_KEY": settings.api_secret,
    "SENDBLUE_FROM_NUMBER": settings.from_number,
    "CHARM_IMESSAGE_WEBHOOK_SECRET": settings.webhook_secret,
    "CHARM_IMESSAGE_ALLOWED": settings.allowed_numbers,
}


def missing_settings() -> list[str]:
    return [name for name, value in _REQUIRED.items() if not value]


__all__ = [*_types, "missing_settings", "number", "settings"]
