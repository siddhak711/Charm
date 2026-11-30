"""Layer 5: service. What the agent is: its model, tools, files, and rules. Imports: providers."""

from typing import Any

from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from ..providers import (
    CALENDAR_NEEDS_APPROVAL,
    DRIVE_NEEDS_APPROVAL,
    GMAIL_NEEDS_APPROVAL,
    LINKEDIN_NEEDS_APPROVAL,
    CONTAINED,
    WEB_SEARCH,
    WRITE_TOOLS,
    ChatRequest,
    Decision,
    Event,
    ResumeRequest,
    Settings,
    build_model,
    calendar_available,
    calendar_connect_url,
    calendar_connected,
    calendar_tools,
    checkpointer,
    contained,
    drive_available,
    drive_connect_url,
    drive_connected,
    drive_tools,
    files_dir,
    gmail_available,
    gmail_connect_url,
    gmail_connected,
    gmail_tools,
    granola_available,
    granola_connect_url,
    granola_connected,
    granola_tools,
    linkedin_available,
    linkedin_sign_in,
    linkedin_signed_in,
    open_linkedin,
    settings,
)
from .tools import NEEDS_APPROVAL, TOOLS

REJECTED = "The user rejected this action. Do not retry it unless asked."
# Built-in deepagents tools that also wait for the user.
BUILT_IN_NEEDS_APPROVAL = {"delete"}


LINKEDIN_PROMPT = " You also have LinkedIn tools."
GMAIL_PROMPT = (
    " You also have Gmail tools: search, read, draft, and send. Sending pauses for the user's approval"
    " automatically, so call the send tool directly rather than asking first. If a Gmail tool reports"
    " no connected account, tell the user to click Connect Gmail."
)
DRIVE_PROMPT = (
    " You also have Google Drive tools: find files and list folders, read file contents, read a Google Doc as"
    " text, and create files and folders. Trashing a file pauses for the user's approval automatically, so call"
    " it directly rather than asking first. If a Drive tool reports no connected account, tell the user to"
    " click Connect Drive."
)
CALENDAR_PROMPT = (
    " You also have Google Calendar tools: find events and free time, and create, edit, and delete events."
    " For the user's own event with no guests, quick add needs no approval. Creating an event with guests,"
    " editing, accepting or declining an invite, and deleting each pause for the user's approval automatically,"
    " so call them directly rather than asking first. If a Calendar tool reports no connected account, tell the"
    " user to click Connect Calendar."
)


GRANOLA_PROMPT = (
    " You also have Granola tools for the user's meeting and class notes: list, search, and read notes and"
    " transcripts. If a Granola tool reports no connected account, tell the user to click Connect Granola."
)


def build_agent(extra_tools: list[Any] = ()) -> CompiledStateGraph:
    approval = NEEDS_APPROVAL | BUILT_IN_NEEDS_APPROVAL
    prompt = settings.system_prompt
    if any(tool.name in LINKEDIN_NEEDS_APPROVAL for tool in extra_tools):
        approval |= LINKEDIN_NEEDS_APPROVAL
        prompt += LINKEDIN_PROMPT
    if any(tool.name in GMAIL_NEEDS_APPROVAL for tool in extra_tools):
        approval |= GMAIL_NEEDS_APPROVAL
        prompt += GMAIL_PROMPT
    if any(tool.name in DRIVE_NEEDS_APPROVAL for tool in extra_tools):
        approval |= DRIVE_NEEDS_APPROVAL
        prompt += DRIVE_PROMPT
    if any(tool.name in CALENDAR_NEEDS_APPROVAL for tool in extra_tools):
        approval |= CALENDAR_NEEDS_APPROVAL
        prompt += CALENDAR_PROMPT
    if any(tool.name.startswith("GRANOLA_MCP_") for tool in extra_tools):
        prompt += GRANOLA_PROMPT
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
    "CONTAINED",
    "WRITE_TOOLS",
    "contained",
    "ChatRequest",
    "Decision",
    "Event",
    "ResumeRequest",
    "Settings",
    "build_agent",
    "calendar_available",
    "calendar_connect_url",
    "calendar_connected",
    "calendar_tools",
    "drive_available",
    "drive_connect_url",
    "drive_connected",
    "drive_tools",
    "gmail_available",
    "gmail_connect_url",
    "gmail_connected",
    "gmail_tools",
    "granola_available",
    "granola_connect_url",
    "granola_connected",
    "granola_tools",
    "linkedin_available",
    "linkedin_sign_in",
    "linkedin_signed_in",
    "open_linkedin",
    "resume_input",
    "settings",
]
