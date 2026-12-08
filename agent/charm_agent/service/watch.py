"""What the watchers post to the inbox. Each look is compared with what that watcher saw last time, and only
what is new becomes a note. A watcher's first look only takes note of what is there, so starting one never
floods the conversation with everything already in the mailbox or on the calendar.

Mail is sorted twice. Rules drop bulk mail for free (Gmail's promotions, social and forum tabs, bots); the
gatekeeper then judges what is left, so only mail that deserves the person's attention reaches them.
"""

import datetime as dt
import json
from typing import Any

from ..providers import Note

# Labels whose mail is never posted, should the search let one through.
SKIPPED_LABELS = {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS", "SPAM", "TRASH"}
MAIL_TEXT = 8000
DETAILS_TEXT = 3000

Seen = dict[str, str]


def wanted(mail: dict[str, Any]) -> bool:
    """Whether a message gets as far as the gatekeeper."""
    return not SKIPPED_LABELS.intersection(mail["labels"]) and "[bot]" not in mail["sender"].lower()


def _same(message: dict[str, Any]) -> str:
    """What makes two messages the same notice sent again: who sent it and its subject."""
    return f"{message['sender']}\n{message['subject']}"


def mail_notes(mail: list[dict[str, Any]], seen: Seen | None) -> tuple[list[Note], Seen]:
    """Notes for the messages not seen before, oldest first, and what to remember as seen. A message with
    the sender and subject of one already seen is a repeat and is not posted again."""
    now_seen = {message["id"]: _same(message) for message in mail}
    if seen is None:
        return [], now_seen
    notes, posted = [], set(seen.values())
    for message in reversed(mail):
        if message["id"] in seen or _same(message) in posted or not wanted(message):
            continue
        posted.add(_same(message))
        notes.append(
            Note(
                source="gmail",
                sender=message["sender"][:500],
                title=message["subject"][:500],
                text=(message["text"].strip() or message["subject"].strip() or "(no text)")[:MAIL_TEXT],
            )
        )
    return notes, now_seen


def _when(event: dict[str, Any]) -> str:
    moment: dt.datetime | None = event["starts"] or event["ends"]
    return moment.astimezone().strftime("%a %b %-d, %-I:%M %p") if moment else "no date given"


def _upcoming(event: dict[str, Any], now: dt.datetime) -> bool:
    moment = event["ends"] or event["starts"]
    return moment is None or moment >= now


def calendar_notes(events: list[dict[str, Any]], seen: Seen | None, now: dt.datetime) -> tuple[list[Note], Seen]:
    """Notes for events that are new or whose title or date changed, and what to remember as seen. Events
    already over are never posted."""
    now_seen = {event["uid"]: json.dumps({"title": event["title"], "when": _when(event)}) for event in events}
    if seen is None:
        return [], now_seen
    notes = []
    for event in events:
        if not _upcoming(event, now):
            continue
        before = json.loads(seen[event["uid"]]) if event["uid"] in seen else None
        if before == json.loads(now_seen[event["uid"]]):
            continue
        if before is None:
            text = f"New on Brightspace: {event['title']}, {_when(event)}."
        else:
            text = f"Changed on Brightspace: {event['title']} is now {_when(event)} (was {before['title']}, {before['when']})."
        if event["course"]:
            text += f" Course: {event['course']}."
        if event["details"]:
            text += f"\n\n{event['details'][:DETAILS_TEXT]}"
        if event["link"]:
            text += f"\n\n{event['link']}"
        notes.append(Note(source="brightspace", sender=event["course"][:500], title=event["title"][:500] or "Calendar event", text=text))
    return notes, now_seen
