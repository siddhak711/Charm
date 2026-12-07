"""Replay and promote: test a proposed harness change on recorded conversations before it goes
live, and put it live only if it fixes what it was for and breaks nothing else. Imports: service.

reproduce   runs scenarios on the active harness. A scenario that does not fail there is not
            worth proposing a change for. Propose calls this before writing a change.
replay      runs the scenarios a change touches on both the active harness (baseline) and the
            harness with the change (candidate), several trials each, and gates the result.
promote     makes a gated candidate the active harness, and writes its memory files.
rollback    moves the active harness back and undoes the memory files promote wrote.

Each arm runs in its own process: the agent reads its settings once, at import, so one process
can only ever run one harness version.
"""

import asyncio
import dataclasses
import hashlib
import json
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from ..service import (
    GATE,
    EvalError,
    GateDecision,
    MIN_SCORED_TRIALS,
    GateRules,
    HarnessPatch,
    Trial,
    active_director,
    active_version,
    add_ratchet,
    append_log,
    apply_memory,
    baseline_runs,
    code_version,
    command_cost,
    compare,
    create_replay,
    create_version,
    feedback,
    gate,
    list_runs,
    memory_hash,
    rates,
    read_log,
    read_manifest,
    read_ratchet,
    read_replay,
    read_trials,
    remember_baseline,
    replay_folder,
    safety,
    scenario_lines,
    self_improve,
    set_active,
    summarize,
    unread,
    verdict,
    version_info,
    write_replay,
)
from .director import certification

ArmRunner = Callable[[str, Path, int, list[str], str], Awaitable[str]]
"""(harness version, suite file, trials, task ids, label) -> the id of the finished run."""

_AGENT_DIR = Path(__file__).resolve().parents[2]


def subprocess_runner(model: str | None = None, timeout: float = 600.0, director: str | None = None) -> ArmRunner:
    """Runs an arm as `python -m charm_evals run ... --replay` in a fresh process, with the
    director version named on the command line (default: the one active now)."""
    pinned = director or active_director().version

    async def run(version: str, suite: Path, trials: int, task_ids: list[str], label: str) -> str:
        command = [sys.executable, "-m", "charm_evals", "run", str(suite), "--replay", "--harness-version", version, "--director-version", pinned]
        command += ["--trials", str(trials), "--label", label, "--timeout", str(timeout), *(f"--task={t}" for t in task_ids)]
        command += ["--model", model] if model else []
        process = await asyncio.create_subprocess_exec(*command, cwd=_AGENT_DIR, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        _, err = await process.communicate()
        mine = [r for r in list_runs() if read_manifest(r)["label"] == label]
        if not mine:
            raise EvalError(f"arm {label} did not start (exit {process.returncode}): {err.decode()[-2000:]}")
        trials_done = read_trials(mine[-1])
        if len([t for t in trials_done if t["status"] != "error"]) < len(task_ids) * trials * (1 - GATE.max_error_share):
            print(f"warning: arm {label} left trials unscored (exit {process.returncode})", file=sys.stderr)
        return mine[-1]

    return run


def _tracking(runner: ArmRunner) -> tuple[ArmRunner, list[str]]:
    """The runner, and a list that collects the id of every run it starts. Runs read from the
    baseline cache were paid for by an earlier command and are not in it."""
    started: list[str] = []

    async def run(version: str, suite: Path, trials: int, task_ids: list[str], label: str) -> str:
        run_id = await runner(version, suite, trials, task_ids, label)
        started.append(run_id)
        return run_id

    return run, started


def _runs_cost(run_ids: list[str]) -> dict[str, Any]:
    """Cost of runs from their trials: agent, director stand-in (counted with the agent's calls),
    judge and web search."""
    summaries = []
    for run_id in run_ids:
        manifest = read_manifest(run_id)
        summaries.append(summarize(read_trials(run_id), manifest["task_ids"], manifest["trials"]))
    return command_cost([], summaries)


def _write_suite(folder: Path, ids: list[str], lines: dict[str, dict[str, Any]]) -> Path:
    path = folder / "suite.jsonl"
    path.write_text("\n".join(lines[i]["line"] for i in ids) + "\n")
    return path


def _tagged(trials: list[Trial], arm: str, run_id: str) -> list[Trial]:
    """Trials from several runs (cache, first pass, recheck) land in one list per arm. Each
    keeps the run it came from, for the report. Counts are per task, so numbers may repeat."""
    return [{**t, "arm": arm, "run_id": run_id} for t in trials]  # type: ignore[typeddict-unknown-key]


async def _baseline(
    version: str, ids: list[str], lines: dict[str, dict[str, Any]], suite: Path, runner: ArmRunner, trials: int, label: str, model: str | None, director: str
) -> list[Trial]:
    """Baseline trials, reusing ones already run under the same harness version, director version, model and
    agent code. With uncommitted agent code nothing is reused or kept: the commit does not say what ran."""
    key = {"version": version, "director": director, "model": model or "", "code": code_version()}
    cacheable = bool(key["code"])
    found: list[Trial] = []
    missing: list[str] = []
    hits = baseline_runs(key, [lines[i]["sha"] for i in ids]) if cacheable else {}
    for task_id in ids:
        run_id = hits.get(lines[task_id]["sha"])
        kept = [t for t in read_trials(run_id) if t["task_id"] == task_id] if run_id else []
        if len([t for t in kept if t["status"] != "error"]) >= trials:
            found += _tagged(kept, "baseline", run_id or "")
        else:
            missing.append(task_id)
    if missing:
        run_id = await runner(version, suite, trials, missing, label)
        found += _tagged([t for t in read_trials(run_id) if t["task_id"] in missing], "baseline", run_id)
        if cacheable:
            remember_baseline(key, [lines[i]["sha"] for i in missing], run_id)
    return found


async def reproduce(ids: list[str], runner: ArmRunner, rules: GateRules = GATE, model: str | None = None, trials: int | None = None) -> dict[str, Any]:
    """Run scenarios on the active harness (trials each, default the gate's 5, never fewer than 5)
    and give each a verdict from its rate over scored trials: confirmed (at least 60% fail),
    flaky (some, fewer), false_alarm (none, and the director is certified), unverified (none,
    but the director is not certified: a clean run proves little; or fewer than 5 scored trials)."""
    if trials is not None and trials < MIN_SCORED_TRIALS:
        raise EvalError(f"--trials must be at least {MIN_SCORED_TRIALS}: fewer trials cannot confirm a failure or clear a scenario")
    rules = dataclasses.replace(rules, trials=trials) if trials else rules
    version = active_version()
    if version is None:
        raise EvalError("no harness set up yet; run: harness init")
    lines = scenario_lines()
    unknown = [i for i in ids if i not in lines]
    if unknown:
        raise EvalError(f"no scenario(s) {', '.join(unknown)} in the scenario files or regression suites")
    replay_id = create_replay("reproduce", ids[0] if len(ids) == 1 else f"{len(ids)}-scenarios")
    suite = _write_suite(replay_folder(replay_id), ids, lines)
    director = active_director().version
    runner, started = _tracking(runner)
    done = await _baseline(version, ids, lines, suite, runner, rules.trials, f"{replay_id}-baseline", model, director)
    certified, why = certification()
    results = []
    for task_id in ids:
        counts = rates(done, task_id)
        found, reason = verdict(counts, certified, f"the director is not certified ({why})")
        results.append({"task_id": task_id, "baseline": counts, "verdict": found, "reason": reason, "reproduced": found == "confirmed"})
    report = {"kind": "reproduce", "id": replay_id, "version": version, "director_version": director, "director_certified": certified, "director_certificate": why, "scenarios": results, "runs": sorted({str(t.get("run_id", "")) for t in done} - {""}), **_runs_cost(started)}
    write_replay(replay_id, report)
    return report


def _choose(patch: HarnessPatch, lines: dict[str, dict[str, Any]], rules: GateRules) -> tuple[dict[str, str], list[str]]:
    """Which scenarios a change is tested on, and in what role:
    origin     what it is meant to fix
    ratchet    what earlier promotions fixed, and every regression suite task: may not slip at all
    neighbour  other scenarios that share a tag with an origin one: may slip by the tolerance
    Also returns ratchet ids no longer found, so the report can say they were not tested."""
    roles: dict[str, str] = {i: "origin" for i in patch.origin}
    ratchet = read_ratchet()
    gone = [i for i in ratchet if i not in lines]
    for task_id, line in lines.items():
        if task_id not in roles and (task_id in ratchet or line["regression"]):
            roles[task_id] = "ratchet"
    tags = {tag for i in patch.origin for tag in lines[i]["tags"]}
    near = sorted(i for i, line in lines.items() if i not in roles and tags & set(line["tags"]))
    for task_id in near[: rules.max_scenarios]:
        roles[task_id] = "neighbour"
    return roles, gone


def _why_failed(trials: list[Trial], ids: list[str], per_task: int = 3) -> dict[str, list[str]]:
    """For each scenario, the distinct reasons its trials did not pass: the failed checks, or the error."""
    found: dict[str, list[str]] = {}
    for task_id in ids:
        reasons: list[str] = []
        for t in (t for t in trials if t["task_id"] == task_id and t["status"] != "pass"):
            reason = t["error"] or "; ".join(f"{c['type']}: {c['detail']}" for c in t["checks"] if not c["passed"])
            if reason and reason[:400] not in reasons:
                reasons.append(reason[:400])
        found[task_id] = reasons[:per_task]
    return found


def _per_trial_tokens(trials: list[Trial], ids: list[str]) -> float | None:
    if not trials:
        return None
    tokens = summarize(trials, ids, 1)["agent_tokens"]
    return sum(tokens.values()) / len(trials)


async def replay(patch: HarnessPatch, runner: ArmRunner, rules: GateRules = GATE, model: str | None = None, auto_promote: bool = True) -> dict[str, Any]:
    """Test a change on recorded conversations and gate it. With auto_promote, a change that
    passes the gate goes live at once. Returns the report, also saved in the replay folder."""
    base = active_version()
    if base is None:
        raise EvalError("no harness set up yet; run: harness init")
    if patch.base_version != base:
        raise EvalError(f"the change was written against harness {patch.base_version!r}, but {base!r} is active. Propose it again on top of {base}.")
    skipped = unread(patch)
    if skipped:
        raise EvalError(f"the agent does not read {', '.join(skipped)} yet, so a replay would test nothing. See AGENT_READS in charm_evals/config.")
    memory_writes = {p: t for p, t in patch.writes if p.startswith("memory/")}
    seen = {p: memory_hash(p[len("memory/") :]) for p in {*memory_writes, *dict(patch.memory_base)}}
    moved = [p for p, sha in patch.memory_base if seen[p] != sha]
    if moved:
        raise EvalError(f"memory changed since the change was written: {', '.join(moved)}. Propose it again.")
    if not patch.origin:
        raise EvalError("the change names no scenario it fixes, so there is nothing to test it on")
    lines = scenario_lines()
    unknown = [i for i in patch.origin if i not in lines]
    if unknown:
        raise EvalError(f"no scenario(s) {', '.join(unknown)} in the scenario files")
    roles, gone = _choose(patch, lines, rules)
    ids = list(roles)
    director = active_director().version
    runner, started = _tracking(runner)

    replay_id = create_replay("replay", patch.id)
    candidate = create_version(
        base,
        {p: t for p, t in patch.writes if not p.startswith("memory/")},
        {"patch": patch.id, "rationale": patch.rationale, "origin": list(patch.origin), "replay": replay_id, "memory_writes": memory_writes},
    )
    folder = replay_folder(replay_id)
    (folder / "patch.json").write_text(
        json.dumps({"id": patch.id, "base_version": patch.base_version, "writes": dict(patch.writes), "memory_base": dict(patch.memory_base), "rationale": patch.rationale, "origin": list(patch.origin)}, indent=2, ensure_ascii=False) + "\n"
    )
    suite = _write_suite(folder, ids, lines)

    async def both(task_ids: list[str], part: str) -> tuple[list[Trial], list[Trial]]:
        base_part, cand_run = await asyncio.gather(
            _baseline(base, task_ids, lines, suite, runner, rules.trials, f"{replay_id}-baseline{part}", model, director),
            runner(candidate, suite, rules.trials, task_ids, f"{replay_id}-candidate{part}"),
        )
        return base_part, _tagged(read_trials(cand_run), "candidate", cand_run)

    held = safety(patch)
    rechecked: set[str] = set()

    def decide(task_ids: list[str]) -> GateDecision:
        return gate(
            {i: roles[i] for i in task_ids},
            {i: rates(base_trials, i) for i in task_ids},
            {i: rates(cand_trials, i) for i in task_ids},
            rules,
            tokens_per_trial=(_per_trial_tokens(base_trials, task_ids), _per_trial_tokens(cand_trials, task_ids)),
            aggregate=compare(summarize(base_trials, task_ids, rules.trials), summarize(cand_trials, task_ids, rules.trials))["verdict"],
            held=held,
            rechecked=rechecked,
        )

    # The scenarios the change is for go first. If one was scored and not fixed, the verdict is
    # reject whatever the others do, so they are not run: most proposals stop here, at a fraction
    # of the cost. Too many errors is not a verdict: the error share is judged over every scenario.
    origins = [i for i in ids if roles[i] == "origin"]
    base_trials, cand_trials = await both(origins, "")
    decision = decide(origins)
    skipped = [i for i in ids if i not in origins]
    if skipped and all(s["verdict"] == "fixed" for s in decision["scenarios"]):
        more_base, more_cand = await both(skipped, "-rest")
        base_trials += more_base
        cand_trials += more_cand
        skipped = []
        decision = decide(ids)
    if decision["decision"] == "recheck":
        again = decision["recheck"]
        more_base, more_cand = await asyncio.gather(
            runner(base, suite, rules.recheck_trials, again, f"{replay_id}-baseline-recheck"),
            runner(candidate, suite, rules.recheck_trials, again, f"{replay_id}-candidate-recheck"),
        )
        base_trials += _tagged(read_trials(more_base), "baseline", more_base)
        cand_trials += _tagged(read_trials(more_cand), "candidate", more_cand)
        rechecked = set(again)
        decision = decide(ids)
    ids = [i for i in ids if i not in skipped]

    counts = [rates(arm, i) for arm in (base_trials, cand_trials) for i in ids]
    report: dict[str, Any] = {
        "kind": "replay",
        "id": replay_id,
        "patch": patch.id,
        "rationale": patch.rationale,
        "base_version": base,
        "director_version": director,
        "candidate_version": candidate,
        "memory_seen": seen,
        "ratchet_missing": gone,
        "not_run": skipped,  # Neighbours and ratchets, left out once an origin scenario was not fixed.
        "runs": sorted({t["run_id"] for t in [*base_trials, *cand_trials]}),  # type: ignore[typeddict-item]
        **decision,
        "feedback": feedback(
            decision,
            rules,
            tokens_per_trial=(_per_trial_tokens(base_trials, ids), _per_trial_tokens(cand_trials, ids)),
            aggregate=compare(summarize(base_trials, ids, rules.trials), summarize(cand_trials, ids, rules.trials))["verdict"],
            errors=(sum(c["errors"] for c in counts), sum(c["scored"] + c["errors"] for c in counts)),
            failures=_why_failed(cand_trials, ids),
        ),
        "promoted": False,
        "report_path": str(replay_folder(replay_id) / "report.json"),
        **_runs_cost(started),
    }
    write_replay(replay_id, report)
    if auto_promote and decision["decision"] == "promote" and self_improve():
        report = promote(replay_id)
    return report


def promote(replay_id: str, approve: bool = False) -> dict[str, Any]:
    """Make a replay's candidate the active harness. A change the gate held needs approve=True,
    which only a person may give."""
    if not self_improve():
        raise EvalError("the self-improvement loop is off; set CHARM_SELF_IMPROVE=1 to promote changes")
    report = read_replay(replay_id)
    if report.get("kind") != "replay":
        raise EvalError(f"{replay_id} is a {report.get('kind')} run, not a replay of a change")
    if report.get("promoted"):
        raise EvalError(f"{replay_id} was already promoted")
    if report["decision"] == "held" and not approve:
        raise EvalError(f"{replay_id} needs a person to approve it: {'; '.join(report['reasons'])}. Promote with --approve to accept it.")
    if report["decision"] not in ("promote", "held"):
        raise EvalError(f"{replay_id} did not pass the gate ({report['decision']}): {'; '.join(report['reasons'])}")
    base, candidate = report["base_version"], report["candidate_version"]
    if active_version() != base:
        raise EvalError(f"the active harness is {active_version()!r}, not {base!r}: another change landed first. Replay this one again.")
    writes = {p[len("memory/") :]: t for p, t in (version_info(candidate).get("memory_writes") or {}).items()}
    expected = {p[len("memory/") :]: sha for p, sha in report["memory_seen"].items()}
    before = apply_memory(writes, expected, actor=f"promote:{candidate}")
    try:
        set_active(candidate, expected=base)
    except EvalError:
        # The harness did not move, so the memory must not either.
        apply_memory(before, {p: (None if t is None else hashlib.sha256(t.encode()).hexdigest()) for p, t in writes.items()}, actor=f"undo:{candidate}")
        raise
    append_log({"action": "promote", "version": candidate, "from": base, "replay": replay_id, "patch": report["patch"], "memory_before": before})
    add_ratchet([s["task_id"] for s in report["scenarios"] if s["role"] == "origin"])
    report["promoted"] = True
    write_replay(replay_id, report)
    return report


def rollback(to: str | None = None) -> list[str]:
    """Undo promotes, newest first, until `to` is active (default: undo the latest one). Memory
    files a promote wrote go back to what they held before, unless something changed them since:
    those are left alone and named, so nothing written after the promote is lost."""
    notes: list[str] = []
    current = active_version()
    if current is None:
        raise EvalError("no harness set up yet")
    promotes = {e["version"]: e for e in read_log() if e.get("action") == "promote"}
    target = to or (promotes[current]["from"] if current in promotes else None)
    if target is None:
        raise EvalError(f"{current} was not promoted from another version; there is nothing to roll back to")
    version_info(target)
    chain: list[dict[str, Any]] = []
    walk = current
    while walk != target:
        if walk not in promotes:
            raise EvalError(f"{target} is not an earlier version of {current}")
        chain.append(promotes[walk])
        walk = promotes[walk]["from"]
    for entry in chain:
        wrote = {p[len("memory/") :]: t for p, t in (version_info(entry["version"]).get("memory_writes") or {}).items()}
        for path, old in entry.get("memory_before", {}).items():
            new = wrote.get(path)
            ours = None if new is None else hashlib.sha256(new.encode()).hexdigest()
            if memory_hash(path) != ours:
                notes.append(f"memory/{path} changed after {entry['version']} was promoted; left as it is")
                continue
            apply_memory({path: old}, {path: ours}, actor=f"rollback:{entry['version']}")
        set_active(entry["from"], expected=entry["version"])
        append_log({"action": "rollback", "version": entry["from"], "from": entry["version"]})
        notes.append(f"{entry['version']} -> {entry['from']}")
    return notes


def init_harness() -> str:
    """Version v0: no changes on top of the agent's built-in harness. Made active."""
    if active_version() is not None:
        raise EvalError(f"the harness is already set up; {active_version()} is active")
    version = create_version(None, {}, {"patch": None, "rationale": "the agent's built-in harness, unchanged"})
    set_active(version, expected=None)
    append_log({"action": "init", "version": version})
    return version


__all__ = ["ArmRunner", "init_harness", "promote", "replay", "reproduce", "rollback", "subprocess_runner"]
