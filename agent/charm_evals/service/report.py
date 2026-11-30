"""Everything a dashboard shows, worked out from saved runs. No drawing here: this builds plain data.

The unit is the task. A task's result is how many of its trials passed every gate; a section or a
suite is described by the mean of its tasks' pass rates, with two intervals side by side: Wilson on
the pooled trials (too narrow when trials of one task move together) and a bootstrap that resamples
whole tasks (honest about that). When they differ, trust the bootstrap.
"""

import random
from collections import Counter
from typing import Any

from ..providers import WEB_SEARCH_USD, Manifest, Trial
from .checks import transcript
from .stats import _spend, summarize, wilson

_DRAWS = 10_000
_SHOWN = 14_000  # Characters of a transcript kept for the dashboard.


def bootstrap(rates: list[float], draws: int = _DRAWS, seed: int = 7) -> tuple[float, float] | None:
    """95% interval for the mean of per-task pass rates, resampling tasks with replacement.
    None below 2 tasks. The seed is fixed so the same run always shows the same interval."""
    count = len(rates)
    if count < 2:
        return None
    pick = random.Random(seed)
    means = sorted(sum(pick.choices(rates, k=count)) / count for _ in range(draws))
    return means[int(0.025 * draws)], means[min(draws - 1, int(0.975 * draws))]


def trial_cost(trial: Trial) -> float | None:
    """What one trial cost at list prices, with the attempts redone before it. None if a model has no price."""
    attempts = [trial, *trial.get("earlier_attempts", [])]
    dollars = 0.0
    for key in ("usage", "judge_usage"):
        _, spent, unpriced = _spend([a.get(key, {}) for a in attempts])
        if unpriced:
            return None
        dollars += spent
    return dollars + WEB_SEARCH_USD * sum(int(a.get("web_searches", 0)) for a in attempts)


def _tag(tags: list[str], prefix: str, default: str = "") -> str:
    return next((t.split(":", 1)[1] for t in tags if t.startswith(prefix + ":")), default)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _tools(trial: Trial) -> list[str]:
    return [str(s.get("name")) for turn in trial["turns"] for s in turn["steps"] if s["kind"] == "tool"]


def _group(name: str, tasks: list[dict[str, Any]], k: int) -> dict[str, Any]:
    scored = [t for t in tasks if t["rate"] is not None]
    rates = [t["rate"] for t in scored]
    passed, total = sum(t["passed"] for t in tasks), sum(t["passed"] + t["failed"] for t in tasks)
    return {
        "name": name,
        "items": len(tasks),
        "passed": passed,
        "scored": total,
        "errors": sum(t["errors"] for t in tasks),
        "rate": _mean(rates),
        "wilson": wilson(passed, total),
        "bootstrap": bootstrap(rates),
        # Share of tasks that passed every one of their k trials.
        "all_k": _mean([float(t["passed"] == k) for t in scored if t["passed"] + t["failed"] >= k]),
        "none": sum(1 for t in scored if t["passed"] == 0),
        "cost": sum(t["cost"] or 0 for t in tasks),
    }


def run_data(manifest: Manifest, trials: list[Trial], transcripts: bool) -> dict[str, Any]:
    """One run, ready to draw."""
    k = manifest["trials"]
    info = manifest.get("task_info", {})
    summary = summarize(trials, manifest["task_ids"], k)
    tasks: list[dict[str, Any]] = []
    used: Counter[str] = Counter()
    used_in: Counter[str] = Counter()
    shown: dict[str, str] = {}
    for task_id in manifest["task_ids"]:
        mine = sorted((t for t in trials if t["task_id"] == task_id), key=lambda t: t["trial"])
        tags = list(info.get(task_id, {}).get("tags", []))
        passed = sum(t["status"] == "pass" for t in mine)
        failed = sum(t["status"] == "fail" for t in mine)
        checks: dict[tuple[int, str], dict[str, Any]] = {}
        rows = []
        for trial in mine:
            names = _tools(trial)
            used.update(names)
            used_in.update(set(names))
            for index, check in enumerate(trial["checks"]):
                label = check.get("name") or check["type"]
                entry = checks.setdefault((index, label), {"name": label, "type": check["type"], "gate": bool(check.get("gate")), "points": check.get("points"), "pass": 0, "partial": 0, "fail": 0, "unknown": 0, "skipped": 0, "earned": []})
                entry[check.get("status") or ("pass" if check["passed"] else "fail")] += 1
                if check.get("earned") is not None:
                    entry["earned"].append(check["earned"])
            rows.append(
                {
                    "n": trial["trial"],
                    "status": trial["status"],
                    "score": trial["score"],
                    "seconds": trial["seconds"],
                    "cost": trial_cost(trial),
                    "error": trial["error"],
                    "tools": len(names),
                    "retries": len(trial.get("earlier_attempts", [])),
                    "checks": [{"name": c.get("name") or c["type"], "status": c.get("status") or ("pass" if c["passed"] else "fail"), "gate": bool(c.get("gate")), "detail": c["detail"][:600]} for c in trial["checks"]],
                }
            )
            if transcripts:
                text = transcript(trial["turns"], trial.get("files"))
                shown[f"{task_id}#{trial['trial']}"] = text if len(text) <= _SHOWN else text[: _SHOWN // 2] + f"\n\n[... {len(text) - _SHOWN} characters left out ...]\n\n" + text[-_SHOWN // 2 :]
        costs = [r["cost"] for r in rows if r["cost"] is not None]
        tasks.append(
            {
                "id": task_id,
                "title": info.get(task_id, {}).get("title", ""),
                "section": _tag(tags, "section", "other"),
                "difficulty": _tag(tags, "difficulty"),
                "student": _tag(tags, "student"),
                "variant": _tag(tags, "variant"),
                "of": _tag(tags, "of"),
                "passed": passed,
                "failed": failed,
                "errors": len(mine) - passed - failed,
                "rate": passed / (passed + failed) if passed + failed else None,
                "wilson": wilson(passed, passed + failed),
                "credit": _mean([t["score"] for t in mine if t["status"] != "error" and t.get("score") is not None]),
                "cost": sum(costs) if costs else None,
                "seconds": _mean([t["seconds"] for t in mine]),
                "tools": _mean([float(r["tools"]) for r in rows]),
                "trials": rows,
                "checks": [{**c, "earned": _mean(c["earned"])} for c in checks.values()],
            }
        )
    sections: dict[str, list[dict[str, Any]]] = {}
    for task in tasks:
        sections.setdefault(task["section"], []).append(task)
    backend = manifest["backend"]
    return {
        "id": manifest["run_id"],
        "label": manifest.get("label", ""),
        "suite": manifest["suite"].rsplit("/", 1)[-1].removesuffix(".jsonl"),
        "kind": manifest.get("suite_kind", "capability"),
        "model": backend.get("model"),
        "judge_model": manifest.get("judge_model"),
        "commit": (backend.get("git_sha") or "")[:10],
        "dirty": bool(backend.get("git_dirty")),
        "started_at": manifest["started_at"],
        "k": k,
        "account_tools": backend.get("account_tools", []),
        "summary": summary,
        "overall": _group("All tasks", tasks, k),
        "sections": [_group(name, group, k) for name, group in sections.items()],
        "tasks": tasks,
        "tools": [{"name": name, "calls": count, "trials": used_in[name]} for name, count in used.most_common()],
        "transcripts": shown,
    }
