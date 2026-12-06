"""Layer 1: types. Data shapes only. No logic."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict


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
class Recorded:
    """One tool call from a recorded conversation: what was asked and what came back."""

    name: str
    input: dict[str, Any]
    output: str


@dataclass(frozen=True)
class Replay:
    """What a task needs to be a replay of a recorded conversation rather than a made-up one.
    A suite line with a "replay" object is a scenario: discover writes these from real traces."""

    trace_id: str = ""
    harness_version: str = ""  # The harness the conversation ran on when it was recorded.
    # Who the user is and what they wanted. Set: a director plays the user, reacting to what the
    # agent does, with the recorded turns as its guide. Empty: the recorded turns play as written.
    persona: str = ""
    cassette: tuple[Recorded, ...] = ()  # Account tool calls answer from these first.
    memory: tuple[tuple[str, str], ...] = ()  # The agent's memory files when the conversation began.
    # User turns a director may add after the recorded ones. Rebuilt scenarios use 0: the checks
    # grade the reply to the turn where the problem happened, so the replay ends there.
    extra_turns: int = 3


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
    # The pretend date and time of each turn, ISO with offset, one per turn. Empty: no pretend
    # clock, the agent sees the real time. A task set in the past or future needs this, or
    # "today" and "tomorrow" mean something different on every run.
    times: tuple[str, ...] = ()
    timezone: str = "America/New_York"
    replay: Replay | None = None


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
    error: str | None
    seconds: float
    seconds_to_first_text: float | None
    usage: Usage  # The agent's tokens, subagents included.
    judge_usage: Usage  # The judge's tokens for grading this trial.
    web_searches: int  # Billed per search, on top of tokens.
    earlier_attempts: list[Attempt]
    played: NotRequired[int]  # Replay only: tool answers taken from the recording.
    made_up: NotRequired[int]  # Replay only: tool answers the stand-in model wrote.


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

Clock = Callable[[str | None], None]
"""Sets the time the agent's own clock reports (ISO with offset). None puts the real time back."""

Meter = Callable[[], AbstractContextManager[Callable[[], Usage]]]
"""Context manager that counts tokens used inside it. Yields a reader: model name -> counts."""

Stage = Callable[[str, Replay | None], Awaitable[None]]
"""(thread_id, replay) -> the recorded world in place for that conversation: its tool answers
and memory. Called after seed, with None for a task that is not a replay."""


@dataclass(frozen=True)
class Director:
    """Plays the user in a replay. say(persona, recorded turns, transcript so far) -> the user's
    next message, or None when the user would be done. decide(persona, transcript so far, the
    request) -> "approve" or "reject" for one request the agent paused to ask about."""

    say: Callable[[str, tuple[str, ...], str], Awaitable[str | None]]
    decide: Callable[[str, str, "Step"], Awaitable[str]]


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
    prepare: Callable[[], Awaitable[None]] | None = None  # Run once before the first trial; may fill in info.
    max_concurrency: int | None = None  # Most trials the backend can keep apart at once. None: no limit.
    stage: Stage | None = None  # None: the backend cannot replay recorded conversations.
    director: Director | None = None  # None: recorded turns always play as written.
    answers: Callable[[], tuple[int, int]] | None = None  # (played, made up) tool answers of the trial just run.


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
    scenarios_dir: Path  # Scenario files from discover: suites whose tasks carry a "replay".
    replays_dir: Path  # One folder per replay or reproduce, holding its suite and report.
    harness_dir: Path  # The versioned harness the agent runs. The agent reads the same folder.
    memory_dir: Path  # The agent's live memory files.
    director_dir: Path  # The director's versions, exams, lessons and certificate.json (the exam's verdict).


@dataclass(frozen=True)
class HarnessPatch:
    """A proposed change to the harness, from propose. Paths are relative to a version folder
    (prompt.md, tools/<group>.md, skills/<name>/SKILL.md, approvals.json) or start with memory/ for a
    file in the agent's memory. A None write deletes the file."""

    id: str
    base_version: str  # The version the change was written against. Promote refuses any other.
    writes: tuple[tuple[str, str | None], ...]
    # Memory paths the change read or writes -> their sha256 when it was written, None if absent.
    memory_base: tuple[tuple[str, str | None], ...] = ()
    rationale: str = ""
    origin: tuple[str, ...] = ()  # Scenario ids the change is meant to fix.


@dataclass(frozen=True)
class GateRules:
    """When a replayed change may be promoted. Rates are pass shares over scored trials."""

    trials: int = 5  # Per scenario per arm.
    recheck_trials: int = 10  # Added to both arms for a scenario that looks like a regression.
    reproduced_at_most: float = 0.4  # The origin must fail on the current harness: 2 of 5 or fewer.
    fixed_at_least: float = 0.8  # And pass on the candidate: 4 of 5 or more.
    tolerance: float = 0.2  # A scenario may drop this much below the current harness, no more.
    max_error_share: float = 0.1  # More errored trials than this: no verdict.
    max_token_ratio: float = 1.25  # Candidate tokens per trial over the current harness's.
    max_scenarios: int = 40  # Neighbours sampled on top of the origin and ratchet scenarios.


Arm = Literal["baseline", "candidate"]


class Rates(TypedDict):
    passed: int
    scored: int
    errors: int


class ScenarioResult(TypedDict):
    task_id: str
    role: Literal["origin", "ratchet", "neighbour"]
    baseline: Rates
    candidate: Rates
    verdict: Literal["fixed", "not_fixed", "not_reproduced", "kept", "regressed", "unclear"]
    rechecked: bool


Reproduction = Literal["confirmed", "false_alarm", "unverified", "flaky"]
"""What reproduce concluded about one scenario. confirmed: it fails on the active harness.
false_alarm: it never fails, and the director is certified, so the replay is trustworthy.
unverified: it never fails, but the director is not certified, so that proves little.
flaky: it fails sometimes."""

Ask = Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any]]]
"""(system, user, JSON schema) -> the model's answer as an object that follows the schema."""


@dataclass(frozen=True)
class TraceView:
    """A recorded live conversation, read for rebuild. Everything is index-aligned by turn."""

    turns: tuple[Turn, ...]
    at: tuple[str, ...]  # When each turn's user message arrived, as the trace wrote it (UTC).
    sessions: tuple[dict[str, Any], ...]  # The session record in effect at the start of each turn.
    calls: tuple[Recorded, ...]  # Every tool call that has a result, in order.
    call_turns: tuple[int, ...]  # The turn each call was made in, aligned with calls.
    reports: tuple[tuple[str, str], ...]  # (problem, wanted) of each user report.


Decision = Literal["promote", "reject", "held", "inconclusive", "recheck"]


class GateDecision(TypedDict):
    decision: Decision
    reasons: list[str]
    recheck: list[str]  # Scenarios to run again on both arms before deciding. Only with "recheck".
    scenarios: list[ScenarioResult]


from .director import *  # noqa: E402,F403
from .director import __all__ as _director  # noqa: E402

__all__ = [
    *_director,
    "Ask",
    "Reproduction",
    "Stage",
    "ScenarioResult",
    "TraceView",
    "Replay",
    "Recorded",
    "Rates",
    "HarnessPatch",
    "GateRules",
    "GateDecision",
    "Director",
    "Decision",
    "Arm",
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
