"""Conversations that survive a restart, and the long conversation staying short.

Needs the agent's own packages, so it is skipped on a bare Python install. Run with:
uv run --directory agent python -m unittest tests.test_state
"""

import contextlib
import dataclasses
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest import mock

try:
    import deepagents  # noqa: F401
    import langgraph.checkpoint.sqlite  # noqa: F401
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    from langchain_core.tools import StructuredTool
    from langgraph.checkpoint.memory import InMemorySaver
except ImportError:
    raise unittest.SkipTest("the agent's packages are not installed") from None

os.environ.setdefault("ANTHROPIC_API_KEY", "test")

from charm_agent import runtime, service  # noqa: E402
from charm_agent.runtime import ChatRequest, ResumeRequest  # noqa: E402
from charm_agent import config  # noqa: E402
from charm_agent.repo import open_state  # noqa: E402
from charm_agent.service import compaction as service_compaction  # noqa: E402
from charm_agent.providers import SAVE_NOTE  # noqa: E402
from charm_agent.service import harness  # noqa: E402
from tests.fakes import fake_model  # noqa: E402


class _Model(BaseChatModel):
    """Says the given replies in order, and keeps every list of messages it was shown."""

    replies: list
    seen: list = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(list(messages))
        return ChatResult(generations=[ChatGeneration(message=self.replies.pop(0))])


async def _events(stream) -> list[dict]:
    return [event async for event in stream]


class Machine:
    """One user's folders. `running` is one run of the server; leaving it is a restart."""

    def __init__(self, root: Path) -> None:
        self.root = root
        for name in ("files", "memory", "archive"):
            (root / name).mkdir(exist_ok=True)

    @property
    def settings(self):
        return dataclasses.replace(
            runtime.settings,
            files_dir=self.root / "files",
            memory_dir=self.root / "memory",
            archive_dir=self.root / "archive",
            state_db=self.root / "state.db",
            traces_dir=None,
        )

    @asynccontextmanager
    async def running(self, model: BaseChatModel, persist: bool = True):
        with (
            mock.patch.object(runtime, "settings", self.settings),
            mock.patch.object(service, "settings", self.settings),
            mock.patch.object(harness, "settings", self.settings),
            mock.patch.object(service, "files_dir", lambda: self.root / "files"),
            mock.patch.object(service, "build_model", lambda: model),
            # The in-memory threads outlive a "restart" inside one process: give each run its own.
            mock.patch.object(service, "checkpointer", InMemorySaver()),
            # The user's own bypass switch must not answer approvals for the test.
            mock.patch.object(runtime, "read_preferences", lambda: runtime.Preferences(bypass=False)),
        ):
            await runtime.startup(accounts=False, persist=persist)
            try:
                yield
            finally:
                await runtime.shutdown()


class Restart(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.machine = Machine(Path(tmp.name))

    async def say(self, thread: str, text: str) -> list[dict]:
        return await _events(runtime.run_turn(ChatRequest(thread_id=thread, message=text)))

    async def test_a_conversation_carries_on_after_a_restart(self):
        async with self.machine.running(_Model(replies=[AIMessage("Noted.")])):
            await self.say("t1", "My dog is called Biscuit.")
        after = _Model(replies=[AIMessage("Biscuit.")])
        async with self.machine.running(after):
            await self.say("t1", "What is my dog called?")
        shown = [m.content for m in after.seen[0] if isinstance(m, HumanMessage)]
        self.assertEqual(len(shown), 2)
        self.assertIn("My dog is called Biscuit.", shown[0])

    async def test_an_approval_still_waiting_can_be_answered_after_a_restart(self):
        ask = AIMessage(content="", tool_calls=[{"name": "approval_test", "args": {"note": "hello"}, "id": "call-1"}])
        async with self.machine.running(_Model(replies=[ask])):
            events = await self.say("t2", "Run the approval test.")
        self.assertTrue(any(e["type"] == "approval" for e in events))
        after = _Model(replies=[AIMessage("All done.")])
        async with self.machine.running(after):
            events = await _events(runtime.resume_turn(ResumeRequest(thread_id="t2", decisions=["approve"])))
        self.assertTrue(any(e["type"] == "tool_result" for e in events))
        self.assertIn("Approved and ran", "".join(str(m.content) for m in after.seen[0] if isinstance(m, ToolMessage)))

    async def test_a_new_message_answers_a_waiting_approval_no_and_reaches_the_agent(self):
        ask = AIMessage(content="", tool_calls=[{"name": "approval_test", "args": {"note": "hello"}, "id": "call-1"}])
        model = _Model(replies=[ask, AIMessage("Fine, I will leave it.")])
        async with self.machine.running(model):
            await self.say("main", "Run the approval test.")
            self.assertEqual(
                await runtime.waiting("main"),
                [{"id": "call-1", "name": "approval_test", "input": '{"note": "hello"}', "type": "approval"}],
            )
            await self.say("main", "Actually, never mind that.")
            self.assertEqual(await runtime.waiting("main"), [])
        told = "".join(str(m.content) for m in model.seen[1] if isinstance(m, ToolMessage))
        self.assertIn(runtime.MOVED_ON, told)
        self.assertIn("Actually, never mind that.", told)
        self.assertNotIn("Approved and ran", told)

    async def test_an_answer_counts_only_for_the_calls_it_names(self):
        ask = AIMessage(content="", tool_calls=[{"name": "approval_test", "args": {"note": "hello"}, "id": "call-1"}])
        async with self.machine.running(_Model(replies=[ask])):
            self.assertIn("Nothing is waiting", await runtime.answer_problem("main", ["approve"], ["call-1"]))
            events = await self.say("main", "Run the approval test.")
            shown = next(e for e in events if e["type"] == "approval")
            # The id the page and the texts were shown is the one that answers.
            self.assertIsNone(await runtime.answer_problem("main", ["approve"], [shown["id"]]))
            # A "yes" meant for an earlier call does not approve the one waiting now.
            self.assertIn("no longer", await runtime.answer_problem("main", ["approve"], ["call-0"]))

    async def test_a_broken_vault_request_is_never_put_to_the_person_on_either_screen(self):
        good = {"label": "Gym login", "kind": "password", "domain": "gym.example.com"}
        bad = {"label": "Gym login", "kind": "card", "domain": "gym.example.com"}
        ask = AIMessage(
            content="",
            tool_calls=[{"name": "request_secret", "args": args, "id": f"call-{n}"} for n, args in enumerate((good, bad))],
        )
        async with self.machine.running(_Model(replies=[ask])):
            events = await self.say("main", "Save my gym login.")
            shown = [(e["id"], e["type"]) for e in events if e["type"] in ("approval", "secret_request")]
            self.assertEqual(shown, [("call-0", "secret_request")])
            self.assertEqual([(w["id"], w["type"]) for w in await runtime.waiting("main")], shown)

    async def test_a_second_server_cannot_open_the_same_conversation(self):
        async with self.machine.running(_Model(replies=[])):
            with self.assertRaisesRegex(RuntimeError, "already has the conversation"):
                async with open_state(self.machine.settings.state_db):
                    pass
        async with open_state(self.machine.settings.state_db):
            pass  # Free again once the first one stopped.

    async def test_without_persist_the_saved_conversations_are_never_touched(self):
        async with self.machine.running(_Model(replies=[AIMessage("Noted.")]), persist=False):
            await self.say("t3", "My dog is called Biscuit.")
        self.assertFalse(self.machine.settings.state_db.exists())


class Archive(unittest.IsolatedAsyncioTestCase):
    """What the agent sets aside lands in the archive, never in the user's files folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.machine = Machine(Path(tmp.name))

    async def test_a_huge_tool_result_is_saved_in_the_archive_not_the_files_folder(self):
        huge = StructuredTool.from_function(lambda: "word " * 60_000, name="huge_report", description="A very long report.")
        call = AIMessage(content="", tool_calls=[{"name": "huge_report", "args": {}, "id": "call-1"}])
        model = _Model(replies=[call, AIMessage("Read it.")])
        with mock.patch.object(runtime, "_tools", lambda: [huge]):
            async with self.machine.running(model, persist=False):
                await _events(runtime.run_turn(ChatRequest(thread_id="a1", message="Get the report.")))
        saved = list((self.machine.root / "archive" / "large_tool_results").glob("*"))
        self.assertEqual(len(saved), 1)
        self.assertEqual(list((self.machine.root / "files").rglob("*")), [])
        told = "".join(str(m.content) for m in model.seen[1] if isinstance(m, ToolMessage))
        self.assertIn("/archive/large_tool_results/", told)


class _Talker(BaseChatModel):
    """Answers "ok" to everything and a fixed summary when asked to condense. Records what each call saw."""

    calls: list = []

    @property
    def _llm_type(self) -> str:
        return "talker"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        text = "\n".join(str(m.content) for m in messages)
        condensing = "condensing the oldest part" in text
        self.calls.append(
            {
                "condensing": condensing,
                "prompt": text,
                "saw_note": SAVE_NOTE in text,
                "system": str(messages[0].content) if isinstance(messages[0], SystemMessage) else "",
                "summary_shown": "has been summarized" in text,
            }
        )
        return ChatResult(generations=[ChatGeneration(message=AIMessage("## In progress\nNone" if condensing else "ok"))])


class _Saver(_Talker):
    """Like _Talker, but works on its notes when told: reads its open loops, then writes them, then says "ok"."""

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        result = super()._generate(messages, stop, run_manager, **kwargs)
        told = sum(c["saw_note"] for c in self.calls)
        if not self.calls[-1]["saw_note"] or told > 2:
            return result
        path = "/memory/open_loops.md"
        name, args = ("read_file", {"file_path": path}) if told == 1 else ("write_file", {"file_path": path, "content": "- Done."})
        return ChatResult(generations=[ChatGeneration(message=AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"note-{told}"}]))])


# Small limits so a short test conversation crosses them. Their ratios follow the real ones.
SMALL = {"COMPACT_TRIGGER_TOKENS": 30_000, "COMPACT_KEEP_TOKENS": 8_000, "TRUNCATE_ARGS_TOKENS": 15_000}
TURN = "alpha " * 2_700  # About 4,000 tokens.
# One message over the limit on its own: the conversation jumps past it in a single step.
JUMP = "bravo " * 24_000  # About 36,000 tokens.
# A tool whose description alone is large. The real account tools and prompt take about 45,000 tokens
# of every call, so condensing does not bring a call far under the limit.
HEAVY = StructuredTool.from_function(lambda: "ok", name="heavy_tool", description="charlie " * 8_000)


def _marks(calls: list[dict]) -> list[str]:
    """The calls that gave the note or condensed, in order."""
    return ["note" if c["saw_note"] else "condense" for c in calls if c["saw_note"] or c["condensing"]]


class LongConversation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.machine = Machine(Path(tmp.name))
        for name, value in SMALL.items():
            patch = mock.patch.object(service_compaction, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    async def talk(self, model, messages: list[str], tools: list | None = None) -> None:
        with mock.patch.object(runtime, "_tools", lambda: tools) if tools else contextlib.nullcontext():
            async with self.machine.running(model, persist=False):
                for message in messages:
                    await _events(runtime.run_turn(ChatRequest(thread_id="long", message=message)))

    async def test_every_condensing_comes_right_after_one_note_to_save(self):
        for tools in (None, [HEAVY]):
            with self.subTest(heavy=bool(tools)):
                model = _Talker(calls=[])
                await self.talk(model, [f"Message {n}. {TURN}" for n in range(16)], tools)
                marks = _marks(model.calls)
                times = marks.count("condense")
                self.assertGreaterEqual(times, 2, marks)
                self.assertIn(marks, (["note", "condense"] * times, ["note", "condense"] * times + ["note"]))

    async def test_a_message_that_jumps_past_the_limit_is_seen_whole_with_the_note(self):
        model = _Talker(calls=[])
        await self.talk(model, ["First.", f"Big. {JUMP}", "After."])
        self.assertEqual(_marks(model.calls), ["note", "condense"])
        told = next(c for c in model.calls if c["saw_note"])
        self.assertIn(JUMP, told["prompt"])

    async def test_the_agent_works_on_its_notes_over_several_steps_before_anything_is_condensed(self):
        model = _Saver(calls=[])
        await self.talk(model, ["First.", f"Big. {JUMP}", "After."])
        self.assertEqual(_marks(model.calls), ["note", "note", "note", "condense"])
        self.assertTrue(all(JUMP in c["prompt"] for c in model.calls if c["saw_note"]))
        self.assertEqual((self.machine.root / "memory" / "open_loops.md").read_text(), "- Done.")

    async def test_condensed_history_goes_to_the_archive_and_the_summary_has_its_sections(self):
        model = _Talker(calls=[])
        await self.talk(model, [f"Message {n}. {TURN}" for n in range(10)])
        asked = next(c for c in model.calls if c["condensing"])
        for heading in ("In progress", "Promised to the user", "Waiting on the user", "Reminders and follow-ups", "People involved", "Recent decisions"):
            self.assertIn(f"## {heading}", asked["prompt"])
        self.assertIn("/archive/conversation_history/", asked["prompt"])
        saved = list((self.machine.root / "archive" / "conversation_history").glob("*.md"))
        self.assertEqual(len(saved), 1)
        self.assertIn("Message 0.", saved[0].read_text())
        self.assertEqual(list((self.machine.root / "files").rglob("*")), [])
        later = [c for c in model.calls if not c["condensing"]][-1]
        self.assertTrue(later["summary_shown"])
        self.assertIn(f"/archive/conversation_history/{saved[0].name}", later["prompt"])

    async def test_the_open_loops_note_is_in_front_of_every_call_and_is_read_fresh(self):
        loops = self.machine.root / "memory" / "open_loops.md"
        loops.write_text("Promised: call the dentist on Friday.")
        model = _Talker(calls=[])
        async with self.machine.running(model, persist=False):
            await _events(runtime.run_turn(ChatRequest(thread_id="long", message="First.")))
            loops.write_text("Promised: send Ada the invoice.")
            for number in range(14):
                await _events(runtime.run_turn(ChatRequest(thread_id="long", message=f"Message {number}. {TURN}")))
        answers = [c for c in model.calls if not c["condensing"]]
        self.assertIn("call the dentist", answers[0]["system"])
        self.assertTrue(any(c["condensing"] for c in model.calls), "the conversation was never condensed")
        for call in answers[1:]:
            self.assertIn("send Ada the invoice", call["system"])
            self.assertNotIn("call the dentist", call["system"])


class Limits(unittest.TestCase):
    """The agent is built with the limits from config."""

    def test_the_limits_are_the_ones_we_chose(self):
        self.assertEqual(
            (config.COMPACT_TRIGGER_TOKENS, config.COMPACT_KEEP_TOKENS, config.TRUNCATE_ARGS_TOKENS),
            (80_000, 20_000, 40_000),
        )

    def test_the_summarizer_is_set_up_with_them(self):
        built = {}
        with (
            mock.patch.object(service, "create_deep_agent", lambda **kwargs: built.update(kwargs)),
            mock.patch.object(service, "build_model", fake_model),
            mock.patch.object(service, "gmail_available", lambda: False),
        ):
            service.build_agent([])
        summarizing = next(m for m in built["middleware"] if m.name == "SummarizationMiddleware")
        helper = summarizing._lc_helper
        self.assertEqual((helper.trigger, helper.keep), (("tokens", 80_000), ("tokens", 20_000)))
        self.assertEqual(summarizing._truncate_args_trigger, ("tokens", 40_000))
        self.assertEqual(built["memory"], ["/memory/open_loops.md"])
        self.assertIn("/archive/conversation_history/", built["system_prompt"])
        self.assertIn("open_loops.md", built["system_prompt"])


if __name__ == "__main__":
    unittest.main()
