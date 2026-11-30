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
    load_suite,
    read_manifest,
    read_trials,
    resolve_run,
    summarize,
    validate,
)


def backend(script, judge_passes=True, model="fake:1"):
    """script(message, call_number) -> list of agent events. call_number counts from 1."""
    calls = {"n": 0, "judge": 0}

    async def target(thread_id, message):
        calls["n"] += 1
        for event in script(message, calls["n"]):
            yield event

    async def judge(rubric, transcript):
        calls["judge"] += 1
        return judge_passes, "scripted verdict"

    @contextlib.contextmanager
    def meter():
        yield lambda: {"fake": {"input_tokens": 10, "output_tokens": 5}}

    made = Backend(target=target, judge=judge, meter=meter, info={"model": model, "system_prompt": "p"})
    return made, calls


def suite_file(folder, cases, name="s.jsonl"):
    path = Path(folder) / name
    path.write_text("\n".join(json.dumps(c) for c in cases) + "\n")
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
TIME_CASE = {
    "id": "time",
    "turns": ["time?"],
    "checks": [{"type": "tool_called", "name": "current_time"}, {"type": "regex", "pattern": "\\d\\d:\\d\\d"}],
}


class Runs(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_pass_and_fail_are_recorded_with_transcript_and_usage(self):
        cases = [TIME_CASE, {"id": "never", "turns": ["x"], "checks": [{"type": "contains", "value": "zebra"}]}]
        made, _ = backend(lambda message, n: GOOD)
        code, out, _ = cli(["run", suite_file(self.folder.name, cases), "--trials", "2"], made)
        self.assertEqual(code, 0)
        run_id = run_id_of(out)
        trials = {(t["case_id"], t["trial"]): t for t in read_trials(run_id)}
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

        made, _ = backend(None)
        made = Backend(target=target, judge=made.judge, meter=made.meter, info=made.info)
        case = {"id": "m", "turns": ["a", "b"], "checks": [{"type": "contains", "value": "bluefinch"}, {"type": "not_contains", "value": "ok"}]}
        code, out, _ = cli(["run", suite_file(self.folder.name, [case]), "--trials", "2", "--concurrency", "1"], made)
        self.assertEqual(code, 0, out)
        self.assertEqual(threads[0], threads[1])
        self.assertNotEqual(threads[0], threads[2])  # Each trial gets a fresh conversation.

    def test_agent_error_is_retried_then_kept_out_of_the_score(self):
        def script(message, n):
            return [{"type": "error", "message": "RateLimitError: slow down"}] if message == "bad" or n == 1 else GOOD

        cases = [TIME_CASE, {**TIME_CASE, "id": "broken", "turns": ["bad"]}]
        made, calls = backend(script)
        code, out, _ = cli(["run", suite_file(self.folder.name, cases), "--concurrency", "1"], made)
        self.assertEqual(code, 2)  # Errors make the run incomplete.
        self.assertEqual(calls["n"], 4)  # time: error then pass. broken: error twice.
        status = {t["case_id"]: t["status"] for t in read_trials(run_id_of(out))}
        self.assertEqual(status, {"time": "pass", "broken": "error"})
        self.assertIn("score   100.0%", out)
        self.assertIn("INCOMPLETE", out)
        self.assertIn("RateLimitError", out)

    def test_resume_redoes_only_errored_trials(self):
        state = {"down": True}

        def script(message, n):
            return [{"type": "error", "message": "down"}] if state["down"] and message == "bad" else GOOD

        cases = [TIME_CASE, {**TIME_CASE, "id": "flaky", "turns": ["bad"]}]
        made, calls = backend(script)
        _, out, _ = cli(["run", suite_file(self.folder.name, cases), "--retries", "0"], made)
        run_id = run_id_of(out)
        state["down"], before = False, calls["n"]
        code, out, _ = cli(["run", "--resume", run_id], made)
        self.assertEqual(code, 0, out)
        self.assertEqual(calls["n"] - before, 1)
        self.assertEqual({t["status"] for t in read_trials(run_id)}, {"pass"})
        self.assertNotIn("INCOMPLETE", out)

    def test_resume_refuses_a_changed_suite_or_model(self):
        path = suite_file(self.folder.name, [TIME_CASE])
        made, _ = backend(lambda m, n: GOOD)
        run_id = run_id_of(cli(["run", path], made)[1])
        other, _ = backend(lambda m, n: GOOD, model="fake:2")
        code, _, err = cli(["run", "--resume", run_id], other)
        self.assertEqual(code, 2)
        self.assertIn("model differs", err)
        suite_file(self.folder.name, [{**TIME_CASE, "turns": ["different"]}])
        code, _, err = cli(["run", "--resume", run_id], made)
        self.assertEqual(code, 2)
        self.assertIn("changed since", err)

    def test_a_run_of_nothing_but_errors_stops_early(self):
        cases = [{**TIME_CASE, "id": f"c{i}"} for i in range(20)]
        made, calls = backend(lambda m, n: [{"type": "error", "message": "AuthenticationError"}])
        code, _, err = cli(["run", suite_file(self.folder.name, cases), "--concurrency", "1", "--retries", "0"], made)
        self.assertEqual(code, 2)
        self.assertEqual(calls["n"], 5)
        self.assertIn("5 trials in a row errored", err)

    def test_timeout_is_an_error_not_a_fail(self):
        import asyncio

        async def target(thread_id, message):
            await asyncio.sleep(5)
            yield {"type": "text", "text": "late"}

        made, _ = backend(None)
        made = Backend(target=target, judge=made.judge, meter=made.meter, info=made.info)
        code, out, _ = cli(["run", suite_file(self.folder.name, [TIME_CASE]), "--timeout", "0.05", "--retries", "0"], made)
        trial = read_trials(run_id_of(out))[0]
        self.assertEqual((trial["status"], trial["error"]), ("error", "timed out after 0.05s"))

    def test_judge_verdict_and_judge_failure(self):
        case = {"id": "j", "turns": ["x"], "checks": [{"type": "judge", "rubric": "is brief"}]}
        path = suite_file(self.folder.name, [case])
        for passes, expected in ((True, "pass"), (False, "fail")):
            made, calls = backend(lambda m, n: GOOD, judge_passes=passes)
            trial = read_trials(run_id_of(cli(["run", path], made)[1]))[0]
            self.assertEqual((trial["status"], calls["judge"]), (expected, 1))

        async def broken(rubric, transcript):
            raise RuntimeError("judge down")

        made, _ = backend(lambda m, n: GOOD)
        made = Backend(target=made.target, judge=broken, meter=made.meter, info=made.info)
        trial = read_trials(run_id_of(cli(["run", path, "--retries", "0"], made)[1]))[0]
        self.assertEqual(trial["status"], "error")
        self.assertIn("grading failed", trial["error"])

    def test_filters_min_score_report_and_compare(self):
        cases = [{**TIME_CASE, "id": f"c{i}", "tags": ["even" if i % 2 == 0 else "odd"]} for i in range(6)]
        path = suite_file(self.folder.name, cases)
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
        code, out, _ = cli(["report", b, "--case", "c0"])
        self.assertIn("TOOL CALL current_time({}) -> 2026-01-01T12:00:00+00:00", out)
        code, out, _ = cli(["run", path, "--tag", "odd"], good)
        self.assertEqual(read_manifest(run_id_of(out))["case_ids"], ["c1", "c3", "c5"])
        code, _, err = cli(["run", path, "--case", "nope"], good)
        self.assertEqual(code, 2)
        self.assertIn("no such case", err)
        self.assertIn(b, cli(["list"])[1])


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
            for label, case in bad.items():
                with self.subTest(label), self.assertRaises(EvalError):
                    validate(load_suite(suite_file(folder, [case])))
            with self.assertRaises(EvalError):
                load_suite(suite_file(folder, [TIME_CASE, TIME_CASE]))  # Duplicate id.
            made, calls = backend(lambda m, n: GOOD)
            code, _, _ = cli(["run", suite_file(folder, [bad["unknown check"]])], made)
            self.assertEqual((code, calls["n"]), (2, 0))


class Stats(unittest.TestCase):
    def trial(self, case_id, number, status):
        return {"case_id": case_id, "trial": number, "status": status, "checks": [], "turns": [], "error": None, "seconds": 1.0, "usage": {}}

    def test_score_is_the_mean_of_case_rates_not_of_trials(self):
        # Case a: 1 of 1. Case b: 1 of 3 scored, 1 error. Mean of rates = (1 + 1/3) / 2.
        trials = [self.trial("a", 1, "pass"), self.trial("b", 1, "pass"), self.trial("b", 2, "fail"), self.trial("b", 3, "fail"), self.trial("b", 4, "error")]
        summary = summarize(trials, ["a", "b", "c"], 4)
        self.assertAlmostEqual(summary["score"], 2 / 3)
        self.assertEqual((summary["cases_scored"], summary["errors"], summary["missing"]), (2, 1, 7))

    def test_interval(self):
        self.assertIsNone(interval([1.0]))
        self.assertEqual(interval([1.0] * 10), (1.0, 1.0))
        low, high = interval([0.0, 1.0] * 50)
        self.assertTrue(0.38 < low < 0.5 < high < 0.62, (low, high))  # Normal theory: 0.5 +/- 0.098.

    def test_compare_pairs_cases_and_needs_evidence(self):
        def run(rates):
            return summarize([self.trial(c, 1, "pass" if r else "fail") for c, r in rates.items()], list(rates), 1)

        ids = [f"c{i}" for i in range(20)]
        a = run({c: i < 10 for i, c in enumerate(ids)})
        one_flip = run({c: i < 11 for i, c in enumerate(ids)})
        result = compare(a, one_flip)
        self.assertAlmostEqual(result["delta"], 0.05)
        self.assertEqual(result["verdict"], "no detectable difference")
        self.assertEqual([c["case_id"] for c in result["changed"]], ["c10"])
        worse = compare(a, run({c: False for c in ids[:15]}))
        self.assertEqual((worse["verdict"], worse["shared"], worse["only_a"]), ("B is worse", 15, ids[15:]))


if __name__ == "__main__":
    unittest.main()
