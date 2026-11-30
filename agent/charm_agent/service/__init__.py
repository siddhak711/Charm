"""Layer 5: service. What the agent is: its model, tools, files, and rules. Imports: providers."""

from typing import Any

from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from ..providers import (
    GMAIL_NEEDS_APPROVAL,
    LINKEDIN_NEEDS_APPROVAL,
    WEB_SEARCH,
    RedactSecrets,
    SecretNew,
    ChatRequest,
    Decision,
    Event,
    ResumeRequest,
    SecretEntry,
    SecretFill,
    Settings,
    build_model,
    checkpointer,
    files_dir,
    gmail_available,
    gmail_connect_url,
    gmail_connected,
    gmail_tools,
    linkedin_available,
    linkedin_sign_in,
    linkedin_signed_in,
    open_linkedin,
    settings,
    vault_delete,
    vault_entries,
)
from .tools import NEEDS_APPROVAL, TOOLS
from .vault import SECRET_TOOL, VaultError, check_request, save_secret, secret_for_site

REJECTED = "The user rejected this action. Do not retry it unless asked."
# Built-in deepagents tools that also wait for the user.
BUILT_IN_NEEDS_APPROVAL = {"delete"}


VAULT_PROMPT = (
    " When a task needs a password or API key, call request_secret: it opens a secure form and pauses"
    " for the user by itself. Never ask for a secret in chat, and never ask for card numbers. You never"
    " see saved values."
)
LINKEDIN_PROMPT = " You also have LinkedIn tools."
GMAIL_PROMPT = (
    " You also have Gmail tools: search, read, draft, and send. Sending pauses for the user's approval"
    " automatically, so call the send tool directly rather than asking first. If a Gmail tool reports"
    " no connected account, tell the user to click Connect Gmail."
)


def build_agent(extra_tools: list[Any] = ()) -> CompiledStateGraph:
    approval = NEEDS_APPROVAL | BUILT_IN_NEEDS_APPROVAL
    prompt = settings.system_prompt + VAULT_PROMPT
    if any(tool.name in LINKEDIN_NEEDS_APPROVAL for tool in extra_tools):
        approval |= LINKEDIN_NEEDS_APPROVAL
        prompt += LINKEDIN_PROMPT
    if gmail_available():
        approval |= GMAIL_NEEDS_APPROVAL
        prompt += GMAIL_PROMPT
    return create_deep_agent(
        model=build_model(),
        tools=[*TOOLS, WEB_SEARCH, *extra_tools],
        system_prompt=prompt,
        # virtual_mode confines every path to the folder: no "..", no absolute paths outside it.
        backend=FilesystemBackend(root_dir=files_dir(), virtual_mode=True),
        interrupt_on={name: True for name in approval},
        # Whatever a tool returns, a saved secret is blanked out before the model reads it.
        middleware=[RedactSecrets()],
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
    "SECRET_TOOL",
    "SecretEntry",
    "SecretFill",
    "SecretNew",
    "Settings",
    "VaultError",
    "build_agent",
    "check_request",
    "gmail_available",
    "gmail_connect_url",
    "gmail_connected",
    "gmail_tools",
    "linkedin_available",
    "linkedin_sign_in",
    "linkedin_signed_in",
    "open_linkedin",
    "resume_input",
    "save_secret",
    "secret_for_site",
    "settings",
    "vault_delete",
    "vault_entries",
]
