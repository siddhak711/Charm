"""Tests for the director: its store, corpus, exam and learning. Standard library only, no model.

The models are fakes. The fake director answers right only when its version holds a lesson or
the word "careful" in its world instructions, so a learned version really does better.
"""

import asyncio
import contextlib
import dataclasses
import io
import json
import tempfile
import unittest
from pathlib import Path

# test_evals points the runs folder at its own temporary folder before charm_evals is first
# imported; importing it first keeps that true whichever test file loads first.
from tests import test_evals  # noqa: F401
from charm_evals.interface import main
from charm_evals.runtime import (
    Backend,
    Corpus,
    ExamModels,
    ExamOptions,
    EvalError,
    RunOptions,
    Trace,
    active_director,
    agreement_score,
    always_wrong,
    certificate_status,
    clears,
    cost,
    create_director,
    director_status,
    director_versions,
    exam,
    init_director,
    is_unverified,
    keep,
    learn,
    load_corpus,
    made_up_share,
    merge_lessons,
    part_score,
    read_certificate,
    read_director,
    read_director_log,
    read_exams,
    run_suite,
    set_active_director,
    settings,
    write_certificate,
    side_of,
    similar,
    split_prompt,
    user_questions,
    world_questions,
)
from charm_evals.repo import configured_traces_dir, join_prompt, without
from charm_evals.service import MIN_TRACES, TARGETS, certificate, exam_hash, exam_verdict, usage_delta

MODEL = "fake:standin"


def write_trace(folder: Path, trace_id: str, turns: int = 4, version: int = 2, report: str = "", bad: bool = False) -> None:
    lines = [{"type": "session", "schema": 2, "harness_version": "v1", "model": "fake:agent", "timezone": "America/New_York", "started_local": "2026-12-01T09:00:00-05:00", "tools": [], "memory": {"people.md": "George"}}] if version == 2 else []
    for n in range(turns):
        lines += [{"type": "user", "text": f"{'BAD ' if bad else ''}message {trace_id} {n} about bearings"}]
        lines += [{"type": "tool", "id": f"c{n}", "name": "gmail_search", "input": "{}", "args": {"q": f"{trace_id}-{n}"}}, {"type": "tool_result", "id": f"c{n}", "output": f"out-{trace_id}-{n}"}]
        lines += [{"type": "text", "text": f"reply {n}"}]
    if report:
        lines.append({"type": "report", "problem": report, "wanted": ""})
    (folder / f"{trace_id}.jsonl").write_text("\n".join(json.dumps({"at": "2026-12-01T09:00:00Z", "thread_id": trace_id, **r}) for r in lines) + "\n")


def make_corpus(folder: Path, exam_traces: int = 6, learn_traces: int = 8, **kwargs) -> None:
    have = {"learn": 0, "exam": 0}
    want = {"learn": learn_traces, "exam": exam_traces}
    n = 0
    while have != want:
        trace_id = f"t{n}"
        n += 1
        side = side_of(trace_id)
        if have[side] < want[side]:
            write_trace(folder, trace_id, **kwargs)
            have[side] += 1


class Isolated(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.saved = dataclasses.asdict(settings)
        object.__setattr__(settings, "director_dir", self.root / "director")
        object.__setattr__(settings, "runs_dir", self.root / "runs")
        self.traces = self.root / "traces"
        self.traces.mkdir()
        self.labels = self.root / "labels.jsonl"

    def tearDown(self):
        for field, value in self.saved.items():
            object.__setattr__(settings, field, value)
        self.tmp.cleanup()

    def corpus(self) -> Corpus:
        return load_corpus(self.traces, self.labels)


def fake_models(seen=None, good_world=lambda v: "careful" in v.world, good_user=lambda v: bool(v.lessons), judged="exact", kinds=None, replay=None):
    """Truth is read back from the traces: the director is right when its version is good."""
    seen = seen if seen is not None else {}
    kinds = kinds or {"world": "contradicted_recording", "user": "unlike_person"}

    async def world(version, cassette, given, name, args):
        seen.setdefault("worlds", []).append(version.version)
        return "out-" + args["q"] if good_world(version) else "no data"

    async def user(version, pool, earlier, conversation):
        seen.setdefault("pools", []).append({t.trace_id for t in pool})
        seen.setdefault("conversations", []).append(conversation)
        if version.version == "blank" or not good_user(version):
            return "ok"
        n = len(earlier)
        trace_id = earlier[0].split()[1]
        return f"message {trace_id} {n} about bearings"

    async def judge_world(cassette, name, args, real, got):
        return "yes" if judged == "always" or got == real else "no"

    async def judge_user(conversation, real, got):
        return "yes" if judged == "always" or got.replace("BAD ", "") == real.replace("BAD ", "") else "no"

    async def judge_replay(transcript, note):
        return "wrong" if "BAD" in transcript else "right"

    async def classify(part, context, real, got):
        return kinds[part], f"the real person did {real[:20]}, the director did {got[:20]}"

    async def propose(world_text, misses):
        return world_text + " Be careful to match the recording."

    return ExamModels(world, user, judge_world, judge_user, judge_replay, classify, propose, lambda: ({}, {}), MODEL, "fake:judge")


def make_runner(made: dict, usage=None):
    """The end-to-end replays, run in process with a fake agent that echoes each message."""

    async def runner(harness, model, suite, trials, task_ids, label, director):
        made.setdefault("calls", []).append((harness, model, trials, sorted(task_ids), director))
        lines = [json.loads(line) for line in suite.read_text().splitlines()]

        async def target(thread_id, message):
            yield {"type": "text", "text": f"I read: {message}"}

        async def nothing(*_):
            return {}

        async def judge(rubric, transcript):
            return "pass", ""

        async def stage(thread_id, replay):
            made["replay"] = replay

        @contextlib.contextmanager
        def meter():
            yield lambda: usage or {}

        backend = Backend(target=target, resume=nothing, seed=nothing, outcome=nothing, judge=judge, meter=meter, info={"model": model}, stage=stage, answers=lambda: (1, 0))
        made["lines"] = lines
        return await run_suite(RunOptions(suite=str(suite), trials=trials, label=label, retries=0, task_ids=tuple(task_ids)), backend)

    return runner


class Store(Isolated):
    def test_no_store_means_the_built_in_v0_and_nothing_is_written(self):
        self.assertEqual(active_director().version, "v0")
        self.assertIn("You play the user", active_director().user)
        self.assertFalse(settings.director_dir.exists())

    def test_versions_are_numbered_immutable_and_activated_on_request(self):
        self.assertEqual(init_director(), "v0")
        made = create_director("user text", "world text", ({"text": "be curt", "trace_id": "a"},), note="first")
        self.assertEqual((made, director_versions(), active_director().version), ("v1", ["v0", "v1"], "v0"))
        self.assertEqual(read_director("v1").lessons[0]["text"], "be curt")
        self.assertEqual(split_prompt(join_prompt("u", "w")), ("u", "w"))
        set_active_director("v1", "test")
        self.assertEqual(active_director().version, "v1")
        self.assertEqual([e["event"] for e in read_director_log()], ["created", "active"])
        with self.assertRaises(EvalError):
            read_director("v9")
        with self.assertRaises(FileExistsError):  # Never overwrite a version.
            (settings.director_dir / "versions" / "v1").mkdir()


class Corpus_(Isolated):
    def test_split_is_stable_and_about_eighty_twenty(self):
        ids = [f"trace-{n}" for n in range(1000)]
        sides = [side_of(i) for i in ids]
        self.assertEqual(sides, [side_of(i) for i in ids])
        self.assertTrue(760 < sides.count("learn") < 840)

    def test_only_version_two_traces_load_and_labels_win_over_reports(self):
        make_corpus(self.traces, exam_traces=3, learn_traces=3)
        write_trace(self.traces, "old", version=1)
        write_trace(self.traces, "reported", report="it ordered twice")
        self.labels.write_text(json.dumps({"trace_id": "reported", "outcome": "right", "note": "fine after all"}) + "\n")
        found = self.corpus()
        everyone = {t.trace_id: t for t in (*found.learn, *found.exam)}
        self.assertNotIn("old", everyone)
        self.assertEqual(found.skipped, 1)
        self.assertEqual(everyone["reported"].label, "right")
        self.labels.write_text("")
        again = {t.trace_id: t for t in (*self.corpus().learn, *self.corpus().exam)}
        self.assertEqual((again["reported"].label, again["reported"].note), ("wrong", "it ordered twice"))
        self.assertTrue(all(side_of(t.trace_id) == "exam" for t in found.exam))

    def test_similar_picks_by_word_overlap(self):
        def trace(trace_id, *users):
            return Trace(trace_id, {}, tuple({"user": u, "steps": []} for u in users), "right")

        pool = (trace("a", "order bearings from acme"), trace("b", "what is on my calendar friday"), trace("c", "unrelated words only"))
        picked = similar(("please order bearings", "from acme again"), pool, 2)
        self.assertEqual([t.trace_id for t in picked], ["a"])  # Zero overlap is not similar.


class Questions(Isolated):
    def test_the_halves_hide_the_second_half_from_the_director(self):
        write_trace(self.traces, "q")
        trace = load_corpus(self.traces, self.labels)
        trace = (trace.learn + trace.exam)[0]
        cassette, asked = world_questions(trace)
        self.assertEqual([c.output for c in cassette], ["out-q-0", "out-q-1"])
        self.assertEqual([c.output for c in asked], ["out-q-2", "out-q-3"])
        questions = user_questions(trace)
        self.assertEqual([q.real for q in questions], ["message q 2 about bearings", "message q 3 about bearings"])
        for q in questions:
            self.assertNotIn(q.real, q.conversation)
        self.assertIn("message q 2 about bearings", questions[1].conversation)  # Real history up to the point.

    def test_a_second_half_call_the_first_half_holds_is_played_back_not_asked(self):
        write_trace(self.traces, "dup", turns=2)
        found = load_corpus(self.traces, self.labels)
        trace = (found.learn + found.exam)[0]
        steps = trace.turns[1]["steps"]
        steps[0]["args"] = {"q": "dup-0"}  # The same call as turn 0.
        self.assertEqual(world_questions(trace)[1], [])


class Scoring(unittest.TestCase):
    def test_part_score_is_per_trace_and_unknown_is_left_out(self):
        rows = [("a", "yes"), ("a", "yes"), ("b", "yes"), ("b", "no"), ("c", "unknown")]
        score = part_score(rows, 0.5)
        self.assertEqual((score["n"], score["yes"], score["no"], score["unknown"]), (2, 3, 1, 1))
        self.assertAlmostEqual(score["score"], 0.75)
        self.assertTrue(score["met"])

    def test_agreement_with_labels_overall_and_on_wrong_traces_only(self):
        rows = [(f"r{n}", "right", "right") for n in range(4)] + [("w1", "wrong", "wrong"), ("w2", "wrong", "right")]
        self.assertAlmostEqual(agreement_score(rows)["score"], 5 / 6)
        self.assertAlmostEqual(agreement_score(rows, only="wrong")["score"], 0.5)
        self.assertAlmostEqual(always_wrong(rows)["score"], 2 / 6)

    def test_clearing_needs_intervals_that_do_not_touch(self):
        good = part_score([(f"t{n}", "yes") for n in range(20)])
        bad = part_score([(f"t{n}", "no") for n in range(20)])
        self.assertTrue(clears(good, bad))
        self.assertFalse(clears(good, good))
        self.assertFalse(clears(part_score([]), bad))

    def test_cost_uses_list_prices_and_reports_unknown_models(self):
        usage = {"openrouter:anthropic/claude-sonnet-5.5": {"input_tokens": 1_000_000, "output_tokens": 0}}
        self.assertAlmostEqual(cost(usage, {})["total_usd"], 2.0)
        self.assertIsNone(cost({"mystery": {"input_tokens": 5, "output_tokens": 5}}, {})["total_usd"])

    def test_lessons_are_flat_deduped_and_capped_newest_last(self):
        old = tuple({"text": f"l{n}", "trace_id": "x"} for n in range(5))
        merged = merge_lessons(old, [{"text": "L1", "trace_id": "y"}, {"text": "new", "trace_id": "y"}], cap=4)
        self.assertEqual([m["text"] for m in merged], ["l3", "l4", "L1", "new"])


class MadeUp(Isolated):
    def test_trials_record_made_up_answers_and_the_report_flags_unverified_ones(self):
        task = {"id": "t", "turns": ["hi"], "checks": [{"type": "contains", "value": "ok"}], "replay": {"trace_id": "t"}}
        suite = self.root / "s.jsonl"
        suite.write_text(json.dumps(task) + "\n")

        async def target(thread_id, message):
            yield {"type": "text", "text": "ok"}

        async def nothing(*_):
            return {}

        async def judge(rubric, transcript):
            return "pass", ""

        async def stage(thread_id, replay):
            pass

        @contextlib.contextmanager
        def meter():
            yield lambda: {}

        counts = {"v": (3, 7)}
        backend = Backend(target=target, resume=nothing, seed=nothing, outcome=nothing, judge=judge, meter=meter, info={"model": "fake"}, stage=stage, answers=lambda: counts["v"])
        run_id = asyncio.run(run_suite(RunOptions(suite=str(suite), retries=0), backend))
        from charm_evals.runtime import read_trials

        trial = read_trials(run_id)[0]
        self.assertEqual((trial["played"], trial["made_up"]), (3, 7))
        self.assertTrue(is_unverified(trial))
        self.assertFalse(is_unverified({"played": 7, "made_up": 3}))  # Exactly 30% is not over.
        self.assertIsNone(made_up_share({}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["report", run_id])
        self.assertIn("UNVERIFIED", out.getvalue())
        self.assertIn("70% made up", out.getvalue())


class Exam(Isolated):
    def setUp(self):
        super().setUp()
        make_corpus(self.traces)

    def run_exam(self, models, version=None, **kwargs):
        return asyncio.run(exam(models, self.corpus(), version or active_director(), kwargs.pop("options", ExamOptions()), **kwargs))

    def certified_exam(self, models=None, **more):
        """A full exam with every part graded. Six traces stand in for thirty (min_traces=1, tests only)."""
        options = ExamOptions(end_to_end=True, trials=2, min_traces=1, **more)
        return self.run_exam(models or fake_models(good_world=lambda v: True, good_user=lambda v: True), options=options, runner=make_runner({}))

    def test_a_good_director_is_certified_a_blank_one_is_not(self):
        report = self.certified_exam()
        self.assertEqual((report["parts"]["world"]["score"], report["parts"]["user"]["score"], report["parts"]["end_to_end"]["score"]), (1.0, 1.0, 1.0))
        self.assertTrue(report["passed"], report["warnings"])
        cert = read_certificate()
        self.assertEqual((cert["director_version"], cert["model"], cert["judge_model"], cert["passed"]), ("v0", MODEL, "fake:judge", True))
        self.assertEqual((cert["exam_id"], cert["exam_traces"]), (report["id"], 6))
        self.assertEqual(cert["exam_hash"], exam_hash(self.corpus().exam))
        self.assertEqual(len(read_exams()), 1)
        weak = self.certified_exam(fake_models())
        self.assertFalse(weak["passed"])
        self.assertEqual(set(weak["unmet"]), {"world", "user"})
        self.assertFalse(read_certificate()["passed"])

    def test_an_exam_without_end_to_end_never_certifies_and_says_why(self):
        report = self.run_exam(fake_models(good_world=lambda v: True, good_user=lambda v: True), options=ExamOptions(min_traces=1))
        self.assertFalse(report["passed"])
        self.assertEqual(report["missing"], ["end_to_end"])
        self.assertTrue(any("end_to_end not run" in w and "--end-to-end" in w for w in report["warnings"]))
        self.assertFalse(read_certificate()["passed"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["director", "exam", "--traces", str(self.traces), "--labels", str(self.labels)], models=fake_models(good_world=lambda v: True, good_user=lambda v: True), e2e=None)
        self.assertIn("end_to_end not run", out.getvalue())

    def test_fewer_than_thirty_exam_traces_never_certify(self):
        self.assertEqual(MIN_TRACES, 30)
        report = self.run_exam(fake_models(good_world=lambda v: True, good_user=lambda v: True), options=ExamOptions(end_to_end=True, trials=2), runner=make_runner({}))
        self.assertFalse(report["passed"])
        self.assertTrue(any("scores are noise" in w for w in report["warnings"]))
        self.assertFalse(read_certificate()["passed"])

    def test_the_verdict_needs_enough_traces_even_when_every_part_is_met_and_clear(self):
        yes = part_score([(f"t{n}", "yes") for n in range(8)], 0.5)
        no = part_score([(f"t{n}", "no") for n in range(8)])
        parts = {p: yes for p in TARGETS}
        controls = {p: no for p in TARGETS}
        self.assertFalse(exam_verdict(parts, controls, MIN_TRACES - 1)["passed"])
        self.assertTrue(exam_verdict(parts, controls, MIN_TRACES)["passed"])
        self.assertFalse(exam_verdict({k: v for k, v in parts.items() if k != "end_to_end"}, controls, 99)["passed"])

    def test_an_exam_that_cannot_beat_the_blank_director_certifies_nothing(self):
        report = self.run_exam(fake_models(judged="always"))  # A judge that says yes to everything.
        self.assertFalse(report["passed"])
        self.assertIn("exam cannot tell directors apart", report["warnings"])
        self.assertEqual(set(report["cannot_tell"]), {"world", "user"})
        self.assertFalse(read_certificate()["passed"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["director", "exam", "--traces", str(self.traces), "--labels", str(self.labels)], models=fake_models(judged="always"), e2e=None)
        self.assertIn("exam cannot tell directors apart", out.getvalue())

    def test_few_traces_are_warned_as_noise(self):
        report = self.run_exam(fake_models(good_world=lambda v: True, good_user=lambda v: True))
        self.assertTrue(any("scores are noise" in w for w in report["warnings"]))

    def test_every_miss_has_a_kind_and_a_lesson(self):
        report = self.run_exam(fake_models())
        self.assertTrue(report["findings"])
        for finding in report["findings"]:
            self.assertIn(finding["kind"], ("contradicted_recording", "unlike_person", "missing_info"))
            self.assertTrue(finding["lesson"].startswith("the real person did"))

    def test_the_director_only_ever_sees_learn_chats_as_examples_and_only_exam_chats_are_graded(self):
        seen = {}
        corpus = self.corpus()
        exam_ids = {t.trace_id for t in corpus.exam}
        asyncio.run(exam(fake_models(seen), corpus, active_director(), ExamOptions(), controls=False))
        self.assertTrue(seen["pools"])
        for pool in seen["pools"]:
            self.assertFalse(pool & exam_ids)
        self.assertTrue(all(any(i in c for i in exam_ids) for c in seen["conversations"]))

    def test_certificate_is_void_for_another_director_or_model(self):
        self.certified_exam()
        info = director_status(self.traces, self.labels, MODEL, "fake:judge")
        self.assertTrue(info["certificate_valid"], info["certificate_why"])
        self.assertFalse(director_status(self.traces, self.labels, "other:model", "fake:judge")["certificate_valid"])
        self.assertIn("judge model", director_status(self.traces, self.labels, MODEL, "other:judge")["certificate_why"])
        create_director("u", "w", ())
        set_active_director("v1")
        self.assertFalse(director_status(self.traces, self.labels, MODEL, "fake:judge")["certificate_valid"])

    def test_certificate_status_names_each_mismatch(self):
        good = {"id": "e1", "passed": True, "parts": {p: {"met": True} for p in TARGETS}}
        cert = certificate("v0", "m", "j", "e1", 6, "h", True)
        check = lambda cert=cert, version="v0", model="m", judge="j", exam_set=(6, "h"), exams=(good,): certificate_status(cert, version, model, judge, exam_set, list(exams))  # noqa: E731
        self.assertTrue(check()[0])
        self.assertIn("is for v0", check(version="v1")[1])
        self.assertIn("stand-in model", check(model="x")[1])
        self.assertIn("judge model", check(judge="x")[1])
        self.assertIn("6 exam traces; the exam set now has 7", check(exam_set=(7, "h"))[1])
        self.assertIn("traces or labels changed", check(exam_set=(6, "other"))[1])
        self.assertIn("not on file", check(exams=())[1])
        self.assertIn("end_to_end", check(exams=({**good, "parts": {"world": {"met": True}, "user": {"met": True}}},))[1])
        self.assertFalse(check(cert={**cert, "passed": False})[0])
        self.assertFalse(certificate_status(None, "v0", "m", "j", (6, "h"), [])[0])

    def test_changing_a_label_in_the_exam_set_voids_the_certificate(self):
        self.certified_exam()
        trace_id = sorted(t.trace_id for t in self.corpus().exam)[0]
        self.labels.write_text(json.dumps({"trace_id": trace_id, "outcome": "wrong"}) + "\n")
        info = director_status(self.traces, self.labels, MODEL, "fake:judge")
        self.assertFalse(info["certificate_valid"])
        self.assertIn("traces or labels changed", info["certificate_why"])

    def test_exam_cost_is_what_was_spent_during_it_plus_the_replay_runs(self):
        spent = {"tokens": 5_000_000, "calls": 0}  # Models used long before the exam count for nothing.

        async def world(version, cassette, given, name, args):
            spent["tokens"] += 10_000
            spent["calls"] += 1
            return "out-" + args["q"]

        models = dataclasses.replace(fake_models(good_world=lambda v: True, good_user=lambda v: True), world=world, spend=lambda: ({"claude-sonnet-5-5": {"input_tokens": spent["tokens"], "output_tokens": 0}}, {}))
        priced = {"claude-sonnet-5-5": {"input_tokens": 1_000_000, "output_tokens": 0}}
        report = self.run_exam(models, options=ExamOptions(end_to_end=True, trials=2, min_traces=1), runner=make_runner({}, priced))
        self.assertAlmostEqual(report["cost"]["stand_in_usd"], spent["calls"] * 10_000 * 2.0 / 1e6)
        self.assertAlmostEqual(report["cost"]["replay_usd"], 12 * 4.0)  # Six traces, two trials each; the fake meter bills $2 to the agent and $2 to the judge.
        self.assertAlmostEqual(report["cost"]["total_usd"], report["cost"]["stand_in_usd"] + 48.0)

    def test_usage_delta_subtracts_nested_counts(self):
        before = {"m": {"input_tokens": 10, "input_token_details": {"cache_read": 4}}}
        after = {"m": {"input_tokens": 25, "input_token_details": {"cache_read": 9}}, "n": {"input_tokens": 3}}
        self.assertEqual(usage_delta(before, after), {"m": {"input_tokens": 15, "input_token_details": {"cache_read": 5}}, "n": {"input_tokens": 3}})

    def test_limit_exams_are_not_certified(self):
        self.run_exam(fake_models(good_world=lambda v: True, good_user=lambda v: True), options=ExamOptions(limit=2))
        self.assertIsNone(read_certificate())

    def test_end_to_end_replays_each_trace_pinned_and_scores_agreement(self):
        corpus = self.corpus()
        wrong = sorted(t.trace_id for t in corpus.exam)[:2]
        for trace_id in wrong:
            write_trace(self.traces, trace_id, bad=True, report="it was wrong")
        made: dict = {"calls": []}
        runner = make_runner(made)
        report = self.run_exam(fake_models(good_world=lambda v: True, good_user=lambda v: True), options=ExamOptions(end_to_end=True, trials=2), runner=runner)
        self.assertEqual(made["calls"][0][:3], ("v1", "fake:agent", 2))  # Pinned to the recorded harness and model.
        self.assertEqual(len(made["calls"][0][3]), len(report["parts"]["end_to_end"]["per_trace"]))
        self.assertEqual(made["lines"][0]["replay"]["memory"], {"people.md": "George"})
        self.assertEqual(report["parts"]["end_to_end"]["score"], 1.0)
        self.assertEqual(report["end_to_end_wrong_labeled"]["score"], 1.0)
        self.assertIn("end_to_end", report["controls"])
        self.assertFalse(report["clears_controls"]["end_to_end"])  # Six traces cannot beat "always wrong".


class Learn(Isolated):
    def setUp(self):
        super().setUp()
        make_corpus(self.traces)

    def run_learn(self, models, **kwargs):
        return asyncio.run(learn(models, self.corpus(), ExamOptions(), **kwargs))

    def test_a_candidate_that_scores_higher_is_kept_and_becomes_active(self):
        report = self.run_learn(fake_models())
        self.assertTrue(report["kept"], report["reasons"])
        self.assertEqual((report["candidate"], active_director().version), ("v1", "v1"))
        kept = active_director()
        self.assertIn("careful", kept.world)
        self.assertTrue(kept.lessons)
        self.assertEqual(len(read_exams()), 2)  # Active and candidate, on the exam set.
        learn_ids = {t.trace_id for t in self.corpus().learn}
        self.assertTrue(all(lesson["trace_id"] in learn_ids for lesson in kept.lessons))  # Nothing learned from the exam set.

    def test_a_kept_version_voids_the_certificate_of_the_one_it_replaced(self):
        write_certificate(certificate("v0", MODEL, "fake:judge", "e1", 6, "h", True))
        self.assertTrue(self.run_learn(fake_models())["kept"])
        self.assertIsNone(read_certificate())

    def test_a_discarded_version_leaves_the_certificate(self):
        write_certificate(certificate("v0", MODEL, "fake:judge", "e1", 6, "h", True))
        models = fake_models(good_world=lambda v: not v.lessons, good_user=lambda v: bool(v.lessons))
        self.assertFalse(self.run_learn(models)["kept"])
        self.assertTrue(read_certificate()["passed"])

    def test_the_report_totals_everything_spent(self):
        spent = {"tokens": 7_000_000, "calls": 0}
        base = fake_models()

        async def world(version, cassette, given, name, args):
            spent["tokens"] += 10_000
            spent["calls"] += 1
            return await base.world(version, cassette, given, name, args)

        models = dataclasses.replace(base, world=world, spend=lambda: ({"claude-sonnet-5-5": {"input_tokens": spent["tokens"], "output_tokens": 0}}, {}))
        report = self.run_learn(models)
        self.assertGreater(spent["calls"], 0)
        self.assertAlmostEqual(report["cost"]["stand_in_usd"], spent["calls"] * 10_000 * 2.0 / 1e6)
        self.assertIsNotNone(report["cost"]["total_usd"])
        self.assertIn("cost", self.run_learn(fake_models(), dry_run=True))

    def test_a_candidate_that_drops_a_part_is_discarded_and_the_old_version_stays(self):
        # The world part is already perfect; the candidate makes it worse while the user part improves.
        models = fake_models(good_world=lambda v: not v.lessons, good_user=lambda v: bool(v.lessons))
        report = self.run_learn(models)
        self.assertFalse(report["kept"])
        self.assertTrue(any("dropped" in r for r in report["reasons"]))
        self.assertEqual(active_director().version, "v0")
        self.assertEqual(director_versions(), ["v0", "v1"])  # Kept on disk, never active.
        self.assertEqual(read_director_log()[-1]["event"], "discarded")

    def test_dry_run_changes_nothing(self):
        report = self.run_learn(fake_models(), dry_run=True)
        self.assertTrue(report["new_lessons"])
        self.assertFalse(settings.director_dir.exists())

    def test_missing_info_becomes_a_gap_request_and_no_lesson(self):
        report = self.run_learn(fake_models(kinds={"world": "missing_info", "user": "missing_info"}))
        self.assertTrue(report["gaps"])
        self.assertEqual(report["new_lessons"], [])
        self.assertEqual(director_versions(), [])  # Nothing to change, so no version made.
        self.assertTrue((settings.director_dir / "gaps.jsonl").is_file())

    def test_an_oversized_instruction_rewrite_is_dropped(self):
        models = fake_models()
        huge = dataclasses.replace(models, propose=lambda w, m: asyncio.sleep(0, "x" * 5000))
        report = self.run_learn(huge)
        self.assertIn("dropped", report["note"])
        self.assertFalse(report["world_changed"])

    def test_learning_refuses_a_trace_that_is_also_in_the_exam_set(self):
        corpus = self.corpus()
        both = Corpus(learn=corpus.learn, exam=(*corpus.exam, corpus.learn[0]))
        with self.assertRaises(EvalError):
            asyncio.run(learn(fake_models(), both, ExamOptions()))

    def test_learning_with_end_to_end_runs_the_replays_through_the_runner(self):
        out = io.StringIO()
        made: dict = {}
        with contextlib.redirect_stdout(out):
            main(["director", "learn", "--end-to-end", "--traces", str(self.traces), "--labels", str(self.labels)], models=fake_models(), e2e=make_runner(made))
        self.assertTrue(made["calls"])

    def test_an_exam_that_fails_after_the_candidate_exists_is_logged_as_discarded(self):
        with self.assertRaises(EvalError):
            asyncio.run(learn(fake_models(), self.corpus(), ExamOptions(end_to_end=True)))
        last = read_director_log()[-1]
        self.assertEqual((last["event"], last["version"]), ("discarded", "v1"))
        self.assertIn("runner", last["reasons"][0])
        self.assertEqual(active_director().version, "v0")

    def test_a_replayed_chat_is_never_its_own_example(self):
        pool = self.corpus().learn
        own = pool[0].trace_id
        for given in (own, f"live:{own}"):
            self.assertNotIn(own, {t.trace_id for t in without(pool, given)})
            self.assertEqual(len(without(pool, given)), len(pool) - 1)
        self.assertEqual(without(pool, ""), pool)

    def test_the_configured_traces_folder_is_read_as_the_agent_reads_it(self):
        from unittest import mock

        with mock.patch.dict("os.environ", {"CHARM_TRACES_DIR": str(self.traces)}):
            self.assertEqual(configured_traces_dir(), self.traces)
        with mock.patch.dict("os.environ", {"CHARM_TRACES_DIR": ""}):
            self.assertIsNone(configured_traces_dir())


class Status(Isolated):
    def test_status_counts_the_corpus(self):
        make_corpus(self.traces, exam_traces=2, learn_traces=3)
        write_trace(self.traces, "w", report="bad")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["director", "status", "--traces", str(self.traces), "--labels", str(self.labels)])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("active     v0", text)
        self.assertIn("no exam has certified", text)
        self.assertIn("1 wrong", text)


class Keep(unittest.TestCase):
    def test_keep_needs_a_rise_beyond_noise_and_no_drop(self):
        a = part_score([(f"t{n}", "no") for n in range(8)], 0.5)
        b = part_score([(f"t{n}", "yes") for n in range(8)], 0.5)
        self.assertTrue(keep({"user": a}, {"user": b})[0])
        self.assertFalse(keep({"user": b}, {"user": a})[0])
        self.assertFalse(keep({"user": a}, {"user": a})[0])
        self.assertFalse(keep({"user": a, "world": b}, {"user": b, "world": a})[0])


if __name__ == "__main__":
    unittest.main()
