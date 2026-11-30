"""Layer 3: repo. Stored data: each conversation thread's saved state. Imports: config."""

from langgraph.checkpoint.memory import InMemorySaver

from ..config import ChatRequest, ErrorEvent, Event, Settings, TextEvent, ToolEvent, ToolResultEvent, settings

# Threads live in memory and are lost when the server restarts.
checkpointer = InMemorySaver()

__all__ = [
    "ChatRequest",
    "ErrorEvent",
    "Event",
    "Settings",
    "TextEvent",
    "ToolEvent",
    "ToolResultEvent",
    "checkpointer",
    "settings",
]
