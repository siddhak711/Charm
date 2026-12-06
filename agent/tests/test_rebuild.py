"""Tests for rebuild, reproduce verdicts, validate-only and gate feedback. Standard library only:
every model is a fake, every folder a temporary one."""

import asyncio
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from charm_evals.config import TOOL_GROUPS
from charm_evals.interface import main
from charm_evals.runtime import GateRules, init_harness, load_suite, rebuild, replay, reproduce, scenario_lines, settings, validate_patch, verdict
from tests.test_replay import LINE_DOWN, NAIVE, ORIGIN, REVISED, Isolated, fake_runner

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
        self.assertEqual(dict(replay_.memory), {"people.md": "George approves new suppliers."})
        self.assertEqual([(c.name, c.input, c.output) for c in replay_.cassette], [("GMAIL_FETCH_EMAILS", {"query": "acme"}, "Acme quote: 40 bearings, $400")])
        self.assertIn("no-george-1", scenario_lines())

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
            code = main(["rebuild", "--issue-file", str(path), "--json"])
        self.assertEqual((code, json.loads(out.getvalue())), (0, {"issue": "no-george", "kept": ["no-george-1"], "skipped": []}))


class Verdicts(Isolated):
    def setUp(self):
        super().setUp()
        object.__setattr__(settings, "director_dir", Path(self.tmp.name) / "director")
        init_harness()

    def certify(self, passed=True):
        settings.director_dir.mkdir(exist_ok=True)
        (settings.director_dir / "certificate.json").write_text(json.dumps({"director_version": "d1", "model": "m", "passed": passed, "at": "2026-12-06T00:00:00Z"}))

    def test_mapping(self):
        counts = lambda passed, scored=5: {"passed": passed, "scored": scored, "errors": 0}  # noqa: E731
        self.assertEqual([verdict(counts(p), False) for p in (5, 4, 3, 2, 0)], ["unverified", "flaky", "flaky", "confirmed", "confirmed"])
        self.assertEqual(verdict(counts(5), True), "false_alarm")
        self.assertEqual(verdict(counts(2), True), "confirmed")
        self.assertEqual(verdict(counts(0, 0), True), "unverified")

    def run_reproduce(self):
        report = asyncio.run(reproduce(["new-supplier", "line-down"], fake_runner({})))
        return {s["task_id"]: s["verdict"] for s in report["scenarios"]}, report

    def test_without_a_certificate_a_clean_scenario_is_unverified(self):
        found, report = self.run_reproduce()
        self.assertEqual(found, {"new-supplier": "confirmed", "line-down": "unverified"})
        self.assertFalse(report["director_certified"])

    def test_with_a_certificate_a_clean_scenario_is_a_false_alarm(self):
        self.certify()
        self.assertEqual(self.run_reproduce()[0], {"new-supplier": "confirmed", "line-down": "false_alarm"})

    def test_a_certificate_that_did_not_pass_does_not_count(self):
        self.certify(passed=False)
        self.assertEqual(self.run_reproduce()[0]["line-down"], "unverified")

    def test_cli_json(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["reproduce", "new-supplier", "--json", "--trials", "3"], runner=fake_runner({}))
        self.assertEqual(json.loads(out.getvalue())["scenarios"][0]["verdict"], "confirmed")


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
        self.assertIn("does not read approvals.json", validate_patch(self.write(writes={"approvals.json": "{}"}))[0])
        self.assertIn("'v9' is not a harness version", validate_patch(self.write(base_version="v9"))[0])
        self.assertIn("no scenario(s) nope", validate_patch(self.write(origin=["nope"]))[0])
        self.assertIn("is not a harness file", validate_patch(self.write(writes={"tools/nope.md": "x"}))[0])
        self.path.write_text("{")
        self.assertIn("cannot read patch", validate_patch(self.path)[0])

    def test_cli_exit_codes_and_json_run_no_trial(self):
        runner = mock.Mock(side_effect=AssertionError("no trial may run"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["replay", str(self.write()), "--validate-only", "--json"], runner=runner), 0)
        self.assertEqual(json.loads(out.getvalue()), {"ok": True, "errors": []})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["replay", str(self.write(base_version="v9")), "--validate-only", "--json"], runner=runner), 1)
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
