"""Layer 5: service. What the agent is: its model, tools, files, and rules. Imports: providers."""

from typing import Any

from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from ..providers import (
    BROWSER_NEEDS_APPROVAL,
    CALENDAR_NEEDS_APPROVAL,
    DRIVE_NEEDS_APPROVAL,
    GMAIL_NEEDS_APPROVAL,
    LINKEDIN_NEEDS_APPROVAL,
    Preferences,
    WRITE_TOOLS,
    WEB_SEARCH,
    RedactSecrets,
    NoteUnlinked,
    StampTurns,
    SecretNew,
    ChatRequest,
    Decision,
    Event,
    ResumeRequest,
    IssueReport,
    SecretEntry,
    SecretFill,
    Settings,
    browser_available,
    browser_fill_tool,
    browser_sign_in,
    browser_tools,
    build_model,
    calendar_available,
    calendar_connect_url,
    calendar_connected,
    calendar_tools,
    checkpointer,
    close_browser,
    contained,
    document_tools,
    drive_available,
    drive_connect_url,
    drive_connected,
    drive_tools,
    files_dir,
    folder_file,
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
    read_preferences,
    search_tools,
    settings,
    write_preferences,
    web_tools,
    vault_delete,
    vault_entries,
)
from .bypass import asks_anyway
from .harness import BUILT_IN_NEEDS_APPROVAL, DEEPAGENTS_TOOLS, approval_rules, harness_parts, tool_prompt, version_changes
from .session import harness_view as _harness_view, note_tools, session_record
from .messages import MESSAGES_TOOLS, messages_available
from .tools import NEEDS_APPROVAL, TOOLS
from .vault import SECRET_TOOL, VaultError, check_request, fill_value, save_secret, secret_for_site

REJECTED = "The user rejected this action. Do not retry it unless asked."


VAULT_PROMPT = (
    " When a task needs a password or API key that is not already in the vault (list_secrets shows what is),"
    " call request_secret right away: it opens a secure popup and pauses for the user by itself, so never ask"
    " whether to. The same goes when the user mentions an account or key they want you to use. Never ask for a"
    " secret in chat, and never ask for card numbers. You never see saved values. In a tool result, \"[vault secret: name]\" means a saved value was hidden from"
    " you: the file, page, or output itself still holds the real secret. Say so, and never claim it"
    " holds only a placeholder."
)
CONNECT_PROMPT = (
    " Be proactive about access. A user message may end with \"[Accounts not linked yet: ...]\": if the task"
    " needs one of those, call ask_to_connect for it right away (it puts a Connect button in the chat), say so"
    " in one line, then do whatever parts you can without it. Do not run its tools and do not quietly use a"
    " weaker source instead. The same goes for any tool that fails because an account is not linked or a site"
    " needs a sign-in: never report the task as done, say what is missing and how to fix it, and for a missing"
    " account call ask_to_connect. When a task would"
    " clearly go better with an account the user has not linked, suggest connecting it. For a website sign-in,"
    " start it yourself (the vault, request_secret, or Open browser) rather than asking whether to."
)
MEMORY_PROMPT = (
    " /memory/ holds your durable notes about the user: their people, preferences, and facts about their"
    " workspace. Before acting, list it and read the notes that bear on the task. When you learn something"
    " lasting, add it to a note there (short, one topic per file, plain text or Markdown) or fix one that is"
    " out of date. Keep it to things worth knowing next month. Never store passwords, keys, or other secrets."
)
TIME_PROMPT = (
    " Each message from the user starts with their local date and time in square brackets, like"
    " [Sat Dec 5, 2026, 10:10 PM ET]. Take today's date from the newest one. Today, tomorrow, and every other"
    " relative date or time mean the user's local calendar, never UTC. current_time gives the same clock to the"
    " second, with its UTC offset."
)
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
MESSAGES_PROMPT = (
    " You also have Messages tools for the user's iMessage and SMS history on this Mac: list conversations,"
    " read one, and search what was said. They only read, never send, and need no approval. Find a person's"
    " chat with messages_chats before reading it. If a Messages tool reports it cannot read Messages, pass on"
    " what it says about Full Disk Access."
)
WEB_PROMPT = (
    " To read a web page whose address you know, use fetch_url: it returns the page's text and links, costs"
    " little, and needs no approval."
)
DOCUMENTS_PROMPT = (
    " For documents in the files folder: read_pdf reads a PDF, write_pdf turns a Markdown or HTML file you wrote"
    " into a PDF, and make_chart draws a line or bar chart to put in one."
)
BROWSER_PROMPT = (
    " You also have a browser for live websites: open a page, read it, click, type, choose from a dropdown, attach a"
    " file from the files folder, go back, wait, and take a screenshot. A page comes back as text, and each control"
    " has a number in square brackets, which is what the browser tools take. The browser costs far more than"
    " fetch_url: use it only to act on a page, or for a page that needs a sign-in or JavaScript. Reading, filling"
    " in forms and adding to a cart need no approval. A control marked FINAL completes something for real (pay,"
    " place an order, submit, send, delete, accept), and browser_click refuses it. For that, call"
    " browser_confirm_action directly with the control's number, its exact label and a plain description of what"
    " will happen. It pauses for the user's approval automatically, so do not ask first. Never enter a password or"
    " payment details the user has not given you. At a sign-in page, the page text ends with a note on what the"
    " vault holds for that site: follow it. Sign in with browser_fill_secret, never browser_type, and when nothing"
    " is saved, call request_secret for that exact site without asking first. Only when the site then wants"
    " something the vault cannot give (a code sent to a phone, a sign-in through another company), tell the user"
    " to click Open browser and finish there."
)


def _tool_name(tool: Any) -> str:
    return tool.get("name", "") if isinstance(tool, dict) else getattr(tool, "name", None) or tool.__name__


def build_agent(extra_tools: list[Any] = ()) -> CompiledStateGraph:
    approval = NEEDS_APPROVAL | BUILT_IN_NEEDS_APPROVAL
    # Each tool group's prompt is the built-in one unless the harness version in use rewrites it.
    prompt = (
        settings.system_prompt
        + tool_prompt("time", TIME_PROMPT)
        + tool_prompt("connect", CONNECT_PROMPT)
        + tool_prompt("vault", VAULT_PROMPT)
        + tool_prompt("web", WEB_PROMPT)
        + tool_prompt("documents", DOCUMENTS_PROMPT)
        + MEMORY_PROMPT
    )
    if any(tool.name in LINKEDIN_NEEDS_APPROVAL for tool in extra_tools):
        approval |= LINKEDIN_NEEDS_APPROVAL
        prompt += tool_prompt("linkedin", LINKEDIN_PROMPT)
    if gmail_available():
        approval |= GMAIL_NEEDS_APPROVAL
        prompt += tool_prompt("gmail", GMAIL_PROMPT)
    if any(tool.name in DRIVE_NEEDS_APPROVAL for tool in extra_tools):
        approval |= DRIVE_NEEDS_APPROVAL
        prompt += tool_prompt("drive", DRIVE_PROMPT)
    if any(tool.name in CALENDAR_NEEDS_APPROVAL for tool in extra_tools):
        approval |= CALENDAR_NEEDS_APPROVAL
        prompt += tool_prompt("calendar", CALENDAR_PROMPT)
    if any(tool.name.startswith("GRANOLA_MCP_") for tool in extra_tools):
        prompt += tool_prompt("granola", GRANOLA_PROMPT)
    if any(tool.name.startswith("messages_") for tool in extra_tools):
        prompt += tool_prompt("messages", MESSAGES_PROMPT)
    if any(tool.name in BROWSER_NEEDS_APPROVAL for tool in extra_tools):
        approval |= BROWSER_NEEDS_APPROVAL
        prompt += tool_prompt("browser", BROWSER_PROMPT)
        # Signing in from the vault. fill_value holds the rule: the entry's own site, or nothing.
        extra_tools = [*extra_tools, browser_fill_tool(fill_value)]
    # The harness version's skills, mounted read-only beside the files folder.
    parts = harness_parts(FilesystemBackend(root_dir=files_dir(), virtual_mode=True))
    tools = [*TOOLS, *web_tools(), *document_tools(), *search_tools(), *extra_tools]
    # The harness version may add tools to the approval set, or take some out that are not locked.
    approval = approval_rules(approval, {_tool_name(tool) for tool in tools})
    note_tools(tools, approval, prompt)
    return create_deep_agent(
        model=build_model(),
        tools=tools,
        system_prompt=prompt,
        # virtual_mode confines every path to the folder: no "..", no absolute paths outside it.
        backend=parts.backend,
        skills=parts.skills or None,
        permissions=parts.permissions or None,
        interrupt_on={name: True for name in approval},
        # Whatever a tool returns, a saved secret is blanked out before the model reads it.
        # Every user message starts with the user's local time, so relative dates land on the right day.
        middleware=[RedactSecrets(), StampTurns(), NoteUnlinked()],
        checkpointer=checkpointer,
    )


def harness_view() -> dict[str, Any]:
    """The agent as built now, for the Harness tab."""
    return _harness_view({**version_changes(), "built_in": sorted(DEEPAGENTS_TOOLS)})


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
    "Preferences",
    "asks_anyway",
    "read_preferences",
    "write_preferences",
    "MESSAGES_TOOLS",
    "messages_available",
    "folder_file",
    "WRITE_TOOLS",
    "contained",
    "ChatRequest",
    "Decision",
    "Event",
    "ResumeRequest",
    "IssueReport",
    "SECRET_TOOL",
    "SecretEntry",
    "SecretFill",
    "SecretNew",
    "Settings",
    "browser_available",
    "browser_sign_in",
    "browser_tools",
    "build_agent",
    "calendar_available",
    "calendar_connect_url",
    "calendar_connected",
    "calendar_tools",
    "close_browser",
    "drive_available",
    "drive_connect_url",
    "drive_connected",
    "drive_tools",
    "VaultError",
    "check_request",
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
    "harness_view",
    "session_record",
    "save_secret",
    "fill_value",
    "secret_for_site",
    "settings",
    "vault_delete",
    "vault_entries",
]
