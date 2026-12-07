"""The loop on its own: read new chats, then work the most-seen open issues, never spending more
than the daily cap. A scheduler (scripts/improve-auto.sh) starts it every few hours. Imports: service.

Spend is counted per local day in out_dir/spend.json. The cap stops new work from starting; a step
already running finishes, so one day can end slightly over the cap."""

import fcntl
import json
from collections.abc import Callable
from datetime import date

from ..service import Evals, LiveModel, Model, settings
from .cycle import cycle
from .discover import discover


def _ledger() -> dict[str, float]:
    path = settings.out_dir / "spend.json"
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _record(day: str, usd: float) -> float:
    ledger = _ledger()
    ledger[day] = round(ledger.get(day, 0.0) + usd, 4)
    settings.out_dir.mkdir(parents=True, exist_ok=True)
    (settings.out_dir / "spend.json").write_text(json.dumps(ledger, indent=2))
    return ledger[day]


def spent_today(today: str | None = None) -> float:
    return _ledger().get(today or date.today().isoformat(), 0.0)


def auto(
    daily_cap: float,
    model: Model | None = None,
    evals: Evals | None = None,
    today: str | None = None,
    say: Callable[[str], None] = lambda line: None,
) -> dict:
    """One scheduled run. Returns {"ran": bool, "spent": dollars this run, "today": dollars today}."""
    day = today or date.today().isoformat()
    settings.out_dir.mkdir(parents=True, exist_ok=True)
    with open(settings.out_dir / "auto.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            say("Another run of the loop is still going; skipping this one.")
            return {"ran": False, "spent": 0.0, "today": spent_today(day)}
        left = daily_cap - spent_today(day)
        if left <= 0:
            say(f"Daily cap of ${daily_cap:.2f} reached (spent ${spent_today(day):.2f} today); nothing runs until tomorrow.")
            return {"ran": False, "spent": 0.0, "today": spent_today(day)}
        thinker = model or LiveModel()
        before = getattr(thinker, "usd", 0.0) or 0.0
        discover(model=thinker, say=say)
        reading = max((getattr(thinker, "usd", 0.0) or 0.0) - before, 0.0)
        total = _record(day, reading)
        spent = reading
        if total < daily_cap:
            result = cycle(model=thinker, evals=evals, budget=daily_cap - total, say=say)
            spent += result["spent"]
            total = _record(day, result["spent"])
        say(f"This run spent ${spent:.2f}; ${total:.2f} of the ${daily_cap:.2f} daily cap used today.")
        return {"ran": True, "spent": round(spent, 4), "today": total}


__all__ = ["auto", "spent_today"]
