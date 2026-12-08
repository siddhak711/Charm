"""Layer 1: types. Data shapes only. No logic."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field


# The one conversation the person has with Charm, from the web page and by text alike.
MAIN_THREAD = "main"

# Where a message came from.
Source = Literal["web", "imessage"]


class ChatRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1)
    source: Source = "web"


class Say(BaseModel):
    """A message to the one conversation, as it arrives over HTTP."""

    message: str = Field(min_length=1)
    source: Source = "web"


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


class ApprovalEvent(TypedDict):
    type: Literal["approval"]
    id: str
    name: str
    input: str


class ErrorEvent(TypedDict, total=False):
    type: Literal["error"]
    message: str
    detail: str  # The chain of causes, with the address each one was calling.


SecretKind = Literal["password", "api_key", "other"]


class SecretRequestEvent(TypedDict):
    """An approval that is answered by typing a secret into the vault form, not by a click."""

    type: Literal["secret_request"]
    id: str
    name: str
    input: str
    token: str
    label: str
    kind: SecretKind
    domain: str


class SecretEntry(TypedDict):
    """What may be shown about a saved secret. Never the value."""

    id: str
    label: str
    kind: SecretKind
    domain: str
    username: str
    created_at: str


class SecretFill(BaseModel):
    token: str = Field(min_length=1, max_length=200)
    username: str = Field(default="", max_length=500)
    value: str = Field(min_length=1, max_length=10_000)


class SecretNew(BaseModel):
    """A secret the user adds from the vault list, without the agent asking."""

    label: str = Field(min_length=1, max_length=100)
    kind: str = Field(min_length=1, max_length=20)
    domain: str = Field(min_length=1, max_length=300)
    username: str = Field(default="", max_length=500)
    value: str = Field(min_length=1, max_length=10_000)


class SessionRecord(TypedDict):
    """The starting state of a conversation, written to its trace (version 2, see evals/TRACES.md)."""

    schema: Literal[2]
    harness_version: str | None
    model: str
    git_sha: str | None
    timezone: str
    started_local: str
    tools: list[str]
    memory: dict[str, str]


Event = TextEvent | ToolEvent | ToolResultEvent | ApprovalEvent | SecretRequestEvent | ErrorEvent


class UserEvent(TypedDict):
    """A turn that starts with something the person said."""

    type: Literal["user"]
    text: str
    source: Source


class ResumeEvent(TypedDict):
    """A turn that starts with the person's answers to the approvals that were waiting."""

    type: Literal["resume"]
    decisions: list[str]


class EndEvent(TypedDict):
    """A turn is over: finished, paused for approval, failed or stopped."""

    type: Literal["end"]


class RefusedEvent(TypedDict):
    """An answer that came too late: what it was for no longer waits. Nothing ran, and no turn began."""

    type: Literal["refused"]
    message: str


# What the gatekeeper decides for a note. ignore: drop it. remember: keep it where the agent can look it up,
# with no turn. act: a turn that handles it quietly. wake: a turn that tells the person.
Verdict = Literal["ignore", "remember", "act", "wake"]


class Note(BaseModel):
    """Something that happened, dropped into the inbox: a new email, a text to the person, a reminder coming due.
    `source` names what sent it ("gmail", "messages", "clock")."""

    source: str = Field(min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_-]*$")
    text: str = Field(min_length=1, max_length=20_000)
    sender: str = Field(default="", max_length=500)
    title: str = Field(default="", max_length=500)


class Triage(TypedDict):
    """The gatekeeper's decision on one note, kept with the note so its calls can be graded later.
    by: "rule" (no model), "jev", "haiku" (Jev unsure or unreachable), or "fallback" (no model answered)."""

    verdict: Verdict
    by: Literal["rule", "jev", "haiku", "fallback"]
    reason: str
    # What each model said: probabilities, and in shadow mode Haiku's verdict beside Jev's.
    detail: dict[str, Any]
    cost: float


class NoteEvent(TypedDict):
    """A turn that starts with a note from the inbox, not with something the person said."""

    type: Literal["note"]
    source: str
    sender: str
    title: str
    verdict: Verdict


# One line of the conversation's feed: every turn, from what started it to its end, and refused answers.
FeedEvent = UserEvent | NoteEvent | ResumeEvent | Event | EndEvent | RefusedEvent


class Waiting(TypedDict):
    """A call paused for the person: a plain approval, or a vault form only the web page can fill.
    `id` is the one its approval event carried, so an answer can say which call it is for."""

    id: str
    name: str
    input: str
    type: Literal["approval", "secret_request"]

Decision = Literal["approve", "reject"]


class IssueReport(BaseModel):
    """The user flagging a problem in a chat: what went wrong and what they wanted instead."""

    thread_id: str = Field(default=MAIN_THREAD, min_length=1, max_length=200)
    problem: str = Field(min_length=1, max_length=4000)
    wanted: str = Field(default="", max_length=4000)


class Preferences(BaseModel):
    """The user's switches. bypass: approvals answer themselves, except the ones that always ask."""

    bypass: bool = False


class ResumeRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=200)
    decisions: list[Decision] = Field(min_length=1)


class Answer(BaseModel):
    """The person's decisions on the approvals waiting in the one conversation, in order, with the id of
    each call they were shown. An answer meant for calls that are no longer the ones waiting is refused."""

    decisions: list[Decision] = Field(min_length=1)
    ids: list[str] = Field(min_length=1)


@dataclass(frozen=True)
class Settings:
    model: str
    # The instructions every harness version starts from. A version's prompt overlay goes after it.
    base_prompt: str
    files_dir: Path
    host: str
    port: int
    has_api_key: bool
    user_id: str
    vault_dir: Path
    composio_api_key: str = field(default="", repr=False)
    # The environment variable that holds the key for the configured model.
    api_key_name: str = "ANTHROPIC_API_KEY"
    openrouter_api_key: str = field(default="", repr=False)
    # A small OpenRouter model that runs web searches for models with no search of their own.
    search_model: str = "openai/gpt-5-nano"
    # Where the agent's browser keeps its sign-ins.
    browser_profile: Path = Path("~/.charm/browser-profile")
    # "" for Playwright's own Chromium, a channel name such as "chrome", or the path of a browser binary.
    browser: str = ""
    browser_visible: bool = False
    # Where each live conversation is logged for the self-improvement loop. None turns logging off.
    traces_dir: Path | None = None
    # Harness versions live in folders under harness_dir/versions. config.current_harness says which one runs.
    harness_dir: Path = Path("~/.charm/harness")
    # The agent's durable notes about the user, mounted at /memory/. Shared with charm_evals.
    memory_dir: Path = Path("~/.charm/memory")
    # The user's switches, such as bypass mode. Outside the files folder, so no agent tool reaches it.
    preferences_file: Path = Path("~/.charm/preferences.json")
    # Every conversation, saved so a restart picks up where it left off. One SQLite file.
    state_db: Path = Path("~/.charm/state.db")
    # Full older history and large tool results, mounted at /archive/. Outside the files folder.
    archive_dir: Path = Path("~/.charm/archive")
    # The one conversation as the person saw it, every turn's events, one JSON line each.
    feed_file: Path = Path("~/.charm/feed.jsonl")
    # Notes of things that happened, kept until the conversation has dealt with them. One SQLite file.
    inbox_db: Path = Path("~/.charm/inbox.db")
    # The gatekeeper: a decision model first, then a Haiku model for notes it is unsure about.
    gate_model: str = "typesafe/jev-1.14"
    gate_fallback_model: str = "anthropic/claude-haiku-5.5"
    # How sure the decision model must be of its verdict to be taken without asking Haiku.
    gate_sure: float = 0.8
    # Shadow mode: Haiku also judges every note the decision model was sure about, and both are kept, so
    # the two can be compared on real notes before the cheaper one is trusted alone.
    gate_shadow: bool = True
    # Watchers that post notes on their own: new mail and Brightspace. Off unless asked for, so tests and
    # evals never read a real mailbox.
    watch: bool = False
    # The private link to the person's Brightspace calendar feed (Calendar, Subscribe). Holds a token.
    brightspace_calendar: str = field(default="", repr=False)


__all__ = [
    "MAIN_THREAD",
    "Answer",
    "ApprovalEvent",
    "Note",
    "NoteEvent",
    "Triage",
    "Verdict",
    "ChatRequest",
    "EndEvent",
    "FeedEvent",
    "RefusedEvent",
    "ResumeEvent",
    "Say",
    "Source",
    "UserEvent",
    "Waiting",
    "IssueReport",
    "Decision",
    "ErrorEvent",
    "Event",
    "Preferences",
    "ResumeRequest",
    "SecretEntry",
    "SecretFill",
    "SecretKind",
    "SecretNew",
    "SecretRequestEvent",
    "SessionRecord",
    "Settings",
    "TextEvent",
    "ToolEvent",
    "ToolResultEvent",
]
