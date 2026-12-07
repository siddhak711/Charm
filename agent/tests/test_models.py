"""Offline tests for OpenRouter models and the web search they get. The only server is a fake one on this machine.

Run: python3 -m unittest discover -s tests -t .
"""

import asyncio
import io
import json
import os
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    from charm_agent import interface, providers, service
    from tests.fakes import fake_model
    from charm_agent.providers import web
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error

USAGE = {
    "prompt_tokens": 1200,
    "completion_tokens": 30,
    "total_tokens": 1230,
    "cost": 0.0004,
    "prompt_tokens_details": {"cached_tokens": 900, "cache_write_tokens": 100},
    "completion_tokens_details": {"reasoning_tokens": 12},
}


class _OpenRouter(BaseHTTPRequestHandler):
    """Answers the way OpenRouter's chat completions endpoint does, streamed or whole."""

    asked: list[dict] = []

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["content-length"])))
        _OpenRouter.asked.append(asked)
        base = {"id": "gen-1", "model": "acme/model-1", "object": "chat.completion.chunk", "created": 1, "system_fingerprint": None}
        if asked.get("stream"):
            chunks = [
                {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Hel"}, "finish_reason": None}]},
                {**base, "choices": [{"index": 0, "delta": {"content": "lo"}, "finish_reason": "stop"}]},
                {**base, "choices": [], "usage": USAGE},
            ]
            body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
            kind = "text/event-stream"
        else:
            whole = {**base, "object": "chat.completion", "usage": USAGE}
            whole["choices"] = [{"index": 0, "message": {"role": "assistant", "content": "Hello"}, "finish_reason": "stop"}]
            body, kind = json.dumps(whole), "application/json"
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body.encode())))
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


class Usage(unittest.TestCase):
    """The eval harness prices a run from LangChain's usage metadata. Cached tokens must arrive there."""

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _OpenRouter)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def model(self):
        fake = SimpleNamespace(model="openrouter:acme/model-1")
        with mock.patch.object(providers, "settings", fake), mock.patch.dict(
            os.environ, {"OPENROUTER_API_KEY": "test-key", "OPENROUTER_API_BASE": f"http://127.0.0.1:{self.server.server_port}/api/v1"}
        ):
            return providers.build_model()

    def check(self, counted):
        self.assertEqual(list(counted), ["acme/model-1"])
        usage = counted["acme/model-1"]
        self.assertEqual((usage["input_tokens"], usage["output_tokens"]), (1200, 30))
        self.assertEqual(usage["input_token_details"]["cache_read"], 900)
        self.assertEqual(usage["input_token_details"]["cache_creation"], 100)

    def test_claude_requests_ask_for_prompt_caching(self):
        """Each step resends the step before it. Anthropic's automatic caching bills that part at a
        tenth of the price; other models get no marker, since it means nothing to them."""
        for name, wanted in (("anthropic/claude-haiku-5.5", {"type": "ephemeral"}), ("acme/model-1", None)):
            _OpenRouter.asked.clear()
            fake = SimpleNamespace(model=f"openrouter:{name}")
            with mock.patch.object(providers, "settings", fake), mock.patch.dict(
                os.environ, {"OPENROUTER_API_KEY": "test-key", "OPENROUTER_API_BASE": f"http://127.0.0.1:{self.server.server_port}/api/v1"}
            ):
                providers.build_model().invoke("hi")
            self.assertEqual(_OpenRouter.asked[-1].get("cache_control"), wanted, name)

    def test_an_openrouter_model_is_built_from_its_prefix(self):
        self.assertEqual(type(self.model()).__name__, "ChatOpenRouter")
        self.assertEqual(self.model().model_name, "acme/model-1")

    def test_cached_tokens_reach_usage_metadata_when_streaming(self):
        from langchain_core.callbacks import get_usage_metadata_callback

        async def run():
            with get_usage_metadata_callback() as meter:
                text = "".join([chunk.text async for chunk in self.model().astream("hi")])
            return text, meter.usage_metadata

        text, counted = asyncio.run(run())  # The agent streams, so this is the path every turn takes.
        self.assertEqual(text, "Hello")
        self.assertTrue(_OpenRouter.asked[-1]["stream"])
        self.check(counted)

    def test_cached_tokens_reach_usage_metadata_without_streaming(self):
        from langchain_core.callbacks import get_usage_metadata_callback

        with get_usage_metadata_callback() as meter:
            self.assertEqual(self.model().invoke("hi").text, "Hello")
        self.check(meter.usage_metadata)


class Settings(unittest.TestCase):
    def read(self, **env):
        """The settings a fresh process would read. They are fixed at import, so ask a new interpreter."""
        code = "from charm_agent.config import settings as s; print(s.model, s.api_key_name, s.has_api_key, sep='|')"
        clean = {k: v for k, v in os.environ.items() if k not in ("CHARM_AGENT_MODEL", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY")}
        # Empty values are set, so a developer's own .env.local cannot fill them in.
        given = {"ANTHROPIC_API_KEY": "", "OPENROUTER_API_KEY": "", **env}
        done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[1], env={**clean, **given}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip().split("|")

    def test_each_model_service_reads_its_own_key(self):
        self.assertEqual(self.read(CHARM_AGENT_MODEL="openrouter:anthropic/claude-haiku-5.5", OPENROUTER_API_KEY="k")[1:], ["OPENROUTER_API_KEY", "True"])
        self.assertEqual(self.read(CHARM_AGENT_MODEL="openrouter:anthropic/claude-haiku-5.5", ANTHROPIC_API_KEY="k")[1:], ["OPENROUTER_API_KEY", "False"])
        self.assertEqual(self.read(CHARM_AGENT_MODEL="anthropic:claude-haiku-5-5", ANTHROPIC_API_KEY="k")[1:], ["ANTHROPIC_API_KEY", "True"])

    def test_only_haiku_runs(self):
        """Sonnet and Opus cost 20 to 40 times as much. A setting naming one stops the agent."""
        for name in ("openrouter:anthropic/claude-sonnet-5.5", "anthropic:claude-opus-5-5", "openrouter:openai/gpt-5-mini"):
            code = "import charm_agent.config"
            clean = {k: v for k, v in os.environ.items() if k != "CHARM_AGENT_MODEL"}
            done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[1], env={**clean, "CHARM_AGENT_MODEL": name}, capture_output=True, text=True)
            self.assertNotEqual(done.returncode, 0, name)
            self.assertIn("Claude Haiku only", done.stderr)

    def test_a_missing_key_is_named_in_the_error(self):
        async def first_line():
            async def no_events():
                return
                yield

            response = interface._respond(no_events())
            return [line async for line in response.body_iterator][0]

        with mock.patch.object(interface, "settings", SimpleNamespace(has_api_key=False, api_key_name="OPENROUTER_API_KEY")):
            self.assertIn("OPENROUTER_API_KEY is not set", asyncio.run(first_line()))


def _answer(annotations=None, error=None):
    said = {"error": error} if error else {"choices": [{"message": {"content": "done", "annotations": annotations or []}}]}
    return io.BytesIO(json.dumps(said).encode())


def _cited(url, title, content):
    return {"type": "url_citation", "url_citation": {"url": url, "title": title, "content": content}}


class Search(unittest.TestCase):
    def setting(self, model, key="k"):
        return mock.patch.object(web, "settings", SimpleNamespace(model=model, openrouter_api_key=key, search_model="acme/small"))

    def test_anthropic_models_keep_the_hosted_search_and_others_get_a_tool_of_the_same_name(self):
        for model in ["anthropic:claude-sonnet-5-5", "claude-opus-5-5"]:
            with self.setting(model):
                self.assertEqual(web.search_tools(), [web.WEB_SEARCH])
        # An Anthropic model reached through OpenRouter cannot use Anthropic's hosted tool either.
        for model in ["openrouter:openai/gpt-5-mini", "openrouter:anthropic/claude-sonnet-5.5"]:
            with self.setting(model):
                self.assertEqual([tool.name for tool in web.search_tools()], ["web_search"])
            with self.setting(model, key=""):
                self.assertEqual(web.search_tools(), [])
        self.assertEqual(web.WEB_SEARCH["name"], web.web_search.name)  # One name: evals count searches by it.

    def test_the_agent_is_built_with_the_search_for_its_model(self):
        with (
            self.setting("openrouter:openai/gpt-5-mini"),
            mock.patch.object(service, "create_deep_agent") as create,
            mock.patch.object(service, "build_model", return_value=fake_model()),
            mock.patch.object(service, "gmail_available", return_value=False),
        ):
            service.build_agent([])
        tools = create.call_args.kwargs["tools"]
        self.assertIn(web.web_search, tools)
        self.assertNotIn(web.WEB_SEARCH, tools)

    def test_results_come_back_as_a_short_numbered_list(self):
        found = [
            _cited("https://a.test/1", "First  result", "Body one " * 200),
            _cited("https://a.test/1", "First result again", "duplicate"),
            _cited("https://b.test/2", "", ""),
        ]
        with self.setting("openrouter:x/y"), mock.patch.object(web.urllib.request, "urlopen", return_value=_answer(found)) as opened:
            said = web.web_search.invoke({"query": "nyu calendar"})
        sent = opened.call_args.args[0]
        asked = json.loads(sent.data)
        self.assertEqual(sent.get_header("Authorization"), "Bearer k")
        self.assertEqual(asked["model"], "acme/small")
        self.assertIn("nyu calendar", asked["messages"][0]["content"])
        self.assertEqual(asked["tools"][0]["type"], "openrouter:web_search")
        first, second = said.split("\n\n")
        self.assertTrue(first.startswith("1. First result\nhttps://a.test/1\nBody one"))
        self.assertLessEqual(len(first), 40 + web.SNIPPET_CHARS)
        self.assertEqual(second, "2. https://b.test/2\nhttps://b.test/2")

    def test_failures_come_back_as_text(self):
        with self.setting("openrouter:x/y"):
            with mock.patch.object(web.urllib.request, "urlopen", return_value=_answer()):
                self.assertEqual(web.search_web("q"), "No results.")
            with mock.patch.object(web.urllib.request, "urlopen", return_value=_answer(error={"message": "no credits"})):
                self.assertIn("no credits", web.search_web("q"))
            with mock.patch.object(web.urllib.request, "urlopen", side_effect=OSError("network down")):
                self.assertTrue(web.search_web("q").startswith("Error: the search did not run"))

    def test_a_search_the_account_cannot_run_says_not_to_retry(self):
        refused = web.urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO(b"restricted to BYOK"))
        with self.setting("openrouter:x/y"), mock.patch.object(web.urllib.request, "urlopen", side_effect=refused):
            said = web.search_web("q")
        self.assertIn("not working", said)
        self.assertIn("block automated reads", said)
        self.assertNotIn("use the browser on a search page", said)
        self.assertIn("Retrying will not help", said)


if __name__ == "__main__":
    unittest.main()
