import asyncio
import unittest

try:
    from charm_agent.interface import turns
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error


async def count(n: int):
    for i in range(n):
        await asyncio.sleep(0.01)
        yield {"type": "text", "text": str(i)}


async def hang():
    yield {"type": "text", "text": "a"}
    await asyncio.sleep(60)
    yield {"type": "text", "text": "never"}


async def texts(events) -> list[str]:
    return [event["text"] async for event in events]


class TurnsTest(unittest.IsolatedAsyncioTestCase):
    async def test_turn_runs_on_after_the_reader_leaves(self):
        turn = turns.start("left", lambda: count(5))
        async for _ in turn.read():
            break  # The page reloads after the first event.
        await asyncio.wait_for(turn.task, 2)
        self.assertEqual(await texts(turns.find("left").read()), ["0", "1", "2", "3", "4"])
        self.assertEqual(await texts(turns.find("left").read(3)), ["3", "4"])

    async def test_a_second_turn_waits_for_the_first(self):
        started: list[str] = []

        def second():
            started.append("second")
            return count(1)

        turns.start("busy", lambda: count(3))
        self.assertIsNone(turns.start("busy", second))
        self.assertEqual(started, [])

    async def test_stop_ends_the_turn_for_its_readers(self):
        turn = turns.start("stopped", hang)
        reading = asyncio.ensure_future(texts(turn.read()))
        await asyncio.sleep(0.05)
        self.assertTrue(turns.stop("stopped"))
        self.assertEqual(await asyncio.wait_for(reading, 2), ["a"])
        self.assertFalse(turns.stop("stopped"))


if __name__ == "__main__":
    unittest.main()
