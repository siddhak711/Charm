"""Scores and comparisons.

The unit is the task, not the trial. Repeated trials of one task are not independent
samples of the agent's skill, so a task's score is its pass rate over its scored trials,
a run's score is the mean of its task scores, and its interval comes from the spread of
task scores (Miller, "Adding Error Bars to Evals", arXiv 2411.00640, sections 2.1 and 4.2).
"""

from math import comb, sqrt
from typing import Any

from ..providers import WEB_SEARCH_USD, Comparison, Summary, TaskSummary, Tokens, Trial, Usage, price_of

# Two-sided 95% Student t critical values for 1 to 30 degrees of freedom.
_T95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
        2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042]  # fmt: skip


def _t95(freedom: int) -> float:
    return _T95[freedom - 1] if freedom <= 30 else 1.96 + 2.5 / freedom  # Within 0.002 of the exact value.


def interval(values: list[float], low: float = 0.0, high: float = 1.0) -> tuple[float, float] | None:
    """95% interval for the mean: mean +/- t * standard error, kept inside [low, high].

    None below 2 values (one task says nothing about spread) and when every value is the
    same (the spread is zero, which would print a falsely exact interval).
    """
    count = len(values)
    if count < 2:
        return None
    mean = sum(values) / count
    error = sqrt(sum((v - mean) ** 2 for v in values) / (count - 1) / count)
    if error == 0:
        return None
    reach = _t95(count - 1) * error
    return max(low, mean - reach), min(high, mean + reach)


def wilson(passed: int, total: int) -> tuple[float, float] | None:
    """95% Wilson interval for a pass rate. Treats every trial as independent, so it is
    too narrow when trials of one task move together. Used only when tasks show no spread."""
    if total == 0:
        return None
    z = 1.96
    rate = passed / total
    middle = (rate + z * z / (2 * total)) / (1 + z * z / total)
    reach = z * sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return max(0.0, middle - reach), min(1.0, middle + reach)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def pass_any(passed: int, scored: int, k: int) -> float:
    """pass@k for one task: chance that k trials drawn from the scored ones hold at least one pass."""
    return 1 - comb(scored - passed, k) / comb(scored, k)


def pass_all(passed: int, scored: int, k: int) -> float:
    """pass^k for one task: chance that k trials drawn from the scored ones all pass."""
    return comb(passed, k) / comb(scored, k)


def _spend(usages: list[Usage]) -> tuple[Tokens, float, list[str]]:
    """Tokens split the way they are billed, their list price in dollars, and the models
    with no known price. The library's input count includes cached tokens; they are taken
    back out here because each kind has its own price."""
    tokens: Tokens = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0}
    dollars = 0.0
    unpriced: set[str] = set()
    for usage in usages:
        for model, counts in usage.items():
            detail = counts.get("input_token_details") or {}
            read = int(detail.get("cache_read") or 0)
            long_write = int(detail.get("ephemeral_1h_input_tokens") or 0)
            # The library reports writes either by lifetime or as one number, never both.
            short_write = int(detail.get("ephemeral_5m_input_tokens") or 0) + int(detail.get("cache_creation") or 0)
            fresh = max(0, int(counts.get("input_tokens") or 0) - read - short_write - long_write)
            output = int(counts.get("output_tokens") or 0)
            tokens["input"] += fresh
            tokens["cache_read"] += read
            tokens["cache_write"] += short_write + long_write
            tokens["output"] += output
            price = price_of(model)
            if price is None:
                unpriced.add(model)
                continue
            dollars += (
                fresh * price.input
                + read * price.cache_read
                + short_write * price.cache_write
                + long_write * price.cache_write_1h
                + output * price.output
            ) / 1_000_000
    return tokens, dollars, sorted(unpriced)


def summarize(trials: list[Trial], task_ids: list[str], trials_per_task: int) -> Summary:
    tasks: list[TaskSummary] = []
    k = trials_per_task
    any_k: list[float] = []
    all_k: list[float] = []
    for task_id in task_ids:
        mine = [t for t in trials if t["task_id"] == task_id]
        passed = sum(t["status"] == "pass" for t in mine)
        failed = sum(t["status"] == "fail" for t in mine)
        scored = passed + failed
        credit = _mean([t["score"] for t in mine if t["status"] != "error" and t.get("score") is not None])
        tasks.append(
            {
                "task_id": task_id,
                "passed": passed,
                "failed": failed,
                "errors": len(mine) - scored,
                "rate": passed / scored if scored else None,
                "credit": credit,
            }
        )
        if scored >= k:  # Only tasks with all k trials scored can speak to "k in a row".
            any_k.append(pass_any(passed, scored, k))
            all_k.append(pass_all(passed, scored, k))
    rates = [c["rate"] for c in tasks if c["rate"] is not None]
    known = [t for t in trials if t["task_id"] in set(task_ids)]
    done = [t for t in known if t["status"] != "error"]
    # Everything billed counts: the kept attempt of each trial and the ones redone before it.
    attempts = [a for t in known for a in (t, *t.get("earlier_attempts", []))]
    agent_tokens, agent_cost, agent_unpriced = _spend([a["usage"] for a in attempts])
    judge_tokens, judge_cost, judge_unpriced = _spend([a.get("judge_usage", {}) for a in attempts])
    searches = sum(int(a.get("web_searches", 0)) for a in attempts)
    unpriced = sorted({*agent_unpriced, *judge_unpriced})
    total_passed = sum(c["passed"] for c in tasks)
    total_scored = total_passed + sum(c["failed"] for c in tasks)
    spread = interval(rates)
    return {
        "score": _mean(rates),
        # Every task at the same rate (say all passing) has zero spread. Fall back to the trial count.
        "ci95": spread or wilson(total_passed, total_scored),
        "ci_method": "tasks" if spread or not total_scored else "trials",
        "credit": _mean([c["credit"] for c in tasks if c["credit"] is not None]),
        "k": k,
        "pass_any_k": _mean(any_k),
        "pass_all_k": _mean(all_k),
        "mean_tool_calls": _mean([sum(s["kind"] == "tool" for turn in t["turns"] for s in turn["steps"]) for t in done]),
        "tasks_scored": len(rates),
        "passed": sum(c["passed"] for c in tasks),
        "failed": sum(c["failed"] for c in tasks),
        "errors": sum(c["errors"] for c in tasks),
        "missing": len(task_ids) * trials_per_task - len(known),
        "input_tokens": agent_tokens["input"] + agent_tokens["cache_read"] + agent_tokens["cache_write"],
        "output_tokens": agent_tokens["output"],
        "agent_tokens": agent_tokens,
        "judge_tokens": judge_tokens,
        "web_searches": searches,
        "retried_attempts": len(attempts) - len(known),
        "cost_usd": None if unpriced else agent_cost + judge_cost + searches * WEB_SEARCH_USD,
        "agent_cost_usd": None if agent_unpriced else agent_cost,
        "judge_cost_usd": None if judge_unpriced else judge_cost,
        "search_cost_usd": searches * WEB_SEARCH_USD,
        "unpriced_models": unpriced,
        "total_seconds": sum(a["seconds"] for a in attempts),
        "mean_seconds": _mean([t["seconds"] for t in done]),
        "tasks": tasks,
    }


def command_cost(usages: list[dict[str, Any]], runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Dollars a command spent at list prices: model calls it made itself (usage records, model ->
    counts) plus the run summaries of the runs it started (each {"cost_usd", "unpriced_models"}).
    cost_usd is None, with the reasons in cost_unpriced, when any part has no price."""
    _, dollars, unpriced = _spend(usages)
    reasons = [f"no price on file for {m}" for m in unpriced]
    for run in runs:
        if run["cost_usd"] is None:
            reasons += [f"no price on file for {m}" for m in run.get("unpriced_models", [])] or ["a run's cost is unknown"]
        else:
            dollars += run["cost_usd"]
    reasons = sorted(set(reasons))
    return {"cost_usd": None if reasons else dollars, "cost_unpriced": reasons}


def compare(a: Summary, b: Summary) -> Comparison:
    """B minus A over the tasks both runs scored, paired task by task."""
    rate_a = {c["task_id"]: c["rate"] for c in a["tasks"] if c["rate"] is not None}
    rate_b = {c["task_id"]: c["rate"] for c in b["tasks"] if c["rate"] is not None}
    shared = [task_id for task_id in rate_a if task_id in rate_b]
    deltas = [rate_b[c] - rate_a[c] for c in shared]
    ci = interval(deltas, -1.0, 1.0)
    if len(shared) < 2:
        verdict = "too few shared tasks to compare"
    elif ci is None:
        verdict = "no detectable difference" if not deltas[0] else ("B is better" if deltas[0] > 0 else "B is worse") + " by the same amount on every task"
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
        "changed": [{"task_id": c, "a": rate_a[c], "b": rate_b[c]} for c in shared if rate_a[c] != rate_b[c]],
    }
