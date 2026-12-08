"""The watchers: look for new mail and for Brightspace changes on a schedule, and post what is new to the inbox.
They run only when CHARM_WATCH is on. Mail needs Gmail linked; Brightspace needs the calendar feed link."""

import asyncio
import datetime as dt
import logging
from collections.abc import Awaitable, Callable

from ..runtime import calendar_notes, fetch_calendar, fetch_mail, mail_notes, settings
from . import inbox

_log = logging.getLogger("uvicorn.error")
MAIL_SECONDS = 300
BRIGHTSPACE_SECONDS = 3600


async def check_mail() -> int:
    """Post new mail. Returns how many notes it posted."""
    notes, seen = mail_notes(await fetch_mail(), inbox.inbox.seen("gmail"))
    for note in notes:
        inbox.post(note)
    # Posted before marked seen: a crash in between posts a message twice rather than never.
    inbox.inbox.saw("gmail", seen)
    return len(notes)


async def check_brightspace() -> int:
    """Post new and changed Brightspace events. Returns how many notes it posted."""
    events = await fetch_calendar(settings.brightspace_calendar)
    notes, seen = calendar_notes(events, inbox.inbox.seen("brightspace"), dt.datetime.now().astimezone())
    for note in notes:
        inbox.post(note)
    inbox.inbox.saw("brightspace", seen)
    return len(notes)


async def _every(seconds: float, check: Callable[[], Awaitable[int]], name: str) -> None:
    while True:
        try:
            await check()
        except Exception as error:  # Boundary: an outside service. Look again next time.
            _log.warning("the %s watcher could not look: %s", name, error)
        await asyncio.sleep(seconds)


async def watch_forever() -> None:
    """Run every configured watcher for the life of the server."""
    jobs = []
    if settings.composio_api_key:
        jobs.append(_every(MAIL_SECONDS, check_mail, "mail"))
    if settings.brightspace_calendar:
        jobs.append(_every(BRIGHTSPACE_SECONDS, check_brightspace, "Brightspace"))
    await asyncio.gather(*jobs)
