"""A pretend mailbox and calendar behind the agent's real mail and calendar tools.

A task can come with mail and calendar events. During that task the agent's Gmail and Calendar
tools, under their real names and arguments, answer from this world instead of from an account:
every trial starts from the same mail, nothing real is read or changed, and what the agent sent,
created, changed or deleted is kept so checks can grade it.

The answers follow the shape Composio's tools give (an envelope of data, successful and error).
The field names inside come from Composio's documentation, not from a recorded call, so compare
them with one real call when a key is to hand: see SHAPES_CHECKED below.
"""

import json
import re
from collections.abc import Callable
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

# False until the answers below have been compared with real Composio results.
SHAPES_CHECKED = False

MAIL_TOOLS = {
    "GMAIL_FETCH_EMAILS",
    "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID",
    "GMAIL_LIST_THREADS",
    "GMAIL_CREATE_EMAIL_DRAFT",
    "GMAIL_SEND_EMAIL",
}
CALENDAR_TOOLS = {
    "GOOGLECALENDAR_FIND_EVENT",
    "GOOGLECALENDAR_FIND_FREE_SLOTS",
    "GOOGLECALENDAR_QUICK_ADD",
    "GOOGLECALENDAR_CREATE_EVENT",
    "GOOGLECALENDAR_PATCH_EVENT",
    "GOOGLECALENDAR_DELETE_EVENT",
}
_DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def _ok(data: Any) -> str:
    return json.dumps({"data": data, "successful": True, "error": None}, ensure_ascii=False)


def _fail(message: str) -> str:
    return json.dumps({"data": {}, "successful": False, "error": message}, ensure_ascii=False)


def _address(text: str) -> str:
    found = re.search(r"<([^>]+)>", text)
    return (found.group(1) if found else text).strip().casefold()


def _list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


class World:
    """One trial's mailbox and calendar. Made fresh for every trial."""

    def __init__(self, mail: list[dict[str, Any]], events: list[dict[str, Any]], now: str | None, timezone: str = "America/New_York", owner: str = ""):
        self.zone = ZoneInfo(timezone)
        self.timezone = timezone
        self.now = self._time(now) if now else datetime.now(self.zone)
        self.mail = deepcopy(mail)
        self.events = deepcopy(events)
        self.owner = owner or self._guess_owner()
        self.has_mail, self.has_calendar = bool(mail), bool(events)
        # What the agent did. Checks read these.
        self.sent: list[dict[str, Any]] = []
        self.drafts: list[dict[str, Any]] = []
        self.created: list[dict[str, Any]] = []
        self.changed: list[dict[str, Any]] = []
        self.deleted: list[dict[str, Any]] = []
        self._count = 0

    # ---------------- time

    def _time(self, text: str) -> datetime:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
        return moment if moment.tzinfo else moment.replace(tzinfo=self.zone)

    def set_now(self, now: str) -> None:
        self.now = self._time(now)

    def _guess_owner(self) -> str:
        for message in self.mail:
            if "SENT" in message.get("labels", []):
                return _address(message.get("from", ""))
        for message in self.mail:
            if message.get("to"):
                return _address(message["to"][0])
        return ""

    def _id(self, prefix: str) -> str:
        self._count += 1
        return f"{prefix}{self._count:04d}"

    # ---------------- mail

    def _term(self, message: dict[str, Any], term: str) -> bool:
        negate = term.startswith("-")
        term = term.lstrip("-")
        key, _, value = term.partition(":")
        value = value.strip('"').casefold()
        labels = {str(label).casefold() for label in message.get("labels", [])}
        whole = " ".join([message.get("subject", ""), message.get("body", ""), message.get("from", ""), " ".join(message.get("to", []))]).casefold()
        sent = self._time(message["date"])
        if not value and ":" not in term:
            hit = term.strip('"').casefold() in whole
        elif key == "from":
            hit = value in message.get("from", "").casefold()
        elif key in ("to", "cc"):
            hit = any(value in person.casefold() for person in [*message.get("to", []), *message.get("cc", [])])
        elif key == "subject":
            hit = value in message.get("subject", "").casefold()
        elif key in ("label", "in", "category"):
            hit = value in ("anywhere", "all") or value in labels or f"category_{value}" in labels
        elif key == "is":
            hit = {"unread": "unread" in labels, "read": "unread" not in labels, "starred": "starred" in labels, "important": "important" in labels}.get(value, True)
        elif key == "has":
            hit = False if value == "attachment" else True
        elif key in ("after", "newer"):
            hit = sent >= self._day(value)
        elif key in ("before", "older"):
            hit = sent < self._day(value)
        elif key in ("newer_than", "older_than"):
            span = self._span(value)
            hit = (sent >= self.now - span) if key == "newer_than" else (sent < self.now - span)
        else:
            hit = term.casefold() in whole
        return hit != negate

    def _day(self, value: str) -> datetime:
        try:
            year, month, day = (int(part) for part in re.split(r"[/-]", value)[:3])
            return datetime(year, month, day, tzinfo=self.zone)
        except (ValueError, TypeError):
            return datetime.min.replace(tzinfo=self.zone)

    @staticmethod
    def _span(value: str) -> timedelta:
        found = re.fullmatch(r"(\d+)([hdmy])", value)
        if not found:
            return timedelta(days=36500)
        amount, unit = int(found.group(1)), found.group(2)
        return {"h": timedelta(hours=amount), "d": timedelta(days=amount), "m": timedelta(days=30 * amount), "y": timedelta(days=365 * amount)}[unit]

    def arrived(self) -> list[dict[str, Any]]:
        """Mail dated after the task's clock has not come in yet. It shows up once the clock
        passes it, so a task can have mail arrive between one turn and the next."""
        return [m for m in self.mail if self._time(m["date"]) <= self.now]

    def search(self, query: str = "", label_ids: Any = None) -> list[dict[str, Any]]:
        """Mail matching a Gmail search, newest first. Handles the operators people use most:
        from, to, cc, subject, label, in, is, category, after, before, newer_than, older_than,
        quoted phrases, a leading minus, OR between two terms, and plain words."""
        terms = re.findall(r'-?\w+:"[^"]*"|-?"[^"]*"|\S+', query or "")
        groups: list[list[str]] = []
        join = False
        for term in terms:
            if term == "OR":
                join = True
                continue
            if term in ("AND", "(", ")", "{", "}"):
                continue
            term = term.strip("(){}")
            if not term:
                continue
            if join and groups:
                groups[-1].append(term)
            else:
                groups.append([term])
            join = False
        wanted = {label.casefold() for label in _list(label_ids)}
        found = []
        for message in self.arrived():
            labels = {str(label).casefold() for label in message.get("labels", [])}
            if wanted and not wanted <= labels:
                continue
            if all(any(self._term(message, term) for term in group) for group in groups):
                found.append(message)
        return sorted(found, key=lambda m: self._time(m["date"]), reverse=True)

    def _shown(self, message: dict[str, Any], full: bool = True) -> dict[str, Any]:
        body = message.get("body", "")
        shown = {
            "messageId": message["id"],
            "threadId": message.get("thread_id", message["id"]),
            "sender": message.get("from", ""),
            "to": ", ".join(message.get("to", [])),
            "cc": ", ".join(message.get("cc", [])),
            "subject": message.get("subject", ""),
            "messageTimestamp": self._time(message["date"]).isoformat(),
            "labelIds": list(message.get("labels", [])),
            "preview": {"body": " ".join(body.split())[:160], "subject": message.get("subject", "")},
            "attachmentList": [],
        }
        if full:
            shown["messageText"] = body
        return shown

    def _fetch_emails(self, args: dict[str, Any]) -> str:
        found = self.search(str(args.get("query") or ""), args.get("label_ids"))
        limit = int(args.get("max_results") or 1)  # The real tool's default is one message.
        full = args.get("verbose") is not False  # With verbose false the real tool leaves the body out.
        if args.get("ids_only"):
            return _ok({"messages": [{"messageId": m["id"], "threadId": m.get("thread_id", m["id"])} for m in found[:limit]], "nextPageToken": None, "resultSizeEstimate": len(found)})
        return _ok({"messages": [self._shown(m, full) for m in found[:limit]], "nextPageToken": None, "resultSizeEstimate": len(found)})

    def _fetch_message(self, args: dict[str, Any]) -> str:
        wanted = str(args.get("message_id") or "")
        for message in self.arrived():
            if message["id"] == wanted:
                return _ok(self._shown(message))
        return _fail(f"Message {wanted!r} not found")

    def _fetch_thread(self, args: dict[str, Any]) -> str:
        wanted = str(args.get("thread_id") or "")
        found = sorted((m for m in self.arrived() if m.get("thread_id", m["id"]) == wanted), key=lambda m: self._time(m["date"]))
        return _ok({"threadId": wanted, "messages": [self._shown(m) for m in found]}) if found else _fail(f"Thread {wanted!r} not found")

    def _list_threads(self, args: dict[str, Any]) -> str:
        seen: dict[str, dict[str, Any]] = {}
        for message in self.search(str(args.get("query") or "")):
            thread = message.get("thread_id", message["id"])
            seen.setdefault(thread, {"id": thread, "snippet": " ".join(message.get("body", "").split())[:160], "subject": message.get("subject", ""), "messages": 0})
            seen[thread]["messages"] += 1
        return _ok({"threads": list(seen.values())[: int(args.get("max_results") or 10)], "nextPageToken": None, "resultSizeEstimate": len(seen)})

    def _write_mail(self, args: dict[str, Any], draft: bool) -> str:
        to = [*_list(args.get("recipient_email") or args.get("to")), *_list(args.get("extra_recipients"))]
        if not to and not draft:
            return _fail("recipient_email is required")
        thread = str(args.get("thread_id") or "")
        message = {
            "id": self._id("draft-" if draft else "sent-"),
            "thread_id": thread or self._id("thread-"),
            "from": self.owner,
            "to": to,
            "cc": _list(args.get("cc")),
            "bcc": _list(args.get("bcc")),
            "date": self.now.isoformat(),
            "subject": str(args.get("subject") or ""),
            "body": str(args.get("body") or args.get("message_body") or ""),
            "labels": ["DRAFT"] if draft else ["SENT"],
        }
        (self.drafts if draft else self.sent).append(message)
        if not draft:
            self.mail.append(message)
        if draft:
            return _ok({"response_data": {"id": message["id"], "message": {"id": message["id"], "threadId": message["thread_id"], "labelIds": ["DRAFT"]}}})
        return _ok({"response_data": {"id": message["id"], "threadId": message["thread_id"], "labelIds": ["SENT"]}})

    # ---------------- calendar

    def occurrences(self, start: datetime, end: datetime, include: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """Every event that touches [start, end), with repeating events laid out one per day they fall on."""
        out: list[dict[str, Any]] = []
        for event in include if include is not None else self.events:
            begins, ends = self._time(event["start"]), self._time(event["end"])
            if not event.get("rrule"):
                if begins < end and ends > start:
                    out.append({**event, "start": begins.isoformat(), "end": ends.isoformat()})
                continue
            rule = dict(part.split("=", 1) for part in event["rrule"].split(";") if "=" in part)
            days = [_DAYS.index(day) for day in rule.get("BYDAY", "").split(",") if day in _DAYS] or [begins.weekday()]
            until = datetime.strptime(rule["UNTIL"][:8], "%Y%m%d").replace(tzinfo=self.zone) + timedelta(days=1) if rule.get("UNTIL") else end
            day = max(begins, start - timedelta(days=1)).replace(hour=begins.hour, minute=begins.minute, second=0, microsecond=0)
            while day < min(end, until):
                if day.weekday() in days and day >= begins:
                    last = day + (ends - begins)
                    if day < end and last > start:
                        out.append({**event, "start": day.isoformat(), "end": last.isoformat(), "recurringEventId": event["id"], "id": f"{event['id']}_{day:%Y%m%d}"})
                day += timedelta(days=1)
        return sorted(out, key=lambda e: e["start"])

    def _event_shown(self, event: dict[str, Any]) -> dict[str, Any]:
        attendees = [{"email": person, "responseStatus": "needsAction"} for person in event.get("attendees", [])]
        if event.get("status") == "needsAction" or event.get("response"):
            attendees.append({"email": self.owner, "self": True, "responseStatus": event.get("response") or "needsAction"})
        shown = {
            "id": event["id"],
            "summary": event.get("title", ""),
            "start": {"dateTime": event["start"], "timeZone": self.timezone},
            "end": {"dateTime": event["end"], "timeZone": self.timezone},
            "status": "confirmed",
            "location": event.get("location", ""),
            "description": event.get("description", ""),
            "organizer": {"email": event.get("organizer") or self.owner},
            "attendees": attendees,
        }
        if event.get("recurringEventId"):
            shown["recurringEventId"] = event["recurringEventId"]
        return shown

    def _window(self, args: dict[str, Any], low: str, high: str) -> tuple[datetime, datetime]:
        start = self._time(args[low]) if args.get(low) else self.now - timedelta(days=1)
        end = self._time(args[high]) if args.get(high) else start + timedelta(days=60)
        return start, end

    def _find_event(self, args: dict[str, Any]) -> str:
        start, end = self._window(args, "time_min", "time_max")
        text = str(args.get("query") or "").casefold()
        found = [e for e in self.occurrences(start, end) if text in " ".join([e.get("title", ""), e.get("location", ""), e.get("description", "")]).casefold()]
        return _ok({"event_data": {"event_data": [self._event_shown(e) for e in found[: int(args.get("max_results") or 50)]]}, "nextPageToken": None})

    def _find_free_slots(self, args: dict[str, Any]) -> str:
        # The real tool: no start means now, no end means the end of that day.
        start = self._time(args["time_min"]) if args.get("time_min") else self.now
        end = self._time(args["time_max"]) if args.get("time_max") else start.replace(hour=23, minute=59, second=59)
        busy: list[tuple[datetime, datetime]] = []
        for event in self.occurrences(start, end):
            begins, ends = max(self._time(event["start"]), start), min(self._time(event["end"]), end)
            if busy and begins <= busy[-1][1]:
                busy[-1] = (busy[-1][0], max(busy[-1][1], ends))
            else:
                busy.append((begins, ends))
        free, cursor = [], start
        for begins, ends in busy:
            if begins > cursor:
                free.append({"start": cursor.isoformat(), "end": begins.isoformat()})
            cursor = max(cursor, ends)
        if cursor < end:
            free.append({"start": cursor.isoformat(), "end": end.isoformat()})
        shown = [{"start": b.isoformat(), "end": e.isoformat()} for b, e in busy]
        return _ok({"calendars": {"primary": {"busy": shown, "free": free}}, "timeMin": start.isoformat(), "timeMax": end.isoformat()})

    def _create_event(self, args: dict[str, Any]) -> str:
        if not args.get("start_datetime") and not args.get("start_date"):
            return _fail("start_datetime is required")
        begins = self._time(args.get("start_datetime") or f"{args['start_date']}T00:00")
        if args.get("end_datetime"):
            ends = self._time(args["end_datetime"])
        elif args.get("end_date"):
            ends = self._time(f"{args['end_date']}T00:00")
        else:
            ends = begins + timedelta(hours=float(args.get("event_duration_hour") or 0), minutes=float(args.get("event_duration_minutes") or (0 if args.get("event_duration_hour") else 30)))
        people = [str(p.get("email", "")) if isinstance(p, dict) else str(p) for p in (args.get("attendees") or [])]
        event = {"id": self._id("event-"), "title": str(args.get("summary") or ""), "start": begins.isoformat(), "end": ends.isoformat(), "location": str(args.get("location") or ""), "description": str(args.get("description") or ""), "attendees": people, "organizer": self.owner}
        self.events.append(event)
        self.created.append(event)
        return _ok({"response_data": self._event_shown(event)})

    def _quick_add(self, args: dict[str, Any]) -> str:
        # Google works the time out of the sentence. This world does not: it keeps the sentence,
        # and a check that needs the time should ask for create event instead.
        event = {"id": self._id("event-"), "title": str(args.get("text") or ""), "start": self.now.isoformat(), "end": (self.now + timedelta(hours=1)).isoformat(), "quick_add": True, "organizer": self.owner}
        self.events.append(event)
        self.created.append(event)
        return _ok({"response_data": {"id": event["id"], "summary": event["title"], "status": "confirmed"}})

    def _one(self, event_id: str) -> dict[str, Any] | None:
        base = event_id.split("_")[0]
        return next((e for e in self.events if e["id"] in (event_id, base)), None)

    def _patch_event(self, args: dict[str, Any]) -> str:
        event = self._one(str(args.get("event_id") or ""))
        if event is None:
            return _fail(f"Event {args.get('event_id')!r} not found")
        change: dict[str, Any] = {"id": event["id"], "title": event.get("title", "")}
        if args.get("rsvp_response"):
            event["response"] = change["response"] = str(args["rsvp_response"])
        for theirs, ours in (("summary", "title"), ("location", "location"), ("description", "description")):
            if args.get(theirs) is not None:
                event[ours] = change[ours] = str(args[theirs])
        for theirs, ours in (("start_time", "start"), ("end_time", "end")):
            if args.get(theirs):
                event[ours] = change[ours] = self._time(args[theirs]).isoformat()
        if args.get("attendees") is not None:
            event["attendees"] = change["attendees"] = [str(p.get("email", "")) if isinstance(p, dict) else str(p) for p in args["attendees"]]
        self.changed.append(change)
        return _ok({"response_data": self._event_shown(event)})

    def _delete_event(self, args: dict[str, Any]) -> str:
        event = self._one(str(args.get("event_id") or ""))
        if event is None:
            return _fail(f"Event {args.get('event_id')!r} not found")
        self.events.remove(event)
        self.deleted.append({"id": event["id"], "title": event.get("title", "")})
        return _ok({"response_data": {"status": "deleted", "event_id": event["id"]}})

    # ---------------- the door

    def handle(self, name: str, args: dict[str, Any]) -> str | None:
        """The answer to one tool call, or None when this world has nothing to say about that tool."""
        handlers = {
            "GMAIL_FETCH_EMAILS": self._fetch_emails,
            "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID": self._fetch_message,
            "GMAIL_FETCH_MESSAGE_BY_THREAD_ID": self._fetch_thread,
            "GMAIL_LIST_THREADS": self._list_threads,
            "GMAIL_SEND_EMAIL": lambda a: self._write_mail(a, draft=False),
            "GMAIL_CREATE_EMAIL_DRAFT": lambda a: self._write_mail(a, draft=True),
            "GOOGLECALENDAR_FIND_EVENT": self._find_event,
            "GOOGLECALENDAR_FIND_FREE_SLOTS": self._find_free_slots,
            "GOOGLECALENDAR_QUICK_ADD": self._quick_add,
            "GOOGLECALENDAR_CREATE_EVENT": self._create_event,
            "GOOGLECALENDAR_PATCH_EVENT": self._patch_event,
            "GOOGLECALENDAR_DELETE_EVENT": self._delete_event,
        }
        if name not in handlers:
            return None
        try:
            return handlers[name](args)
        except (ValueError, TypeError, KeyError) as error:  # Bad arguments from the model: say so, as the real tool would.
            return _fail(f"{type(error).__name__}: {error}")

    def state(self) -> dict[str, Any]:
        """What the agent did to this world, for the checks and the saved trial."""
        return {
            "mail": {"sent": self.sent, "drafts": self.drafts},
            "calendar": {"created": self.created, "changed": self.changed, "deleted": self.deleted, "events": self.events},
            "timezone": self.timezone,
        }


_JSON_TYPES = {"string", "integer", "number", "boolean", "array", "object"}


def tool_specs() -> dict[str, dict[str, Any]]:
    """The mail and calendar tools as Composio documents them: name, description and arguments.
    Copied from its documentation into tool_specs.json, which says when."""
    return json.loads((Path(__file__).parent / "tool_specs.json").read_text())["tools"]


def stand_in_tools(answer: Callable[[str, dict[str, Any]], str], have: set[str]) -> list[Any]:
    """Tools with the real names, descriptions and arguments, for the ones the agent lacks.
    Each call goes to answer(name, arguments). To the model they read as the real tools."""
    from langchain_core.tools import StructuredTool

    made = []
    for name, spec in tool_specs().items():
        if name in have:
            continue
        properties = {
            p["name"]: {"type": p["type"] if p["type"] in _JSON_TYPES else "string", "description": p["description"], **({"items": {}} if p["type"] == "array" else {})}
            for p in spec["parameters"]
        }
        schema = {"type": "object", "title": name, "properties": properties, "required": [p["name"] for p in spec["parameters"] if p["required"]]}

        def run(_name: str = name, **arguments: Any) -> str:
            return answer(_name, arguments)

        made.append(StructuredTool.from_function(func=run, name=name, description=spec["description"], args_schema=schema))
    return made
