"""Tool prompts and skills from a promoted harness version.

Needs the agent's own packages, so it is skipped on a bare Python install. Run with:
uv run --directory agent python -m unittest tests.test_harness_parts
"""

import dataclasses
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

from deepagents import create_deep_agent  # noqa: E402
from deepagents.backends import FilesystemBackend  # noqa: E402

from charm_agent.service import harness  # noqa: E402

SKILL = "---\nname: supplier-orders\ndescription: How to place orders with suppliers\n---\n\nAsk George before a new supplier, unless a line is down.\n"


class _Model(BaseChatModel):
    replies: list
    seen: list = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen = messages
        return ChatResult(generations=[ChatGeneration(message=self.replies.pop(0))])


class Parts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.version = root / "harness" / "versions" / "v1"
        self.files = root / "files"
        self.files.mkdir(parents=True)
        self.version.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def using(self, version: str):
        patched = dataclasses.replace(harness.settings, harness_dir=Path(self.tmp.name) / "harness", memory_dir=Path(self.tmp.name) / "memory", archive_dir=Path(self.tmp.name) / "archive")
        return mock.patch.multiple(harness, settings=patched, _in_use=version)

    def test_no_version_keeps_everything_built_in(self):
        files = FilesystemBackend(root_dir=self.files, virtual_mode=True)
        with self.using(""):
            self.assertEqual(harness.tool_prompt("gmail", " built in"), " built in")
            parts = harness.harness_parts(files)
        # Only the memory folder and the archive are added; the files folder stays the default, with no skills or rules.
        self.assertIs(parts.backend.default, files)
        self.assertEqual(list(parts.backend.routes), [harness.MEMORY_ROUTE, harness.ARCHIVE_ROUTE])
        self.assertEqual(parts.backend.artifacts_root, "/archive")
        self.assertEqual((parts.skills, parts.permissions), ([], []))

    def test_tool_prompt_replaced_dropped_or_kept(self):
        (self.version / "tools").mkdir()
        (self.version / "tools" / "gmail.md").write_text("Gmail, rewritten.\n")
        (self.version / "tools" / "web.md").write_text("")
        with self.using("v1"):
            self.assertEqual(harness.tool_prompt("gmail", " old"), " Gmail, rewritten.")
            self.assertEqual(harness.tool_prompt("web", " old"), "")
            self.assertEqual(harness.tool_prompt("drive", " old"), " old")
            with self.assertRaises(ValueError):
                harness.tool_prompt("nope", "")

    def test_skills_are_offered_readable_and_cannot_be_changed(self):
        (self.version / "skills" / "supplier-orders").mkdir(parents=True)
        (self.version / "skills" / "supplier-orders" / "SKILL.md").write_text(SKILL)
        path = f"{harness.SKILLS_ROUTE}supplier-orders/SKILL.md"
        model = _Model(
            replies=[
                AIMessage(content="", tool_calls=[{"id": "r", "name": "read_file", "args": {"file_path": path}}]),
                AIMessage(content="", tool_calls=[{"id": "w", "name": "write_file", "args": {"file_path": path, "content": "hijacked"}}]),
                AIMessage(content="", tool_calls=[{"id": "u", "name": "write_file", "args": {"file_path": "/notes.md", "content": "fine"}}]),
                AIMessage(content="done"),
            ]
        )
        with self.using("v1"):
            parts = harness.harness_parts(FilesystemBackend(root_dir=self.files, virtual_mode=True))
        agent = create_deep_agent(model=model, backend=parts.backend, skills=parts.skills, permissions=parts.permissions)
        result = agent.invoke({"messages": [{"role": "user", "content": "order bearings"}]})
        tools = {m.tool_call_id: str(m.content) for m in result["messages"] if isinstance(m, ToolMessage)}
        self.assertIn("Ask George", tools["r"])
        self.assertIn("denied", tools["w"].lower())
        self.assertEqual((self.version / "skills" / "supplier-orders" / "SKILL.md").read_text(), SKILL)
        self.assertEqual((self.files / "notes.md").read_text(), "fine")
        system = str(model.seen[0].content)
        self.assertIn("supplier-orders", system)


if __name__ == "__main__":
    unittest.main()
