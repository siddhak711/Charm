import asyncio
import json
import tempfile
import unittest
from pathlib import Path

try:
    from charm_agent.interface import turns
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error


async def count(n: int, tag: str = ""):
    for i in range(n):
        await asyncio.sleep(0.01)
        yield {"type": "text", "text": f"{tag}{i}"}


async def hang():
    yield {"type": "text", "text": "a"}
    await asyncio.sleep(60)
    yield {"type": "text", "text": "never"}


def said(text: str) -> dict:
    return {"type": "user", "text": text, "source": "web"}


async def texts(events) -> list[str]:
    return [event["text"] async for event in events]


async def feed_until(n: int, since: int = 0) -> list[dict]:
    got: list[dict] = []
    async for _, event in turns.feed.read(since):
        got.append(event)
        if len(got) == n:
            return got
    return got


class TurnsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        turns.open_feed(None)

    async def asyncTearDown(self):
        await turns.stop_all()

    async def test_turn_runs_on_after_the_reader_leaves(self):
        turn = turns.start(said("hi"), lambda: count(5))
        async for _ in turn.read():
            break  # The page reloads after the first event.
        await asyncio.wait_for(turn.task, 2)
        self.assertEqual(await texts(turn.read()), ["0", "1", "2", "3", "4"])

    async def test_a_message_sent_mid_turn_waits_its_turn(self):
        first = turns.start(said("from the web"), lambda: count(3, "w"))
        second = turns.start({"type": "user", "text": "by text", "source": "imessage"}, lambda: count(2, "t"))
        self.assertEqual(await asyncio.wait_for(texts(second.read()), 2), ["t0", "t1"])
        self.assertTrue(first.done)
        kinds = [(e["type"], e.get("text")) for e in await feed_until(9)]
        self.assertEqual(
            kinds,
            [("user", "from the web"), ("text", "w0"), ("text", "w1"), ("text", "w2"), ("end", None),
             ("user", "by text"), ("text", "t0"), ("text", "t1"), ("end", None)],
        )

    async def test_stop_ends_only_the_running_turn(self):
        stuck = turns.start(said("slow"), hang)
        queued = turns.start(said("next"), lambda: count(1))
        await asyncio.sleep(0.05)
        self.assertTrue(turns.stop())
        self.assertEqual(await asyncio.wait_for(texts(stuck.read()), 2), ["a"])
        self.assertEqual(await asyncio.wait_for(texts(queued.read()), 2), ["0"])
        self.assertFalse(turns.stop())

    async def test_a_page_reading_the_feed_sees_new_turns_as_they_happen(self):
        reading = asyncio.ensure_future(feed_until(3))
        await asyncio.sleep(0.02)
        turns.start(said("hello"), lambda: count(1))
        self.assertEqual([e["type"] for e in await asyncio.wait_for(reading, 2)], ["user", "text", "end"])

    async def test_a_turn_refused_when_its_time_comes_leaves_only_a_refusal(self):
        ran: list[str] = []

        def events():
            ran.append("ran")
            return count(1)

        async def too_late():
            return "Nothing is waiting for an answer now."

        first = turns.start(said("hi"), lambda: count(2))
        answer = turns.start({"type": "resume", "decisions": ["approve"]}, events, too_late)
        self.assertEqual([e["type"] async for e in answer.read()], ["error"])
        self.assertTrue(first.done)
        self.assertEqual(ran, [])
        self.assertEqual([e["type"] for e in turns.feed.events], ["user", "text", "text", "end", "refused"])

    async def test_a_turn_that_breaks_still_ends_and_says_why(self):
        async def broken():
            yield {"type": "text", "text": "a"}
            raise RuntimeError("boom")

        await turns.start(said("hi"), broken).task
        self.assertEqual([e["type"] for e in turns.feed.events], ["user", "text", "error", "end"])

    async def test_an_idle_feed_keeps_saying_it_is_there(self):
        beats = turns.feed.read(0, beat=0.01)
        self.assertIsNone(await asyncio.wait_for(anext(beats), 1))
        await beats.aclose()

    async def test_last_turns_start_at_a_message(self):
        for word in ("one", "two", "three"):
            await turns.start(said(word), lambda: count(1)).task
        start = turns.feed.start_of_last(2)
        # Each turn's opening also carries when it started.
        self.assertEqual({k: v for k, v in turns.feed.events[start].items() if k != "time"}, said("two"))
        self.assertEqual(turns.feed.start_of_last(10), 0)


class SavedFeedTest(unittest.IsolatedAsyncioTestCase):
    async def test_the_feed_survives_a_restart_and_a_cut_off_turn_is_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "feed.jsonl"
            turns.open_feed(path)
            await turns.start(said("saved"), lambda: count(1)).task
            turns.feed.add(said("cut off"))
            turns.feed.add({"type": "secret_request", "id": "s", "name": "request_secret", "input": "{}", "token": "t0ken"})
            with path.open("a") as file:
                file.write('{"type": "text", "te')  # The process died mid-line.
            self.assertNotIn("t0ken", path.read_text())

            turns.open_feed(path)
            types = [e["type"] for e in turns.feed.events]
            self.assertEqual(types, ["user", "text", "end", "user", "secret_request", "error", "end"])
            self.assertEqual(turns.feed.events[-2]["message"], turns.CUT_SHORT)
            # Lines written after the restart land on their own line, not glued to the cut-off one.
            turns.feed.add(said("after"))
            self.assertEqual(json.loads(path.read_text().splitlines()[-1]), said("after"))
            turns.open_feed(None)


if __name__ == "__main__":
    unittest.main()
