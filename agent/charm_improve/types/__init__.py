"""Layer 1: types. Data shapes for the self-improvement loop. No logic. Imports: nothing."""

from dataclasses import dataclass
from pathlib import Path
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


class Issue(TypedDict):
    """A problem with one cause, seen in one or more traces."""

    id: str
    title: str
    problem: str
    why_it_matters: str
    evidence: list[Evidence]
    count: int  # How many traces show it.
    first_seen: str
    last_seen: str


class Model(Protocol):
    """The model the loop thinks with. Faked in tests."""

    def json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]: ...

    def text(self, system: str, user: str) -> str: ...


@dataclass(frozen=True)
class ImproveSettings:
    traces_dir: Path | None  # Live chats, written by the agent's runtime. None: logging is off.
    eval_runs_dir: Path  # Eval runs, written by charm_evals.
    out_dir: Path  # issues.json, reviewed.json, proposals/.
    harness_dir: Path  # The agent's source: what a proposal changes.


class ImproveError(Exception):
    """A problem to show the user as one line, not a traceback."""


__all__ = ["Evidence", "Finding", "ImproveError", "ImproveSettings", "Issue", "Model", "Step", "Trace", "Turn"]
