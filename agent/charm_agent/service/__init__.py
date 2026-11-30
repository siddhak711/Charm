"""Layer 5: service. What the agent is: its model, tools, files, and rules. Imports: providers."""

from typing import Any

from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from ..providers import (
    LINKEDIN_NEEDS_APPROVAL,
    WEB_SEARCH,
    ChatRequest,
    Decision,
    Event,
    ResumeRequest,
    Settings,
    build_model,
    checkpointer,
    files_dir,
    open_linkedin,
    settings,
)
from .tools import NEEDS_APPROVAL, TOOLS

REJECTED = "The user rejected this action. Do not retry it unless asked."
# Built-in deepagents tools that also wait for the user.
BUILT_IN_NEEDS_APPROVAL = {"delete"}


LINKEDIN_PROMPT = " You also have LinkedIn tools."


def build_agent(extra_tools: list[Any] = ()) -> CompiledStateGraph:
    approval = NEEDS_APPROVAL | BUILT_IN_NEEDS_APPROVAL
    prompt = settings.system_prompt
    if settings.linkedin:
        approval |= LINKEDIN_NEEDS_APPROVAL
        prompt += LINKEDIN_PROMPT
    return create_deep_agent(
        model=build_model(),
        tools=[*TOOLS, WEB_SEARCH, *extra_tools],
        system_prompt=prompt,
        # virtual_mode confines every path to the folder: no "..", no absolute paths outside it.
        backend=FilesystemBackend(root_dir=files_dir(), virtual_mode=True),
        interrupt_on={name: True for name in approval},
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
    "open_linkedin",
    "resume_input",
    "settings",
]
