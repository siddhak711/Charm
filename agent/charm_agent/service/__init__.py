"""Layer 5: service. What the agent is: its model, tools, and instructions. Imports: providers."""

from deepagents import create_deep_agent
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


__all__ = [
    "ChatRequest",
    "ErrorEvent",
    "Event",
    "Settings",
    "TextEvent",
    "ToolEvent",
    "ToolResultEvent",
    "build_agent",
    "settings",
]
