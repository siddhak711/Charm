"""Layer 1: types. Data shapes only. No logic."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TypedDict

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1)


class TextEvent(TypedDict):
    type: Literal["text"]
    text: str


class ToolEvent(TypedDict):
    type: Literal["tool"]
    id: str
    name: str
    input: str


class ToolResultEvent(TypedDict):
    type: Literal["tool_result"]
    id: str
    output: str


class ApprovalEvent(TypedDict):
    type: Literal["approval"]
    id: str
    name: str
    input: str


class ErrorEvent(TypedDict):
    type: Literal["error"]
    message: str


Event = TextEvent | ToolEvent | ToolResultEvent | ApprovalEvent | ErrorEvent

Decision = Literal["approve", "reject"]


class ResumeRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=200)
    decisions: list[Decision] = Field(min_length=1)


@dataclass(frozen=True)
class Settings:
    model: str
    system_prompt: str
    files_dir: Path
    host: str
    port: int
    has_api_key: bool
    user_id: str
    composio_api_key: str = field(default="", repr=False)
    # The environment variable that holds the key for the configured model.
    api_key_name: str = "ANTHROPIC_API_KEY"
    openrouter_api_key: str = field(default="", repr=False)
    # A small OpenRouter model that runs web searches for models with no search of their own.
    search_model: str = "openai/gpt-5-nano"
    # Where the agent's browser keeps its sign-ins.
    browser_profile: Path = Path("~/.charm/browser-profile")
    # "" for Playwright's own Chromium, a channel name such as "chrome", or the path of a browser binary.
    browser: str = ""
    browser_visible: bool = False


__all__ = [
    "ApprovalEvent",
    "ChatRequest",
    "Decision",
    "ErrorEvent",
    "Event",
    "ResumeRequest",
    "Settings",
    "TextEvent",
    "ToolEvent",
    "ToolResultEvent",
]
