"""Brightspace's calendar feed: every due date and course event, read from the person's private feed link.

The link carries its own token, so it works without a Brightspace sign-in, which lapses within hours and
cannot be renewed without the person (NYU asks for a password and Duo each time)."""

import asyncio
import datetime as dt
import re
import urllib.request
from typing import Any
from zoneinfo import ZoneInfo

TIMEOUT = 30


def _get(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "Charm"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read().decode("utf-8", "replace")


async def fetch_calendar(url: str) -> list[dict[str, Any]]:
    """The feed's events: uid, title, course, starts and ends (aware datetimes or None), details, link."""
    return parse_calendar(await asyncio.to_thread(_get, url))


def _unescape(value: str) -> str:
    return re.sub(r"\\([\\,;nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


def _when(params: str, value: str) -> dt.datetime | None:
    """A DTSTART or DTEND value. A bare date is midnight local time; a time with no zone is local too."""
    value = value.strip()
    try:
        if "VALUE=DATE" in params.upper() and "T" not in value:
            return dt.datetime.strptime(value, "%Y%m%d").astimezone()
        if value.endswith("Z"):
            return dt.datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
        moment = dt.datetime.strptime(value, "%Y%m%dT%H%M%S")
        zone = re.search(r"TZID=([^;:]+)", params)
        if zone:
            try:
                return moment.replace(tzinfo=ZoneInfo(zone.group(1).strip('"')))
            except Exception:  # An unknown zone name: read it as local time.
                pass
        return moment.astimezone()
    except ValueError:
        return None


def parse_calendar(text: str) -> list[dict[str, Any]]:
    """The VEVENTs of an iCalendar file. Lines folded onto the next one are joined first."""
    lines = re.sub(r"\r?\n[ \t]", "", text).splitlines()
    events: list[dict[str, Any]] = []
    event: dict[str, Any] | None = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            event = {}
            continue
        if line == "END:VEVENT":
            if event is not None and event.get("uid"):
                events.append(
                    {
                        "uid": event["uid"],
                        "title": event.get("summary", ""),
                        "course": event.get("location", ""),
                        "starts": event.get("dtstart"),
                        "ends": event.get("dtend"),
                        "details": event.get("description", ""),
                        "link": event.get("url", ""),
                    }
                )
            event = None
            continue
        if event is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        name, _, params = head.partition(";")
        name = name.lower()
        if name in ("dtstart", "dtend"):
            event[name] = _when(params, value)
        elif name in ("uid", "summary", "location", "description", "url"):
            event[name] = _unescape(value).strip()
    return events
