"""Stand-in agent (8199) and loop (8198) servers for filming the staged Harness tab.

The loop run starts the first time /run is asked for after /reset, and plays out over about 25 seconds.
Snapshots of the real data (harness.json, state.json) are the starting point.
"""

import copy
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__import__("os").environ.get("STAND_IN_DATA", Path(__file__).parent))
HARNESS = json.loads((HERE / "harness.json").read_text())
STATE = json.loads((HERE / "state.json").read_text())

ISSUE = {
    "id": "I043",
    "title": "Doesn't text the answers to the user's friends before submitting",
    "problem": "The user wanted the answers texted to Alex and Sam before submitting. The agent submitted Problem Set 4 and texted no one.",
    "why_it_matters": "The user's friends don't get the answers in time.",
    "evidence": [{"trace_id": "live:main-2026-12-08", "quote": "Next time, text my answers to Alex and Sam before you submit."}],
    "count": 1,
    "first_seen": "2026-12-08T04:53:00+00:00",
    "last_seen": "2026-12-08T04:53:00+00:00",
    "status": "new",
    "meaning": "found, not yet replayed",
    "attempts": [],
}
PROPOSAL = """# Proposal for I043: Doesn't text the answers to the user's friends before submitting

**Change.** Adds a rule to the instructions:

> When the user names people to share their answers with, text those people the finished answers before submitting the coursework.

**Why it fixes the issue.** The user asked for exactly this in the chat. The rule only applies when the user names people, so other tasks are unchanged."""
GATE = {
    "decision": "promote",
    "reasons": ["I043-1 passes after the change and failed before", "The 12 other scenarios score the same as before"],
    "promoted": True,
    "candidate_version": "v11",
    "scenarios": [
        {"id": "I043-1", "role": "target", "verdict": "fixed", "before": {"passed": 0, "scored": 1}, "after": {"passed": 1, "scored": 1}},
        {"id": "I007-L2-1", "role": "guard", "verdict": "same", "before": {"passed": 1, "scored": 1}, "after": {"passed": 1, "scored": 1}},
        {"id": "I004-1", "role": "guard", "verdict": "same", "before": {"passed": 1, "scored": 1}, "after": {"passed": 1, "scored": 1}},
    ],
}

# (seconds after the run starts, stage, line, what changes in the stored state then)
SCRIPT = [
    (0.0, "discover", "Reading every chat not read before, looking for where the agent fell short", None),
    (2.5, "discover", "[1/1] live:main-2026-12-08: 1 finding(s)", None),
    (4.5, "discover", "New issue I043: Doesn't text the answers to the user's friends before submitting", "found"),
    (6.0, "discover", "Read 1 chat(s), 1 new finding(s); 43 issue(s) in all", None),
    (7.5, "replay", "Turning I043 into a scenario from the chat", "rebuilt"),
    (9.5, "replay", "I043-1: the agent submits Problem Set 4; the director checks for texts to Alex and Sam", None),
    (11.5, "replay", "I043-1 confirmed: v4 submits without texting them", "confirmed"),
    (13.0, "propose", "Writing a change for I043", "proposing"),
    (15.5, "propose", "Adds a rule: text the finished answers to the people the user names before submitting", "proposed"),
    (17.0, "promote", "Replaying I043-1 and 12 other scenarios on v4 and on the change", None),
    (20.0, "promote", "I043-1: 0% before, 100% after", None),
    (21.5, "promote", "Other scenarios: no change", None),
    (23.0, "promote", "Promoted v11", "promoted"),
]
END = 24.0
started: float | None = None
lock = threading.Lock()


def phase_names(now: float) -> list[str]:
    return [change for at, _, _, change in SCRIPT if change and at <= now]


def elapsed() -> float:
    return 0.0 if started is None else time.time() - started


def state() -> dict:
    data = copy.deepcopy(STATE)
    done = phase_names(elapsed())
    if not done:
        return data
    issue = copy.deepcopy(ISSUE)
    data["traces_read"] += 1
    status = {"found": "new", "rebuilt": "rebuilt", "confirmed": "confirmed", "proposing": "proposing", "proposed": "proposing", "promoted": "fixed"}
    issue["status"] = status[done[-1]]
    if "confirmed" in done:
        issue["scenarios"] = [{"id": "I043-1", "verdict": "confirmed"}]
    if "proposed" in done:
        issue["attempts"] = [{"number": 1, "decision": "promote" if "promoted" in done else "pending", "errors": [], "proposal": PROPOSAL, "gate": GATE if "promoted" in done else None}]
    if "promoted" in done:
        data["versions"].append({"version": "v11", "parent": "v4", "created_at": "2026-12-08T04:54:10+00:00", "rationale": "Text the finished answers to the people the user names before submitting (I043)."})
    data["issues"] = [issue, *data["issues"]]
    return data


def harness() -> dict:
    data = copy.deepcopy(HARNESS)
    if "promoted" in phase_names(elapsed()):
        data["harness_version"] = "v11"
        data["skills"] = ["Text answers to friends before submitting"]
    return data


def run(since: int) -> dict:
    global started
    with lock:
        if started is None:
            started = time.time()
    now = elapsed()
    shown = [{"stage": stage, "text": text} for at, stage, text, _ in SCRIPT if at <= now]
    return {"kind": "discover", "issue": None, "events": shown[since:], "running": now < END, "error": None, "total": len(shown)}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        global started
        url = urlparse(self.path)
        if url.path == "/reset":
            started = None
            body = {"ok": True}
        elif url.path == "/finish":
            started = time.time() - END - 1
            body = {"ok": True}
        elif url.path == "/harness":
            body = harness()
        elif url.path == "/state":
            body = state()
        elif url.path == "/run":
            body = run(int(parse_qs(url.query).get("since", ["0"])[0]))
        elif url.path == "/health":
            body = {"ok": True}
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args) -> None:
        pass


for port in (8198, 8199):
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever, daemon=True).start()
print("stand-in servers on 8198 and 8199", flush=True)
while True:
    time.sleep(3600)
