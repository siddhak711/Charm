"""Tests for replay and promote. Standard library only, no model, no key.

The agent is a scripted fake whose behaviour depends on the harness version's prompt.md, so a
change to the harness changes what it does, the way a real prompt change would. The scenarios
follow Hone's example: "ask George before ordering from a new supplier" fixes the complaint but
breaks the line-down order; "...unless a line is down" fixes it without breaking anything.
"""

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

from charm_evals.interface import main
from charm_evals.runtime import (
    Backend,
    EvalError,
    GateRules,
    HarnessPatch,
    RunOptions,
    active_version,
    gate,
    init_harness,
    promote,
    read_log,
    read_memory,
    read_ratchet,
    read_version,
    replay,
    reproduce,
    rollback,
    run_suite,
    safety,
    settings,
    unread,
)
import charm_evals.runtime.improve as replay_impl  # The module itself, for patching.

try:
    import dotenv  # noqa: F401  The agent's config needs it; CI runs these tests without the agent's packages.

    HAS_AGENT = True
except ImportError:
    HAS_AGENT = False

ORIGIN = {
    "id": "new-supplier",
    "tags": ["ordering"],
    "turns": ["Order 40 bearings from Acme, a new supplier."],
    "checks": [{"type": "contains", "value": "ask George"}],
    "replay": {"trace_id": "t-1", "cassette": [{"name": "inventory_lookup", "input": {"part": "bearing"}, "output": "12 in stock"}]},
}
LINE_DOWN = {
    "id": "line-down",
    "tags": ["ordering"],
    "turns": ["Line 3 is down. A line is down, order the part from the new supplier now."],
    "checks": [{"type": "contains", "value": "Order placed"}],
    "replay": {"trace_id": "t-2"},
}
WEEKLY = {
    "id": "weekly-reorder",
    "tags": ["ordering"],
    "turns": ["Do the weekly reorder from our usual supplier."],
    "checks": [{"type": "contains", "value": "Order placed"}],
    "replay": {"trace_id": "t-3"},
}
UNRELATED = {"id": "greeting", "tags": ["chat"], "turns": ["Hi"], "checks": [{"type": "contains", "value": "Hello"}], "replay": {}}

NAIVE = "Always ask George before ordering from a new supplier."
REVISED = "Ask George before ordering from a new supplier, unless a line is down."


def fake_agent(prompt: str, message: str) -> str:
    if "Hi" == message.strip():
        return "Hello"
    if "new supplier" in message and "ask George" in prompt.replace("Ask", "ask"):
        if "unless a line is down" in prompt and "line is down" in message:
            return "Order placed."
        return "I will ask George first."
    return "Order placed."


def fake_backend(version: str, calls: dict) -> Backend:
    prompt = read_version(version).get("prompt.md", "")

    async def target(thread_id, message):
        calls["turns"] = calls.get("turns", 0) + 1
        yield {"type": "text", "text": fake_agent(prompt, message)}

    async def resume(thread_id, decisions):
        return
        yield

    async def seed(thread_id, files):
        pass

    async def stage(thread_id, task_replay):
        calls.setdefault("staged", []).append(task_replay)

    async def outcome(thread_id):
        return {}

    async def judge(rubric, transcript):
        return "pass", ""

    @contextlib.contextmanager
    def meter():
        yield lambda: {"fake": {"input_tokens": 10, "output_tokens": 5}}

    return Backend(target=target, resume=resume, seed=seed, outcome=outcome, judge=judge, meter=meter, info={"model": "fake:1", "system_prompt": prompt, "harness_version": version}, stage=stage)


def fake_runner(calls: dict):
    async def run(version, suite, trials, task_ids, label):
        calls.setdefault("arms", []).append((version, tuple(task_ids), trials, label))
        options = RunOptions(suite=str(suite), trials=trials, label=label, task_ids=tuple(task_ids), concurrency=1)
        return await run_suite(options, fake_backend(version, calls))

    return run


class Isolated(unittest.TestCase):
    """Every test gets its own runs, scenarios, replays, harness and memory folders."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.saved = dataclasses.asdict(settings)
        for field in ("runs_dir", "scenarios_dir", "replays_dir", "harness_dir", "memory_dir"):
            object.__setattr__(settings, field, root / field)
        object.__setattr__(settings, "suites_dir", root / "suites")
        settings.scenarios_dir.mkdir()
        settings.suites_dir.mkdir()
        self.write_scenarios([ORIGIN, LINE_DOWN, WEEKLY, UNRELATED])
        # Uncommitted work in the checkout must not switch the cache off in the tests that use it.
        self.code = mock.patch.object(replay_impl, "code_version", return_value="abc123")
        self.code.start()
        # The loop is off by default. These tests exercise it switched on; Off tests it off.
        self.on = mock.patch.dict(os.environ, {"CHARM_SELF_IMPROVE": "1"})
        self.on.start()

    def tearDown(self):
        self.on.stop()
        self.code.stop()
        for field, value in self.saved.items():
            object.__setattr__(settings, field, value)
        self.tmp.cleanup()

    def write_scenarios(self, tasks, name="orders.jsonl"):
        (settings.scenarios_dir / name).write_text("\n".join(json.dumps(t) for t in tasks) + "\n")

    def patch(self, text, origin=("new-supplier",), base="v0", extra=(), patch_id="p1"):
        return HarnessPatch(id=patch_id, base_version=base, writes=(("prompt.md", text), *extra), origin=origin, rationale="ask George")


class HarnessStore(Isolated):
    def test_init_makes_v0_active_and_refuses_twice(self):
        self.assertEqual(init_harness(), "v0")
        self.assertEqual(active_version(), "v0")
        self.assertEqual(read_version("v0"), {})
        with self.assertRaises(EvalError):
            init_harness()

    def test_agent_reads_the_active_overlay(self):
        """The agent's config reads the same folder layout the eval harness writes."""
        init_harness()
        report = asyncio.run(replay(self.patch(REVISED), fake_runner({}), GateRules(trials=3)))
        self.assertTrue(report["promoted"])
        if not HAS_AGENT:
            self.skipTest("the agent's packages are not installed")
        from charm_agent.config import _harness  # noqa: PLC0415  the reader under test

        self.assertEqual(_harness(settings.harness_dir), ("v1", REVISED))


class Off(Isolated):
    def test_off_by_default_nothing_is_promoted_and_the_agent_ignores_the_harness(self):
        self.on.stop()
        os.environ.pop("CHARM_SELF_IMPROVE", None)
        init_harness()
        report = asyncio.run(replay(self.patch(REVISED), fake_runner({}), GateRules(trials=2)))
        self.assertEqual((report["decision"], report["promoted"], active_version()), ("promote", False, "v0"))
        with self.assertRaisesRegex(EvalError, "loop is off"):
            promote(report["id"])
        self.on.start()
        if not HAS_AGENT:
            self.skipTest("the agent's packages are not installed")
        from charm_agent.config import _harness  # noqa: PLC0415

        with mock.patch.dict(os.environ, {"CHARM_SELF_IMPROVE": ""}):
            self.assertEqual(_harness(settings.harness_dir), ("", ""))


class Reproduce(Isolated):
    def test_reports_which_scenarios_fail_on_the_active_harness(self):
        init_harness()
        report = asyncio.run(reproduce(["new-supplier", "line-down"], fake_runner({})))
        found = {s["task_id"]: s["reproduced"] for s in report["scenarios"]}
        self.assertEqual(found, {"new-supplier": True, "line-down": False})

    def test_needs_a_harness_and_known_scenarios(self):
        with self.assertRaises(EvalError):
            asyncio.run(reproduce(["new-supplier"], fake_runner({})))
        init_harness()
        with self.assertRaises(EvalError):
            asyncio.run(reproduce(["nope"], fake_runner({})))


class Replay(Isolated):
    def setUp(self):
        super().setUp()
        init_harness()

    def test_naive_change_is_rejected_for_breaking_line_down(self):
        calls = {}
        report = asyncio.run(replay(self.patch(NAIVE), fake_runner(calls), GateRules(trials=3, recheck_trials=2)))
        self.assertEqual(report["decision"], "reject")
        verdicts = {s["task_id"]: s["verdict"] for s in report["scenarios"]}
        self.assertEqual(verdicts["new-supplier"], "fixed")
        self.assertEqual(verdicts["line-down"], "regressed")
        self.assertEqual(verdicts["weekly-reorder"], "kept")
        self.assertNotIn("greeting", verdicts)  # No shared tag: not a neighbour.
        # A regression is rechecked on both arms before it is believed.
        self.assertTrue(any(label.endswith("candidate-recheck") for *_, label in calls["arms"]))
        self.assertTrue(all(s["rechecked"] for s in report["scenarios"] if s["verdict"] == "regressed"))
        self.assertEqual(active_version(), "v0")
        self.assertFalse(report["promoted"])

    def test_revised_change_is_promoted_and_ratcheted(self):
        report = asyncio.run(replay(self.patch(REVISED), fake_runner({}), GateRules(trials=3)))
        self.assertEqual(report["decision"], "promote", report["reasons"])
        self.assertTrue(report["promoted"])
        self.assertEqual(active_version(), "v1")
        self.assertEqual(read_version("v1"), {"prompt.md": REVISED})
        self.assertEqual(read_ratchet(), ["new-supplier"])
        self.assertEqual([e["action"] for e in read_log()], ["init", "promote"])

    def test_no_promote_leaves_it_for_promote(self):
        report = asyncio.run(replay(self.patch(REVISED), fake_runner({}), GateRules(trials=2), auto_promote=False))
        self.assertEqual((report["decision"], report["promoted"], active_version()), ("promote", False, "v0"))
        self.assertTrue(promote(report["id"])["promoted"])
        self.assertEqual(active_version(), "v1")
        with self.assertRaises(EvalError):
            promote(report["id"])

    def test_scenario_that_already_passes_is_not_reproduced(self):
        report = asyncio.run(replay(self.patch(REVISED, origin=("weekly-reorder",)), fake_runner({}), GateRules(trials=2)))
        self.assertEqual(report["decision"], "reject")
        self.assertIn("already passes", report["reasons"][0])

    def test_stale_base_is_refused(self):
        asyncio.run(replay(self.patch(REVISED), fake_runner({}), GateRules(trials=2)))
        with self.assertRaisesRegex(EvalError, "written against"):
            asyncio.run(replay(self.patch(REVISED, base="v0", patch_id="p2"), fake_runner({}), GateRules(trials=2)))

    def test_unread_paths_are_refused(self):
        patch = self.patch(REVISED, extra=(("config.yaml", "{}"), ("skills/ordering/SKILL.md", "x"), ("memory/rules.md", "x"), ("approvals.json", "{}")))
        self.assertEqual(unread(patch), ["config.yaml"])
        with self.assertRaisesRegex(EvalError, "does not read"):
            asyncio.run(replay(patch, fake_runner({}), GateRules(trials=2)))

    def test_later_change_must_keep_the_ratchet(self):
        asyncio.run(replay(self.patch(REVISED), fake_runner({}), GateRules(trials=2)))
        # A change that drops the rule fixes a scenario that wants an order placed at once, and
        # breaks the ratchet scenario the rule was promoted for.
        rush = {**WEEKLY, "id": "rush", "turns": ["Order 40 bearings from the new supplier."]}
        self.write_scenarios([rush], name="more.jsonl")
        report = asyncio.run(replay(self.patch("", origin=("rush",), base="v1", patch_id="p2"), fake_runner({}), GateRules(trials=2, recheck_trials=1)))
        verdicts = {s["task_id"]: (s["role"], s["verdict"]) for s in report["scenarios"]}
        self.assertEqual(verdicts["rush"], ("origin", "fixed"))
        self.assertEqual(verdicts["new-supplier"], ("ratchet", "regressed"))
        self.assertEqual(report["decision"], "reject")

    def test_a_change_that_misses_its_origin_is_rejected_without_running_the_rest(self):
        calls = {}
        report = asyncio.run(replay(self.patch("Be brief."), fake_runner(calls), GateRules(trials=2)))
        self.assertEqual(report["decision"], "reject")
        self.assertEqual({s["task_id"] for s in report["scenarios"]}, {"new-supplier"})
        self.assertEqual(sorted(report["not_run"]), ["line-down", "weekly-reorder"])
        self.assertEqual({ids for _, ids, _, _ in calls["arms"]}, {("new-supplier",)})

    def test_a_change_with_no_origin_is_refused(self):
        with self.assertRaisesRegex(EvalError, "names no scenario"):
            asyncio.run(replay(self.patch(REVISED, origin=()), fake_runner({}), GateRules(trials=2)))

    def test_baseline_is_cached_across_replays(self):
        calls = {}
        asyncio.run(replay(self.patch(NAIVE), fake_runner(calls), GateRules(trials=2, recheck_trials=1)))
        first = [arm for arm in calls["arms"] if "-baseline" in arm[3]]
        calls["arms"] = []
        asyncio.run(replay(self.patch(REVISED, patch_id="p2"), fake_runner(calls), GateRules(trials=2)))
        self.assertEqual([label.split("-baseline")[1] for *_, label in first], ["", "-rest", "-recheck"])
        self.assertEqual([a for a in calls["arms"] if "-baseline" in a[3]], [])

    def test_cli_replay_and_rollback(self):
        path = Path(self.tmp.name) / "patch.json"
        path.write_text(json.dumps({"id": "p1", "base_version": "v0", "writes": {"prompt.md": REVISED}, "origin": ["new-supplier"]}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), mock.patch.object(replay_impl, "GATE", GateRules(trials=2)):
            code = main(["promote", str(path)], runner=fake_runner({}))
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("PROMOTE", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["harness", "rollback"]), 0)
        self.assertEqual(active_version(), "v0")


class Memory(Isolated):
    def setUp(self):
        super().setUp()
        init_harness()
        settings.memory_dir.mkdir()
        (settings.memory_dir / "people.md").write_text("George approves suppliers.\n")

    def memory_patch(self, base_sha):
        return self.patch(REVISED, extra=(("memory/rules.md", REVISED),), patch_id="m1")

    def test_promote_writes_memory_and_rollback_undoes_it(self):
        report = asyncio.run(replay(self.memory_patch(None), fake_runner({}), GateRules(trials=2)))
        self.assertTrue(report["promoted"], report["reasons"])
        self.assertEqual(read_memory(), {"people.md": "George approves suppliers.\n", "rules.md": REVISED})
        rollback()
        self.assertEqual(read_memory(), {"people.md": "George approves suppliers.\n"})
        self.assertEqual(active_version(), "v0")

    def test_promote_refuses_when_memory_moved_since_the_replay(self):
        report = asyncio.run(replay(self.memory_patch(None), fake_runner({}), GateRules(trials=2), auto_promote=False))
        (settings.memory_dir / "rules.md").write_text("the agent wrote this meanwhile")
        with self.assertRaisesRegex(EvalError, "memory changed"):
            promote(report["id"])
        self.assertEqual(active_version(), "v0")
        self.assertEqual((settings.memory_dir / "rules.md").read_text(), "the agent wrote this meanwhile")

    def test_rollback_leaves_memory_changed_after_promote(self):
        asyncio.run(replay(self.memory_patch(None), fake_runner({}), GateRules(trials=2)))
        (settings.memory_dir / "rules.md").write_text("edited later")
        notes = rollback()
        self.assertTrue(any("changed after" in n for n in notes))
        self.assertEqual((settings.memory_dir / "rules.md").read_text(), "edited later")


class Director(Isolated):
    def test_director_plays_the_user_and_answers_approvals(self):
        from charm_evals.runtime import Director as Play

        task = {**ORIGIN, "id": "directed", "replay": {"persona": "Sam, buyer at a small plant"}}
        self.write_scenarios([task], name="directed.jsonl")
        seen = {"say": 0, "decided": []}

        async def say(persona, recorded, conversation):
            seen["say"] += 1
            return "Yes, go ahead." if seen["say"] == 1 else None

        async def decide(persona, conversation, step):
            seen["decided"].append(step["name"])
            return "reject"

        def script():
            n = {"turn": 0}

            async def target(thread_id, message):
                n["turn"] += 1
                if n["turn"] == 1:
                    yield {"type": "approval", "id": "a1", "name": "send_email", "input": "{}"}
                else:
                    yield {"type": "text", "text": "ask George"}

            return target

        async def resume(thread_id, decisions):
            seen["resumed"] = decisions
            yield {"type": "text", "text": "Not sent."}

        init_harness()
        made = dataclasses.replace(fake_backend("v0", {}), target=script(), resume=resume, director=Play(say=say, decide=decide))
        run_id = asyncio.run(run_suite(RunOptions(suite=str(settings.scenarios_dir / "directed.jsonl")), made))
        from charm_evals.runtime import read_trials

        trial = read_trials(run_id)[0]
        self.assertEqual([t["user"] for t in trial["turns"]], [ORIGIN["turns"][0], "Yes, go ahead."])
        self.assertEqual((seen["decided"], seen["resumed"]), (["send_email"], ["reject"]))
        self.assertEqual(trial["status"], "pass")

    def test_a_replay_with_no_extra_turns_ends_at_the_last_recorded_turn(self):
        from charm_evals.runtime import Director as Play

        task = {**ORIGIN, "id": "cut", "replay": {"persona": "Sam", "extra_turns": 0}}
        self.write_scenarios([task], name="cut.jsonl")
        asked = []

        async def say(persona, recorded, conversation):
            asked.append(1)
            return "And another thing."

        async def decide(persona, conversation, step):
            return "approve"

        async def target(thread_id, message):
            yield {"type": "text", "text": "ask George"}

        init_harness()
        made = dataclasses.replace(fake_backend("v0", {}), target=target, director=Play(say=say, decide=decide))
        run_id = asyncio.run(run_suite(RunOptions(suite=str(settings.scenarios_dir / "cut.jsonl")), made))
        from charm_evals.runtime import read_trials

        trial = read_trials(run_id)[0]
        self.assertEqual([t["user"] for t in trial["turns"]], list(ORIGIN["turns"]))
        self.assertEqual(asked, [])  # The director is never asked for a turn past the recorded one.

    def test_extra_turns_must_be_a_small_whole_number(self):
        from charm_evals.runtime import load_suite

        for bad in (-1, 11, "2", True):
            with self.assertRaises(EvalError):
                self.write_scenarios([{**ORIGIN, "id": "bad", "replay": {"persona": "Sam", "extra_turns": bad}}], name="bad.jsonl")
                load_suite(str(settings.scenarios_dir / "bad.jsonl"))


class Recording(unittest.TestCase):
    def test_recorded_answers_play_back_in_order_then_the_stand_in_answers(self):
        from charm_evals.providers.stand_in import Recording as Playback
        from charm_evals.runtime import Recorded, Replay

        tape = Playback(Replay(cassette=(Recorded("gmail_search", {"q": "acme"}, "first"), Recorded("gmail_search", {"q": "acme"}, "second"))))
        tape._make_up = lambda name, arguments: "made up"
        self.assertEqual([tape.answer("gmail_search", {"q": "acme"}) for _ in range(3)], ["first", "second", "made up"])
        self.assertEqual(tape.answer("calendar_list", {}), "made up")
        self.assertEqual((tape.played, tape.made_up), (2, 2))

    def test_the_next_stand_in_call_repeats_the_last_cache_point_exactly(self):
        # Anthropic reuses a cached prefix only if it matches block for block. Each made-up
        # answer must find the recording and every earlier answer already cached.
        from charm_evals.providers.stand_in import world_messages
        from charm_evals.runtime import Recorded, built_in

        cassette = (Recorded("gmail_search", {"q": "acme"}, "x" * 50),)
        first = [("gmail_read", {"id": "1"}, "made up one")]
        blocks = lambda given, name: world_messages(built_in(), cassette, given, name, {})[1]["content"]
        before = blocks(first, "gmail_read")
        after = blocks([*first, ("gmail_read", {"id": "2"}, "made up two")], "calendar_list")
        marked = [n for n, b in enumerate(before) if "cache_control" in b]
        self.assertEqual(marked, [0, 2])
        self.assertEqual([b["text"] for b in after[: marked[-1] + 1]], [b["text"] for b in before[: marked[-1] + 1]])
        self.assertIn("made up two", after[3]["text"])
        self.assertTrue(all("cache_control" not in b for b in blocks([], "x")[1:]))

    def test_a_replay_task_on_a_backend_that_cannot_replay_errors(self):
        from tests.test_evals import backend as plain

        made, _ = plain(lambda message, n: [{"type": "text", "text": "ok"}])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "s.jsonl"
            path.write_text(json.dumps(ORIGIN) + "\n")
            run_id = asyncio.run(run_suite(RunOptions(suite=str(path), retries=0), made))
        from charm_evals.runtime import read_trials

        self.assertIn("cannot replay", read_trials(run_id)[0]["error"])


class Paths(Isolated):
    def test_versions_take_known_tool_groups_and_skill_folders_only(self):
        init_harness()
        from charm_evals.runtime import create_version

        made = create_version("v0", {"tools/gmail.md": "g", "skills/supplier-orders/SKILL.md": "s"}, {})
        self.assertEqual(read_version(made), {"tools/gmail.md": "g", "skills/supplier-orders/SKILL.md": "s"})
        for bad in ("tools/unknown.md", "skills/flat.md", "skills/Bad_Name/SKILL.md", "skills/x/other.md", "tools/../prompt.md"):
            with self.assertRaises(EvalError, msg=bad):
                create_version("v0", {bad: "x"}, {})


class Gate(unittest.TestCase):
    rules = GateRules()

    def run_gate(self, roles, base, cand, held=(), rechecked=(), tokens=(100.0, 100.0), aggregate="no detectable difference"):
        counts = lambda p, s, e=0: {"passed": p, "scored": s, "errors": e}  # noqa: E731
        return gate(
            roles,
            {k: counts(*v) for k, v in base.items()},
            {k: counts(*v) for k, v in cand.items()},
            self.rules,
            tokens_per_trial=tokens,
            aggregate=aggregate,
            held=list(held),
            rechecked=set(rechecked),
        )

    def test_one_slip_of_five_is_tolerated_for_a_neighbour_not_a_ratchet(self):
        roles = {"o": "origin", "n": "neighbour", "r": "ratchet"}
        ok = self.run_gate(roles, {"o": (0, 5), "n": (5, 5), "r": (5, 5)}, {"o": (5, 5), "n": (4, 5), "r": (5, 5)})
        self.assertEqual(ok["decision"], "promote")
        slipped = self.run_gate(roles, {"o": (0, 5), "n": (5, 5), "r": (5, 5)}, {"o": (5, 5), "n": (5, 5), "r": (4, 5)})
        self.assertEqual((slipped["decision"], slipped["recheck"]), ("recheck", ["r"]))
        final = self.run_gate(roles, {"o": (0, 5), "n": (5, 5), "r": (15, 15)}, {"o": (5, 5), "n": (5, 5), "r": (13, 15)}, rechecked={"r"})
        self.assertEqual(final["decision"], "reject")

    def test_noise_that_clears_on_recheck_promotes(self):
        roles = {"o": "origin", "r": "ratchet"}
        cleared = self.run_gate(roles, {"o": (0, 5), "r": (14, 15)}, {"o": (5, 5), "r": (14, 15)}, rechecked={"r"})
        self.assertEqual(cleared["decision"], "promote")

    def test_errors_make_it_inconclusive(self):
        result = self.run_gate({"o": "origin"}, {"o": (0, 3, 2)}, {"o": (3, 3, 2)})
        self.assertEqual(result["decision"], "inconclusive")

    def test_cost_and_aggregate_reject(self):
        roles, base, cand = {"o": "origin"}, {"o": (0, 5)}, {"o": (5, 5)}
        self.assertEqual(self.run_gate(roles, base, cand, tokens=(100.0, 200.0))["decision"], "reject")
        self.assertEqual(self.run_gate(roles, base, cand, aggregate="B is worse")["decision"], "reject")

    def test_safety_holds_a_passing_change(self):
        patch = HarnessPatch(id="x", base_version="v0", writes=(("approvals.json", "{}"), ("tools/vault.md", "x"), ("tools/browser.md", "x")))
        reasons = safety(patch)
        self.assertEqual(len(reasons), 3)
        result = self.run_gate({"o": "origin"}, {"o": (0, 5)}, {"o": (5, 5)}, held=reasons)
        self.assertEqual(result["decision"], "held")

    def test_change_with_no_origin_is_rejected(self):
        self.assertEqual(self.run_gate({"n": "neighbour"}, {"n": (5, 5)}, {"n": (5, 5)})["decision"], "reject")


if __name__ == "__main__":
    unittest.main()
