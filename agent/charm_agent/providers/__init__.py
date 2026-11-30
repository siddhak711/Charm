"""Layer 4: providers. The outside world: the model backend. Imports: repo."""

from langchain.chat_models import init_chat_model
from langchain.chat_models.base import BaseChatModel

from ..repo import (
    ChatRequest,
    ErrorEvent,
    Event,
    Settings,
    TextEvent,
    ToolEvent,
    ToolResultEvent,
    checkpointer,
    settings,
)


def build_model() -> BaseChatModel:
    return init_chat_model(settings.model)


__all__ = [
    "ChatRequest",
    "ErrorEvent",
    "Event",
    "Settings",
    "TextEvent",
    "ToolEvent",
    "ToolResultEvent",
    "build_model",
    "checkpointer",
    "settings",
]
