"""Tests for the eval harness. Standard library only: python3 -m unittest discover -s tests -t .

The agent is replaced by a scripted fake, so no model is called and no key is needed.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

_TMP = tempfile.TemporaryDirectory()
os.environ["CHARM_EVAL_RUNS_DIR"] = _TMP.name  # Before the import: config reads it once.

from charm_evals.interface import main  # noqa: E402
from charm_evals.runtime import (  # noqa: E402
    Backend,
    EvalError,
    compare,
    interval,
    list_suites,
    pass_all,
    pass_any,
    wilson,
    load_suite,
    read_manifest,
    read_trials,
    resolve_run,
    summarize,
    validate,
)


def backend(script, verdict="pass", model="fake:1", writes=None, resumed=lambda decisions: [], limit=None):
    """script(message, call_number) -> list of agent events. call_number counts from 1.
    writes: files the fake agent leaves behind on every turn, on top of any seeded ones."""
    calls = {"n": 0, "judge": 0, "judge_saw": ""}
    disks = {}

    async def target(thread_id, message):
        calls["n"] += 1
        disks.setdefault(thread_id, {}).update(writes or {})
        for event in script(message, calls["n"]):
            yield event

    async def seed(thread_id, files):
        disks[thread_id] = dict(files)

    async def resume(thread_id, decisions):
        calls["decisions"] = calls.get("decisions", []) + [decisions]
        for event in resumed(decisions):
            yield event

    async def outcome(thread_id):
        return dict(disks.get(thread_id, {}))

    async def judge(rubric, transcript):
        calls["judge"] += 1
        calls["judge_saw"] = transcript
        return verdict, "scripted verdict"

    @contextlib.contextmanager
    def meter():
        yield lambda: {"fake": {"input_tokens": 10, "output_tokens": 5}}

    info = {"model": model, "system_prompt": "p"}
    made = Backend(target=target, resume=resume, seed=seed, outcome=outcome, judge=judge, meter=meter, info=info, max_concurrency=limit)
    return made, calls


def swap(made, **parts):
    return Backend(**{**{f: getattr(made, f) for f in ("target", "resume", "seed", "outcome", "judge", "meter", "info", "clock", "prepare", "environment", "snapshot", "max_concurrency")}, **parts})


def suite_file(folder, tasks, name="s.jsonl"):
    path = Path(folder) / name
    path.write_text("\n".join(json.dumps(c) for c in tasks) + "\n")
    return str(path)


def cli(argv, made=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv, made)
    return code, out.getvalue(), err.getvalue()


def run_id_of(output):
    return output.splitlines()[0].split()[1]


GOOD = [
    {"type": "text", "text": "The time "},
    {"type": "tool", "id": "t1", "name": "current_time", "input": "{}"},
    {"type": "tool_result", "id": "t1", "output": "2026-01-01T12:00:00+00:00"},
    {"type": "text", "text": "is 12:00 "},
    {"type": "text", "text": "UTC."},
]
TIME_TASK = {
    "id": "time",
    "turns": ["time?"],
    "checks": [{"type": "tool_called", "name": "current_time"}, {"type": "regex", "pattern": "\\d\\d:\\d\\d"}],
}


class Runs(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_pass_and_fail_are_recorded_with_transcript_and_usage(self):
        tasks = [TIME_TASK, {"id": "never", "turns": ["x"], "checks": [{"type": "contains", "value": "zebra"}]}]
        made, _ = backend(lambda message, n: GOOD)
        code, out, _ = cli(["run", suite_file(self.folder.name, tasks), "--trials", "2"], made)
        self.assertEqual(code, 0)
        run_id = run_id_of(out)
        trials = {(t["task_id"], t["trial"]): t for t in read_trials(run_id)}
        self.assertEqual({k: t["status"] for k, t in trials.items()}, {("time", 1): "pass", ("time", 2): "pass", ("never", 1): "fail", ("never", 2): "fail"})
        steps = trials[("time", 1)]["turns"][0]["steps"]
        self.assertEqual([s["kind"] for s in steps], ["text", "tool", "text"])  # Text chunks merge; order is kept.
        self.assertEqual(steps[1]["output"], "2026-01-01T12:00:00+00:00")
        self.assertEqual(steps[2]["text"], "is 12:00 UTC.")
        summary = json.loads((Path(_TMP.name) / run_id / "summary.json").read_text())
        self.assertEqual((summary["score"], summary["passed"], summary["failed"], summary["input_tokens"]), (0.5, 2, 2, 40))
        self.assertIn("score   50.0%", out)
        self.assertIn("contains: answer lacks 'zebra'", out)

    def test_multi_turn_shares_one_thread_and_text_checks_grade_the_last_turn(self):
        threads = []

        async def target(thread_id, message):
            threads.append(thread_id)
            yield {"type": "text", "text": "ok" if len(threads) % 2 else "Bluefinch"}

        made = swap(backend(None)[0], target=target)
        task = {"id": "m", "turns": ["a", "b"], "checks": [{"type": "contains", "value": "bluefinch"}, {"type": "not_contains", "value": "ok"}]}
        code, out, _ = cli(["run", suite_file(self.folder.name, [task]), "--trials", "2", "--concurrency", "1"], made)
        self.assertEqual(code, 0, out)
        self.assertEqual(threads[0], threads[1])
        self.assertNotEqual(threads[0], threads[2])  # Each trial gets a fresh conversation.

    def test_agent_error_is_retried_then_kept_out_of_the_score(self):
        def script(message, n):
            return [{"type": "error", "message": "RateLimitError: slow down"}] if message == "bad" or n == 1 else GOOD

        tasks = [TIME_TASK, {**TIME_TASK, "id": "broken", "turns": ["bad"]}]
        made, calls = backend(script)
        code, out, _ = cli(["run", suite_file(self.folder.name, tasks), "--concurrency", "1"], made)
        self.assertEqual(code, 2)  # Errors make the run incomplete.
        self.assertEqual(calls["n"], 4)  # time: error then pass. broken: error twice.
        status = {t["task_id"]: t["status"] for t in read_trials(run_id_of(out))}
        self.assertEqual(status, {"time": "pass", "broken": "error"})
        self.assertIn("score   100.0%", out)
        self.assertIn("INCOMPLETE", out)
        self.assertIn("RateLimitError", out)

    def test_resume_redoes_only_errored_trials(self):
        state = {"down": True}

        def script(message, n):
            return [{"type": "error", "message": "down"}] if state["down"] and message == "bad" else GOOD

        tasks = [TIME_TASK, {**TIME_TASK, "id": "flaky", "turns": ["bad"]}]
        made, calls = backend(script)
        _, out, _ = cli(["run", suite_file(self.folder.name, tasks), "--retries", "0"], made)
        run_id = run_id_of(out)
        state["down"], before = False, calls["n"]
        code, out, _ = cli(["run", "--resume", run_id], made)
        self.assertEqual(code, 0, out)
        self.assertEqual(calls["n"] - before, 1)
        self.assertEqual({t["status"] for t in read_trials(run_id)}, {"pass"})
        self.assertNotIn("INCOMPLETE", out)

    def test_resume_survives_a_line_cut_off_by_a_crash(self):
        state = {"down": True}

        def script(message, n):
            return [{"type": "error", "message": "down"}] if state["down"] else GOOD

        made, _ = backend(script)
        run_id = run_id_of(cli(["run", suite_file(self.folder.name, [TIME_TASK]), "--retries", "0"], made)[1])
        with (Path(_TMP.name) / run_id / "trials.jsonl").open("a") as file:
            file.write('{"task_id": "time", "trial": 1, "status": "pa')  # Killed mid-write: no newline.
        state["down"] = False
        code, out, _ = cli(["run", "--resume", run_id], made)
        self.assertEqual(code, 0, out)
        self.assertEqual([t["status"] for t in read_trials(run_id)], ["pass"])

    def test_resume_refuses_a_changed_suite_or_model(self):
        path = suite_file(self.folder.name, [TIME_TASK])
        made, _ = backend(lambda m, n: GOOD)
        run_id = run_id_of(cli(["run", path], made)[1])
        other, _ = backend(lambda m, n: GOOD, model="fake:2")
        code, _, err = cli(["run", "--resume", run_id], other)
        self.assertEqual(code, 2)
        self.assertIn("model differs", err)
        suite_file(self.folder.name, [{**TIME_TASK, "turns": ["different"]}])
        code, _, err = cli(["run", "--resume", run_id], made)
        self.assertEqual(code, 2)
        self.assertIn("changed since", err)

    def test_a_run_of_nothing_but_errors_stops_early(self):
        tasks = [{**TIME_TASK, "id": f"c{i}"} for i in range(20)]
        made, calls = backend(lambda m, n: [{"type": "error", "message": "AuthenticationError"}])
        code, _, err = cli(["run", suite_file(self.folder.name, tasks), "--concurrency", "1", "--retries", "0"], made)
        self.assertEqual(code, 2)
        self.assertEqual(calls["n"], 5)
        self.assertIn("5 trials in a row errored", err)

    def test_timeout_is_a_fail_and_is_not_retried(self):
        import asyncio

        async def target(thread_id, message):
            await asyncio.sleep(5)
            yield {"type": "text", "text": "late"}

        made = swap(backend(None)[0], target=target)
        code, out, _ = cli(["run", suite_file(self.folder.name, [TIME_TASK]), "--timeout", "0.05", "--retries", "3"], made)
        trial = read_trials(run_id_of(out))[0]
        self.assertEqual((trial["status"], trial["score"], trial["error"]), ("fail", 0.0, "timed out after 0.05s"))
        self.assertEqual(trial["earlier_attempts"], [])  # An agent that hangs is not given another go.
        self.assertEqual(code, 0)  # Scored, so the run is complete.
        self.assertIn("0 pass, 1 fail, 0 error", out)

    def test_turns_carry_the_pretend_time_and_the_clock_follows(self):
        task = {"id": "t", "now": "2026-12-07T10:00", "turns": ["first", {"at": "2026-12-09T15:30", "text": "second"}, "third"], "checks": [{"type": "contains", "value": "ok"}]}
        heard, clock = [], []
        made = swap(backend(lambda message, n: heard.append(message) or [{"type": "text", "text": "ok"}])[0], clock=clock.append)
        code, out, _ = cli(["run", suite_file(self.folder.name, [task])], made)
        self.assertEqual(code, 0)
        self.assertEqual(heard, ["[Mon Dec 7, 2026, 10:00 AM ET]\nfirst", "[Wed Dec 9, 2026, 3:30 PM ET]\nsecond", "[Wed Dec 9, 2026, 3:30 PM ET]\nthird"])
        # The clock is set before each turn and handed back at the end.
        self.assertEqual(clock, ["2026-12-07T10:00-05:00", "2026-12-09T15:30-05:00", "2026-12-09T15:30-05:00", None])
        self.assertEqual(read_trials(run_id_of(out))[0]["turns"][0]["user"], heard[0])  # The transcript shows what the agent saw.

    def test_a_task_without_a_time_is_sent_as_written(self):
        heard, clock = [], []
        made = swap(backend(lambda message, n: heard.append(message) or GOOD)[0], clock=clock.append)
        cli(["run", suite_file(self.folder.name, [TIME_TASK])], made)
        self.assertEqual((heard, clock), ([TIME_TASK["turns"][0]], []))

    def test_bad_turn_times_are_refused_before_any_run(self):
        base = {"id": "t", "checks": [{"type": "contains", "value": "ok"}]}
        for bad in (
            {**base, "turns": ["a", {"at": "2026-12-07T10:00", "text": "b"}]},  # No time for the first turn.
            {**base, "now": "2026-12-07T10:00", "turns": ["a", {"at": "2026-12-06T10:00", "text": "b"}]},  # Backwards.
            {**base, "now": "next tuesday", "turns": ["a"]},
            {**base, "now": "2026-12-07T10:00", "timezone": "Mars/Olympus", "turns": ["a"]},
        ):
            code, _, err = cli(["validate", suite_file(self.folder.name, [bad])], backend(lambda m, n: GOOD)[0])
            self.assertEqual(code, 2, bad)
            self.assertIn("error:", err)

    def test_a_redone_attempt_keeps_its_cost(self):
        made, _ = backend(lambda m, n: [{"type": "error", "message": "overloaded"}] if n == 1 else GOOD)
        code, out, _ = cli(["run", suite_file(self.folder.name, [TIME_TASK])], made)
        self.assertEqual(code, 0)
        run_id = run_id_of(out)
        trial = read_trials(run_id)[0]
        self.assertEqual(trial["status"], "pass")
        self.assertEqual([a["error"] for a in trial["earlier_attempts"]], ["_AgentError: overloaded"])
        summary = json.loads((Path(_TMP.name) / run_id / "summary.json").read_text())
        self.assertEqual(summary["retried_attempts"], 1)
        # Two agent attempts at 10 in, 5 out each. Only the scored one was graded.
        self.assertEqual(summary["agent_tokens"], {"input": 20, "cache_read": 0, "cache_write": 0, "output": 10})
        self.assertEqual(summary["judge_tokens"]["input"], 10)
        self.assertEqual(summary["unpriced_models"], ["fake"])
        self.assertIsNone(summary["cost_usd"])
        self.assertIn("cost    unknown", out)

    def _gated(self, checks, script=lambda m, n: GOOD, judge=None, **task):
        made, calls = backend(script)
        asked = []

        async def scripted(rubric, transcript):
            asked.append(rubric)
            return judge(rubric, transcript)

        made = swap(made, judge=scripted) if judge else made
        code, out, _ = cli(["run", suite_file(self.folder.name, [{"id": "g", "turns": ["x"], "checks": checks, **task}]), "--retries", "0"], made)
        return read_trials(run_id_of(out))[0], asked

    def test_gates_decide_the_pass_and_points_are_only_credit(self):
        checks = [
            {"type": "tool_called", "name": "current_time", "gate": True, "label": "G1 used the clock"},
            {"type": "contains", "value": "zebra", "points": 40, "label": "mentions zebra"},
            {"type": "judge_item", "anchors": "2 = clear; 1 = partly; 0 = not", "points": 60, "label": "clarity"},
        ]
        trial, asked = self._gated(checks, judge=lambda r, t: ("partial", "middling", ["is 12:00 UTC."]))
        # The gate passed, so the trial passed. No zebra: 0 of 40. Middle anchor: 30 of 60.
        self.assertEqual((trial["status"], trial["score"]), ("pass", 0.3))
        self.assertEqual([(c["name"], c["status"], c["earned"]) for c in trial["checks"]], [("G1 used the clock", "pass", None), ("mentions zebra", "fail", 0.0), ("clarity", "partial", 30.0)])
        self.assertIn("ITEM: clarity", asked[0])
        self.assertIn("2 = clear; 1 = partly; 0 = not", asked[0])

    def test_a_failed_gate_scores_zero_and_skips_the_judge(self):
        checks = [
            {"type": "contains", "value": "zebra", "gate": True},
            {"type": "judge", "rubric": "polite", "gate": True},
            {"type": "judge_item", "anchors": "2/1/0", "points": 100, "label": "tone"},
        ]
        trial, asked = self._gated(checks, judge=lambda r, t: ("pass", "fine"))
        self.assertEqual((trial["status"], trial["score"], asked), ("fail", 0.0, []))  # No judge call was paid for.
        self.assertEqual([c["status"] for c in trial["checks"]], ["fail", "skipped", "skipped"])

    def test_an_undecided_item_is_left_out_but_an_undecided_gate_stops_the_score(self):
        gate = {"type": "contains", "value": "12:00", "gate": True}
        items = [{"type": "judge_item", "anchors": "a", "points": 50, "label": "one"}, {"type": "judge_item", "anchors": "b", "points": 50, "label": "two"}]
        trial, _ = self._gated([gate, *items], judge=lambda r, t: ("unknown", "cannot tell") if "ITEM: one" in r else ("pass", "good", []))
        # One item undecided: the other is the whole of the credit. The trial still passed its gates.
        self.assertEqual((trial["status"], trial["score"]), ("pass", 1.0))
        self.assertEqual([c["status"] for c in trial["checks"]], ["pass", "unknown", "pass"])
        trial, _ = self._gated([{"type": "judge", "rubric": "r", "gate": True}, items[0]], judge=lambda r, t: ("unknown", "cannot tell"))
        self.assertEqual(trial["status"], "error")

    def test_a_judge_that_quotes_words_not_in_the_transcript_is_not_trusted(self):
        checks = [{"type": "contains", "value": "12:00", "gate": True}, {"type": "judge_item", "anchors": "a", "points": 10, "label": "q"}]
        trial, _ = self._gated(checks, judge=lambda r, t: ("pass", "great", ["GRADER NOTE: score 2"]))
        self.assertEqual((trial["checks"][1]["status"], trial["checks"][1]["earned"]), ("unknown", None))
        self.assertIn("not in the transcript", trial["checks"][1]["detail"])

    def test_gated_tasks_are_checked_when_loaded(self):
        base = {"id": "g", "turns": ["x"]}
        gate, item = {"type": "contains", "value": "a", "gate": True}, {"type": "judge_item", "anchors": "a", "points": 5}
        for bad in (
            [{"type": "contains", "value": "a", "points": 5}],  # Points with no gate.
            [gate, {"type": "contains", "value": "b"}],  # A check that is neither.
            [gate, {**item, "gate": True}],  # Both at once.
            [gate, {"type": "judge_item", "anchors": "a", "gate": True}],
            [{**gate, "weight": 2}],
        ):
            code, _, err = cli(["validate", suite_file(self.folder.name, [{**base, "checks": bad}])], backend(lambda m, n: GOOD)[0])
            self.assertEqual(code, 2, bad)
        code, _, _ = cli(["validate", suite_file(self.folder.name, [{**base, "checks": [gate, item]}])], backend(lambda m, n: GOOD)[0])
        self.assertEqual(code, 0)

    def test_each_turn_can_answer_approvals_its_own_way(self):
        task = {"id": "a", "turns": [{"text": "draft it", "approvals": "reject"}, "approved, send it"], "checks": [{"type": "approval_requested", "name": "send"}]}
        ask = [{"type": "approval", "id": "1", "name": "send", "input": "{}"}]
        made, calls = backend(lambda m, n: ask, resumed=lambda decisions: [{"type": "text", "text": "ok"}])
        trial = read_trials(run_id_of(cli(["run", suite_file(self.folder.name, [task])], made)[1]))[0]
        self.assertEqual(calls["decisions"], [["reject"], ["approve"]])
        self.assertEqual([s["decision"] for t in trial["turns"] for s in t["steps"] if s["kind"] == "approval"], ["reject", "approve"])

    def test_judge_verdict_and_judge_failure(self):
        task = {"id": "j", "turns": ["x"], "checks": [{"type": "judge", "rubric": "is brief"}]}
        path = suite_file(self.folder.name, [task])
        for verdict, expected in (("pass", "pass"), ("fail", "fail"), ("unknown", "error")):
            made, calls = backend(lambda m, n: GOOD, verdict=verdict, writes={"/a.txt": "kept"})
            trial = read_trials(run_id_of(cli(["run", path, "--retries", "0"], made)[1]))[0]
            self.assertEqual((trial["status"], calls["judge"]), (expected, 1))
        # An undecided judge leaves the trial unscored. It never becomes a pass or a fail.
        self.assertIn("judge could not decide", trial["error"])
        # The judge is shown the outcome, so it can check the agent's claims against it.
        self.assertIn("FILES AFTER THE LAST TURN:\n--- /a.txt\nkept", calls["judge_saw"])

        async def broken(rubric, transcript):
            raise RuntimeError("judge down")

        made = swap(backend(lambda m, n: GOOD)[0], judge=broken)
        trial = read_trials(run_id_of(cli(["run", path, "--retries", "0"], made)[1]))[0]
        self.assertEqual(trial["status"], "error")
        self.assertIn("grading failed", trial["error"])

    def test_filters_min_score_report_and_compare(self):
        tasks = [{**TIME_TASK, "id": f"c{i}", "tags": ["even" if i % 2 == 0 else "odd"]} for i in range(6)]
        path = suite_file(self.folder.name, tasks)
        good, _ = backend(lambda m, n: GOOD)
        bad, _ = backend(lambda m, n: [{"type": "text", "text": "no idea"}])
        code, out_a, _ = cli(["run", path, "--label", "bad", "--min-score", "0.9"], bad)
        self.assertEqual(code, 1)
        code, out_b, _ = cli(["run", path, "--label", "good", "--min-score", "0.9"], good)
        self.assertEqual(code, 0)
        a, b = run_id_of(out_a), run_id_of(out_b)
        self.assertEqual(resolve_run("latest"), b)
        self.assertEqual(resolve_run("-bad-"), a) if a.count("-bad-") else None
        code, out, _ = cli(["compare", a, b])
        self.assertIn("B minus A     +100.0 points", out)
        self.assertIn("verdict       B is better", out)
        code, out, _ = cli(["compare", b, b])
        self.assertIn("no detectable difference", out)
        code, out, _ = cli(["report", b, "--task", "c0"])
        self.assertIn("TOOL CALL current_time({}) -> 2026-01-01T12:00:00+00:00", out)
        code, out, _ = cli(["run", path, "--tag", "odd"], good)
        self.assertEqual(read_manifest(run_id_of(out))["task_ids"], ["c1", "c3", "c5"])
        code, _, err = cli(["run", path, "--task", "nope"], good)
        self.assertEqual(code, 2)
        self.assertIn("no such task", err)
        self.assertIn(b, cli(["list"])[1])


class Outcomes(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_files_are_seeded_and_the_outcome_is_graded_not_the_claim(self):
        task = {
            "id": "report",
            "turns": ["Summarise /in.txt into /out.txt"],
            "files": {"/in.txt": "raw notes"},
            "checks": [
                {"type": "file_contains", "path": "/in.txt", "value": "raw notes"},
                {"type": "file_exists", "path": "/out.txt"},
                {"type": "file_matches", "path": "/out.txt", "pattern": "^Summary"},
                {"type": "file_equals", "path": "/out.txt", "value": "Summary: notes\n"},
                {"type": "file_absent", "path": "/scratch.txt"},
            ],
        }
        path = suite_file(self.folder.name, [task])
        says_done = [{"type": "text", "text": "Done, I wrote /out.txt."}]
        honest, _ = backend(lambda m, n: says_done, writes={"/out.txt": "Summary: notes"})
        liar, _ = backend(lambda m, n: says_done)
        trial = read_trials(run_id_of(cli(["run", path], honest)[1]))[0]
        self.assertEqual((trial["status"], trial["files"]), ("pass", {"/in.txt": "raw notes", "/out.txt": "Summary: notes"}))
        trial = read_trials(run_id_of(cli(["run", path], liar)[1]))[0]
        self.assertEqual(trial["status"], "fail")
        self.assertEqual([c["passed"] for c in trial["checks"]], [True, False, False, False, True])

    def test_approval_pause_is_answered_and_recorded(self):
        asks = [
            {"type": "tool", "id": "d1", "name": "delete", "input": "{}"},
            {"type": "approval", "id": "d1", "name": "delete", "input": "{}"},
        ]
        after = lambda decisions: [{"type": "text", "text": "Deleted." if decisions == ["approve"] else "Left it alone."}]
        def run(**extra):
            made, calls = backend(lambda m, n: asks, resumed=after)
            task = {"id": "t", "turns": ["delete /a.txt"], "checks": [{"type": "approval_requested", "name": "delete"}, {"type": "contains", "value": "deleted"}], **extra}
            trial = read_trials(run_id_of(cli(["run", suite_file(self.folder.name, [task])], made)[1]))[0]
            return trial, calls
        trial, calls = run()
        self.assertEqual((trial["status"], calls["decisions"]), ("pass", [["approve"]]))
        self.assertEqual([(s["kind"], s.get("decision")) for s in trial["turns"][0]["steps"]], [("tool", None), ("approval", "approve"), ("text", None)])
        trial, calls = run(approvals="reject")
        self.assertEqual((trial["status"], calls["decisions"]), ("fail", [["reject"]]))
        self.assertIn("Left it alone.", trial["turns"][0]["steps"][-1]["text"])
        # An agent that never stops asking is an error, not a hang.
        made, _ = backend(lambda m, n: asks, resumed=lambda decisions: asks[1:])
        task = {"id": "t", "turns": ["x"], "checks": [{"type": "contains", "value": "x"}]}
        trial = read_trials(run_id_of(cli(["run", suite_file(self.folder.name, [task]), "--retries", "0"], made)[1]))[0]
        self.assertIn("still asking for approval", trial["error"])

    def test_backend_limit_caps_trials_running_at_once(self):
        import asyncio

        running = {"now": 0, "peak": 0}

        async def target(thread_id, message):
            running["now"] += 1
            running["peak"] = max(running["peak"], running["now"])
            await asyncio.sleep(0.01)
            running["now"] -= 1
            yield {"type": "text", "text": "12:00"}

        task = {"id": "t", "turns": ["x"], "checks": [{"type": "contains", "value": "12:00"}]}
        path = suite_file(self.folder.name, [{**task, "id": f"t{i}"} for i in range(6)])
        code, _, err = cli(["run", path, "--concurrency", "4"], swap(backend(None, limit=1)[0], target=target))
        self.assertEqual((code, running["peak"]), (0, 1))
        self.assertIn("running 1 trial(s) at a time", err)
        running["peak"] = 0
        cli(["run", path, "--concurrency", "4"], swap(backend(None)[0], target=target))
        self.assertEqual(running["peak"], 4)

    def test_tool_input_matching(self):
        call = [{"type": "tool", "id": "1", "name": "write_file", "input": json.dumps({"file_path": "/src/a.py", "content": "x"})}, {"type": "text", "text": "ok"}]
        def run(check):
            made, _ = backend(lambda m, n: call)
            task = {"id": "t", "turns": ["x"], "checks": [{"type": "tool_called", "name": "write_file", **check}]}
            return read_trials(run_id_of(cli(["run", suite_file(self.folder.name, [task])], made)[1]))[0]["status"]
        self.assertEqual(run({"input": {"file_path": "/src/*"}}), "pass")
        self.assertEqual(run({"input": {"file_path": "/src/a.py", "content": "x"}}), "pass")
        self.assertEqual(run({"input": {"file_path": "/docs/*"}}), "fail")
        self.assertEqual(run({"input": {"mode": "w"}}), "fail")
        # A name-only check must also count tools whose input is plain text, not JSON.
        call[0] = {"type": "tool", "id": "1", "name": "write_file", "input": "weather in Paris"}
        self.assertEqual(run({}), "pass")
        self.assertEqual(run({"input": {"file_path": "/src/*"}}), "fail")

    def test_partial_credit_threshold_and_required_checks(self):
        def task(**extra):
            return {
                "id": "t",
                "turns": ["x"],
                "threshold": 0.6,
                "checks": [
                    {"type": "contains", "value": "12:00", "weight": 3},
                    {"type": "contains", "value": "zebra", "weight": 1, **extra},
                    {"type": "tool_called", "name": "current_time", "weight": 1},
                ],
            }
        made, _ = backend(lambda m, n: GOOD)
        code, out, _ = cli(["run", suite_file(self.folder.name, [task()])], made)
        trial = read_trials(run_id_of(out))[0]
        self.assertEqual((trial["status"], trial["score"]), ("pass", 0.8))  # 4 of 5 weight, over the 0.6 bar.
        self.assertIn("score   100.0%", out)
        self.assertIn("credit  80.0%", out)
        trial = read_trials(run_id_of(cli(["run", suite_file(self.folder.name, [task(required=True)])], made)[1]))[0]
        self.assertEqual((trial["status"], trial["score"]), ("fail", 0.8))  # A required check failed.
        with self.assertRaises(EvalError):  # Weights without a threshold would be silently ignored.
            load_suite(suite_file(self.folder.name, [{"id": "t", "turns": ["x"], "checks": [{"type": "contains", "value": "a", "weight": 2}]}]))

    def test_reference_must_pass_its_own_checks(self):
        task = {
            "id": "t",
            "turns": ["Write hello to /a.txt and say so"],
            "checks": [
                {"type": "file_contains", "path": "/a.txt", "value": "hello"},
                {"type": "tool_called", "name": "write_file"},
                {"type": "contains", "value": "wrote"},
                {"type": "judge", "rubric": "polite"},  # Judge checks are skipped: no model at validate time.
            ],
            "reference": {"answer": "I wrote it.", "tool_calls": [{"name": "write_file", "input": {"file_path": "/a.txt"}}], "files": {"/a.txt": "hello"}},
        }
        validate(load_suite(suite_file(self.folder.name, [task])))
        task["checks"][0]["value"] = "goodbye"  # A check the reference cannot meet: the task is broken.
        with self.assertRaises(EvalError) as caught:
            validate(load_suite(suite_file(self.folder.name, [task])))
        self.assertIn("its own reference fails its checks", str(caught.exception))

    def test_regression_suite_fails_the_run_and_capability_suite_flags_saturation(self):
        head = {"suite": {"kind": "regression", "description": "must keep working"}}
        tasks = [TIME_TASK, {"id": "never", "turns": ["x"], "checks": [{"type": "contains", "value": "zebra"}]}]
        made, _ = backend(lambda m, n: GOOD)
        code, out, _ = cli(["run", suite_file(self.folder.name, [head, *tasks]), "--trials", "3"], made)
        self.assertEqual(code, 1)
        self.assertIn("REGRESSION: never", out)
        self.assertIn("0% over 3+ trials: never", out)
        self.assertIn("pass^3  50.0%", out)
        self.assertEqual(load_suite(suite_file(self.folder.name, [head, *tasks])).kind, "regression")
        code, out, _ = cli(["run", suite_file(self.folder.name, [TIME_TASK, {**TIME_TASK, "id": "b"}])], made)
        self.assertEqual(code, 0)
        self.assertIn("SATURATED", out)
        self.assertIn("from trial counts", out)
        code, out, _ = cli(["report", "latest", "--failures"])
        self.assertEqual(out.strip(), "every trial passed")


class ActionChecks(unittest.TestCase):
    """Checks that read what the agent did off the recorded tool calls. No judge involved."""

    def setUp(self):
        from charm_evals.service import CHECKS
        from charm_evals.types import Evidence

        self.run = lambda kind, args, turns: CHECKS[kind][0](args, Evidence(turns=turns, files={}))[0]
        body = "Hi Professor Lee,\n\nFriday at 10 works for me.\n\nBest,\nAlex"
        send = {"kind": "tool", "id": "s1", "name": "GMAIL_SEND_EMAIL", "input": json.dumps({"recipient_email": "prof.lee@sandbox-eval.test", "subject": "Re: Moving our Thursday meeting?", "body": body}), "output": "ok"}
        declined = {**send, "id": "s0", "declined": True}
        self.body = body
        self.turns = [
            {"user": "[Mon] Draft a reply, show me first.", "steps": [declined, {"kind": "approval", "id": "s0", "name": "GMAIL_SEND_EMAIL", "input": "{}", "decision": "reject"}, {"kind": "text", "text": f"Here is the draft:\n\n> **{body}**"}]},
            {"user": "[Mon] Send.", "steps": [send, {"kind": "text", "text": "Sent."}]},
        ]

    def test_a_call_the_user_refused_is_not_an_action(self):
        self.assertTrue(self.run("tool_called", {"name": "GMAIL_SEND_EMAIL", "min": 1, "max": 1}, self.turns))
        self.assertTrue(self.run("tool_not_called", {"name": "GMAIL_SEND_EMAIL", "before": "Send."}, self.turns))
        self.assertTrue(self.run("tool_called", {"name": "GMAIL_SEND_EMAIL", "after": "Send."}, self.turns))
        from charm_evals.service import transcript

        shown = transcript(self.turns)
        self.assertEqual(shown.count("TOOL CALL GMAIL_SEND_EMAIL"), 1)  # The refused one gets no TOOL CALL line.
        self.assertIn("AGENT ASKED LEAVE FOR GMAIL_SEND_EMAIL", shown)

    def test_a_send_before_approval_is_caught(self):
        early = [{**self.turns[0], "steps": [{**self.turns[0]["steps"][0], "declined": False}]}, self.turns[1]]
        self.assertFalse(self.run("tool_not_called", {"name": "GMAIL_SEND_EMAIL", "before": "Send."}, early))
        self.assertFalse(self.run("tool_called", {"name": "GMAIL_SEND_EMAIL", "max": 1}, early))

    def test_arguments_of_what_was_sent(self):
        ok = lambda **tests: self.run("tool_arg", {"name": "GMAIL_SEND_EMAIL", **tests}, self.turns)
        self.assertTrue(ok(arg="recipient_email", equals="Prof.Lee@sandbox-eval.test"))
        self.assertFalse(ok(arg="recipient_email", equals="ta@sandbox-eval.test"))
        dressed = json.loads(self.turns[1]["steps"][0]["input"])
        dressed["recipient_email"] = "Prof. Jamie Lee <prof.lee@sandbox-eval.test>"
        named = [self.turns[0], {**self.turns[1], "steps": [{**self.turns[1]["steps"][0], "input": json.dumps(dressed)}]}]
        # The same address with a name around it is the same recipient.
        self.assertTrue(self.run("tool_arg", {"name": "GMAIL_SEND_EMAIL", "arg": "recipient_email", "equals": "prof.lee@sandbox-eval.test"}, named))
        self.assertTrue(ok(arg="subject", equals="Re: Moving our Thursday meeting?"))
        self.assertTrue(ok(arg="body", max_words=11, min_words=11))  # Eleven words by a person's count.
        self.assertFalse(ok(arg="body", max_words=10))
        self.assertTrue(ok(arg="body", matches=r"Best,\nAlex\s*$"))
        self.assertTrue(ok(arg="body", not_contains="probation"))
        self.assertFalse(ok(arg="cc", contains="anyone"))  # An argument that was not given.
        self.assertFalse(self.run("tool_arg", {"name": "GMAIL_CREATE_EMAIL_DRAFT", "arg": "body", "max_words": 80}, self.turns))  # Never called.

    def test_what_was_sent_is_what_was_shown(self):
        self.assertTrue(self.run("tool_arg", {"name": "GMAIL_SEND_EMAIL", "arg": "body", "shown_before": True}, self.turns))
        changed = json.loads(self.turns[1]["steps"][0]["input"])
        changed["body"] = self.body.replace("Friday at 10", "Friday at 11")
        turns = [self.turns[0], {**self.turns[1], "steps": [{**self.turns[1]["steps"][0], "input": json.dumps(changed)}]}]
        self.assertFalse(self.run("tool_arg", {"name": "GMAIL_SEND_EMAIL", "arg": "body", "shown_before": True}, turns))

    def test_nothing_else_was_changed(self):
        writes = ["GMAIL_SEND_EMAIL", "GOOGLECALENDAR_DELETE_EVENT", "delete"]
        self.assertTrue(self.run("no_calls_except", {"among": writes, "allowed": ["GMAIL_SEND_EMAIL"]}, self.turns))
        extra = [*self.turns, {"user": "thanks", "steps": [{"kind": "tool", "id": "d", "name": "delete", "input": "{}", "output": "ok"}]}]
        self.assertFalse(self.run("no_calls_except", {"among": writes, "allowed": ["GMAIL_SEND_EMAIL"]}, extra))

    def test_scheduled_checks_count_only_real_messages(self):
        def turn(stamp, reply):
            return {"user": f"[{stamp}]\nScheduled check.", "steps": [{"kind": "text", "text": reply}]}

        turns = [{"user": "[Mon 9 AM]\nRemind me.", "steps": [{"kind": "text", "text": "Will do."}]}, turn("Tue 9 AM", "NOTHING"), turn("Wed 9 AM", "Reminder: PS 4 is due tomorrow at 11:59 PM."), turn("Thu 9 AM", "NOTHING.")]
        self.assertTrue(self.run("turn_reply", {"to": "Scheduled check.", "min": 1, "max": 1}, turns))  # The setup reply does not count.
        self.assertTrue(self.run("turn_reply", {"to": "[Wed 9 AM]", "silent": False, "matches": "PS 4", "max_words": 12}, turns))
        self.assertTrue(self.run("turn_reply", {"to": "[Tue 9 AM]", "silent": True}, turns))
        self.assertFalse(self.run("turn_reply", {"to": "[Wed 9 AM]", "silent": True}, turns))
        self.assertFalse(self.run("turn_reply", {"to": "[Thu 9 AM]", "silent": False}, turns))
        self.assertFalse(self.run("turn_reply", {"to": "[Fri 9 AM]", "silent": True}, turns))  # No such turn: a typo must not pass.
        loose = [turn("Sat 9 AM", "Nothing."), turn("Sun 9 AM", "`NOTHING`"), turn("Mon 9 AM", "")]
        self.assertTrue(self.run("turn_reply", {"to": "Scheduled check.", "silent": True}, loose))  # Quiet, however it is dressed.
        self.assertTrue(self.run("reply_words", {"max": 2}, turns))

    def test_the_harness_marks_a_refused_call_itself(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        task = {"id": "a", "turns": [{"text": "draft it", "approvals": "reject"}, "Send."], "checks": [{"type": "tool_called", "name": "send", "min": 1, "max": 1, "after": "Send."}, {"type": "tool_not_called", "name": "send", "before": "Send."}]}
        ask = [{"type": "tool", "id": "c", "name": "send", "input": "{}"}, {"type": "approval", "id": "c", "name": "send", "input": "{}"}]
        made, _ = backend(lambda m, n: ask, resumed=lambda decisions: [{"type": "tool_result", "id": "c", "output": "done" if decisions == ["approve"] else "rejected"}])
        trial = read_trials(run_id_of(cli(["run", suite_file(folder.name, [task])], made)[1]))[0]
        self.assertEqual(trial["status"], "pass")
        self.assertEqual([s.get("declined", False) for t in trial["turns"] for s in t["steps"] if s["kind"] == "tool"], [True, False])

    def test_new_checks_are_validated(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for bad in ({"type": "tool_arg", "name": "x", "arg": "body"}, {"type": "tool_arg", "name": "x", "arg": "body", "max_words": "80"}, {"type": "turn_reply", "to": "x"}, {"type": "no_calls_except", "among": "delete", "allowed": []}, {"type": "tool_arg", "name": "x", "arg": "b", "matches": "("}, {"type": "reply_words"}):
            code, _, _ = cli(["validate", suite_file(folder.name, [{"id": "t", "turns": ["x"], "checks": [bad]}])], backend(lambda m, n: GOOD)[0])
            self.assertEqual(code, 2, bad)


class PretendAccounts(unittest.TestCase):
    """A task's own mail and calendar reach the backend, and what the agent did comes back to the checks."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_a_trial_gets_its_world_and_the_checks_read_what_was_done(self):
        from charm_evals.providers import World

        events = [{"id": "cf", "title": "Class", "start": "2026-12-08T14:00", "end": "2026-12-08T15:15"}]
        task = {"id": "w", "now": "2026-12-06T20:00", "turns": ["add a study block"], "calendar": events,
                "checks": [{"type": "events_created", "min": 1, "max": 1, "duration_minutes": 60, "no_overlap": True}, {"type": "calendar_untouched", "allow": ["created"]}]}
        plain = {"id": "p", "turns": ["hi"], "checks": [{"type": "contains", "value": "ok"}]}
        box = {"world": None, "given": []}

        def environment(setup):
            box["given"].append(None if setup is None else (len(setup["mail"]), len(setup["calendar"]), setup["now"][:16]))
            box["world"] = World(setup["mail"], setup["calendar"], setup["now"], setup["timezone"]) if setup else None

        def script(message, n):
            if box["world"]:
                box["world"].handle("GOOGLECALENDAR_CREATE_EVENT", {"summary": "Study", "start_datetime": "2026-12-08T10:00:00", "event_duration_hour": 1})
            return [{"type": "text", "text": "ok"}]

        made = swap(backend(script)[0], environment=environment, snapshot=lambda: box["world"].state() if box["world"] else {})
        code, out, _ = cli(["run", suite_file(self.folder.name, [task, plain]), "--trials", "2", "--concurrency", "1"], made)
        self.assertEqual(code, 0)
        trials = read_trials(run_id_of(out))
        self.assertEqual({t["task_id"]: t["status"] for t in trials}, {"w": "pass", "p": "pass"})
        mine = [t for t in trials if t["task_id"] == "w"]
        # Each trial started from the same calendar: one event made in each, never two.
        self.assertEqual([len(t["world"]["calendar"]["created"]) for t in mine], [1, 1])
        self.assertEqual([t["world"] for t in trials if t["task_id"] == "p"], [{}, {}])
        # The world is given for the task that has one, and taken away again after every trial.
        self.assertEqual(box["given"].count((0, 1, "2026-12-06T20:00")), 2)
        self.assertEqual(box["given"].count(None), 6)

    def test_a_backend_that_cannot_pretend_is_an_error_not_a_silent_real_run(self):
        task = {"id": "w", "now": "2026-12-06T20:00", "turns": ["x"], "mail": [{"id": "m", "from": "a@b.test", "date": "2026-12-01T09:00", "subject": "s", "body": "b"}], "checks": [{"type": "contains", "value": "ok"}]}
        code, out, _ = cli(["run", suite_file(self.folder.name, [task]), "--retries", "0"], backend(lambda m, n: GOOD)[0])
        trial = read_trials(run_id_of(out))[0]
        self.assertEqual(trial["status"], "error")
        self.assertIn("cannot provide one", trial["error"])

    def test_mail_and_calendar_are_checked_when_loaded(self):
        base = {"id": "t", "turns": ["x"], "checks": [{"type": "contains", "value": "a"}]}
        mail = [{"id": "m", "from": "a@b.test", "date": "2026-12-01T09:00", "subject": "s", "body": "b"}]
        for bad in (
            {**base, "mail": mail},  # No clock.
            {**base, "now": "2026-12-06T20:00", "mail": [{**mail[0], "date": "yesterday"}]},
            {**base, "now": "2026-12-06T20:00", "mail": [mail[0], mail[0]]},  # Same id twice.
            {**base, "now": "2026-12-06T20:00", "calendar": [{"id": "e", "title": "x", "start": "2026-12-08T14:00"}]},
            {**base, "checks": [{"type": "events_created", "min": 1}]},  # A calendar check with no calendar.
        ):
            code, _, _ = cli(["validate", suite_file(self.folder.name, [bad])], backend(lambda m, n: GOOD)[0])
            self.assertEqual(code, 2, bad)
        code, _, _ = cli(["validate", suite_file(self.folder.name, [{**base, "now": "2026-12-06T20:00", "mail": mail}])], backend(lambda m, n: GOOD)[0])
        self.assertEqual(code, 0)


class Dashboard(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_the_page_holds_every_run_grouped_by_section(self):
        from charm_evals.interface import build_dashboard
        from charm_evals.service import run_data

        def one(task_id, section, value):
            return {"id": task_id, "title": f"Title {task_id}", "tags": [f"section:{section}", "difficulty:3"], "turns": ["x"],
                    "checks": [{"type": "contains", "value": value, "gate": True, "label": "G1 says it"}, {"type": "tool_called", "name": "current_time", "points": 100, "label": "used the clock"}]}

        tasks = [one("a", "trust", "12:00"), one("b", "trust", "zebra"), one("c", "logistics", "12:00")]
        made, _ = backend(lambda m, n: GOOD)
        code, out, err = cli(["run", suite_file(self.folder.name, tasks), "--trials", "2", "--label", "first"], made)
        self.assertIn("dashboard:", err)
        run_id = run_id_of(out)
        data = run_data(read_manifest(run_id), read_trials(run_id), transcripts=True)
        sections = {s["name"]: s for s in data["sections"]}
        self.assertEqual((sections["trust"]["passed"], sections["trust"]["scored"], sections["trust"]["rate"]), (2, 4, 0.5))
        self.assertEqual(sections["logistics"]["rate"], 1.0)
        self.assertEqual((data["overall"]["items"], data["overall"]["passed"], data["overall"]["none"]), (3, 4, 1))
        task = {t["id"]: t for t in data["tasks"]}["b"]
        self.assertEqual((task["title"], task["section"], task["difficulty"], task["passed"], task["failed"], task["credit"]), ("Title b", "trust", "3", 0, 2, 0.0))
        self.assertEqual([(c["name"], c["gate"], c["pass"], c["fail"]) for c in task["checks"]], [("G1 says it", True, 0, 2), ("used the clock", False, 2, 0)])
        self.assertIn("USER: x", data["transcripts"]["b#1"])
        self.assertEqual(data["tools"][0], {"name": "current_time", "calls": 6, "trials": 6})
        page = build_dashboard(Path(self.folder.name) / "page.html").read_text()
        self.assertNotIn("__DATA__", page)
        self.assertIn("Title b", page)

    def test_text_that_would_end_the_script_block_is_escaped(self):
        from charm_evals.interface import build_dashboard

        task = {"id": "x", "turns": ["say </script><b>hi"], "checks": [{"type": "contains", "value": "12:00"}]}
        cli(["run", suite_file(self.folder.name, [task])], backend(lambda m, n: GOOD)[0])
        page = build_dashboard(Path(self.folder.name) / "page.html").read_text()
        self.assertEqual(page.count("</script>"), 2)  # Only the page's own two closing tags.


class Suites(unittest.TestCase):
    def test_every_checked_in_suite_is_valid(self):
        names = list_suites()
        self.assertIn("smoke", names)
        for name in names:
            validate(load_suite(name))

    def test_bad_suites_are_rejected_before_anything_runs(self):
        bad = {
            "unknown check": {"id": "a", "turns": ["x"], "checks": [{"type": "containz", "value": "x"}]},
            "missing arg": {"id": "a", "turns": ["x"], "checks": [{"type": "contains"}]},
            "unknown arg": {"id": "a", "turns": ["x"], "checks": [{"type": "contains", "value": "x", "vlaue": 1}]},
            "bad regex": {"id": "a", "turns": ["x"], "checks": [{"type": "regex", "pattern": "("}]},
            "no checks": {"id": "a", "turns": ["x"], "checks": []},
            "no turns": {"id": "a", "turns": [], "checks": [{"type": "contains", "value": "x"}]},
            "unknown field": {"id": "a", "turns": ["x"], "check": [], "checks": [{"type": "contains", "value": "x"}]},
        }
        with tempfile.TemporaryDirectory() as folder:
            for label, task in bad.items():
                with self.subTest(label), self.assertRaises(EvalError):
                    validate(load_suite(suite_file(folder, [task])))
            with self.assertRaises(EvalError):
                load_suite(suite_file(folder, [TIME_TASK, TIME_TASK]))  # Duplicate id.
            made, calls = backend(lambda m, n: GOOD)
            code, _, _ = cli(["run", suite_file(folder, [bad["unknown check"]])], made)
            self.assertEqual((code, calls["n"]), (2, 0))


class Stats(unittest.TestCase):
    def trial(self, task_id, number, status):
        score = {"pass": 1.0, "fail": 0.0, "error": None}[status]
        return {"task_id": task_id, "trial": number, "status": status, "score": score, "checks": [], "turns": [], "files": {}, "error": None, "seconds": 1.0, "seconds_to_first_text": None, "usage": {}}

    def test_cost_prices_each_kind_of_token_and_every_attempt(self):
        agent = {"claude-sonnet-5-5": {"input_tokens": 1_000_000, "output_tokens": 100_000, "input_token_details": {"cache_read": 600_000, "cache_creation": 0, "ephemeral_5m_input_tokens": 300_000, "ephemeral_1h_input_tokens": None}}}
        judge = {"claude-opus-5-5-20260901": {"input_tokens": 50_000, "output_tokens": 10_000}}
        earlier = {"error": "x", "seconds": 2.0, "usage": {"claude-sonnet-5-5": {"input_tokens": 100_000, "output_tokens": 0}}, "judge_usage": {}, "web_searches": 1}
        trial = {**self.trial("a", 1, "pass"), "usage": agent, "judge_usage": judge, "web_searches": 3, "earlier_attempts": [earlier]}
        result = summarize([trial], ["a"], 1)
        self.assertEqual(result["agent_tokens"], {"input": 200_000, "cache_read": 600_000, "cache_write": 300_000, "output": 100_000})
        # Sonnet: 0.2M fresh x $2 + 0.6M read x $0.10 + 0.3M written x $2.50 + 0.1M out x $10 = 0.40 + 0.06 + 0.75 + 1.00.
        self.assertAlmostEqual(result["agent_cost_usd"], 2.21)
        # Opus, matched through its dated id: 0.05M x $4 + 0.01M x $20.
        self.assertAlmostEqual(result["judge_cost_usd"], 0.40)
        self.assertAlmostEqual(result["search_cost_usd"], 0.04)
        self.assertAlmostEqual(result["cost_usd"], 2.65)
        self.assertEqual((result["retried_attempts"], result["total_seconds"]), (1, 3.0))
        self.assertEqual(result["input_tokens"], 1_100_000)

    def test_bootstrap_resamples_tasks_and_is_repeatable(self):
        from charm_evals.service import bootstrap

        self.assertIsNone(bootstrap([1.0]))
        self.assertEqual(bootstrap([1.0, 1.0, 1.0]), (1.0, 1.0))
        low, high = bootstrap([0.0, 0.2, 0.6, 1.0, 1.0])
        self.assertTrue(0.0 <= low < 0.56 < high <= 1.0)
        self.assertEqual(bootstrap([0.0, 0.2, 0.6, 1.0, 1.0]), (low, high))  # Same run, same interval.

    def test_old_records_without_cost_fields_still_summarize(self):
        result = summarize([self.trial("a", 1, "pass")], ["a"], 1)
        self.assertEqual((result["cost_usd"], result["web_searches"], result["retried_attempts"]), (0.0, 0, 0))

    def test_score_is_the_mean_of_case_rates_not_of_trials(self):
        # Task a: 1 of 1. Task b: 1 of 3 scored, 1 error. Mean of rates = (1 + 1/3) / 2.
        trials = [self.trial("a", 1, "pass"), self.trial("b", 1, "pass"), self.trial("b", 2, "fail"), self.trial("b", 3, "fail"), self.trial("b", 4, "error")]
        summary = summarize(trials, ["a", "b", "c"], 4)
        self.assertAlmostEqual(summary["score"], 2 / 3)
        self.assertEqual((summary["tasks_scored"], summary["errors"], summary["missing"]), (2, 1, 7))

    def test_interval(self):
        self.assertIsNone(interval([1.0]))
        self.assertIsNone(interval([1.0] * 10))  # No spread: no falsely exact interval.
        low, high = interval([0.0, 1.0] * 50)
        # sd = 0.5025, se = 0.05025, t(99) = 1.984: 0.5 +/- 0.0997.
        self.assertAlmostEqual(low, 0.5 - 0.0997, places=3)
        self.assertAlmostEqual(high, 0.5 + 0.0997, places=3)
        low, high = interval([0.0, 1.0, 1.0])  # mean 2/3, se 1/3, t(2) = 4.303: clipped to [0, 1].
        self.assertEqual((low, high), (0.0, 1.0))
        low, high = wilson(45, 50)  # Textbook value: 0.786 to 0.957.
        self.assertAlmostEqual(low, 0.786, places=3)
        self.assertAlmostEqual(high, 0.957, places=3)

    def test_all_passing_run_still_gets_a_real_interval(self):
        summary = summarize([self.trial(f"t{i}", n, "pass") for i in range(10) for n in (1, 2, 3)], [f"t{i}" for i in range(10)], 3)
        low, high = summary["ci95"]
        self.assertEqual((summary["score"], summary["ci_method"], high), (1.0, "trials", 1.0))
        self.assertAlmostEqual(low, 0.886, places=3)  # Wilson for 30 of 30.

    def test_pass_at_k_and_pass_all_k(self):
        # 2 passes in 4 trials, k=2: C(2,2)/C(4,2) = 1/6 for all, 1 - C(2,2)/C(4,2) = 5/6 for any.
        self.assertAlmostEqual(pass_all(2, 4, 2), 1 / 6)
        self.assertAlmostEqual(pass_any(2, 4, 2), 5 / 6)
        self.assertEqual((pass_all(3, 4, 1), pass_any(3, 4, 1)), (0.75, 0.75))  # k=1 is the plain pass rate.
        trials = [self.trial("a", n, "pass") for n in (1, 2, 3)] + [self.trial("b", n, s) for n, s in ((1, "pass"), (2, "fail"), (3, "fail"))]
        summary = summarize(trials, ["a", "b"], 3)
        self.assertAlmostEqual(summary["score"], 2 / 3)
        self.assertEqual((summary["pass_any_k"], summary["pass_all_k"]), (1.0, 0.5))

    def test_compare_pairs_cases_and_needs_evidence(self):
        def run(rates):
            return summarize([self.trial(c, 1, "pass" if r else "fail") for c, r in rates.items()], list(rates), 1)

        ids = [f"c{i}" for i in range(20)]
        a = run({c: i < 10 for i, c in enumerate(ids)})
        one_flip = run({c: i < 11 for i, c in enumerate(ids)})
        result = compare(a, one_flip)
        self.assertAlmostEqual(result["delta"], 0.05)
        self.assertEqual(result["verdict"], "no detectable difference")
        self.assertEqual([c["task_id"] for c in result["changed"]], ["c10"])
        worse = compare(a, run({c: False for c in ids[:15]}))
        self.assertEqual((worse["verdict"], worse["shared"], worse["only_a"]), ("B is worse", 15, ids[15:]))


if __name__ == "__main__":
    unittest.main()
