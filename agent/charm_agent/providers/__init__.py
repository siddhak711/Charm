"""Layer 4: providers. The outside world: the model backend and hosted tools. Imports: repo."""

from typing import Any

from langchain.chat_models import init_chat_model
from langchain.chat_models.base import BaseChatModel

from ..repo import ChatRequest, Decision, Event, ResumeRequest, Settings, checkpointer, files_dir, settings
from .calendar import (
    CALENDAR_NEEDS_APPROVAL,
    calendar_available,
    calendar_connect_url,
    calendar_connected,
    calendar_tools,
)
from .drive import DRIVE_NEEDS_APPROVAL, drive_available, drive_connect_url, drive_connected, drive_tools
from .gmail import GMAIL_NEEDS_APPROVAL, gmail_available, gmail_connect_url, gmail_connected, gmail_tools
from .linkedin import LINKEDIN_NEEDS_APPROVAL, linkedin_available, linkedin_sign_in, linkedin_signed_in, open_linkedin

# Runs on Anthropic's servers. No extra key. The basic variant on purpose: the
# 20260209 variant brings hosted code execution with it, which lets the agent
# run arbitrary commands in Anthropic's sandbox.
WEB_SEARCH: dict[str, Any] = {"type": "web_search_20250305", "name": "web_search", "max_uses": 5}


def build_model() -> BaseChatModel:
    return init_chat_model(settings.model)


__all__ = [
    "CALENDAR_NEEDS_APPROVAL",
    "DRIVE_NEEDS_APPROVAL",
    "GMAIL_NEEDS_APPROVAL",
    "LINKEDIN_NEEDS_APPROVAL",
    "WEB_SEARCH",
    "ChatRequest",
    "Decision",
    "Event",
    "ResumeRequest",
    "Settings",
    "build_model",
    "checkpointer",
    "calendar_available",
    "calendar_connect_url",
    "calendar_connected",
    "calendar_tools",
    "drive_available",
    "drive_connect_url",
    "drive_connected",
    "drive_tools",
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
]
