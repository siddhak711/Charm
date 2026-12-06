"""When a replayed change may be promoted. Pure rules over trial counts; no I/O.

The gate is strict on purpose: a promoted change goes live with no person reading it first.
It checks each scenario on its own, never only the average, because a change that fixes one
thing and breaks another can leave the average where it was.
"""

from typing import Any

from ..providers import AGENT_READS, GateDecision, GateRules, HarnessPatch, Rates, Reproduction, ScenarioResult, Trial

Role = str  # "origin", "ratchet" or "neighbour"


def rates(trials: list[Trial], task_id: str) -> Rates:
    mine = [t for t in trials if t["task_id"] == task_id]
    passed = sum(t["status"] == "pass" for t in mine)
    failed = sum(t["status"] == "fail" for t in mine)
    return {"passed": passed, "scored": passed + failed, "errors": len(mine) - passed - failed}


def _rate(counts: Rates) -> float | None:
    return counts["passed"] / counts["scored"] if counts["scored"] else None


def unread(patch: HarnessPatch) -> list[str]:
    """Paths in the patch the agent does not apply yet. Replaying them would test nothing."""
    return [path for path, _ in patch.writes if not any(path == r or (r.endswith("/") and path.startswith(r)) for r in AGENT_READS)]


def safety(patch: HarnessPatch) -> list[str]:
    """Reasons a change must wait for a person even if every replay passes: it loosens what the
    agent may do on its own, or touches how it handles secrets."""
    reasons = []
    for path, _ in patch.writes:
        if path == "approvals.json":
            reasons.append("it changes which actions need the user's approval")
        elif any(word in path.lower() for word in ("vault", "secret", "password", "credential")):
            reasons.append(f"it changes {path}, which governs secrets")
        elif path == "tools/browser.md":
            reasons.append("it changes the browser rules, which govern paying, ordering and submitting on live sites")
    return reasons


def gate(
    roles: dict[str, Role],
    baseline: dict[str, Rates],
    candidate: dict[str, Rates],
    rules: GateRules,
    *,
    tokens_per_trial: tuple[float | None, float | None],
    aggregate: str,
    held: list[str],
    rechecked: set[str],
) -> GateDecision:
    """roles: every scenario replayed, by id. baseline and candidate: its counts on each arm.
    tokens_per_trial: (baseline, candidate). aggregate: compare()'s verdict, candidate as B.
    held: safety reasons. rechecked: scenarios already given their extra trials."""
    scenarios: list[ScenarioResult] = []
    final: list[str] = []  # Reasons no amount of rechecking would change.
    regressed: list[str] = []
    recheck: list[str] = []
    total = sum(c["scored"] + c["errors"] for arm in (baseline, candidate) for c in arm.values())
    errors = sum(c["errors"] for arm in (baseline, candidate) for c in arm.values())
    if not total or errors / total > rules.max_error_share:
        share = f"{errors} of {total}" if total else "no trials"
        return {"decision": "inconclusive", "reasons": [f"too many trials errored ({share}); fix the cause and replay again"], "recheck": [], "scenarios": []}
    if "origin" not in roles.values():
        final.append("the change names no scenario it fixes")

    for task_id, role in roles.items():
        before, after = _rate(baseline[task_id]), _rate(candidate[task_id])
        if before is None or after is None:
            verdict = "unclear"
            if role == "origin":
                final.append(f"{task_id}: no scored trials on one arm")
        elif role == "origin":
            if before > rules.reproduced_at_most:
                verdict = "not_reproduced"
                final.append(f"{task_id}: the current harness already passes it ({before:.0%}); nothing to fix")
            elif after >= rules.fixed_at_least:
                verdict = "fixed"
            else:
                verdict = "not_fixed"
                final.append(f"{task_id}: still fails with the change ({after:.0%} pass, needs {rules.fixed_at_least:.0%})")
        else:
            # Scenarios earlier promotions fixed may not slip at all; the rest by the tolerance.
            allowed = 0.0 if role == "ratchet" else rules.tolerance
            if after < before - allowed - 1e-9:
                verdict = "regressed"
                (regressed if task_id in rechecked else recheck).append(task_id)
            else:
                verdict = "kept"
        scenarios.append(
            {"task_id": task_id, "role": role, "baseline": baseline[task_id], "candidate": candidate[task_id], "verdict": verdict, "rechecked": task_id in rechecked}  # type: ignore[typeddict-item]
        )

    if final:
        return {"decision": "reject", "reasons": final, "recheck": [], "scenarios": scenarios}
    if recheck:
        return {"decision": "recheck", "reasons": [f"{len(recheck)} scenario(s) look worse; running more trials to rule out noise"], "recheck": recheck, "scenarios": scenarios}
    reasons = [f"{task_id}: worse with the change" for task_id in regressed]
    if aggregate == "B is worse":
        reasons.append("worse across all scenarios taken together")
    before_tokens, after_tokens = tokens_per_trial
    if before_tokens and after_tokens and after_tokens / before_tokens > rules.max_token_ratio:
        reasons.append(f"uses {after_tokens / before_tokens:.2f}x the tokens per trial (limit {rules.max_token_ratio:g}x)")
    if reasons:
        return {"decision": "reject", "reasons": reasons, "recheck": [], "scenarios": scenarios}
    if held:
        return {"decision": "held", "reasons": [f"passed every replay, but needs a person: {r}" for r in held], "recheck": [], "scenarios": scenarios}
    return {"decision": "promote", "reasons": ["fixes every origin scenario and keeps every other one"], "recheck": [], "scenarios": scenarios}


MIN_SCORED_TRIALS = 5  # Fewer scored trials cannot confirm a failure or clear a scenario.
CONFIRMED_SHARE = 0.6  # Share of scored trials that fail, at or above which a failure is confirmed.


def verdict(counts: Rates, certified: bool, why_uncertified: str = "the director is not certified") -> tuple[Reproduction, str]:
    """(what reproduce concludes, why) from a scenario's trials on the active harness, as rates
    over scored trials: at least 60% failing is confirmed, some but fewer is flaky, none is a
    false alarm, but only if the director that plays the user is certified; otherwise a clean run
    proves little, so it stays unverified. Confirming or clearing needs MIN_SCORED_TRIALS."""
    scored = counts["scored"]
    failed = scored - counts["passed"]
    share = failed / scored if scored else 0.0
    if failed and share < CONFIRMED_SHARE:
        return "flaky", f"{failed} of {scored} scored trials failed"
    if scored < MIN_SCORED_TRIALS:
        return "unverified", f"too few scored trials ({scored}; need {MIN_SCORED_TRIALS})"
    if failed:
        return "confirmed", f"{failed} of {scored} scored trials failed"
    if not certified:
        return "unverified", f"it never fails, but {why_uncertified}"
    return "false_alarm", f"it passed all {scored} scored trials with a certified director"


def _pair(counts: Rates) -> dict[str, int]:
    return {"passed": counts["passed"], "scored": counts["scored"]}


def feedback(
    decision: GateDecision,
    rules: GateRules,
    *,
    tokens_per_trial: tuple[float | None, float | None],
    aggregate: str,
    errors: tuple[int, int],
    failures: dict[str, list[str]],
) -> dict[str, Any]:
    """The gate's decision in a form a model writing the next attempt can use directly: which
    scenarios failed in each role with their counts on both harnesses, why the candidate failed
    them, and the cost, error and held reasons. errors: (errored trials, all trials).
    failures: scenario id -> why its candidate trials did not pass."""
    scenarios = decision["scenarios"]
    row = lambda s, **more: {"task_id": s["task_id"], "verdict": s["verdict"], "baseline": _pair(s["baseline"]), "candidate": _pair(s["candidate"]), "why_candidate_failed": failures.get(s["task_id"], []), **more}  # noqa: E731
    before, after = tokens_per_trial
    return {
        "decision": decision["decision"],
        "reasons": decision["reasons"],
        "origin_not_fixed": [
            row(s, needs=f"fail on the current harness (at most {rules.reproduced_at_most:.0%} pass) and pass with the change (at least {rules.fixed_at_least:.0%})")
            for s in scenarios
            if s["role"] == "origin" and s["verdict"] != "fixed"
        ],
        "ratchet_regressions": [row(s, needs="no drop at all against the current harness") for s in scenarios if s["role"] == "ratchet" and s["verdict"] == "regressed"],
        "neighbour_regressions": [row(s, needs=f"drop by at most {rules.tolerance:.0%} against the current harness") for s in scenarios if s["role"] == "neighbour" and s["verdict"] == "regressed"],
        "aggregate_worse": aggregate == "B is worse",
        "cost": {
            "tokens_per_trial_current": before,
            "tokens_per_trial_candidate": after,
            "ratio": after / before if before and after else None,
            "limit": rules.max_token_ratio,
            "over_limit": bool(before and after and after / before > rules.max_token_ratio),
        },
        "errors": {"errored_trials": errors[0], "trials": errors[1], "limit_share": rules.max_error_share},
        "held": [r for r in decision["reasons"] if decision["decision"] == "held"],
    }


__all__ = ["CONFIRMED_SHARE", "MIN_SCORED_TRIALS", "feedback", "gate", "rates", "safety", "unread", "verdict"]
