"""Turns that outlive the page that started them.

Each turn runs as its own task and keeps every event it made. A page reads it from any point,
drops off on a reload, and reads it again from the start; the turn never notices. The last turn
of each chat is kept until the next one starts, so a page that comes back after it finished
still gets the whole reply.
"""

import asyncio
from collections.abc import AsyncIterator, Callable

from ..runtime import Event


class Turn:
    def __init__(self, events: AsyncIterator[Event]) -> None:
        self.events: list[Event] = []
        self.done = False
        self._changed = asyncio.Event()
        self.task = asyncio.get_running_loop().create_task(self._run(events))

    async def _run(self, events: AsyncIterator[Event]) -> None:
        try:
            async for event in events:
                self.events.append(event)
                self._wake()
        finally:
            self.done = True
            self._wake()

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    async def read(self, since: int = 0) -> AsyncIterator[Event]:
        """Every event from `since` on, waiting for new ones until the turn ends."""
        sent = since
        while True:
            changed = self._changed
            while sent < len(self.events):
                yield self.events[sent]
                sent += 1
            if self.done:
                return
            await changed.wait()


_turns: dict[str, Turn] = {}


def start(thread_id: str, events: Callable[[], AsyncIterator[Event]]) -> Turn | None:
    """Start a chat's next turn. None, with nothing started, while its last one is still running."""
    current = _turns.get(thread_id)
    if current and not current.done:
        return None
    turn = _turns[thread_id] = Turn(events())
    return turn


def find(thread_id: str) -> Turn | None:
    return _turns.get(thread_id)


def stop(thread_id: str) -> bool:
    """Stop a chat's running turn. False if nothing was running."""
    turn = _turns.get(thread_id)
    if not turn or turn.done:
        return False
    turn.task.cancel()
    return True


async def stop_all() -> None:
    running = [turn.task for turn in _turns.values() if not turn.done]
    for task in running:
        task.cancel()
    await asyncio.gather(*running, return_exceptions=True)
