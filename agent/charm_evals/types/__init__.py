"""Layer 1: types. Data shapes only. No logic."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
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
    # Gated scoring, used by suites that separate "did it succeed" from "how good was it":
    # a gate must pass for the trial to pass; points are partial credit and never decide a pass.
    gate: bool = False
    points: float | None = None
    name: str = ""  # A short label for reports ("label" in the suite file). Defaults to the check type.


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
    # A pretend mailbox and calendar for this task. With either set, the agent's mail and
    # calendar tools answer from them, not from an account, and every trial starts the same.
    mail: tuple[dict[str, Any], ...] = ()
    calendar: tuple[dict[str, Any], ...] = ()
    approvals: Literal["approve", "reject"] = "approve"  # The answer when the agent asks leave to act.
    turn_approvals: tuple[str, ...] = ()  # The answer during each turn, when turns differ. Empty: approvals for all.
    title: str = ""
    threshold: float | None = None  # None: every check must pass. Else: weighted score needed.
    reference: Reference | None = None
    # The pretend date and time of each turn, ISO with offset, one per turn. Empty: no pretend
    # clock, the agent sees the real time. A task set in the past or future needs this, or
    # "today" and "tomorrow" mean something different on every run.
    times: tuple[str, ...] = ()
    timezone: str = "America/New_York"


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
    # What the agent did to the task's pretend mailbox and calendar. Empty when the task has none.
    world: dict[str, Any] = field(default_factory=dict)


class Step(TypedDict, total=False):
    """One thing that happened inside a turn, in order: a run of text, a tool call, or the
    agent pausing to ask leave for a tool call (with the answer the harness gave)."""

    kind: Literal["text", "tool", "approval"]
    decision: str
    declined: bool  # A tool call the user refused when asked. It never ran.
    text: str
    id: str
    name: str
    input: str
    output: str | None


class Turn(TypedDict):
    user: str
    steps: list[Step]


class _CheckResult(TypedDict):
    type: str
    passed: bool
    detail: str
    weight: float
    required: bool


class CheckResult(_CheckResult, total=False):
    """The extra fields are set on gated tasks."""

    name: str
    gate: bool
    points: float | None
    earned: float | None  # Points won. None when the check was skipped or the judge could not decide.
    # partial: a judged item met its middle anchor. unknown: the judge could not decide; left out
    # of the points. skipped: not graded because a gate had already failed.
    status: Literal["pass", "partial", "fail", "unknown", "skipped"]
    evidence: list[str]  # What the judge quoted from the transcript.


# pass and fail are verdicts on the agent. error means the trial could not be scored
# (API failure, judge failure) and is kept out of the score. A trial that runs out of
# time is a fail: an agent that never finishes did not do the task.
Status = Literal["pass", "fail", "error"]

Usage = dict[str, dict[str, Any]]
"""Model name -> token counts, as the model library reports them."""


class Attempt(TypedDict):
    """An earlier try at a trial that errored and was redone. Kept because it was paid for."""

    error: str | None
    seconds: float
    usage: Usage
    judge_usage: Usage
    web_searches: int


class Trial(TypedDict):
    task_id: str
    trial: int
    status: Status
    score: float | None  # Weighted share of checks passed: partial credit. None if unscored.
    checks: list[CheckResult]
    turns: list[Turn]
    files: dict[str, str]
    world: dict[str, Any]
    error: str | None
    seconds: float
    seconds_to_first_text: float | None
    usage: Usage  # The agent's tokens, subagents included.
    judge_usage: Usage  # The judge's tokens for grading this trial.
    web_searches: int  # Billed per search, on top of tokens.
    earlier_attempts: list[Attempt]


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
    task_info: dict[str, dict[str, Any]]  # task id -> title and tags, so reports need no suite file.


class TaskSummary(TypedDict):
    task_id: str
    passed: int
    failed: int
    errors: int
    rate: float | None
    credit: float | None


class Tokens(TypedDict):
    """Token counts split the way they are billed."""

    input: int  # Read at full price.
    cache_read: int
    cache_write: int
    output: int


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
    input_tokens: int  # The agent's, cached ones included, over every attempt.
    output_tokens: int
    agent_tokens: Tokens  # Every attempt counts, retried ones too: all of it was billed.
    judge_tokens: Tokens
    web_searches: int
    retried_attempts: int
    cost_usd: float | None  # At list prices. None when a model used has no known price.
    agent_cost_usd: float | None
    judge_cost_usd: float | None
    search_cost_usd: float
    unpriced_models: list[str]
    total_seconds: float  # Time spent in trials, retried attempts included.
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

Verdict = Literal["pass", "partial", "fail", "unknown"]

Judge = Callable[[str, str], Awaitable[tuple[Any, ...]]]
"""(rubric, transcript) -> (verdict, reasoning) or (verdict, reasoning, quotes).
unknown: the transcript cannot settle it. partial: only a judged item with a middle anchor uses it.
quotes: the parts of the transcript the verdict rests on, word for word."""

Seed = Callable[[str, dict[str, str]], Awaitable[None]]
"""(thread_id, files) -> a clean files folder for that conversation, holding exactly these files.
Called before every trial, with no files if the task has none."""

Outcome = Callable[[str], Awaitable[dict[str, str]]]
"""thread_id -> that conversation's files folder now, path -> text."""

Resume = Callable[[str, list[str]], AsyncIterator[dict[str, Any]]]
"""(thread_id, decisions) -> the rest of a turn that paused for approval. One decision,
approve or reject, per pending request, in order."""

Clock = Callable[[str | None], None]
"""Sets the time the agent's own clock reports (ISO with offset). None puts the real time back."""

Meter = Callable[[], AbstractContextManager[Callable[[], Usage]]]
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
    clock: Clock | None = None  # None: the backend has no clock to set.
    # Give the trial its pretend mailbox and calendar ({"mail", "calendar", "now", "timezone"}),
    # or None to take them away. And read back what the agent did to them.
    environment: Callable[[dict[str, Any] | None], None] | None = None
    snapshot: Callable[[], dict[str, Any]] | None = None
    prepare: Callable[[], Awaitable[None]] | None = None  # Run once before the first trial; may fill in info.
    max_concurrency: int | None = None  # Most trials the backend can keep apart at once. None: no limit.


@dataclass(frozen=True)
class RunOptions:
    suite: str
    trials: int = 1
    concurrency: int = 4
    timeout: float = 600.0
    retries: int = 1
    max_consecutive_errors: int = 5
    label: str = ""
    task_ids: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    resume: str | None = None


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write: float  # Kept 5 minutes, the default.
    cache_write_1h: float


@dataclass(frozen=True)
class EvalSettings:
    suites_dir: Path
    runs_dir: Path


__all__ = [
    "Attempt",
    "Backend",
    "Task",
    "TaskDelta",
    "TaskSummary",
    "Check",
    "Clock",
    "CheckResult",
    "Comparison",
    "EvalError",
    "Evidence",
    "EvalSettings",
    "Judge",
    "Manifest",
    "Meter",
    "Outcome",
    "Price",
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
    "Tokens",
    "Trial",
    "Turn",
    "Usage",
    "Verdict",
]
