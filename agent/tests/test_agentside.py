"""Trace version 2 from the agent, its memory folder, and approvals.json.

Needs the agent's own packages, so it is skipped on a bare Python install. Run with:
uv run --directory agent python -m unittest tests.test_agentside
"""

import asyncio
import dataclasses
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import deepagents  # noqa: F401
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage, ToolMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
except ImportError:
    raise unittest.SkipTest("the agent's packages are not installed") from None

os.environ.setdefault("ANTHROPIC_API_KEY", "test")
os.environ.setdefault("CHARM_TRACES_DIR", "")

from deepagents import create_deep_agent  # noqa: E402
from deepagents.backends import FilesystemBackend  # noqa: E402

from charm_agent import runtime  # noqa: E402
from charm_agent.service import harness, session  # noqa: E402


class _Model(BaseChatModel):
    replies: list

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=self.replies.pop(0))])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.memory = self.root / "memory"
        self.traces = self.root / "traces"
        self.files = self.root / "files"
        for folder in (self.memory, self.files):
            folder.mkdir()
        self.settings = dataclasses.replace(
            runtime.settings,
            memory_dir=self.memory,
            traces_dir=self.traces,
            harness_dir=self.root / "harness",
        )
        for module in (runtime, session, harness):
            patch = mock.patch.object(module, "settings", self.settings)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)
        runtime._sessions.clear()
        in_use = mock.patch.object(harness, "_in_use", "")
        in_use.start()
        self.addCleanup(in_use.stop)

    def version(self, **files: str) -> None:
        folder = self.root / "harness" / "versions" / "v1"
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (folder / name).write_text(text)
        harness.use_version("v1")


class TraceVersion2(Base):
    def rows(self, thread="t") -> list[dict]:
        return [json.loads(line) for line in (self.traces / f"{thread}.jsonl").read_text().splitlines()]

    def turn(self, events: list[dict], message="hi", thread="t") -> None:
        async def stream(graph_input, thread_id):
            for event in events:
                yield event

        async def drain():
            return [e async for e in runtime.run_turn(runtime.ChatRequest(thread_id=thread, message=message))]

        async def nothing_waits(thread_id):
            return []

        with mock.patch.object(runtime, "_stream", stream), mock.patch.object(runtime, "_paused", nothing_waits):
            asyncio.run(drain())

    def test_session_comes_first_with_the_contract_fields(self):
        (self.memory / "people.md").write_text("George approves suppliers.")
        session.note_tools([mock.Mock(spec=["name"], name="x"), lambda: None])
        self.turn([{"type": "text", "text": "ok"}])
        first, user = self.rows()[:2]
        self.assertEqual((first["type"], user["type"]), ("session", "user"))
        self.assertEqual(first["schema"], 2)
        self.assertIsNone(first["harness_version"])
        self.assertEqual(first["model"], self.settings.model)
        self.assertEqual(first["memory"], {"people.md": "George approves suppliers."})
        self.assertIn("T", first["started_local"])
        self.assertTrue(first["timezone"])
        self.assertIn("git_sha", first)
        self.assertIsInstance(first["tools"], list)

    def test_session_again_only_when_something_changes(self):
        self.turn([])
        self.turn([])
        self.assertEqual([r["type"] for r in self.rows()], ["session", "user", "user"])
        (self.memory / "prefs.md").write_text("Short replies.")
        self.turn([])
        types = [r["type"] for r in self.rows()]
        self.assertEqual(types, ["session", "user", "user", "session", "user"])
        self.assertEqual(self.rows()[3]["memory"], {"prefs.md": "Short replies."})
        session.note_tools([lambda: None])  # The agent was rebuilt with another tool set.
        self.turn([])
        self.assertEqual([r["type"] for r in self.rows()].count("session"), 3)

    def follow(self, active):
        """The running agent, with the active version read from active() and builds counted."""
        builds = []

        def build(tools):
            harness.use_version(active())
            builds.append(harness.version_in_use())
            return object()

        def current():
            return active(), ""

        for name, value in (("build_agent", build), ("_agent", object()), ("current_harness", current)):
            patch = mock.patch.object(runtime, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        return builds

    def test_a_promoted_version_takes_over_at_the_next_message(self):
        active = [""]
        builds = self.follow(lambda: active[0])
        self.turn([])
        self.assertEqual(builds, [])  # Nothing moved: no rebuild.
        active[0] = "v1"  # promote, while the agent runs
        self.turn([])
        self.turn([])
        self.assertEqual(builds, ["v1"])  # Rebuilt once, before the first message after the promote.
        sessions = [r for r in self.rows() if r["type"] == "session"]
        self.assertEqual([s["harness_version"] for s in sessions], [None, "v1"])

    def test_a_broken_active_version_keeps_the_agent_it_has(self):
        def broken():
            raise RuntimeError("harness version 'v9' not found")

        builds = self.follow(broken)
        with self.assertLogs("uvicorn.error", "ERROR"):
            self.turn([{"type": "text", "text": "ok"}])
        self.assertEqual(builds, [])
        self.assertEqual([r["type"] for r in self.rows()], ["session", "user", "text"])

    def test_session_per_thread_and_off_when_traces_are_off(self):
        self.turn([], thread="a")
        self.turn([], thread="b")
        self.assertEqual(self.rows("b")[0]["type"], "session")
        with mock.patch.object(runtime, "settings", dataclasses.replace(self.settings, traces_dir=None)):
            self.turn([], thread="c")
        self.assertFalse((self.traces / "c.jsonl").exists())

    def test_args_on_tool_and_approval_records_only_in_the_trace(self):
        events = [
            {"type": "tool", "id": "1", "name": "web_search", "input": "bearings"},
            {"type": "tool", "id": "2", "name": "read_file", "input": json.dumps({"file_path": "/a.md"})},
            {"type": "approval", "id": "3", "name": "GMAIL_SEND_EMAIL", "input": json.dumps({"to": "g@x.co"})},
            {"type": "tool_result", "id": "1", "output": "r"},
        ]
        seen: list[dict] = []

        async def stream(graph_input, thread_id):
            for event in events:
                yield event

        async def drain():
            async for e in runtime.run_turn(runtime.ChatRequest(thread_id="t", message="x")):
                seen.append(e)

        async def nothing_waits(thread_id):
            return []

        with mock.patch.object(runtime, "_stream", stream), mock.patch.object(runtime, "_paused", nothing_waits):
            asyncio.run(drain())
        rows = {r["id"]: r for r in self.rows() if r["type"] in ("tool", "approval")}
        self.assertEqual(rows["1"]["args"], {"query": "bearings"})
        self.assertEqual(rows["1"]["input"], "bearings")
        self.assertEqual(rows["2"]["args"], {"file_path": "/a.md"})
        self.assertEqual(rows["3"]["args"], {"to": "g@x.co"})
        self.assertTrue(all("args" not in e for e in seen))

    def test_memory_snapshot_is_capped_and_skips_hidden_and_binary_files(self):
        (self.memory / "a.md").write_text("a" * 150)
        (self.memory / "b.md").write_text("b" * 150)
        (self.memory / ".journal.jsonl").write_text("{}")
        (self.memory / "bin.dat").write_bytes(b"\xff\xfe\x00")
        (self.memory / "sub").mkdir()
        (self.memory / "sub" / "c.md").write_text("c")
        with mock.patch.object(session, "MEMORY_CAP", 200):
            notes, left_out = session.read_memory()
            self.turn([])
        self.assertEqual(sorted(notes), ["a.md", "sub/c.md"])
        self.assertEqual(left_out, ["b.md"])
        self.assertEqual(self.rows()[0]["memory_omitted"], ["b.md"])


class MemoryMount(Base):
    def test_memory_is_writable_and_skills_stay_read_only(self):
        self.version(**{})
        skill = self.root / "harness" / "versions" / "v1" / "skills" / "s"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\nbody\n")
        (self.memory / "people.md").write_text("George")
        parts = harness.harness_parts(FilesystemBackend(root_dir=self.files, virtual_mode=True))
        skill_path = f"{harness.SKILLS_ROUTE}s/SKILL.md"
        model = _Model(
            replies=[
                AIMessage(content="", tool_calls=[{"id": "r", "name": "read_file", "args": {"file_path": "/memory/people.md"}}]),
                AIMessage(content="", tool_calls=[{"id": "w", "name": "write_file", "args": {"file_path": "/memory/new.md", "content": "Likes tea"}}]),
                AIMessage(content="", tool_calls=[{"id": "k", "name": "write_file", "args": {"file_path": skill_path, "content": "x"}}]),
                AIMessage(content="", tool_calls=[{"id": "f", "name": "write_file", "args": {"file_path": "/notes.md", "content": "n"}}]),
                AIMessage(content="done"),
            ]
        )
        agent = create_deep_agent(model=model, backend=parts.backend, skills=parts.skills, permissions=parts.permissions)
        result = agent.invoke({"messages": [{"role": "user", "content": "go"}]})
        out = {m.tool_call_id: str(m.content) for m in result["messages"] if isinstance(m, ToolMessage)}
        self.assertIn("George", out["r"])
        self.assertEqual((self.memory / "new.md").read_text(), "Likes tea")
        self.assertIn("denied", out["k"].lower())
        self.assertEqual((skill / "SKILL.md").read_text().count("body"), 1)
        self.assertEqual((self.files / "notes.md").read_text(), "n")
        self.assertFalse((self.memory / "notes.md").exists())


class Approvals(Base):
    BASE = {"approval_test", "request_secret", "delete", "GMAIL_SEND_EMAIL"}
    KNOWN = {"approval_test", "request_secret", "GMAIL_SEND_EMAIL", "fetch_url", "write_pdf"}

    def rules(self, body: str | None) -> set[str]:
        if body is not None:
            self.version(**{"approvals.json": body})
        return harness.approval_rules(set(self.BASE), set(self.KNOWN))

    def test_no_version_or_file_changes_nothing(self):
        self.assertEqual(self.rules(None), self.BASE)
        self.version()
        self.assertEqual(harness.approval_rules(set(self.BASE), self.KNOWN), self.BASE)

    def test_add_gates_a_known_tool_and_unknown_names_are_ignored(self):
        with self.assertLogs("uvicorn.error", "WARNING") as logs:
            got = self.rules('{"add": ["write_pdf", "write_file", "nope"]}')
        self.assertEqual(got, self.BASE | {"write_pdf", "write_file"})
        self.assertIn("nope", "".join(logs.output))

    def test_remove_works_for_unlocked_tools_only(self):
        with self.assertLogs("uvicorn.error", "WARNING") as logs:
            got = self.rules('{"remove": ["approval_test", "GMAIL_SEND_EMAIL", "request_secret", "delete", "fetch_url"]}')
        self.assertEqual(got, {"request_secret", "delete", "GMAIL_SEND_EMAIL"})
        self.assertIn("always needs approval", "".join(logs.output))

    def test_locked_set_covers_what_sends_deletes_or_holds_secrets(self):
        for name in ("request_secret", "delete", "GMAIL_SEND_EMAIL", "GOOGLEDRIVE_TRASH_FILE", "GOOGLECALENDAR_DELETE_EVENT", "browser_confirm_action"):
            self.assertIn(name, harness.LOCKED_APPROVALS)

    def test_malformed_files_are_ignored(self):
        for body in ("{nope", "[]", '{"add": "write_pdf"}', '{"add": [1]}', '{"extra": []}', '"x"'):
            self.settings = self.settings  # Same folder, new file each time.
            with self.assertLogs("uvicorn.error", "WARNING"):
                self.assertEqual(self.rules(body), self.BASE, body)


if __name__ == "__main__":
    unittest.main()
