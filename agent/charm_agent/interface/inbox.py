"""The inbox's reader: takes each note in order, asks the gatekeeper what it deserves, and does that.

A note that wakes the conversation becomes a turn only when no turn runs or waits and nothing waits for
the person to answer. So anything the person says goes first, and a note never answers "no" to an
approval the person has not seen yet. A note is marked done once it is dropped, remembered, or its turn
has started, so a restart takes up exactly the notes it had not reached.
"""

import asyncio
import logging
from typing import Any

from ..runtime import MAIN_THREAD, Inbox, Note, NoteEvent, keep_note, run_note, triage, waiting
from . import turns

_log = logging.getLogger("uvicorn.error")
# How often a reader holding a note looks again for a moment it may start its turn.
RETRY_SECONDS = 2.0

# A note that fails this many times in a row is given up on, so one bad note cannot hold up the rest.
TRIES = 3

inbox = Inbox(None)
# Set when a note comes in. Made by the reader, on the loop it runs on.
_arrived: asyncio.Event | None = None
_failures: dict[int, int] = {}


def open_inbox(inbox_db: Any) -> None:
    global inbox
    inbox.close()
    inbox = Inbox(inbox_db)


def post(note: Note, outside: bool = True) -> int:
    """Keep a note and let the reader know. Returns its id."""
    note_id = inbox.add(note, outside)
    if _arrived:
        _arrived.set()
    return note_id


async def _quiet() -> None:
    """Until no turn runs or waits and nothing waits for the person. Returns with nothing awaited after its
    last check, so the caller can start a turn before anything else gets in."""
    while True:
        if turns.idle():
            before = turns.started
            if not await waiting(MAIN_THREAD) and turns.started == before and turns.idle():
                return
        await asyncio.sleep(RETRY_SECONDS)


async def handle(note: dict[str, Any]) -> turns.Turn | None:
    """Deal with one note. Returns the turn it started, if it started one."""
    judged = note["triage"] or await triage(note)
    if not note["triage"]:
        inbox.judged(note["id"], judged)
    verdict = judged["verdict"]
    if verdict == "remember":
        keep_note(note)
    turn = None
    if verdict in ("act", "wake"):
        await _quiet()
        opening: NoteEvent = {"type": "note", "source": note["source"], "sender": note["sender"], "title": note["title"], "verdict": verdict}
        turn = turns.start(opening, lambda: run_note(note, verdict))
    inbox.done(note["id"])
    return turn


async def read_forever() -> None:
    """Deal with every open note, oldest first, then wait for more. Runs for the life of the server."""
    global _arrived
    _arrived = asyncio.Event()
    while True:
        _arrived.clear()
        try:
            notes = inbox.open()
        except Exception:  # Boundary: the inbox file could not be read. Try again rather than stop for good.
            _log.exception("could not read the inbox")
            await asyncio.sleep(RETRY_SECONDS)
            continue
        for note in notes:
            try:
                await handle(note)
            except Exception:  # Boundary: one bad note must not stop the inbox. It is tried again, then given up on.
                _log.exception("could not deal with note %s", note["id"])
                _failures[note["id"]] = _failures.get(note["id"], 0) + 1
                if _failures[note["id"]] >= TRIES:
                    inbox.done(note["id"])
                await asyncio.sleep(RETRY_SECONDS)
                break
        else:
            await _arrived.wait()
