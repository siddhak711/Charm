"""Layer 1: types. Data shapes for the self-improvement loop. No logic. Imports: nothing."""

from dataclasses import dataclass
from pathlib import Path
from collections.abc import Callable
from typing import Any, Literal, Protocol, TypedDict


class Step(TypedDict, total=False):
    """One thing the agent did inside a turn, in order."""

    kind: Literal["text", "tool", "approval", "error", "report"]
    text: str
    id: str
    name: str
    input: str
    output: str | None
    decision: str  # For an approval: what the user answered, "" if never answered.
    problem: str  # For a report: what the user said went wrong.
    wanted: str  # For a report: what the user wanted instead, "" if not said.


class Turn(TypedDict):
    user: str
    steps: list[Step]


class Trace(TypedDict):
    """One conversation, live or from an eval trial, in one shape.

    version changes when the trace grows (a live chat that went on), so its new turns are read.
    For a live trace it is how many bytes of the log were read."""

    id: str  # "live:<thread>" or "eval:<run>:<task>:<trial>"
    source: Literal["live", "eval"]
    version: str
    turns: list[Turn]
    new_from: int  # Index of the first turn not reviewed before. Earlier turns are context only.
    notes: list[str]  # Extra facts: an eval trial's status and its failed checks.


class Evidence(TypedDict):
    trace_id: str
    quote: str  # What in the trace shows the problem, quoted or closely paraphrased.


class Finding(TypedDict):
    """One problem seen in one trace, before findings are grouped into issues."""

    title: str
    problem: str
    why_it_matters: str
    evidence: list[Evidence]


IssueStatus = Literal["new", "rebuilt", "confirmed", "false_alarm", "unverified", "flaky", "proposing", "next_level", "promoted", "held", "needs_you", "unreplayable"]


class Scenario(TypedDict):
    id: str
    verdict: str  # What reproduce said: confirmed, flaky, false_alarm, unverified. "" before it ran.


class Attempt(TypedDict, total=False):
    """One proposed change and what the gate said about it."""

    change: str  # Path of the change file.
    report: str  # Path of the saved gate report. Missing if the change never reached the gate.
    decision: str  # promote, held, reject, or invalid (it never passed validation).
    errors: list[str]  # For invalid: what validation objected to.


class _IssueBase(TypedDict):
    id: str
    title: str
    problem: str
    why_it_matters: str
    evidence: list[Evidence]
    count: int  # How many traces show it.
    first_seen: str
    last_seen: str


class Issue(_IssueBase, total=False):
    """A problem with one cause, seen in one or more traces. The fields below the line are the
    loop's own state: an issues file from before they existed still loads, as status "new"."""

    status: IssueStatus
    scenarios: list[Scenario]  # The current level's.
    attempts: list[Attempt]  # The current level's.
    cost: dict[str, Any]  # {"usd": spend that was priced, "unpriced": steps with no price}.
    note: str  # Why it is in this status, for a person.
    level: int  # Which step of the user's task the loop is on, from 1. Missing: 1.
    levels: list["Level"]  # Earlier levels, each fixed by a promoted change, oldest first.
    task_check: bool  # A level's fix went live; whether the whole task now gets done is not settled yet.


class Level(TypedDict):
    """A level the loop finished: its scenarios, how many changes it took, and the version that fixed it."""

    level: int
    scenarios: list[str]
    attempts: int
    version: str


class Proposal(TypedDict):
    change: Path  # The change file the evals CLI replays.
    markdown: Path  # The same change, for a person to read.
    attempt: int
    errors: list[str]  # What validation still objected to. Empty: fit to replay.


# Runs the evals command line with these arguments: (exit code, stdout, stderr). Faked in tests.
Evals = Callable[[list[str]], tuple[int, str, str]]


class Model(Protocol):
    """The model the loop thinks with. Faked in tests."""

    def json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]: ...

    def text(self, system: str, user: str) -> str: ...


@dataclass(frozen=True)
class ImproveSettings:
    traces_dir: Path | None  # Live chats, written by the agent's runtime. None: logging is off.
    eval_runs_dir: Path  # Eval runs, written by charm_evals.
    out_dir: Path  # issues.json, reviewed.json, proposals/.
    harness_dir: Path  # The agent's source, shown to the model with a proposal.
    agent_dir: Path  # Where the evals command line runs from.
    harness_store: Path  # The versioned harness the evals CLI promotes into (CHARM_HARNESS_DIR).
    memory_dir: Path  # The agent's memory files (CHARM_MEMORY_DIR).
    scenarios_dir: Path  # Where the evals command line writes replay scenarios (CHARM_EVAL_SCENARIOS_DIR).


class ImproveError(Exception):
    """A problem to show the user as one line, not a traceback."""


__all__ = [
    "Attempt",
    "Evals",
    "Evidence",
    "Finding",
    "ImproveError",
    "ImproveSettings",
    "Issue",
    "IssueStatus",
    "Level",
    "Model",
    "Proposal",
    "Scenario",
    "Step",
    "Trace",
    "Turn",
]
