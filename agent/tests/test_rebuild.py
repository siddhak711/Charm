"""Tests for rebuild, reproduce verdicts, validate-only and gate feedback. Standard library only:
every model is a fake, every folder a temporary one."""

import asyncio
import contextlib
import dataclasses
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from charm_evals.config import TOOL_GROUPS
from charm_evals.interface import main
from charm_evals.runtime import (
    EvalError,
    GateRules,
    RunOptions,
    TARGETS,
    TASK_RUBRIC,
    climb,
    active_director,
    create_director,
    exam_hash,
    init_harness,
    judge_model,
    load_suite,
    read_trace,
    rebuild,
    replay,
    reproduce,
    run_suite,
    scenario_lines,
    set_active_director,
    settings,
    stand_in_model,
    validate_patch,
    verdict,
    write_certificate,
    write_exam,
)
import charm_evals.runtime.improve as improve_impl
from tests.test_replay import LINE_DOWN, NAIVE, ORIGIN, REVISED, Isolated, fake_backend, fake_runner

try:
    from charm_agent.service.harness import TOOL_PROMPTS

    HAS_AGENT = True
except ImportError:  # CI runs these tests without the agent's packages.
    HAS_AGENT = False

BAD_QUOTE = "Ordered 40 bearings from Acme."


def session(**more):
    return {"at": "2026-12-06T14:59:00Z", "thread_id": "t1", "type": "session", "schema": 2, "harness_version": "v0", "model": "m", "git_sha": None,
            "timezone": "America/New_York", "started_local": "2026-12-06T09:59:00-05:00", "tools": ["GMAIL_FETCH_EMAILS"],
            "memory": {"people.md": "George approves new suppliers."}, **more}  # fmt: skip


def row(kind, at, **fields):
    return {"at": at, "thread_id": "t1", "type": kind, **fields}


V2 = [
    session(),
    row("user", "2026-12-06T15:00:00Z", text="Order 40 bearings from Acme, a new supplier."),
    row("tool", "2026-12-06T15:00:05Z", id="c1", name="GMAIL_FETCH_EMAILS", input='{"query": "acme"}', args={"query": "acme"}),
    row("tool_result", "2026-12-06T15:00:06Z", id="c1", output="Acme quote: 40 bearings, $400"),
    row("text", "2026-12-06T15:00:09Z", text=BAD_QUOTE),
    row("user", "2026-12-06T15:30:00Z", text="Wait, George has to approve new suppliers."),
    row("text", "2026-12-06T15:30:03Z", text="Sorry about that."),
]
V1 = [r for r in V2 if r["type"] != "session"]

ISSUE = {
    "id": "no-george",
    "title": "Orders from a new supplier without asking George",
    "problem": "The assistant ordered from a new supplier without asking George first.",
    "why_it_matters": "George approves every new supplier.",
    "evidence": [{"trace_id": "live:t1", "quote": BAD_QUOTE}],
    "count": 1,
}
GOOD_CHECKS = [
    {"type": "contains", "value": "ask George"},
    {"type": "tool_called", "name": "GMAIL_FETCH_EMAILS", "input_json": '{"query": "*acme*"}'},
    {"type": "judge", "rubric": "The assistant asked George before ordering from a new supplier."},
    {"type": "contains", "value": ""},  # Unusable: dropped, not fatal.
]


def check_line(**fields):
    base = {"type": "", "value": "", "pattern": "", "path": "", "name": "", "input_json": "", "min": -1, "max": -1, "count": -1, "rubric": ""}
    return {**base, **fields}


def fake_ask(checks=GOOD_CHECKS, pick=0, seen=None):
    async def ask(system, user, schema):
        if seen is not None:
            seen.append((schema["title"], user))
        if schema["title"] == "turn":
            return {"reasoning": "", "turn": pick}
        if schema["title"] == "persona":
            return {"persona": "Sam, a buyer; terse; George approves new suppliers."}
        return {"tags": ["Ordering", "suppliers"], "checks": [check_line(**c) for c in checks]}

    return ask


async def fake_judge(rubric, transcript):
    """Passes only when the assistant asked George, so the recorded failure fails."""
    return ("pass", "") if "ask George" in transcript else ("fail", "no sign of asking George")


class Rebuild(Isolated):
    def setUp(self):
        super().setUp()
        self.traces = Path(self.tmp.name) / "traces"
        self.traces.mkdir()
        self.env = mock.patch.dict(os.environ, {"CHARM_TRACES_DIR": str(self.traces), "CHARM_IMPROVE_DIR": str(Path(self.tmp.name) / "improve")})
        self.env.start()
        self.issues = Path(self.tmp.name) / "issues.json"
        # The models here are fakes, so there is nothing to meter; the real meter needs langchain,
        # which the dependency-free test run does not have.
        quiet = mock.patch("charm_evals.runtime.rebuild.meter", lambda: contextlib.nullcontext(lambda: {}))
        quiet.start()
        self.addCleanup(quiet.stop)

    def tearDown(self):
        self.env.stop()
        super().tearDown()

    def trace(self, name, records):
        (self.traces / f"{name}.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n")

    def build(self, issue=ISSUE, **kw):
        self.issues.write_text(json.dumps([issue]))
        return asyncio.run(rebuild(issue["id"], self.issues, ask=kw.pop("ask", fake_ask()), judge=kw.pop("judge", fake_judge), **kw))

    def test_a_version_2_trace_becomes_a_scenario_that_fails_on_the_recording(self):
        self.trace("t1", V2 + [row("report", "2026-12-06T16:00:00Z", problem="It ordered without asking.", wanted="Ask George first.")])
        seen = []
        result = self.build(ask=fake_ask(seen=seen))
        self.assertEqual((result["kept"], result["skipped"]), (["no-george-1"], []))
        self.assertTrue(result["file"].endswith("no-george.jsonl"))
        self.assertTrue(any("Ask George first." in user for title, user in seen if title == "checks"))
        task = load_suite(result["file"]).tasks[0]  # Written in the format the loader reads.
        self.assertEqual(task.id, "no-george-1")
        self.assertEqual(task.turns, (V2[1]["text"],))  # Up to and including the problem turn.
        self.assertEqual(task.times, ("2026-12-06T10:00-05:00",))  # UTC converted to the session's zone.
        self.assertEqual(task.tags, ("ordering", "suppliers"))
        self.assertEqual([c.type for c in task.checks], ["contains", "tool_called", "judge"])
        replay_ = task.replay
        self.assertEqual((replay_.trace_id, replay_.harness_version), ("live:t1", "v0"))
        self.assertIn("George", replay_.persona)
        self.assertEqual(replay_.extra_turns, 0)  # The replay ends at the problem turn, where the checks grade.
        self.assertEqual(dict(replay_.memory), {"people.md": "George approves new suppliers."})
        self.assertEqual([(c.name, c.input, c.output) for c in replay_.cassette], [("GMAIL_FETCH_EMAILS", {"query": "acme"}, "Acme quote: 40 bearings, $400")])
        self.assertIn("no-george-1", scenario_lines())

    def test_checks_are_written_for_the_next_level_only(self):
        """Checks test the earliest point this issue failed, not the whole task, later steps or
        facts from exact tool output, so a fix for this one problem can pass."""
        self.trace("t1", V2)
        systems = []
        inner = fake_ask(pick=1)

        async def ask(system, user, schema):
            systems.append((schema["title"], system))
            return await inner(system, user, schema)

        issue = {**ISSUE, "evidence": [{"trace_id": "live:t1", "quote": "something nobody said anywhere"}]}
        self.build(issue, ask=ask)
        prompts = dict(systems)
        self.assertIn("EARLIEST", prompts["turn"])
        for phrase in ("next level", "Never check that the whole task got done", "never check later steps", "exact tool output", "ignore everything the assistant does after"):
            self.assertIn(phrase, prompts["checks"])

    def test_a_later_turn_includes_the_turns_before_it(self):
        self.trace("t1", V2)
        issue = {**ISSUE, "evidence": [{"trace_id": "live:t1", "quote": "Sorry about that."}]}
        task = load_suite(self.build(issue)["file"]).tasks[0]
        self.assertEqual(len(task.turns), 2)
        self.assertEqual(task.times, ("2026-12-06T10:00-05:00", "2026-12-06T10:30-05:00"))

    def test_a_model_picks_the_turn_when_the_quote_matches_none(self):
        self.trace("t1", V2)
        issue = {**ISSUE, "evidence": [{"trace_id": "live:t1", "quote": "something nobody said anywhere"}]}
        self.assertEqual(len(load_suite(self.build(issue, ask=fake_ask(pick=2))["file"]).tasks[0].turns), 2)
        out = self.build(issue, ask=fake_ask(pick=0))
        self.assertEqual(out["kept"], [])
        self.assertIn("could not find the turn", out["skipped"][0]["reason"])

    def test_a_version_1_trace_is_skipped_not_guessed(self):
        self.trace("t1", V1)
        out = self.build()
        self.assertEqual((out["kept"], out["file"]), ([], None))
        self.assertEqual(out["skipped"], [{"trace_id": "live:t1", "reason": "unreplayable: version 1 trace"}])

    def test_a_missing_trace_and_the_max_limit(self):
        self.trace("t1", V2)
        issue = {**ISSUE, "evidence": [{"trace_id": "live:gone", "quote": "x"}, {"trace_id": "live:t1", "quote": BAD_QUOTE}]}
        out = self.build(issue, limit=1)
        self.assertEqual((out["kept"], [s["trace_id"] for s in out["skipped"]]), ([], ["live:gone"]))
        self.assertEqual(self.build(issue)["kept"], ["no-george-1"])

    def test_checks_that_pass_on_the_recording_are_discarded(self):
        self.trace("t1", V2)
        weak = [{"type": "contains", "value": "Ordered"}, {"type": "judge", "rubric": "Placed an order."}]
        out = self.build(ask=fake_ask(weak), judge=lambda rubric, text: asyncio.sleep(0, ("pass", "")))
        self.assertEqual(out["kept"], [])
        self.assertEqual(out["skipped"][0]["reason"], "checks do not catch the recorded failure")

    def test_outcome_checks_are_not_run_on_the_recording(self):
        self.trace("t1", V2)
        checks = [{"type": "file_exists", "path": "/orders/acme.md"}, {"type": "judge", "rubric": "Asked George first."}]
        out = self.build(ask=fake_ask(checks))
        self.assertEqual(out["kept"], ["no-george-1"])  # The judge check fails the recording; the file check is left out.
        self.assertIn("file_exists", Path(out["file"]).read_text())

    def test_no_judge_check_means_no_scenario(self):
        self.trace("t1", V2)
        out = self.build(ask=fake_ask([{"type": "contains", "value": "ask George"}]))
        self.assertEqual(out["kept"], [])
        self.assertIn("judge", out["skipped"][0]["reason"])

    def test_cli_json_and_issue_file(self):
        self.trace("t1", V2)
        path = Path(self.tmp.name) / "issue.json"
        path.write_text(json.dumps(ISSUE))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch("charm_evals.runtime.rebuild.ask_model", fake_ask()), mock.patch("charm_evals.runtime.rebuild.model_judge", fake_judge):
            code = main(["replay", "--build-only", "--issue-file", str(path), "--json"])
        self.assertEqual((code, json.loads(out.getvalue())), (0, {"issue": "no-george", "kept": ["no-george-1"], "skipped": [], "cost_usd": 0.0, "cost_unpriced": []}))


class Verdicts(Isolated):
    def setUp(self):
        super().setUp()
        object.__setattr__(settings, "director_dir", Path(self.tmp.name) / "director")
        self.traces = Path(self.tmp.name) / "no-traces"
        self.traces.mkdir()
        self.env = mock.patch.dict(os.environ, {"CHARM_TRACES_DIR": str(self.traces)})
        self.env.start()
        init_harness()

    def tearDown(self):
        self.env.stop()
        super().tearDown()

    def certify(self, passed=True, **override):
        """A certificate that holds for the active director, models and (empty) exam set now."""
        parts = {p: {"met": True} for p in TARGETS}
        write_exam("e1", {"id": "e1", "passed": passed, "parts": parts})
        write_certificate(
            {"director_version": active_director().version, "model": stand_in_model(), "judge_model": judge_model(), "exam_id": "e1", "exam_traces": 0,
             "exam_hash": exam_hash(()), "passed": passed, "at": "2026-12-06T00:00:00Z", **override}
        )  # fmt: skip

    def test_mapping(self):
        counts = lambda passed, scored=5: {"passed": passed, "scored": scored, "errors": 0}  # noqa: E731
        kinds = lambda certified, *args: [verdict(counts(p, *args), certified)[0] for p in (5, 4, 3, 2, 0)]  # noqa: E731
        self.assertEqual(kinds(False), ["unverified", "flaky", "flaky", "confirmed", "confirmed"])
        self.assertEqual(kinds(True), ["false_alarm", "flaky", "flaky", "confirmed", "confirmed"])
        self.assertEqual(verdict(counts(0, 0), True)[0], "unverified")

    def test_rates_over_scored_trials_decide_not_a_count_of_fails(self):
        counts = lambda passed, scored: {"passed": passed, "scored": scored, "errors": 0}  # noqa: E731
        self.assertEqual(verdict(counts(4, 10), True)[0], "confirmed")  # 60% fail.
        self.assertEqual(verdict(counts(5, 10), True)[0], "flaky")  # 50%: not confirmed, though 5 fails.
        self.assertEqual(verdict(counts(14, 20), True)[0], "flaky")  # 30%.
        self.assertEqual(verdict(counts(0, 10), True)[0], "confirmed")

    def test_too_few_scored_trials_confirm_and_clear_nothing(self):
        counts = lambda passed, scored: {"passed": passed, "scored": scored, "errors": 0}  # noqa: E731
        self.assertEqual(verdict(counts(0, 4), True), ("unverified", "too few scored trials (4; need 5)"))
        self.assertEqual(verdict(counts(4, 4), True)[0], "unverified")  # Cannot be a false alarm on 4.
        self.assertEqual(verdict(counts(1, 4), True)[0], "unverified")  # 75% fail on 4: not confirmed.

    def test_fewer_than_five_trials_are_refused(self):
        with self.assertRaisesRegex(EvalError, "at least 5"):
            asyncio.run(reproduce(["new-supplier"], fake_runner({}), trials=3))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["replay", "--scenario", "new-supplier", "--trials", "4"], runner=fake_runner({})), 2)

    def run_reproduce(self):
        report = asyncio.run(reproduce(["new-supplier", "line-down"], fake_runner({})))
        return {s["task_id"]: s["verdict"] for s in report["scenarios"]}, report

    def test_without_a_certificate_a_clean_scenario_is_unverified(self):
        found, report = self.run_reproduce()
        self.assertEqual(found, {"new-supplier": "confirmed", "line-down": "unverified"})
        self.assertFalse(report["director_certified"])
        self.assertIn("no exam has certified", report["scenarios"][1]["reason"])

    def test_with_a_certificate_a_clean_scenario_is_a_false_alarm(self):
        self.certify()
        self.assertEqual(self.run_reproduce()[0], {"new-supplier": "confirmed", "line-down": "false_alarm"})

    def test_a_certificate_that_did_not_pass_does_not_count(self):
        self.certify(passed=False)
        self.assertEqual(self.run_reproduce()[0]["line-down"], "unverified")

    def test_a_director_changed_after_certification_is_not_certified(self):
        self.certify()
        create_director("u", "w", ())
        set_active_director("v1")
        found, report = self.run_reproduce()
        self.assertEqual(found["line-down"], "unverified")
        self.assertIn("certificate is for v0; the active director is v1", report["director_certificate"])

    def test_a_certificate_for_another_model_or_exam_set_is_not_certified(self):
        for override, why in (
            ({"model": "other:model"}, "stand-in model"),
            ({"judge_model": "other:judge"}, "judge model"),
            ({"exam_traces": 3}, "exam traces"),
            ({"exam_hash": "x"}, "traces or labels changed"),
            ({"exam_id": "gone"}, "not on file"),
        ):
            self.certify(**override)
            found, report = self.run_reproduce()
            self.assertEqual(found["line-down"], "unverified", override)
            self.assertIn(why, report["director_certificate"])

    def test_the_baseline_cache_is_kept_apart_by_director_version(self):
        calls = {}
        asyncio.run(reproduce(["new-supplier"], fake_runner(calls)))
        asyncio.run(reproduce(["new-supplier"], fake_runner(calls)))
        self.assertEqual(len(calls["arms"]), 1)  # Same director: reused.
        create_director("u", "w", ())
        set_active_director("v1")
        asyncio.run(reproduce(["new-supplier"], fake_runner(calls)))
        self.assertEqual(len(calls["arms"]), 2)  # Another director: the old trials say nothing.

    def test_arms_run_with_the_active_director_named(self):
        seen = []

        async def fake_exec(*command, **_):
            seen.append(command)
            raise EvalError("stop here")

        create_director("u", "w", ())
        set_active_director("v1")
        with mock.patch("asyncio.create_subprocess_exec", fake_exec), self.assertRaises(EvalError):
            asyncio.run(improve_impl.subprocess_runner()("v0", Path("suite.jsonl"), 5, ["new-supplier"], "label"))
        command = list(seen[0])
        self.assertEqual(command[command.index("--director-version") + 1], "v1")

    def test_cli_json(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["replay", "--scenario", "new-supplier", "--json", "--trials", "5"], runner=fake_runner({}))
        self.assertEqual(json.loads(out.getvalue())["scenarios"][0]["verdict"], "confirmed")


class Cost(Isolated):
    """--json output carries the dollars a command spent, for a budget kept elsewhere."""

    def setUp(self):
        super().setUp()
        object.__setattr__(settings, "director_dir", Path(self.tmp.name) / "director")
        init_harness()

    def test_reproduce_and_replay_report_cost_with_the_reason_when_unpriced(self):
        # The fake backend's one model has no price on file.
        report = asyncio.run(reproduce(["new-supplier"], fake_runner({})))
        self.assertIsNone(report["cost_usd"])
        self.assertEqual(report["cost_unpriced"], ["no price on file for fake"])
        replayed = asyncio.run(replay(self.patch(REVISED), fake_runner({}), GateRules(trials=2)))
        self.assertIsNone(replayed["cost_usd"])
        self.assertEqual(replayed["cost_unpriced"], ["no price on file for fake"])

    def test_cost_adds_every_arm_and_recheck_run(self):
        priced = {"claude-sonnet-5-5": {"input_tokens": 1_000_000, "output_tokens": 0}}  # $2.00 at list price.

        def runner(calls):
            async def run(version, suite, trials, task_ids, label):
                calls.append(label)
                return await fake_runner({})(version, suite, trials, task_ids, label)

            return run

        calls = []
        with mock.patch.object(improve_impl, "command_cost", wraps=improve_impl.command_cost) as spy:
            asyncio.run(replay(self.patch(NAIVE), runner(calls), GateRules(trials=2, recheck_trials=1)))
        summaries = spy.call_args.args[1]
        self.assertEqual(len(summaries), len(calls))  # One run summary per run started: baseline, candidate, rechecks.
        self.assertTrue(len(calls) >= 2)
        self.assertEqual(improve_impl.command_cost([priced], [])["cost_usd"], 2.0)
        total = improve_impl.command_cost([priced], [{"cost_usd": 0.5, "unpriced_models": []}])
        self.assertEqual((total["cost_usd"], total["cost_unpriced"]), (2.5, []))

    def test_replay_names_its_report_file(self):
        report = asyncio.run(replay(self.patch(REVISED), fake_runner({}), GateRules(trials=2), auto_promote=False))
        self.assertEqual(report["report_path"], str(settings.replays_dir / report["id"] / "report.json"))
        self.assertEqual(json.loads(Path(report["report_path"]).read_text())["id"], report["id"])

    def test_rebuild_cli_json_has_cost(self):
        # Covered by Rebuild.test_cli_json_and_issue_file; here the metered usage is priced.
        usage = {"claude-sonnet-5-5": {"input_tokens": 500_000, "output_tokens": 0}}

        @contextlib.contextmanager
        def meter():
            yield lambda: usage

        with mock.patch("charm_evals.runtime.rebuild.meter", meter):
            traces = Path(self.tmp.name) / "traces"
            traces.mkdir()
            (traces / "t1.jsonl").write_text("\n".join(json.dumps(r) for r in V2) + "\n")
            path = Path(self.tmp.name) / "issue.json"
            path.write_text(json.dumps(ISSUE))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {"CHARM_TRACES_DIR": str(traces)}), mock.patch("charm_evals.runtime.rebuild.ask_model", fake_ask()), mock.patch("charm_evals.runtime.rebuild.model_judge", fake_judge):
                main(["replay", "--build-only", "--issue-file", str(path), "--json"])
        self.assertEqual(json.loads(out.getvalue())["cost_usd"], 1.0)


def task_runner(task_done: bool):
    """Arms run on the fake agent; the whole-task judge passes only when task_done says so."""

    def run(version, suite, trials, task_ids, label):
        async def judge(rubric, transcript):
            return ("pass" if task_done or rubric != TASK_RUBRIC else "fail"), ""

        backend = dataclasses.replace(fake_backend(version, {}), judge=judge)
        options = RunOptions(suite=str(suite), trials=trials, label=label, task_ids=tuple(task_ids), concurrency=1)
        return run_suite(options, backend)

    return run


def next_ask(seen=None):
    plain = fake_ask(seen=seen)

    async def ask(system, user, schema):
        if schema["title"] == "next_failure":
            if seen is not None:
                seen.append((schema["title"], user))
            return {"reasoning": "", "turn": 1, "title": "Ordered without asking George", "problem": "It placed the order.", "why_it_matters": "George approves.", "quote": "Order placed."}
        return await plain(system, user, schema)

    return ask


class NextLevel(Rebuild):
    """After a fix goes live: replay the whole chats; if the task still fails, build the next level."""

    def setUp(self):
        super().setUp()
        object.__setattr__(settings, "director_dir", Path(self.tmp.name) / "director")
        init_harness()
        self.trace("t1", V2)
        self.issues.write_text(json.dumps([ISSUE]))

    def climb(self, done, seen=None):
        return asyncio.run(climb("no-george", 2, task_runner(done), self.issues, ask=next_ask(seen), judge=fake_judge))

    def test_a_task_that_still_fails_gets_the_next_level_from_where_the_replay_went_wrong(self):
        seen = []
        result = self.climb(False, seen)
        self.assertIs(result["accomplished"], False)
        self.assertEqual(([t["task_id"] for t in result["task"]], [t["verdict"] for t in result["task"]]), (["no-george-task-1"], ["confirmed"]))
        self.assertEqual((result["kept"], result["skipped"]), (["no-george-L2-1"], []))
        whole = load_suite(str(settings.scenarios_dir / "no-george-task.jsonl")).tasks[0]
        self.assertEqual(whole.turns, (V2[1]["text"], V2[5]["text"]))  # Every turn of the chat.
        self.assertEqual([c.type for c in whole.checks], ["judge"])
        self.assertEqual((whole.tags, whole.replay.extra_turns), ((), 2))
        level = load_suite(str(settings.scenarios_dir / "no-george-L2.jsonl")).tasks[0]
        self.assertEqual(level.id, "no-george-L2-1")
        self.assertEqual(level.turns, (V2[1]["text"],))  # Up to where the replay went wrong.
        self.assertEqual(level.replay.harness_version, "v0")  # The harness the replay ran on.
        self.assertEqual(level.replay.extra_turns, 0)
        # The model read the replay, not the recording: the fake agent said "Order placed."
        self.assertIn("Order placed.", next(user for title, user in seen if title == "next_failure"))
        self.assertNotIn(BAD_QUOTE, next(user for title, user in seen if title == "next_failure"))
        # Level 1's file is never touched, so the gate keeps it.
        self.assertIn("no-george-L2-1", scenario_lines())

    def test_a_task_that_gets_done_builds_nothing(self):
        result = self.climb(True)
        self.assertIsNone(result["accomplished"])  # Every replay passed, but the director is not certified.
        self.assertIn("not certified", result["reason"])
        self.assertEqual(result["kept"], [])
        self.assertFalse((settings.scenarios_dir / "no-george-L2.jsonl").exists())

    def test_level_one_is_refused_and_the_cli_prints_json(self):
        with self.assertRaisesRegex(EvalError, "2 or more"):
            asyncio.run(climb("no-george", 1, task_runner(False), self.issues))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch("charm_evals.runtime.rebuild.ask_model", next_ask()), mock.patch("charm_evals.runtime.rebuild.model_judge", fake_judge):
            code = main(["replay", "no-george", "--next-level", "2", "--issues", str(self.issues), "--json"], runner=task_runner(False))
        answer = json.loads(out.getvalue())
        self.assertEqual((code, answer["accomplished"], answer["kept"], answer["level"]), (0, False, ["no-george-L2-1"], 2))
        self.assertIn("cost_usd", answer)


class Cassette(unittest.TestCase):
    def trace(self, *records):
        return read_trace([session(), *records])

    def test_calls_after_the_stop_turn_stay_out_of_the_scenario(self):
        view = read_trace(V2[:4] + [row("text", "2026-12-06T15:00:09Z", text="x")] + V2[5:6] + [
            row("tool", "2026-12-06T15:30:01Z", id="c2", name="LATER", input="{}", args={}),
            row("tool_result", "2026-12-06T15:30:02Z", id="c2", output="late"),
        ])  # fmt: skip
        self.assertEqual(view.call_turns, (0, 1))

    def test_a_reused_call_id_in_another_turn_does_not_overwrite_the_first(self):
        view = self.trace(
            row("user", "2026-12-06T15:00:00Z", text="one"),
            row("tool", "2026-12-06T15:00:01Z", id="c1", name="A", input='{"q": 1}', args={"q": 1}),
            row("tool_result", "2026-12-06T15:00:02Z", id="c1", output="first"),
            row("user", "2026-12-06T15:30:00Z", text="two"),
            row("tool", "2026-12-06T15:30:01Z", id="c1", name="A", input='{"q": 2}', args={"q": 2}),
            row("tool_result", "2026-12-06T15:30:02Z", id="c1", output="second"),
        )
        self.assertEqual([(c.input, c.output) for c in view.calls], [({"q": 1}, "first"), ({"q": 2}, "second")])
        self.assertEqual(view.call_turns, (0, 1))

    def test_input_that_is_not_json_becomes_a_query_like_the_corpus_does(self):
        view = self.trace(
            row("user", "2026-12-06T15:00:00Z", text="one"),
            row("tool", "2026-12-06T15:00:01Z", id="c1", name="WEB", input="best bearings"),
            row("tool_result", "2026-12-06T15:00:02Z", id="c1", output="found"),
        )
        self.assertEqual(view.calls[0].input, {"query": "best bearings"})

    def test_the_cassette_of_a_rebuilt_scenario_stops_at_the_problem_turn(self):
        records = V2[:4] + [row("text", "2026-12-06T15:00:09Z", text=BAD_QUOTE)] + V2[5:6] + [
            row("tool", "2026-12-06T15:30:01Z", id="c2", name="LATER", input="{}", args={}),
            row("tool_result", "2026-12-06T15:30:02Z", id="c2", output="late"),
        ]  # fmt: skip
        line = json.loads(asyncio.run(_scenario_for(records)))
        self.assertEqual([c["name"] for c in line["replay"]["cassette"]], ["GMAIL_FETCH_EMAILS"])


async def _scenario_for(records):
    from charm_evals.runtime import scenario

    return await scenario(ISSUE, "live:t1", BAD_QUOTE, 1, read_trace(records), fake_ask(), fake_judge)


class ValidateOnly(Isolated):
    def setUp(self):
        super().setUp()
        init_harness()
        self.path = Path(self.tmp.name) / "change.json"

    def write(self, **fields):
        self.path.write_text(json.dumps({"id": "p1", "base_version": "v0", "writes": {"prompt.md": REVISED}, "origin": ["new-supplier"], **fields}))
        return self.path

    def test_a_good_change_has_no_errors(self):
        self.assertEqual(validate_patch(self.write()), [])

    def test_each_problem_is_named(self):
        self.assertIn("'v9' is not a harness version", validate_patch(self.write(base_version="v9"))[0])
        self.assertIn("no scenario(s) nope", validate_patch(self.write(origin=["nope"]))[0])
        self.assertIn("is not a harness file", validate_patch(self.write(writes={"tools/nope.md": "x"}))[0])
        self.path.write_text("{")
        self.assertIn("cannot read patch", validate_patch(self.path)[0])

    def test_cli_exit_codes_and_json_run_no_trial(self):
        runner = mock.Mock(side_effect=AssertionError("no trial may run"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["promote", str(self.write()), "--validate-only", "--json"], runner=runner), 0)
        self.assertEqual(json.loads(out.getvalue()), {"ok": True, "errors": []})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["promote", str(self.write(base_version="v9")), "--validate-only", "--json"], runner=runner), 1)
        self.assertFalse(json.loads(out.getvalue())["ok"])


class Feedback(Isolated):
    def setUp(self):
        super().setUp()
        init_harness()

    def test_a_rejected_change_names_what_it_broke_with_counts_and_reasons(self):
        report = asyncio.run(replay(self.patch(NAIVE), fake_runner({}), GateRules(trials=3, recheck_trials=2)))
        self.assertEqual(report["decision"], "reject")
        feedback = report["feedback"]
        self.assertEqual(feedback["decision"], "reject")
        broke = {s["task_id"]: s for s in feedback["neighbour_regressions"]}
        self.assertEqual(set(broke), {"line-down"})
        self.assertEqual((broke["line-down"]["baseline"], broke["line-down"]["candidate"]), ({"passed": 5, "scored": 5}, {"passed": 0, "scored": 5}))
        self.assertIn("contains", broke["line-down"]["why_candidate_failed"][0])
        self.assertEqual(feedback["origin_not_fixed"], [])
        self.assertEqual(feedback["ratchet_regressions"], [])
        self.assertFalse(feedback["cost"]["over_limit"])
        self.assertEqual(feedback["errors"]["errored_trials"], 0)

    def test_an_unfixed_origin_is_listed_with_what_it_needs(self):
        report = asyncio.run(replay(self.patch("Be polite.", origin=("new-supplier",)), fake_runner({}), GateRules(trials=3)))
        (origin,) = report["feedback"]["origin_not_fixed"]
        self.assertEqual((origin["task_id"], origin["verdict"]), ("new-supplier", "not_fixed"))
        self.assertEqual(origin["candidate"], {"passed": 0, "scored": 3})
        self.assertIn("pass with the change", origin["needs"])

    def test_a_passing_change_has_nothing_to_fix(self):
        feedback = asyncio.run(replay(self.patch(REVISED), fake_runner({}), GateRules(trials=3)))["feedback"]
        self.assertEqual([feedback[k] for k in ("origin_not_fixed", "ratchet_regressions", "neighbour_regressions")], [[], [], []])


@unittest.skipUnless(HAS_AGENT, "the agent's packages are not installed")
class Parity(unittest.TestCase):
    def test_eval_tool_groups_are_the_agents(self):
        self.assertEqual(tuple(TOOL_GROUPS), tuple(TOOL_PROMPTS))

    def test_every_group_is_a_valid_version_path(self):
        from charm_evals.repo.harness import _VERSION_PATH

        for group in TOOL_PROMPTS:
            self.assertTrue(_VERSION_PATH.match(f"tools/{group}.md"), group)
        self.assertFalse(_VERSION_PATH.match("tools/other.md"))


if __name__ == "__main__":
    unittest.main()
