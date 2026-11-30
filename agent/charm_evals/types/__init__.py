"""Layer 1: types. Data shapes only. No logic."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TypedDict


class EvalError(Exception):
    """A problem the person running the evals must fix: bad suite, bad run id, missing key."""


@dataclass(frozen=True)
class Check:
    type: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Case:
    id: str
    turns: tuple[str, ...]
    checks: tuple[Check, ...]
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Suite:
    name: str
    sha256: str
    cases: tuple[Case, ...]


class Step(TypedDict, total=False):
    """One thing the agent did inside a turn, in order: a run of text, or a tool call."""

    kind: Literal["text", "tool"]
    text: str
    id: str
    name: str
    input: str
    output: str | None


class Turn(TypedDict):
    user: str
    steps: list[Step]


class CheckResult(TypedDict):
    type: str
    passed: bool
    detail: str


# pass and fail are verdicts on the agent. error means the trial could not be scored
# (API failure, timeout, judge failure) and is kept out of the score.
Status = Literal["pass", "fail", "error"]


class Trial(TypedDict):
    case_id: str
    trial: int
    status: Status
    checks: list[CheckResult]
    turns: list[Turn]
    error: str | None
    seconds: float
    usage: dict[str, dict[str, Any]]


class Manifest(TypedDict):
    run_id: str
    label: str
    suite: str
    suite_sha256: str
    case_ids: list[str]
    trials: int
    concurrency: int
    timeout: float
    retries: int
    started_at: str
    judge_model: str
    backend: dict[str, Any]


class CaseSummary(TypedDict):
    case_id: str
    passed: int
    failed: int
    errors: int
    rate: float | None


class Summary(TypedDict):
    score: float | None
    ci95: tuple[float, float] | None
    cases_scored: int
    passed: int
    failed: int
    errors: int
    missing: int
    input_tokens: int
    output_tokens: int
    mean_seconds: float | None
    cases: list[CaseSummary]


class CaseDelta(TypedDict):
    case_id: str
    a: float
    b: float


class Comparison(TypedDict):
    shared: int
    only_a: list[str]
    only_b: list[str]
    score_a: float | None
    score_b: float | None
    delta: float | None
    ci95: tuple[float, float] | None
    verdict: str
    changed: list[CaseDelta]


Target = Callable[[str, str], AsyncIterator[dict[str, Any]]]
"""(thread_id, user message) -> the agent's event stream for that turn."""

Judge = Callable[[str, str], Awaitable[tuple[bool, str]]]
"""(rubric, transcript) -> (passed, reasoning)."""

Meter = Callable[[], AbstractContextManager[Callable[[], dict[str, dict[str, Any]]]]]
"""Context manager that counts tokens used inside it. Yields a reader: model name -> counts."""


@dataclass(frozen=True)
class Backend:
    """The system under test plus the things needed to score it. Tests swap in fakes."""

    target: Target
    judge: Judge
    meter: Meter
    info: dict[str, Any]


@dataclass(frozen=True)
class RunOptions:
    suite: str
    trials: int = 1
    concurrency: int = 4
    timeout: float = 300.0
    retries: int = 1
    max_consecutive_errors: int = 5
    label: str = ""
    case_ids: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    resume: str | None = None


@dataclass(frozen=True)
class EvalSettings:
    suites_dir: Path
    runs_dir: Path
    judge_model: str


__all__ = [
    "Backend",
    "Case",
    "CaseDelta",
    "CaseSummary",
    "Check",
    "CheckResult",
    "Comparison",
    "EvalError",
    "EvalSettings",
    "Judge",
    "Manifest",
    "Meter",
    "RunOptions",
    "Status",
    "Step",
    "Suite",
    "Summary",
    "Target",
    "Trial",
    "Turn",
]
