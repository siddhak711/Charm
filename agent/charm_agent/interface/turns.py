"""The one conversation's turns and its feed.

Turns run one at a time, in the order they arrive: a message sent while another turn runs, from the
web page or by text, waits for it and then runs. Each turn runs as its own task, so it finishes
whether or not anyone is reading.

The feed is everything the person saw, every turn from what started it to its end, kept on disk.
Every page reads it from any point and keeps reading as new events arrive, so a turn started by
text shows up on the web page as it happens.
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

from ..runtime import Event, FeedEvent, feed_read, feed_write

_log = logging.getLogger("uvicorn.error")
CUT_SHORT = "The server stopped before this reply finished."


class Feed:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.events: list[dict[str, Any]] = feed_read(path) if path else []
        self._changed = asyncio.Event()
        if self.events and self.events[-1].get("type") != "end":
            # The last process stopped mid-turn. Close that turn, so no page waits on it forever.
            self.add({"type": "error", "message": CUT_SHORT})
            self.add({"type": "end"})

    def add(self, event: FeedEvent | dict[str, Any]) -> None:
        self.events.append(dict(event))
        if self.path:
            try:
                feed_write(self.path, dict(event))
            except OSError as error:  # Boundary: a full disk must not stop the conversation.
                _log.error("could not save to the feed: %s", error)
        self._changed.set()
        self._changed = asyncio.Event()

    def start_of_last(self, turns: int) -> int:
        """Where the last `turns` turns begin: the place to start reading for a page that wants only those."""
        starts = [i for i, event in enumerate(self.events) if event.get("type") in ("user", "note")]
        return starts[-turns] if 0 < turns <= len(starts) else 0

    async def read(self, since: int = 0, beat: float | None = None) -> AsyncIterator[tuple[int, dict[str, Any]] | None]:
        """Every event from `since` on with its place, then each new one as it comes. Never ends by itself.
        With `beat`, None after every `beat` seconds with nothing new: a reader that hears nothing at all
        knows the connection is gone."""
        sent = max(since, 0)
        while True:
            changed = self._changed
            while sent < len(self.events):
                yield sent, self.events[sent]
                sent += 1
            try:
                await asyncio.wait_for(changed.wait(), beat)
            except TimeoutError:
                yield None


# Why a turn should not run after all, checked once the turns before it have ended. None to run it.
Check = Callable[[], Awaitable[str | None]]


class Turn:
    def __init__(self, opening: FeedEvent, events: Callable[[], AsyncIterator[Event]], after: "Turn | None", check: Check | None) -> None:
        self.events: list[Event] = []
        self.done = False
        self._changed = asyncio.Event()
        self.task = asyncio.get_running_loop().create_task(self._run(opening, events, after, check))

    async def _run(self, opening: FeedEvent, events: Callable[[], AsyncIterator[Event]], after: "Turn | None", check: Check | None) -> None:
        started = False
        try:
            if after and not after.done:
                await asyncio.wait({after.task})
            problem = await check() if check else None
            if problem:
                feed.add({"type": "refused", "message": problem})
                self.events.append({"type": "error", "message": problem})
                return
            # When the turn started, so the page can show the time over messages after a long quiet.
            feed.add({**opening, "time": round(time.time())})
            started = True
            async for event in events():
                self.events.append(event)
                feed.add(event)
                self._wake()
        except Exception as error:  # Boundary: a turn that breaks still ends, and says why, on every screen.
            _log.exception("turn failed")
            failed: Event = {"type": "error", "message": f"{type(error).__name__}: {error}"}
            self.events.append(failed)
            if started:
                feed.add(failed)
            else:
                feed.add({"type": "refused", "message": failed["message"]})
        finally:
            if started:
                feed.add({"type": "end"})
            self.done = True
            self._wake()

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    async def read(self) -> AsyncIterator[Event]:
        """This turn's events, waiting for new ones until it ends. Empty until the turns before it end."""
        sent = 0
        while True:
            changed = self._changed
            while sent < len(self.events):
                yield self.events[sent]
                sent += 1
            if self.done:
                return
            await changed.wait()


feed = Feed()
_queue: list[Turn] = []
# Turns started so far. Lets a caller that awaited something tell whether a turn began in the meantime.
started = 0


def open_feed(path: Path | None) -> None:
    """Load the saved feed, or start one in memory with no path."""
    global feed
    feed = Feed(path)


def start(opening: FeedEvent, events: Callable[[], AsyncIterator[Event]], check: Check | None = None) -> Turn:
    """Queue a turn behind every turn not yet finished. `opening` goes into the feed when it begins. When
    its time comes, `check` can still refuse it: then the feed gets only a "refused" line."""
    global started
    _queue[:] = [turn for turn in _queue if not turn.done]
    turn = Turn(opening, events, _queue[-1] if _queue else None, check)
    _queue.append(turn)
    started += 1
    return turn


def idle() -> bool:
    """No turn is running or waiting to run."""
    return all(turn.done for turn in _queue)


def stop() -> bool:
    """Stop the turn running now. Turns queued behind it still run. False if nothing was running."""
    running = next((turn for turn in _queue if not turn.done), None)
    if running is None:
        return False
    running.task.cancel()
    return True


async def stop_all() -> None:
    running = [turn.task for turn in _queue if not turn.done]
    for task in running:
        task.cancel()
    await asyncio.gather(*running, return_exceptions=True)
    _queue.clear()
