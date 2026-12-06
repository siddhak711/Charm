"""The loop over HTTP, for the web app's Harness tab: where every issue stands, and one run at a
time, narrated stage by stage. Start it with: npm run improve -- serve"""

import threading
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from ..runtime import ImproveError, loop_state, watched

app = FastAPI(title="Charm self-improvement loop")

# The latest run. Kept after it ends so a page opened later still shows what it did.
_lock = threading.Lock()
_run: dict[str, Any] = {"kind": None, "issue": None, "events": [], "running": False, "error": None}


class RunRequest(BaseModel):
    kind: str  # discover | cycle
    issue: str | None = None
    budget: float = 5.0


@app.get("/state")
def state() -> dict[str, Any]:
    try:
        return loop_state()
    except ImproveError as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


def _work(request: RunRequest) -> None:
    def emit(event: dict[str, str]) -> None:
        with _lock:
            _run["events"].append(event)

    try:
        watched(request.kind, emit, issue_id=request.issue, budget=request.budget)
    except Exception as error:  # Boundary: whatever stops a run is shown on the page, not lost in a thread.
        with _lock:
            _run["error"] = str(error) if isinstance(error, ImproveError) else f"{type(error).__name__}: {error}"
    finally:
        with _lock:
            _run["running"] = False


@app.post("/run")
def start(request: RunRequest) -> dict[str, bool]:
    if request.kind not in ("discover", "cycle"):
        raise HTTPException(status_code=400, detail="kind is discover or cycle")
    with _lock:
        if _run["running"]:
            raise HTTPException(status_code=409, detail="A run is already going")
        _run.update(kind=request.kind, issue=request.issue, events=[], running=True, error=None)
    threading.Thread(target=_work, args=(request,), daemon=True).start()
    return {"started": True}


@app.get("/run")
def progress(since: int = 0) -> dict[str, Any]:
    """The latest run: its lines from `since` on, and whether it is still going."""
    with _lock:
        return {**_run, "events": _run["events"][since:], "total": len(_run["events"])}


__all__ = ["app"]
