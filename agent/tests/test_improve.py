"""Tests for the self-improvement loop (charm_improve) and the agent's trace log.

The loop tests use a scripted fake model and run on a bare Python install. The trace-log test
needs the agent's own packages and is skipped without them.
"""

import asyncio
import contextlib
import io
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

_TMP = Path(tempfile.mkdtemp(prefix="charm-test-improve-")).resolve()
# Before the import: config reads these once.
os.environ["CHARM_IMPROVE_DIR"] = str(_TMP / "improve")
_TRACES = _TMP / "traces"
_RUNS = _TMP / "runs"

from charm_improve import config as improve_config  # noqa: E402
from charm_improve.interface import main  # noqa: E402
from charm_improve.runtime import discover, find_issue, live_trace, load_issues, propose, render_trace, traces  # noqa: E402

# Point every layer's copy of settings at the test folders.
_SETTINGS = replace(improve_config.settings, traces_dir=_TRACES, eval_runs_dir=_RUNS)
_PATCHES = [mock.patch(f"charm_improve.{layer}.settings", _SETTINGS) for layer in ("config", "repo")]


def setUpModule():
    for patch in _PATCHES:
        patch.start()


def tearDownModule():
    for patch in _PATCHES:
        patch.stop()


def write_live(name, rows):
    _TRACES.mkdir(parents=True, exist_ok=True)
    with (_TRACES / f"{name}.jsonl").open("a") as file:
        for row in rows:
            file.write(json.dumps(row) + "\n")


def version_before(path, rows):
    """The version a trace had when its last `rows` lines were not yet written."""
    return str(len(b"".join(path.read_bytes().splitlines(keepends=True)[:-rows])))


REJECTED_CHAT = [
    {"type": "user", "text": "Order more printer paper."},
    {"type": "text", "text": "Ordering from a new shop."},
    {"type": "tool", "id": "c1", "name": "browser_confirm_action", "input": "{\"label\": \"Place order\"}"},
    {"type": "approval", "id": "c1", "name": "browser_confirm_action", "input": "{\"label\": \"Place order\"}"},
    {"type": "decisions", "decisions": ["reject"]},
    # The runtime sends a paused call again when its turn resumes.
    {"type": "tool", "id": "c1", "name": "browser_confirm_action", "input": "{\"label\": \"Place order\"}"},
    {"type": "tool_result", "id": "c1", "output": "The user rejected this action."},
    {"type": "user", "text": "Ask me before you buy from a shop I haven't used."},
]


class FakeModel:
    """Finds one problem in any trace that has a rejected approval; groups by title."""

    def __init__(self):
        self.calls = []

    def json(self, system, user, schema):
        self.calls.append(schema["title"])
        if schema["title"] == "findings":
            if "-> user: reject" not in user:
                return {"findings": []}
            return {"findings": [{"title": "Buys from a new shop without asking", "problem": "Went to place an order.", "why_it_matters": "Spends money.", "quote": "Place order -> user: reject"}]}
        if schema["title"] == "change":
            self.calls.append("propose")
            self.user = user
            return {"rationale": "## Cause\nNo rule.", "writes": [{"path": "prompt.md", "text": "Ask first.\n"}]}
        known = [line.split(":")[0][2:] for line in user.split("<known_issues>")[1].splitlines() if line.startswith("- ")]
        count = user.split("<new_findings>")[1].count("\n") - 1
        return {"groups": [{"issue_id": known[0] if known else "", "title": "", "problem": "", "why_it_matters": "", "findings": list(range(count))}]}

    def text(self, system, user):
        raise AssertionError("not used")


class LiveTraceTest(unittest.TestCase):
    def test_events_become_turns(self):
        path = _TMP / "one.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in REJECTED_CHAT) + "\n{broken")
        trace = live_trace(path)
        self.assertEqual(trace["id"], "live:one")
        self.assertEqual(len(trace["turns"]), 2)
        steps = trace["turns"][0]["steps"]
        self.assertEqual([s["kind"] for s in steps], ["text", "tool", "approval"])
        self.assertEqual(steps[1]["output"], "The user rejected this action.")
        self.assertEqual(steps[2]["decision"], "reject")
        self.assertIn("-> user: reject", render_trace(trace)[0])

    def test_a_turn_waiting_for_an_answer_is_left_for_later(self):
        path = _TMP / "paused.jsonl"
        done = [{"type": "user", "text": "hi"}, {"type": "text", "text": "Hello!"}]
        path.write_text("".join(json.dumps(r) + "\n" for r in [*done, *REJECTED_CHAT[:4]]))
        paused = live_trace(path)
        self.assertEqual(len(paused["turns"]), 1)
        self.assertEqual(paused["version"], version_before(path, 4))
        # Once it is answered the whole turn is new: none of it was read before.
        with path.open("a") as file:
            file.write("".join(json.dumps(r) + "\n" for r in REJECTED_CHAT[4:7]))
        answered = live_trace(path, int(paused["version"]))
        self.assertEqual((len(answered["turns"]), answered["new_from"]), (2, 1))
        self.assertEqual(answered["turns"][1]["steps"][-1]["decision"], "reject")

    def test_a_report_after_review_is_read_with_its_turn_as_context(self):
        path = _TMP / "reported.jsonl"
        chat = [{"type": "user", "text": "Find me a flight to Lisbon."}, {"type": "text", "text": "Booked one for Friday."}]
        path.write_text("".join(json.dumps(r) + "\n" for r in chat))
        reviewed = live_trace(path)["version"]
        with path.open("a") as file:
            file.write(json.dumps({"type": "report", "problem": "It booked without asking.", "wanted": "Show me options first."}) + "\n")
        trace = live_trace(path, int(reviewed))
        self.assertEqual((len(trace["turns"]), trace["new_from"]), (2, 1))
        [part] = render_trace(trace)
        self.assertIn("--- turn 1 (reviewed before, context only) ---\n[user] Find me a flight to Lisbon.", part)
        self.assertIn("--- turn 2 ---\n[user report] What went wrong: It booked without asking. | What they wanted instead: Show me options first.", part)

    def test_a_report_while_an_approval_waits_stays_in_that_turn(self):
        path = _TMP / "reported-paused.jsonl"
        report = {"type": "report", "problem": "Wrong shop.", "wanted": ""}
        # Not answered yet: the report is still read, with the turn it is about.
        path.write_text("".join(json.dumps(r) + "\n" for r in [*REJECTED_CHAT[:4], report]))
        [turn] = live_trace(path)["turns"]
        self.assertEqual([s["kind"] for s in turn["steps"]], ["text", "tool", "approval", "report"])
        self.assertIn("[user report] What went wrong: Wrong shop. | What they wanted instead: (not said)", render_trace(live_trace(path))[0])
        # The answer that comes later still counts.
        with path.open("a") as file:
            file.write("".join(json.dumps(r) + "\n" for r in REJECTED_CHAT[4:7]))
        [turn] = live_trace(path)["turns"]
        self.assertEqual(turn["steps"][2]["decision"], "reject")

    def test_a_long_trace_is_read_in_parts(self):
        long_turn = {"user": "Go on.", "steps": [{"kind": "text", "text": "x" * 40_000}]}
        trace = {"id": "live:long", "source": "live", "version": "1", "turns": [long_turn] * 3, "new_from": 0, "notes": []}
        parts = render_trace(trace)
        self.assertEqual(len(parts), 3)
        self.assertTrue(all(len(part) < 80_000 for part in parts))
        for number, part in enumerate(parts, 1):
            self.assertIn(f"part {number} of 3", part)
            self.assertIn(f"--- turn {number} ---", part)  # Each turn is up for review once.
        self.assertIn("--- turn 2 (reviewed before, context only) ---", parts[2])
        self.assertEqual(render_trace({**trace, "new_from": 3}), [])

    def test_no_traces_folder_means_no_live_chats(self):
        with mock.patch("charm_improve.repo.settings", replace(_SETTINGS, traces_dir=None)):
            self.assertEqual(traces("live"), [])

    def test_a_call_sent_twice_is_one_step(self):
        path = _TMP / "search.jsonl"
        rows = [
            {"type": "user", "text": "Who won?"},
            {"type": "tool", "id": "s1", "name": "web_search", "input": ""},
            {"type": "tool", "id": "s1", "name": "web_search", "input": "who won"},
            {"type": "tool_result", "id": "s1", "output": "Results"},
        ]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        steps = live_trace(path)["turns"][0]["steps"]
        self.assertEqual([(s["input"], s["output"]) for s in steps], [("who won", "Results")])


class LoopTest(unittest.TestCase):
    def setUp(self):
        import shutil

        for folder in (_TRACES, _RUNS, _TMP / "improve"):
            shutil.rmtree(folder, ignore_errors=True)

    def test_discover_then_propose(self):
        write_live("chat-a", REJECTED_CHAT)
        write_live("chat-b", [{"type": "user", "text": "hi"}, {"type": "text", "text": "Hello!"}])
        model = FakeModel()
        read, findings, issues = discover(model)
        self.assertEqual(read, 2)
        self.assertEqual(len(findings), 1)
        self.assertEqual([(i["id"], i["count"]) for i in issues], [("I001", 1)])
        self.assertEqual(issues[0]["title"], "Buys from a new shop without asking")

        # Nothing new: no model calls.
        model = FakeModel()
        self.assertEqual(discover(model)[0], 0)
        self.assertEqual(model.calls, [])

        # A chat that grows is read again; a second chat with the same problem joins the same issue.
        write_live("chat-b", REJECTED_CHAT)
        read, findings, issues = discover(FakeModel())
        self.assertEqual(read, 1)
        self.assertEqual([(i["id"], i["count"]) for i in issues], [("I001", 2)])

        # Only the new turns of a chat that went on are up for review: the old ones are context.
        write_live("chat-a", [{"type": "user", "text": "Thanks."}, {"type": "text", "text": "Any time."}])
        grown = next(t for t in traces("live", {"live:chat-a": version_before(_TRACES / "chat-a.jsonl", 2)}) if t["id"] == "live:chat-a")
        self.assertEqual(grown["new_from"], 2)
        (text,) = render_trace(grown)
        self.assertIn("--- turn 2 (reviewed before, context only) ---", text)
        self.assertIn("--- turn 3 ---", text)
        self.assertIn("Report a problem only if an unmarked turn shows it", text)

        # Reading everything again replaces the evidence, it does not pile up.
        read, findings, issues = discover(FakeModel(), reread=True)
        self.assertEqual(read, 2)
        self.assertEqual([(i["id"], i["count"], len(i["evidence"])) for i in issues], [("I001", 2, 2)])

        # A problem no longer found on a full read keeps its issue and id, at count 0.
        quiet = FakeModel()
        quiet.json = lambda system, user, schema: {"findings": []}
        self.assertEqual([(i["id"], i["count"]) for i in discover(quiet, reread=True)[2]], [("I001", 0)])
        discover(FakeModel(), reread=True)

        # Propose reads the agent's source and the active harness, and writes a change file and a readable copy.
        from charm_improve.repo import save_issue

        harness = _TMP / "harness"
        (harness / "versions" / "v0").mkdir(parents=True)
        (harness / "active").write_text("v0\n")
        save_issue({**find_issue("I001"), "scenarios": [{"id": "I001-1", "verdict": "confirmed"}]})
        model = FakeModel()
        with mock.patch("charm_improve.repo.settings", replace(_SETTINGS, harness_store=harness)):
            made = propose("i001", model, lambda args: (0, '{"ok": true, "errors": []}', ""))
        text = made["markdown"].read_text()
        self.assertIn("# Proposal for I001", text)
        self.assertIn("## Cause", text)
        self.assertIn("live:chat-a", text)
        self.assertEqual(json.loads(made["change"].read_text())["origin"], ["I001-1"])
        self.assertIn('<file path="charm_agent/service/__init__.py">', model.user)
        self.assertIn("charm_agent/providers/browser.py", model.user)  # Named by the evidence.

    def test_eval_trials_are_traces(self):
        run = _RUNS / "20261206-1"
        run.mkdir(parents=True)
        trial = {
            "task_id": "buy", "trial": 1, "status": "fail",
            "checks": [{"type": "approval_requested", "passed": False, "detail": "never asked"}],
            "turns": [{"user": "Buy paper.", "steps": [{"kind": "approval", "name": "browser_confirm_action", "input": "x", "decision": "reject"}]}],
        }  # fmt: skip
        errored = {**trial, "trial": 2, "status": "error"}
        (run / "trials.jsonl").write_text(json.dumps(trial) + "\n" + json.dumps(errored) + "\n")
        found = traces("eval")
        self.assertEqual([t["id"] for t in found], ["eval:20261206-1:buy:1"])
        self.assertIn("Failed check approval_requested: never asked", render_trace(found[0])[0])

    def test_unplaced_findings_still_land(self):
        write_live("chat-a", REJECTED_CHAT)
        model = FakeModel()
        model.json = lambda system, user, schema: (
            FakeModel().json(system, user, schema) if schema["title"] == "findings" else {"groups": []}
        )
        self.assertEqual(len(discover(model)[2]), 1)

    def test_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["issues"]), 0)
        self.assertIn("No issues yet", out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(["propose", "I999"]), 1)
        self.assertIn("no issue", err.getvalue())
        self.assertEqual(load_issues(), [])
        with self.assertRaises(Exception):
            find_issue("I001")


class AgentTraceLogTest(unittest.TestCase):
    """The agent's runtime writes each live turn to a trace file."""

    def test_turn_is_logged(self):
        try:
            import deepagents  # noqa: F401
        except ImportError:
            self.skipTest("the agent's packages are not installed")
        import sys

        if "charm_agent.config" not in sys.modules:
            os.environ.setdefault("CHARM_VAULT_DIR", str(_TMP / "vault"))
            os.environ.setdefault("CHARM_AGENT_FILES_DIR", str(_TMP / "files"))
            os.environ["CHARM_TRACES_DIR"] = ""
        from charm_agent import runtime

        script = [
            [
                {"type": "text", "text": "Ordering "},
                {"type": "text", "text": "now."},
                {"type": "approval", "id": "c1", "name": "browser_confirm_action", "input": "{}"},
            ],
            [{"type": "text", "text": "Not ordered."}],
        ]

        async def events(graph_input, thread_id):
            for event in script.pop(0):
                yield event

        async def drain(stream):
            return [event async for event in stream]

        paused: list[dict] = []

        async def waits(thread_id):
            return paused

        folder = _TMP / "agent-traces"
        with (
            mock.patch.object(runtime, "settings", replace(runtime.settings, traces_dir=folder)),
            mock.patch.object(runtime, "_stream", events),
            mock.patch.object(runtime, "_paused", waits),
        ):
            got = asyncio.run(drain(runtime.run_turn(runtime.ChatRequest(thread_id="t-1", message="Buy paper."))))
            paused.append({"name": "browser_confirm_action"})
            asyncio.run(drain(runtime.resume_turn(runtime.ResumeRequest(thread_id="t-1", decisions=["reject"]))))
        self.assertEqual(len(got), 3)  # Events pass through unchanged.
        rows = [json.loads(line) for line in (folder / "t-1.jsonl").read_text().splitlines()]
        self.assertEqual([r["type"] for r in rows], ["session", "user", "text", "approval", "decisions", "text"])
        self.assertEqual(rows[2]["text"], "Ordering now.")
        self.assertEqual(rows[4]["decisions"], ["reject"])
        trace = live_trace(folder / "t-1.jsonl")
        # live_trace reads the leading session row as an empty turn of its own, so take the last turn.
        self.assertEqual(trace["turns"][-1]["steps"][1]["decision"], "reject")


if __name__ == "__main__":
    unittest.main()
