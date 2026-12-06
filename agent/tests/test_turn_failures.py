"""What a failed or stopped turn leaves behind: the error names the call that failed, and a stop is recorded."""

import asyncio
import unittest
from unittest import mock

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    import httpx

    from charm_agent import runtime
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error


class Failures(unittest.TestCase):
    def test_an_error_names_every_cause_and_the_address_it_was_calling(self):
        request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions?key=secret")
        try:
            try:
                raise httpx.ReadTimeout("", request=request)
            except httpx.ReadTimeout as timeout:
                raise RuntimeError("model call failed") from timeout
        except RuntimeError as error:
            said = runtime._cause_chain(error)
        self.assertEqual(
            said,
            "RuntimeError: model call failed <- ReadTimeout [POST https://openrouter.ai/api/v1/chat/completions]: ",
        )

    def test_a_stopped_turn_is_recorded_with_the_text_written_so_far(self):
        written: list[dict] = []

        async def events():
            yield {"type": "text", "text": "Half an ans"}
            await asyncio.sleep(60)
            yield {"type": "text", "text": "never"}

        async def run():
            async def drain():
                async for _ in runtime._traced(events(), "t1"):
                    pass

            task = asyncio.create_task(drain())
            await asyncio.sleep(0.05)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        with mock.patch.object(runtime, "_trace", side_effect=lambda _thread, record: written.append(record)):
            asyncio.run(run())
        self.assertEqual(written, [{"type": "text", "text": "Half an ans"}, {"type": "stopped"}])


if __name__ == "__main__":
    unittest.main()
