"""Scores and comparisons.

The unit is the case, not the trial. Repeated trials of one case are not independent
samples of the agent's skill, so a case's score is its pass rate over its scored trials,
a run's score is the mean of its case scores, and intervals come from resampling cases.
"""

import random

from ..providers import CaseSummary, Comparison, Summary, Trial

_RESAMPLES = 4000


def interval(values: list[float]) -> tuple[float, float] | None:
    """95% bootstrap interval for the mean. None below 2 values: one case says nothing about spread."""
    if len(values) < 2:
        return None
    rng = random.Random(0)  # Fixed seed: the same results always print the same interval.
    count = len(values)
    means = sorted(sum(rng.choices(values, k=count)) / count for _ in range(_RESAMPLES))
    return means[int(0.025 * _RESAMPLES)], means[int(0.975 * _RESAMPLES) - 1]


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def summarize(trials: list[Trial], case_ids: list[str], trials_per_case: int) -> Summary:
    cases: list[CaseSummary] = []
    for case_id in case_ids:
        mine = [t for t in trials if t["case_id"] == case_id]
        passed = sum(t["status"] == "pass" for t in mine)
        failed = sum(t["status"] == "fail" for t in mine)
        rate = passed / (passed + failed) if passed + failed else None
        cases.append({"case_id": case_id, "passed": passed, "failed": failed, "errors": len(mine) - passed - failed, "rate": rate})
    rates = [c["rate"] for c in cases if c["rate"] is not None]
    known = [t for t in trials if t["case_id"] in set(case_ids)]
    usage = [counts for t in known for counts in t["usage"].values()]
    return {
        "score": _mean(rates),
        "ci95": interval(rates),
        "cases_scored": len(rates),
        "passed": sum(c["passed"] for c in cases),
        "failed": sum(c["failed"] for c in cases),
        "errors": sum(c["errors"] for c in cases),
        "missing": len(case_ids) * trials_per_case - len(known),
        "input_tokens": sum(int(u.get("input_tokens", 0)) for u in usage),
        "output_tokens": sum(int(u.get("output_tokens", 0)) for u in usage),
        "mean_seconds": _mean([t["seconds"] for t in known if t["status"] != "error"]),
        "cases": cases,
    }


def compare(a: Summary, b: Summary) -> Comparison:
    """B minus A over the cases both runs scored, paired case by case."""
    rate_a = {c["case_id"]: c["rate"] for c in a["cases"] if c["rate"] is not None}
    rate_b = {c["case_id"]: c["rate"] for c in b["cases"] if c["rate"] is not None}
    shared = [case_id for case_id in rate_a if case_id in rate_b]
    deltas = [rate_b[c] - rate_a[c] for c in shared]
    ci = interval(deltas)
    if ci is None:
        verdict = "too few shared cases to compare"
    elif ci[0] > 0:
        verdict = "B is better"
    elif ci[1] < 0:
        verdict = "B is worse"
    else:
        verdict = "no detectable difference"
    return {
        "shared": len(shared),
        "only_a": [c for c in rate_a if c not in rate_b],
        "only_b": [c for c in rate_b if c not in rate_a],
        "score_a": _mean([rate_a[c] for c in shared]),
        "score_b": _mean([rate_b[c] for c in shared]),
        "delta": _mean(deltas),
        "ci95": ci,
        "verdict": verdict,
        "changed": [{"case_id": c, "a": rate_a[c], "b": rate_b[c]} for c in shared if rate_a[c] != rate_b[c]],
    }
