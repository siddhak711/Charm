"""Layer 2: config. Settings read from the environment. Imports: types."""

import os
from pathlib import Path

from dotenv import load_dotenv

from ..types import ChatRequest, Decision, Event, ResumeRequest, SecretEntry, SecretFill, SecretKind, SecretNew, Settings

# The key lives in the repo-root .env.local, shared with the web app.
_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(_ROOT / ".env.local")
load_dotenv(_ROOT / ".env")

DEFAULT_PROMPT = (
    "You are Charm, a personal assistant. You can search the web and read, write, "
    "and search files in the user's Charm folder. Use your tools when they help. "
    "Keep replies short unless asked for detail."
)

settings = Settings(
    model=os.environ.get("CHARM_AGENT_MODEL", "anthropic:claude-sonnet-5-5"),
    system_prompt=os.environ.get("CHARM_AGENT_SYSTEM_PROMPT", DEFAULT_PROMPT),
    files_dir=Path(os.environ.get("CHARM_AGENT_FILES_DIR", "~/Charm Files")).expanduser(),
    host=os.environ.get("CHARM_AGENT_HOST", "127.0.0.1"),
    port=int(os.environ.get("CHARM_AGENT_PORT", "8123")),
    has_api_key=bool(os.environ.get("ANTHROPIC_API_KEY")),
    # One Composio connected account per user id. A fixed value until there is sign-in.
    user_id=os.environ.get("CHARM_USER_ID", "default"),
    # Saved secrets. Kept outside the files folder so the agent's file tools cannot reach them.
    vault_dir=Path(os.environ.get("CHARM_VAULT_DIR", "~/.charm/vault")).expanduser(),
    composio_api_key=os.environ.get("COMPOSIO_API_KEY", ""),
)

__all__ = ["ChatRequest", "Decision", "Event", "ResumeRequest", "SecretEntry", "SecretFill", "SecretKind", "SecretNew", "Settings", "settings"]
