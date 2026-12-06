"""Files a tool hands back reach an OpenRouter model as something OpenRouter accepts. Offline: the
request is only built and checked by OpenRouter's own client, never sent.

Run: python3 -m unittest discover -s tests -t .
"""

import base64
import unittest

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from langchain_openrouter import ChatOpenRouter
    from openrouter.components.chatrequest import ChatRequest

    from charm_agent.providers.openrouter import OpenRouterModel
    from tests.test_documents import blank_pdf
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error


def chat_with(blocks: list) -> list:
    """A chat whose agent read a file, as the agent's file reader returns it."""
    return [
        HumanMessage("Complete my homework"),
        AIMessage("", tool_calls=[{"id": "read", "name": "read_file", "args": {"file_path": "/hw.pdf"}}]),
        ToolMessage(content=blocks, tool_call_id="read"),
        HumanMessage("Go on"),
    ]


def request(model_class, messages) -> list[dict]:
    model = model_class(model="deepseek/deepseek-v4.1-flash", api_key="unused")
    dicts, _ = model._create_message_dicts(messages, None)
    ChatRequest(model="deepseek/deepseek-v4.1-flash", messages=dicts)  # OpenRouter's own check.
    return dicts


PDF = {"type": "file", "base64": base64.b64encode(blank_pdf(2)).decode(), "mime_type": "application/pdf"}


class ToolFiles(unittest.TestCase):
    def test_the_plain_model_refuses_a_pdf_a_tool_read(self):
        # The failure this works around. When it stops failing, OpenRouterModel can go.
        with self.assertRaises(Exception):
            request(ChatOpenRouter, chat_with([PDF]))

    def test_a_pdf_a_tool_read_goes_as_its_text(self):
        sent = request(OpenRouterModel, chat_with([PDF]))[2]["content"]
        self.assertIsInstance(sent, str)
        self.assertIn("page 2 of 2", sent)

    def test_a_broken_pdf_becomes_a_note_not_a_failed_turn(self):
        broken = {**PDF, "base64": base64.b64encode(b"not a pdf").decode()}
        self.assertIn("could not read this PDF", request(OpenRouterModel, chat_with([broken]))[2]["content"])

    def test_a_picture_goes_in_openrouters_own_form(self):
        picture = {"type": "image", "base64": base64.b64encode(b"\x89PNG").decode(), "mime_type": "image/png"}
        sent = request(OpenRouterModel, chat_with([picture]))[2]["content"]
        self.assertEqual(sent[0]["type"], "image_url")

    def test_text_results_are_left_alone(self):
        self.assertEqual(request(OpenRouterModel, chat_with("plain text"))[2]["content"], "plain text")


if __name__ == "__main__":
    unittest.main()
