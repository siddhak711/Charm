"""Layer 1: types. Data shapes only. No logic."""

from dataclasses import dataclass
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


class ErrorEvent(TypedDict):
    type: Literal["error"]
    message: str


Event = TextEvent | ToolEvent | ToolResultEvent | ErrorEvent


@dataclass(frozen=True)
class Settings:
    model: str
    system_prompt: str
    host: str
    port: int
    has_api_key: bool


__all__ = ["ChatRequest", "ErrorEvent", "Event", "Settings", "TextEvent", "ToolEvent", "ToolResultEvent"]
