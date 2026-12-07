"""Conversations that survive a restart, and the long conversation staying short.

Needs the agent's own packages, so it is skipped on a bare Python install. Run with:
uv run --directory agent python -m unittest tests.test_state
"""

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
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    from langgraph.checkpoint.memory import InMemorySaver
except ImportError:
    raise unittest.SkipTest("the agent's packages are not installed") from None

os.environ.setdefault("ANTHROPIC_API_KEY", "test")

from charm_agent import runtime, service  # noqa: E402
from charm_agent.runtime import ChatRequest, ResumeRequest  # noqa: E402
from charm_agent.service import harness  # noqa: E402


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

    async def test_without_persist_the_saved_conversations_are_never_touched(self):
        async with self.machine.running(_Model(replies=[AIMessage("Noted.")]), persist=False):
            await self.say("t3", "My dog is called Biscuit.")
        self.assertFalse(self.machine.settings.state_db.exists())


if __name__ == "__main__":
    unittest.main()
