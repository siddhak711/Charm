"""Layer 5: service. What the agent is: its model, tools, and instructions. Imports: providers."""

from typing import Any

from deepagents import create_deep_agent
from deepagents.backends.utils import create_file_data, file_data_to_string
from langgraph.graph.state import CompiledStateGraph

from ..providers import (
    ChatRequest,
    ErrorEvent,
    Event,
    Settings,
    TextEvent,
    ToolEvent,
    ToolResultEvent,
    build_model,
    checkpointer,
    settings,
)
from .tools import TOOLS


def build_agent() -> CompiledStateGraph:
    # deepagents adds its own tools: an in-memory file system and subagents.
    # The default file system is virtual. It does not touch the real disk.
    return create_deep_agent(
        model=build_model(),
        tools=TOOLS,
        system_prompt=settings.system_prompt,
        checkpointer=checkpointer,
    )


def files_to_state(files: dict[str, str]) -> dict[str, Any]:
    """Plain path -> text, as a state update for the agent's virtual file system."""
    return {"files": {path: create_file_data(text) for path, text in files.items()}}


def files_from_state(values: dict[str, Any]) -> dict[str, str]:
    """The agent's virtual file system as plain path -> text."""
    return {path: file_data_to_string(data) for path, data in (values.get("files") or {}).items()}


__all__ = [
    "ChatRequest",
    "ErrorEvent",
    "Event",
    "Settings",
    "TextEvent",
    "ToolEvent",
    "ToolResultEvent",
    "build_agent",
    "files_from_state",
    "files_to_state",
    "settings",
]
