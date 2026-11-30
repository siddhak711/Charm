"""Layer 4: providers. The outside world: the model backend and hosted tools. Imports: repo."""

from typing import Any

from langchain.chat_models import init_chat_model
from langchain.chat_models.base import BaseChatModel

from ..repo import (
    ChatRequest,
    Decision,
    Event,
    ResumeRequest,
    SecretEntry,
    SecretFill,
    SecretKind,
    SecretNew,
    Settings,
    checkpointer,
    files_dir,
    settings,
    vault_delete,
    vault_entries,
    vault_put,
    vault_redact,
    vault_value,
)
from .gmail import GMAIL_NEEDS_APPROVAL, gmail_available, gmail_connect_url, gmail_connected, gmail_tools
from .redact import RedactSecrets
from .linkedin import LINKEDIN_NEEDS_APPROVAL, linkedin_available, linkedin_sign_in, linkedin_signed_in, open_linkedin

# Runs on Anthropic's servers. No extra key. The basic variant on purpose: the
# 20260209 variant brings hosted code execution with it, which lets the agent
# run arbitrary commands in Anthropic's sandbox.
WEB_SEARCH: dict[str, Any] = {"type": "web_search_20250305", "name": "web_search", "max_uses": 5}


def build_model() -> BaseChatModel:
    return init_chat_model(settings.model)


__all__ = [
    "GMAIL_NEEDS_APPROVAL",
    "LINKEDIN_NEEDS_APPROVAL",
    "RedactSecrets",
    "WEB_SEARCH",
    "ChatRequest",
    "Decision",
    "Event",
    "ResumeRequest",
    "SecretEntry",
    "SecretFill",
    "SecretKind",
    "SecretNew",
    "Settings",
    "build_model",
    "checkpointer",
    "files_dir",
    "gmail_available",
    "gmail_connect_url",
    "gmail_connected",
    "gmail_tools",
    "linkedin_available",
    "linkedin_sign_in",
    "linkedin_signed_in",
    "open_linkedin",
    "settings",
    "vault_delete",
    "vault_entries",
    "vault_put",
    "vault_value",
]
