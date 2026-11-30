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
    weight: float = 1.0
    required: bool = False


@dataclass(frozen=True)
class Reference:
    """A known-good result for a task. It must pass the task's own code checks, which
    proves the task can be solved and the checks are wired up right."""

    answer: str = ""
    tool_calls: tuple[tuple[str, dict[str, Any]], ...] = ()
    files: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Task:
    id: str
    turns: tuple[str, ...]
    checks: tuple[Check, ...]
    tags: tuple[str, ...] = ()
    files: tuple[tuple[str, str], ...] = ()  # The agent's files folder before the first turn.
    approvals: Literal["approve", "reject"] = "approve"  # The answer when the agent asks leave to act.
    threshold: float | None = None  # None: every check must pass. Else: weighted score needed.
    reference: Reference | None = None


# capability: tasks the agent struggles with; a low score is expected and gives room to climb.
# regression: tasks the agent already handles; anything under 100% is a break.
SuiteKind = Literal["capability", "regression"]


@dataclass(frozen=True)
class Suite:
    name: str
    sha256: str
    tasks: tuple[Task, ...]
    kind: SuiteKind = "capability"
    description: str = ""


@dataclass(frozen=True)
class Evidence:
    """What a trial left behind. turns is the transcript; files is the outcome: the
    agent's file system after the last turn. Checks grade one or the other."""

    turns: list["Turn"]
    files: dict[str, str]


class Step(TypedDict, total=False):
    """One thing that happened inside a turn, in order: a run of text, a tool call, or the
    agent pausing to ask leave for a tool call (with the answer the harness gave)."""

    kind: Literal["text", "tool", "approval"]
    decision: str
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
    weight: float
    required: bool


# pass and fail are verdicts on the agent. error means the trial could not be scored
# (API failure, timeout, judge failure) and is kept out of the score.
Status = Literal["pass", "fail", "error"]


class Trial(TypedDict):
    task_id: str
    trial: int
    status: Status
    score: float | None  # Weighted share of checks passed: partial credit. None if unscored.
    checks: list[CheckResult]
    turns: list[Turn]
    files: dict[str, str]
    error: str | None
    seconds: float
    seconds_to_first_text: float | None
    usage: dict[str, dict[str, Any]]


class Manifest(TypedDict):
    run_id: str
    label: str
    suite: str
    suite_kind: str
    suite_sha256: str
    task_ids: list[str]
    trials: int
    concurrency: int
    timeout: float
    retries: int
    started_at: str
    judge_model: str
    backend: dict[str, Any]


class TaskSummary(TypedDict):
    task_id: str
    passed: int
    failed: int
    errors: int
    rate: float | None
    credit: float | None


class Summary(TypedDict):
    score: float | None  # Mean over tasks of the share of trials passed.
    ci95: tuple[float, float] | None
    ci_method: str  # "tasks": from the spread of task scores. "trials": Wilson on pooled trials.
    credit: float | None  # Mean over tasks of partial credit. Equals score when no check fails alone.
    k: int  # Trials per task, the k in the next two.
    pass_any_k: float | None  # pass@k: share of tasks expected to pass at least once in k trials.
    pass_all_k: float | None  # pass^k: share of tasks expected to pass all k trials.
    mean_tool_calls: float | None
    tasks_scored: int
    passed: int
    failed: int
    errors: int
    missing: int
    input_tokens: int
    output_tokens: int
    mean_seconds: float | None
    tasks: list[TaskSummary]


class TaskDelta(TypedDict):
    task_id: str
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
    changed: list[TaskDelta]


Target = Callable[[str, str], AsyncIterator[dict[str, Any]]]
"""(thread_id, user message) -> the agent's event stream for that turn."""

Verdict = Literal["pass", "fail", "unknown"]

Judge = Callable[[str, str], Awaitable[tuple[Verdict, str]]]
"""(rubric, transcript) -> (verdict, reasoning). unknown: the transcript cannot settle it."""

Seed = Callable[[str, dict[str, str]], Awaitable[None]]
"""(thread_id, files) -> a clean files folder for that conversation, holding exactly these files.
Called before every trial, with no files if the task has none."""

Outcome = Callable[[str], Awaitable[dict[str, str]]]
"""thread_id -> that conversation's files folder now, path -> text."""

Resume = Callable[[str, list[str]], AsyncIterator[dict[str, Any]]]
"""(thread_id, decisions) -> the rest of a turn that paused for approval. One decision,
approve or reject, per pending request, in order."""

Meter = Callable[[], AbstractContextManager[Callable[[], dict[str, dict[str, Any]]]]]
"""Context manager that counts tokens used inside it. Yields a reader: model name -> counts."""


@dataclass(frozen=True)
class Backend:
    """The system under test plus the things needed to score it. Tests swap in fakes."""

    target: Target
    resume: Resume
    seed: Seed
    outcome: Outcome
    judge: Judge
    meter: Meter
    info: dict[str, Any]
    max_concurrency: int | None = None  # Most trials the backend can keep apart at once. None: no limit.


@dataclass(frozen=True)
class RunOptions:
    suite: str
    trials: int = 1
    concurrency: int = 4
    timeout: float = 300.0
    retries: int = 1
    max_consecutive_errors: int = 5
    label: str = ""
    task_ids: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    resume: str | None = None


@dataclass(frozen=True)
class EvalSettings:
    suites_dir: Path
    runs_dir: Path


__all__ = [
    "Backend",
    "Task",
    "TaskDelta",
    "TaskSummary",
    "Check",
    "CheckResult",
    "Comparison",
    "EvalError",
    "Evidence",
    "EvalSettings",
    "Judge",
    "Manifest",
    "Meter",
    "Outcome",
    "Reference",
    "Resume",
    "RunOptions",
    "Seed",
    "Status",
    "Step",
    "Suite",
    "SuiteKind",
    "Summary",
    "Target",
    "Trial",
    "Turn",
    "Verdict",
]
