"""Layer 5: service. What the agent is: its model, tools, files, and rules. Imports: providers."""

from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from ..providers import (
    WEB_SEARCH,
    ChatRequest,
    Decision,
    Event,
    ResumeRequest,
    Settings,
    build_model,
    checkpointer,
    files_dir,
    settings,
)
from .tools import NEEDS_APPROVAL, TOOLS

REJECTED = "The user rejected this action. Do not retry it unless asked."
# Built-in deepagents tools that also wait for the user.
BUILT_IN_NEEDS_APPROVAL = {"delete"}


def build_agent() -> CompiledStateGraph:
    return create_deep_agent(
        model=build_model(),
        tools=[*TOOLS, WEB_SEARCH],
        system_prompt=settings.system_prompt,
        # virtual_mode confines every path to the folder: no "..", no absolute paths outside it.
        backend=FilesystemBackend(root_dir=files_dir(), virtual_mode=True),
        interrupt_on={name: True for name in NEEDS_APPROVAL | BUILT_IN_NEEDS_APPROVAL},
        checkpointer=checkpointer,
    )


def resume_input(decisions: list[Decision]) -> Command:
    """The graph input that answers pending approvals, one decision per request, in order."""
    return Command(
        resume={
            "decisions": [
                {"type": "approve"} if decision == "approve" else {"type": "reject", "message": REJECTED}
                for decision in decisions
            ]
        }
    )


__all__ = [
    "ChatRequest",
    "Decision",
    "Event",
    "ResumeRequest",
    "Settings",
    "build_agent",
    "resume_input",
    "settings",
]
