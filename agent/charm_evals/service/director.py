"""The director exam's rules: what is asked, how an answer is scored, when a director is
certified and when a new version is kept. No model calls here. Imports: providers.

The exam grades the director on real chats. A chat is cut at its halfway turn. The world part
sees the first half and answers the tool calls of the second; the user part sees the real
chat up to each user message of the second half and writes that message. A judge compares
each answer with what really happened. A blank director (the world answers "no data", the user
says "ok") is graded the same way: if the real director cannot beat it, the exam cannot tell
directors apart and certifies nothing.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from collections.abc import Iterable
from typing import Any

from ..providers import PartScore, Recorded, Trace, Turn, calls_of
from .checks import transcript
from .stats import _spend, interval, wilson

UNVERIFIED_ABOVE = 0.30  # A replay trial with a larger share of made-up tool answers is unverified.
TARGETS = {"world": 0.90, "user": 0.80, "end_to_end": 0.80}
MIN_TRACES = 30  # Fewer exam traces than this and the scores are noise.
LESSON_CAP = 12
SAME_GAIN_MIN = 5  # Traces that all gained the same amount: no spread to measure, but a clear sign.


def made_up_share(trial: Any) -> float | None:
    played, made_up = trial.get("played"), trial.get("made_up")
    if played is None or made_up is None or played + made_up == 0:
        return None
    return made_up / (played + made_up)


def is_unverified(trial: Any) -> bool:
    share = made_up_share(trial)
    return share is not None and share > UNVERIFIED_ABOVE


def usable(trace: Trace) -> bool:
    """The exam needs a first half to show and a second half to grade."""
    return len(trace.turns) >= 2


def half(trace: Trace) -> int:
    return len(trace.turns) // 2


def world_questions(trace: Trace) -> tuple[tuple[Recorded, ...], list[Recorded]]:
    """(the first half's tool calls, the second half's calls the first half cannot answer).
    A second-half call identical to a first-half one would be played back, not made up."""
    cassette = calls_of(trace.turns[: half(trace)])
    seen = {(c.name, repr(sorted(c.input.items()))) for c in cassette}
    asked = [c for c in calls_of(trace.turns[half(trace) :]) if (c.name, repr(sorted(c.input.items()))) not in seen]
    return cassette, asked


@dataclass(frozen=True)
class UserQuestion:
    earlier: tuple[str, ...]  # The user's messages so far.
    conversation: str  # The real chat so far.
    real: str  # The message the director must write.


def user_questions(trace: Trace) -> list[UserQuestion]:
    turns: list[Turn] = list(trace.turns)
    return [UserQuestion(tuple(t["user"] for t in turns[:j]), transcript(turns[:j]), turns[j]["user"]) for j in range(half(trace), len(turns))]


def cassette_text(calls: tuple[Recorded, ...]) -> str:
    return "\n".join(f"{c.name}({c.input}) -> {c.output}" for c in calls) or "(nothing)"


def _score(per_trace: dict[str, float], yes: int, no: int, unknown: int, target: float | None) -> PartScore:
    rates = list(per_trace.values())
    score = sum(rates) / len(rates) if rates else None
    # Every trace at the same rate has no spread: fall back to the answer count, as run reports do.
    ci = interval(rates) or wilson(yes, yes + no)
    return {"n": len(rates), "items": yes + no, "yes": yes, "no": no, "unknown": unknown, "score": score, "ci95": ci, "target": target, "met": score is not None and target is not None and score >= target, "per_trace": per_trace}


def part_score(rows: list[tuple[str, str]], target: float | None = None) -> PartScore:
    """rows: (trace id, yes/no/unknown). The unit is the trace: its share of yes among decided answers."""
    by: dict[str, list[str]] = {}
    for trace_id, judged in rows:
        by.setdefault(trace_id, []).append(judged)
    per_trace = {t: v.count("yes") / (v.count("yes") + v.count("no")) for t, v in by.items() if v.count("yes") + v.count("no")}
    yes, no = sum(j == "yes" for _, j in rows), sum(j == "no" for _, j in rows)
    return _score(per_trace, yes, no, len(rows) - yes - no, target)


def agreement_score(rows: list[tuple[str, str, str]], target: float | None = None, only: str | None = None) -> PartScore:
    """rows: (trace id, label, the judge's verdict on one replay). A replay agrees when the
    verdict equals the label. only="wrong" scores the wrong-labeled traces alone."""
    return part_score([(t, "yes" if v == label else "no" if v in ("right", "wrong") else "unknown") for t, label, v in rows if only in (None, label)], target)


def always_wrong(rows: list[tuple[str, str, str]]) -> PartScore:
    """The control for end-to-end: a classifier that calls every replay wrong."""
    return agreement_score([(t, label, "wrong") for t, label, _ in rows])


def clears(real: PartScore, control: PartScore) -> bool:
    """The real director's interval lies wholly above the control's."""
    return bool(real["ci95"] and control["ci95"] and real["ci95"][0] > control["ci95"][1])


def exam_verdict(parts: dict[str, PartScore], controls: dict[str, PartScore], exam_traces: int, min_traces: int = MIN_TRACES) -> dict[str, Any]:
    """passed needs every part in TARGETS (end to end included) present, met and clear of its
    control, on at least min_traces exam traces."""
    missing = [p for p in TARGETS if p not in parts]
    unmet = [p for p, s in parts.items() if not s["met"]]
    unclear = [p for p in parts if p not in controls or not clears(parts[p], controls[p])]
    few = exam_traces < min_traces
    warnings = [f"only {exam_traces} exam traces (fewer than {min_traces}): scores are noise, so nothing is certified"] if few else []
    if missing:
        warnings.append(f"{', '.join(missing)} not run (end to end needs --end-to-end): a director is certified only when every part is graded")
    if unclear:
        warnings.append("exam cannot tell directors apart")
    return {"passed": not missing and not few and bool(parts) and not unmet and not unclear, "unmet": unmet, "cannot_tell": unclear, "missing": missing, "warnings": warnings}


def exam_hash(traces: Iterable[Trace]) -> str:
    """Fingerprint of an exam set: its trace ids and their labels."""
    return hashlib.sha256("\n".join(sorted(f"{t.trace_id}\t{t.label}" for t in traces)).encode()).hexdigest()


def certificate(version: str, model: str, judge: str, exam_id: str, exam_traces: int, traces_hash: str, passed: bool) -> dict[str, Any]:
    return {
        "director_version": version,
        "model": model,
        "judge_model": judge,
        "exam_id": exam_id,
        "exam_traces": exam_traces,
        "exam_hash": traces_hash,
        "passed": passed,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def certificate_status(
    cert: dict[str, Any] | None, version: str, model: str, judge: str, exam_set: tuple[int, str], exams: list[dict[str, Any]]
) -> tuple[bool, str]:
    """(valid, why). The certificate holds only for the director version, stand-in model and judge
    model it was earned on, on the same exam set (count, then ids and labels), and only while the
    exam it names is still on file and shows every part graded and met. exam_set: (traces, hash)."""
    if cert is None:
        return False, "no exam has certified a director"
    if not cert.get("passed"):
        return False, f"the last exam of {cert.get('director_version')} did not pass"
    if cert.get("director_version") != version:
        return False, f"certificate is for {cert.get('director_version')}; the active director is {version}"
    if cert.get("model") != model:
        return False, f"certificate is for stand-in model {cert.get('model')}; now {model}"
    if cert.get("judge_model") != judge:
        return False, f"certificate is for judge model {cert.get('judge_model')}; now {judge}"
    report = next((e for e in exams if e.get("id") == cert.get("exam_id")), None)
    if report is None or not report.get("passed"):
        return False, f"the exam it names ({cert.get('exam_id')}) is not on file as passed"
    ungraded = [p for p in TARGETS if p not in report.get("parts", {}) or not report["parts"][p].get("met")]
    if ungraded:
        return False, f"the exam {cert.get('exam_id')} did not grade and meet every part ({', '.join(ungraded)})"
    if cert.get("exam_traces") != exam_set[0]:
        return False, f"certified on {cert.get('exam_traces')} exam traces; the exam set now has {exam_set[0]}"
    if cert.get("exam_hash") != exam_set[1]:
        return False, "the exam set's traces or labels changed since the exam"
    return True, f"{version} on {model}, exam {cert['exam_id']}"


def usage_delta(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """What was spent between two snapshots of a model-usage record (model -> counts, nested counts too)."""
    out: dict[str, Any] = {}
    for key, value in after.items():
        was = before.get(key, 0 if not isinstance(value, dict) else {})
        if isinstance(value, dict):
            out[key] = usage_delta(was if isinstance(was, dict) else {}, value)
        elif isinstance(value, (int, float)):
            out[key] = value - (was if isinstance(was, (int, float)) else 0)
        else:
            out[key] = value
    return out


def paired(a: PartScore, b: PartScore) -> dict[str, Any]:
    """B minus A over the traces both scored."""
    shared = [t for t in a["per_trace"] if t in b["per_trace"]]
    deltas = [b["per_trace"][t] - a["per_trace"][t] for t in shared]
    return {"n": len(shared), "delta": sum(deltas) / len(deltas) if deltas else None, "ci95": interval(deltas, -1.0, 1.0)}


def keep(active: dict[str, PartScore], candidate: dict[str, PartScore]) -> tuple[bool, list[str]]:
    """Keep a candidate only if some part rises beyond noise and no part falls."""
    reasons: list[str] = []
    rose = False
    for part in active:
        if part not in candidate:
            continue
        change = paired(active[part], candidate[part])
        delta, ci = change["delta"], change["ci95"]
        if delta is None:
            reasons.append(f"{part}: nothing to compare")
        elif delta < 0:
            reasons.append(f"{part} dropped ({100 * delta:+.1f} points)")
        elif (ci and ci[0] > 0) or (ci is None and delta > 0 and change["n"] >= SAME_GAIN_MIN):
            rose = True
            reasons.append(f"{part} rose {100 * delta:+.1f} points, beyond noise")
        else:
            reasons.append(f"{part} moved {100 * delta:+.1f} points, within noise")
    dropped = any("dropped" in r for r in reasons)
    if not rose:
        reasons.append("no part rose beyond noise")
    return rose and not dropped, reasons


def merge_lessons(old: tuple[Any, ...], new: list[dict[str, str]], cap: int = LESSON_CAP) -> tuple[dict[str, str], ...]:
    """A flat list, newest last, without repeats, cut to the newest cap."""
    merged: dict[str, dict[str, str]] = {}
    for lesson in [*old, *new]:
        text = lesson["text"].strip()
        if text:
            merged.pop(text.lower(), None)
            merged[text.lower()] = {"text": text, "trace_id": lesson.get("trace_id", "")}
    return tuple(list(merged.values())[-cap:])


def cost(stand_in_usage: dict[str, Any], judge_usage: dict[str, Any], replays: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """What an exam spent: stand-in and judge model calls (usage during the exam only) plus the
    end-to-end replay runs, each given as its run summary's {"cost_usd", "unpriced_models"}."""
    _, stand_in, unpriced_a = _spend([stand_in_usage])
    _, judge, unpriced_b = _spend([judge_usage])
    replays = replays or []
    unpriced = sorted({*unpriced_a, *unpriced_b, *(m for r in replays for m in r.get("unpriced_models", []))})
    replay_unknown = any(r.get("cost_usd") is None for r in replays)
    replay = sum(r["cost_usd"] or 0.0 for r in replays)
    return {
        "stand_in_usd": None if unpriced_a else stand_in,
        "judge_usd": None if unpriced_b else judge,
        "replay_usd": None if replay_unknown else replay,
        "total_usd": None if unpriced or replay_unknown else stand_in + judge + replay,
        "unpriced_models": unpriced,
    }


__all__ = [
    "LESSON_CAP",
    "MIN_TRACES",
    "TARGETS",
    "UNVERIFIED_ABOVE",
    "UserQuestion",
    "agreement_score",
    "always_wrong",
    "cassette_text",
    "certificate",
    "certificate_status",
    "clears",
    "cost",
    "exam_hash",
    "half",
    "is_unverified",
    "keep",
    "made_up_share",
    "merge_lessons",
    "paired",
    "part_score",
    "usable",
    "usage_delta",
    "user_questions",
    "exam_verdict",
    "world_questions",
]
