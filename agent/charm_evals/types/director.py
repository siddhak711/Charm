"""Data shapes of the director: its versions, the labeled corpus, and the exam. No logic."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

Judged = Literal["yes", "no", "unknown"]
MissKind = Literal["contradicted_recording", "unlike_person", "missing_info"]
MISS_KINDS: tuple[str, ...] = ("contradicted_recording", "unlike_person", "missing_info")


class Lesson(TypedDict):
    text: str  # One line: "the real person did X, the director did Y".
    trace_id: str  # The learn-set chat it came from.


@dataclass(frozen=True)
class DirectorVersion:
    """What the director reads. user and world are the instructions of its two parts."""

    version: str
    user: str
    world: str
    lessons: tuple[Lesson, ...] = ()


@dataclass(frozen=True)
class Trace:
    """One recorded conversation (trace format version 2) with its label."""

    trace_id: str
    session: dict[str, Any]
    turns: tuple[Any, ...]  # Turn dicts: {"user": ..., "steps": [...]}; tool steps carry "args".
    label: Literal["right", "wrong"]
    note: str = ""


@dataclass(frozen=True)
class Corpus:
    learn: tuple[Trace, ...]
    exam: tuple[Trace, ...]
    skipped: int = 0  # Traces left out: version 1 (no session record) or unreadable.


class Finding(TypedDict):
    """One miss: where the director differed from what really happened."""

    trace_id: str
    part: str  # world | user | end_to_end
    kind: str  # A MissKind.
    lesson: str
    real: str
    got: str


class PartScore(TypedDict):
    n: int  # Traces that count.
    items: int  # Judged answers behind them.
    yes: int
    no: int
    unknown: int
    score: float | None
    ci95: tuple[float, float] | None
    target: float | None
    met: bool
    per_trace: dict[str, float]


@dataclass(frozen=True)
class ExamModels:
    """Every model call an exam makes. Tests swap in fakes.

    world(version, cassette, given, name, args) -> the tool's output, made up.
    user(version, pool, earlier user messages, conversation) -> the user's next message or None.
    judge_world(cassette text, name, args, real, got), judge_user(conversation, real, got) -> yes/no/unknown.
    judge_replay(transcript, note) -> right/wrong/unknown.
    classify(part, context, real, got) -> (kind, one-line lesson) for a miss.
    propose(world instructions, misses) -> new world instructions.
    spend() -> (stand-in usage, judge usage), as model name -> counts."""

    world: Callable[[DirectorVersion, tuple[Any, ...], list[tuple[str, dict[str, Any], str]], str, dict[str, Any]], Awaitable[str]]
    user: Callable[[DirectorVersion, tuple[Trace, ...], tuple[str, ...], str], Awaitable[str | None]]
    judge_world: Callable[[str, str, dict[str, Any], str, str], Awaitable[Judged]]
    judge_user: Callable[[str, str, str], Awaitable[Judged]]
    judge_replay: Callable[[str, str], Awaitable[str]]
    classify: Callable[[str, str, str, str], Awaitable[tuple[str, str]]]
    propose: Callable[[str, list[Finding]], Awaitable[str]]
    spend: Callable[[], tuple[dict[str, Any], dict[str, Any]]]
    stand_in_model: str = ""
    judge_model: str = ""


__all__ = [
    "MISS_KINDS",
    "Corpus",
    "DirectorVersion",
    "ExamModels",
    "Finding",
    "Judged",
    "Lesson",
    "MissKind",
    "PartScore",
    "Trace",
]
