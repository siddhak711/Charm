"""Tests for the review step of the loop: propose a change, and cycle through the whole loop.

A scripted model and a fake evals command line stand in for the real ones, so nothing here costs money.
"""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from charm_improve import config as improve_config
from charm_improve.interface import main
from charm_improve.runtime import ImproveError, cycle, find_issue, load_issues, propose, status_of
from charm_improve.service import evals_json

EVIDENCE = [{"trace_id": "live:chat-a", "quote": "Place order -> user: reject"}]


def an_issue(**more):
    return {"id": "I001", "title": "Orders without asking", "problem": "Bought paper.", "why_it_matters": "Money.", "evidence": EVIDENCE, "count": 2, "first_seen": "t", "last_seen": "t", **more}


def a_change(text="Ask before ordering from a new shop.\n", path="prompt.md"):
    return {"rationale": "## Cause\nNo rule.\n## Why it fixes the issue\nAdds one.\n## Could break\nNo.\n## Confidence\nmoderate", "writes": [{"path": path, "text": text}]}


class ScriptedModel:
    """Answers each change request from a list. usd grows by a fixed price per call."""

    def __init__(self, answers, price=0.1):
        self.answers, self.users, self.usd, self.price = list(answers), [], 0.0, price

    def json(self, system, user, schema):
        self.users.append(user)
        self.usd += self.price
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    def text(self, system, user):
        raise AssertionError("not used")


class FakeEvals:
    """The evals command line. replays: one gate report per replay. validation: one errors list per validation."""

    def __init__(self, rebuild=None, reproduce="confirmed", replays=(), validation=(), cost=None, climbs=()):
        self.calls = []
        self.rebuild = rebuild if rebuild is not None else {"issue": "I001", "kept": ["I001-1"], "skipped": []}
        self.reproduce, self.replays, self.validation, self.cost = reproduce, list(replays), list(validation), cost
        self.climbs = list(climbs)  # One whole-task answer per --next-level call; default: the task gets done.

    def __call__(self, args):
        self.calls.append(args)
        assert args[-1] == "--json"
        if step_of(args) == "climb":
            answer = self.climbs.pop(0) if self.climbs else {"accomplished": True, "reason": "done", "kept": [], "skipped": []}
            return 0, json.dumps({"issue": args[1], "level": int(args[3]), "task": [], **answer}), ""
        if step_of(args) == "build":
            return (0 if self.rebuild["kept"] else 1), json.dumps({**self.rebuild, **({"cost_usd": self.cost} if self.cost else {})}), ""
        if step_of(args) == "replay":
            scenarios = [{"task_id": i, "verdict": self.reproduce} for i in args[2:-1:2]]
            return 0, json.dumps({"kind": "reproduce", "id": "r1", "scenarios": scenarios, "director_certified": self.reproduce != "unverified"}), ""
        if "--validate-only" in args:
            errors = self.validation.pop(0) if self.validation else []
            return (1 if errors else 0), json.dumps({"ok": not errors, "errors": errors}), ""
        if step_of(args) == "promote":
            report = self.replays.pop(0)
            return {"promote": 0, "held": 3}.get(report["decision"], 1), json.dumps(report), ""
        raise AssertionError(args)

    def commands(self, name):
        return [c for c in self.calls if step_of(c) == name and "--validate-only" not in c]

    def steps(self):
        return [step_of(c) for c in self.calls]


def step_of(args):
    """The loop step an evals call is: build (the first half of replay), replay, climb (the whole
    chats after a fix, building the next level), or promote."""
    if "--next-level" in args:
        return "climb"
    if args[0] == "replay":
        return "build" if args[1] == "--build-only" else "replay"
    return args[0]


def gate(decision, promoted=False, **more):
    feedback = {"decision": decision, "reasons": ["nope"], "origin_not_fixed": [{"task_id": "I001-1", "needs": "pass at least 80%", "why_candidate_failed": ["contains: ask George"]}]}
    return {"kind": "replay", "id": "p1", "decision": decision, "reasons": ["nope"], "candidate_version": "v1", "promoted": promoted, "feedback": feedback, **more}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="charm-test-cycle-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        settings = replace(improve_config.settings, out_dir=self.tmp / "improve", harness_store=self.tmp / "harness", memory_dir=self.tmp / "memory", scenarios_dir=self.tmp / "scenarios")
        for layer in ("config", "repo"):
            patch = mock.patch(f"charm_improve.{layer}.settings", settings)
            patch.start()
            self.addCleanup(patch.stop)
        (self.tmp / "harness" / "versions" / "v0").mkdir(parents=True)
        (self.tmp / "harness" / "versions" / "v0" / "prompt.md").write_text("Be brief.\n")
        (self.tmp / "harness" / "active").write_text("v0\n")
        self.say, self.lines = None, []

    def seed(self, *issues):
        from charm_improve.repo import save_issues

        save_issues(list(issues))

    def run_cycle(self, model, evals, **options):
        return cycle(model, evals, say=self.lines.append, **options)

    @property
    def output(self):
        return "\n".join(self.lines)


class ProposeTest(Base):
    def test_change_file_has_what_the_gate_needs_and_validates(self):
        (self.tmp / "memory").mkdir()
        (self.tmp / "memory" / "rules.md").write_text("old rules\n")
        self.seed(an_issue(scenarios=[{"id": "I001-1", "verdict": "confirmed"}, {"id": "I001-2", "verdict": "flaky"}]))
        answer = {**a_change(), "writes": [*a_change()["writes"], {"path": "memory/rules.md", "text": "new rules\n"}, {"path": "memory/new.md", "text": "x"}]}
        model, evals = ScriptedModel([answer]), FakeEvals()
        made = propose("i001", model, evals)
        change = json.loads(made["change"].read_text())
        self.assertEqual(made["change"].name, "I001-1.json")
        self.assertEqual((change["base_version"], change["origin"]), ("v0", ["I001-1"]))
        self.assertEqual(change["writes"]["prompt.md"], "Ask before ordering from a new shop.\n")
        import hashlib

        self.assertEqual(change["memory_base"], {"memory/rules.md": hashlib.sha256(b"old rules\n").hexdigest(), "memory/new.md": None})
        self.assertIn("## Cause", change["rationale"])
        self.assertEqual(made["errors"], [])
        self.assertIn("## Could break", made["markdown"].read_text())
        self.assertEqual(evals.calls, [["promote", str(made["change"]), "--validate-only", "--json"]])
        # What the model saw: the active version's files, the memory file, the issue and its scenario.
        user = model.users[0]
        self.assertIn('<file path="prompt.md">\nBe brief.', user)
        self.assertIn("old rules", user)
        self.assertIn("I001-1", user)
        self.assertNotIn("I001-2", user.split("<scenarios_that_replay_it>")[1].split("</")[0])

    def test_a_refused_change_goes_back_once_with_the_errors(self):
        self.seed(an_issue(scenarios=[{"id": "I001-1", "verdict": "confirmed"}]))
        model = ScriptedModel([a_change(path="soul.md"), a_change()])
        evals = FakeEvals(validation=[["'soul.md' is not a harness file or a memory/ path"], []])
        made = propose("I001", model, evals)
        self.assertEqual(made["errors"], [])
        self.assertEqual(len(model.users), 2)
        self.assertIn("soul.md' is not a harness file", model.users[1])
        self.assertNotIn("<validation_errors>", model.users[0])
        self.assertEqual(json.loads(made["change"].read_text())["writes"], {"prompt.md": "Ask before ordering from a new shop.\n"})
        # Still refused after the retry: it is reported, not tried a third time.
        evals = FakeEvals(validation=[["bad"], ["still bad"]])
        made = propose("I001", ScriptedModel([a_change()]), evals)
        self.assertEqual(made["errors"], ["still bad"])
        self.assertEqual(made["attempt"], 2)

    def test_needs_a_confirmed_scenario_and_a_harness(self):
        self.seed(an_issue())
        with self.assertRaisesRegex(ImproveError, "no confirmed scenario"):
            propose("I001", ScriptedModel([a_change()]), FakeEvals())
        self.assertEqual(propose("I001", ScriptedModel([a_change()]), FakeEvals(), origin=["I001-9"])["attempt"], 1)
        (self.tmp / "harness" / "active").unlink()
        with self.assertRaisesRegex(ImproveError, "harness init"):
            propose("I001", ScriptedModel([a_change()]), FakeEvals(), origin=["I001-9"])

    def test_a_report_given_by_hand_reaches_the_prompt(self):
        self.seed(an_issue(scenarios=[{"id": "I001-1", "verdict": "confirmed"}]))
        report = self.tmp / "old-report.json"
        report.write_text(json.dumps(gate("reject")))
        model = ScriptedModel([a_change()])
        propose("I001", model, FakeEvals(), reports=[report])
        self.assertIn("pass at least 80%", model.users[0])


class CycleTest(Base):
    def test_happy_path_to_promoted(self):
        self.seed(an_issue())
        evals, model = FakeEvals(replays=[gate("promote", promoted=True)]), ScriptedModel([a_change()])
        result = self.run_cycle(model, evals)
        issue = find_issue("I001")
        self.assertEqual((issue["status"], result["promoted"]), ("promoted", ["v1"]))
        self.assertEqual(issue["scenarios"], [{"id": "I001-1", "verdict": "confirmed"}])
        self.assertEqual([a["decision"] for a in issue["attempts"]], ["promote"])
        self.assertTrue(Path(issue["attempts"][0]["report"]).is_file())
        # validate, promote, then the whole chats on the new harness: the task gets done.
        self.assertEqual(evals.steps(), ["build", "replay", "promote", "promote", "climb"])
        self.assertEqual(evals.calls[-1], ["replay", "I001", "--next-level", "2", "--issues", str(self.tmp / "improve" / "issues.json"), "--json"])
        self.assertIn("--issues", evals.calls[0])
        self.assertIn("Restart the agent to use version v1.", self.output)
        self.assertEqual(issue["cost"]["unpriced"], 4)  # rebuild, reproduce, replay and the whole-task check gave no price
        self.assertAlmostEqual(issue["cost"]["usd"], 0.1)  # the review model's one call
        self.assertEqual(issue["levels"], [{"level": 1, "scenarios": ["I001-1"], "attempts": 1, "version": "v1"}])
        self.assertFalse(issue["task_check"])

    def test_after_a_fix_the_task_still_fails_so_the_next_level_is_worked(self):
        self.seed(an_issue())
        climbs = [{"accomplished": False, "reason": "still fails", "kept": ["I001-L2-1"], "skipped": []}]
        evals = FakeEvals(replays=[gate("promote", promoted=True), gate("reject"), gate("promote", promoted=True, candidate_version="v2")], climbs=climbs)
        model = ScriptedModel([a_change()])
        result = self.run_cycle(model, evals)
        issue = find_issue("I001")
        self.assertEqual((issue["status"], issue["level"], result["promoted"]), ("promoted", 2, ["v1", "v2"]))
        self.assertEqual(evals.steps(), ["build", "replay", "promote", "promote", "climb", "replay", "promote", "promote", "promote", "promote", "climb"])
        # Level 2 replays its own scenario, and its change must fix that one.
        self.assertEqual(evals.calls[5][:3], ["replay", "--scenario", "I001-L2-1"])
        self.assertEqual(json.loads(Path(evals.calls[6][1]).read_text())["origin"], ["I001-L2-1"])
        self.assertEqual(evals.calls[-1][3], "3")
        self.assertEqual([(lv["level"], lv["scenarios"], lv["attempts"], lv["version"]) for lv in issue["levels"]], [(1, ["I001-1"], 1, "v1"), (2, ["I001-L2-1"], 2, "v2")])

    def test_each_level_gets_its_own_attempts(self):
        self.seed(an_issue())
        climbs = [{"accomplished": False, "reason": "still fails", "kept": ["I001-L2-1"], "skipped": []}]
        evals = FakeEvals(replays=[gate("promote", promoted=True), gate("reject"), gate("reject")], climbs=climbs)
        self.run_cycle(ScriptedModel([a_change()]), evals, attempts=2)
        issue = find_issue("I001")
        self.assertEqual((issue["status"], issue["level"], len(issue["attempts"])), ("needs_you", 2, 2))
        self.assertIn("2 attempt(s)", issue["note"])

    def test_no_next_level_built_or_no_verdict(self):
        self.seed(an_issue())
        climbs = [{"accomplished": False, "reason": "still fails", "kept": [], "skipped": [{"trace_id": "live:chat-a", "reason": "no failed replay to read"}]}]
        self.run_cycle(ScriptedModel([a_change()]), FakeEvals(replays=[gate("promote", promoted=True)], climbs=climbs))
        issue = find_issue("I001")
        self.assertEqual(issue["status"], "needs_you")
        self.assertIn("no failed replay to read", issue["note"])
        # Cannot tell: unverified, and the check stays due, so cycle --issue tries it again.
        self.seed(an_issue())
        climbs = [{"accomplished": None, "reason": "the director is not certified", "kept": [], "skipped": []}]
        self.run_cycle(ScriptedModel([a_change()]), FakeEvals(replays=[gate("promote", promoted=True)], climbs=climbs))
        issue = find_issue("I001")
        self.assertEqual((issue["status"], issue["task_check"]), ("unverified", True))
        evals = FakeEvals()
        self.run_cycle(ScriptedModel([a_change()]), evals, issue_id="I001")
        self.assertEqual((evals.steps(), find_issue("I001")["status"]), (["climb"], "promoted"))

    def test_budget_stops_before_the_whole_task_check_and_the_next_run_resumes(self):
        self.seed(an_issue())
        evals = FakeEvals(replays=[gate("promote", promoted=True)], cost=0.0)
        with mock.patch("charm_improve.runtime.cycle.spent_in", side_effect=[0.0, 0.0, 5.0]):
            result = self.run_cycle(ScriptedModel([a_change()], price=0.0), evals, budget=5.0)
        self.assertEqual(result["stopped"], "budget")
        self.assertEqual(find_issue("I001")["status"], "next_level")
        evals = FakeEvals()
        self.run_cycle(ScriptedModel([a_change()]), evals)
        self.assertEqual((evals.steps(), find_issue("I001")["status"]), (["climb"], "promoted"))

    def test_rejection_retries_with_feedback_then_needs_you(self):
        self.seed(an_issue())
        evals = FakeEvals(replays=[gate("reject")] * 3)
        model = ScriptedModel([a_change(f"rule {n}\n") for n in (1, 2, 3)])
        self.run_cycle(model, evals)
        issue = find_issue("I001")
        self.assertEqual(issue["status"], "needs_you")
        self.assertEqual(len(evals.commands("promote")), 3)
        self.assertEqual(len(model.users), 3)
        self.assertNotIn("<previous_attempts>", model.users[0])
        # Attempt 2 sees attempt 1's change and the gate's reasons; attempt 3 sees both.
        self.assertIn("rule 1", model.users[1])
        self.assertIn("pass at least 80%", model.users[1])
        self.assertIn("contains: ask George", model.users[1])
        self.assertEqual(model.users[2].count("<attempt number="), 2)
        # Another cycle leaves it for a person.
        again = FakeEvals()
        self.run_cycle(ScriptedModel([a_change()]), again)
        self.assertEqual(again.calls, [])

    def test_invalid_attempts_count(self):
        self.seed(an_issue())
        evals = FakeEvals(validation=[["bad"], ["bad"]] * 3)
        self.run_cycle(ScriptedModel([a_change()]), evals, attempts=2)
        issue = find_issue("I001")
        self.assertEqual([a["decision"] for a in issue["attempts"]], ["invalid", "invalid"])
        self.assertEqual((issue["status"], evals.commands("promote")), ("needs_you", []))

    def test_budget_stops_new_work(self):
        self.seed(an_issue(), an_issue(id="I002", count=1))
        evals = FakeEvals(cost=0.6)
        result = self.run_cycle(ScriptedModel([a_change()]), evals, budget=0.5)
        self.assertEqual(result["stopped"], "budget")
        self.assertEqual(evals.steps(), ["build"])  # replay never started
        self.assertEqual(status_of(find_issue("I001")), "rebuilt")
        self.assertEqual(status_of(find_issue("I002")), "new")
        self.assertIn("Budget of $0.50 reached", self.output)
        # The next cycle picks up where it stopped, without rebuilding.
        evals = FakeEvals(replays=[gate("promote", promoted=True)])
        self.run_cycle(ScriptedModel([a_change()]), evals, issue_id="I001")
        self.assertEqual(evals.steps()[:1], ["replay"])

    def test_held_and_unpromoted_passes_wait_for_a_person(self):
        self.seed(an_issue())
        self.run_cycle(ScriptedModel([a_change()]), FakeEvals(replays=[gate("held", reasons=["touches approvals"])]))
        self.assertEqual(find_issue("I001")["status"], "held")
        self.assertIn("touches approvals", find_issue("I001")["note"])
        # Passed the gate, but the loop is off: held too, with the command that promotes it.
        self.seed(an_issue(id="I002"))
        self.run_cycle(ScriptedModel([a_change()]), FakeEvals(replays=[gate("promote", promoted=False)]), issue_id="I002")
        self.assertEqual(find_issue("I002")["status"], "held")
        self.assertIn("CHARM_SELF_IMPROVE", find_issue("I002")["note"])

    def test_unreplayable_is_skipped_and_other_verdicts_stop_early(self):
        self.seed(an_issue(), an_issue(id="I002"), an_issue(id="I003"), an_issue(id="I004"))
        skipped = {"issue": "I001", "kept": [], "skipped": [{"trace_id": "live:chat-a", "reason": "unreplayable: version 1 trace"}]}
        self.run_cycle(None, FakeEvals(rebuild=skipped), issue_id="I001")
        self.assertEqual(find_issue("I001")["status"], "unreplayable")
        self.assertIn("version 1 trace", find_issue("I001")["note"])
        for issue_id, verdict in (("I002", "flaky"), ("I003", "unverified"), ("I004", "false_alarm")):
            evals = FakeEvals(reproduce=verdict)
            self.run_cycle(None, evals, issue_id=issue_id)  # No model needed: nothing is proposed.
            self.assertEqual(find_issue(issue_id)["status"], verdict)
            self.assertEqual(evals.commands("promote"), [])
        self.assertIn("certify the director", find_issue("I003")["note"])

    def test_picks_most_seen_open_issues_up_to_the_limit(self):
        self.seed(an_issue(id="I001", count=1), an_issue(id="I002", count=5), an_issue(id="I003", count=3, status="promoted"), an_issue(id="I004", count=0))
        evals = FakeEvals(reproduce="flaky")
        self.run_cycle(None, evals, limit=1)
        self.assertEqual([c[2] for c in evals.commands("build")], ["I002"])
        evals = FakeEvals(reproduce="flaky")
        self.run_cycle(None, evals)
        self.assertEqual([c[2] for c in evals.commands("build")], ["I001"])  # I002 is flaky now, I003 done, I004 unseen

    def test_dry_run_runs_nothing(self):
        self.seed(an_issue())
        evals = FakeEvals()
        self.run_cycle(None, evals, dry_run=True)
        self.assertEqual(evals.calls, [])
        self.assertIn("would:", self.output)
        self.assertNotIn("status", load_issues()[0])


class StatusTest(Base):
    def test_old_issue_files_load(self):
        (self.tmp / "improve").mkdir()
        (self.tmp / "improve" / "issues.json").write_text(json.dumps([an_issue()]))
        self.assertEqual(status_of(load_issues()[0]), "new")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["status"]), 0)
        self.assertIn("new (1)", out.getvalue())

    def test_what_needs_you_comes_first(self):
        self.seed(
            an_issue(id="I001", status="promoted"),
            an_issue(id="I002", status="unverified"),
            an_issue(id="I003", status="needs_you", note="three tries"),
            an_issue(id="I004", status="held", note="touches approvals"),
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["status"])
        text = out.getvalue()
        order = [text.index(s) for s in ("held (1)", "needs_you (1)", "unverified (1)", "promoted (1)")]
        self.assertEqual(order, sorted(order))
        self.assertIn("npm run eval -- director exam", text)
        self.assertIn("touches approvals", text)

    def test_status_and_show_name_the_level_and_its_history(self):
        levels = [{"level": 1, "scenarios": ["I001-1"], "attempts": 2, "version": "v1"}]
        self.seed(an_issue(status="confirmed", level=2, levels=levels, scenarios=[{"id": "I001-L2-1", "verdict": "confirmed"}], attempts=[]))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["status"])
            main(["show", "I001"])
        text = out.getvalue()
        self.assertIn("[level 2]", text)
        self.assertIn("level 1: fixed in harness v1 after 2 attempt(s); scenarios I001-1", text)
        self.assertIn("level 2: 0 attempt(s) so far; scenarios I001-L2-1", text)

    def test_reset_clears_the_loops_work_and_its_scenario_files(self):
        folder = self.tmp / "scenarios"
        folder.mkdir()
        for name in ("I001.jsonl", "I001-L2.jsonl", "I001-task.jsonl", "I0010.jsonl", "I002.jsonl"):
            (folder / name).write_text("{}\n")
        self.seed(an_issue(status="needs_you", note="old", level=2, levels=[{"level": 1, "scenarios": ["I001-1"], "attempts": 1, "version": "v1"}],
                           scenarios=[{"id": "I001-L2-1", "verdict": "confirmed"}], attempts=[{"change": "x", "decision": "reject"}], task_check=False, cost={"usd": 1.0, "unpriced": 0}))  # fmt: skip
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["reset", "i001"]), 0)
        issue = find_issue("I001")
        self.assertEqual({k for k in ("scenarios", "attempts", "level", "levels", "task_check", "note") if k in issue}, set())
        self.assertEqual((issue["status"], issue["cost"]["usd"], issue["evidence"]), ("new", 1.0, EVIDENCE))
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["I0010.jsonl", "I002.jsonl"])
        self.assertIn("removed", out.getvalue())
        # The next cycle rebuilds it from its chats.
        evals = FakeEvals(reproduce="flaky")
        self.run_cycle(None, evals)
        self.assertEqual(evals.steps(), ["build", "replay"])


class SessionRecordTest(unittest.TestCase):
    def test_session_rows_are_not_turns(self):
        from charm_improve.runtime import live_trace

        path = Path(tempfile.mkdtemp(prefix="charm-test-session-")) / "chat.jsonl"
        rows = [
            {"type": "session", "version": 2, "harness_version": "v0"},
            {"type": "user", "text": "Hi."},
            {"type": "tool", "id": "c1", "name": "web_search", "input": "x", "args": {"q": "x"}},
            {"type": "session", "version": 2},
            {"type": "tool_result", "id": "c1", "output": "ok"},
            {"type": "text", "text": "Done."},
        ]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        trace = live_trace(path)
        self.assertEqual(len(trace["turns"]), 1)
        self.assertEqual(trace["turns"][0]["user"], "Hi.")
        self.assertEqual([(s["kind"], s.get("output")) for s in trace["turns"][0]["steps"]], [("tool", "ok"), ("text", None)])
        shutil.rmtree(path.parent)


class EvalsJsonTest(unittest.TestCase):
    def test_errors_show_the_command_message(self):
        with self.assertRaisesRegex(ImproveError, "no harness set up"):
            evals_json(lambda args: (2, "", "error: no harness set up yet"), ["replay", "x.json"])
        with self.assertRaisesRegex(ImproveError, "failed"):
            evals_json(lambda args: (0, "not json", ""), ["rebuild", "I001"])


if __name__ == "__main__":
    unittest.main()
