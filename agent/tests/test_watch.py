"""The watchers: new mail and Brightspace changes become inbox notes, and nothing already seen comes back.

Needs the agent's own packages, so it is skipped on a bare Python install. Run with:
uv run --directory agent python -m unittest tests.test_watch
"""

import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import langchain_core  # noqa: F401
except ImportError:
    raise unittest.SkipTest("the agent's packages are not installed") from None

os.environ.setdefault("ANTHROPIC_API_KEY", "test")

from charm_agent.interface import inbox as reader, watch  # noqa: E402
from charm_agent.providers.brightspace import parse_calendar  # noqa: E402
from charm_agent.repo import Inbox  # noqa: E402
from charm_agent.service import calendar_notes, mail_notes  # noqa: E402

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 7, 12, 0, tzinfo=UTC)

FEED = (
    "BEGIN:VCALENDAR\r\n"
    "BEGIN:VEVENT\r\n"
    "UID:ps6@brightspace\r\n"
    "SUMMARY:Problem Set 6 - Due\r\n"
    "LOCATION:MATH-UA 140 Linear Algebra\r\n"
    "DTSTART:20261219T045900Z\r\n"
    "DTEND:20261219T045900Z\r\n"
    "DESCRIPTION:Submit sections 4.1\\, 4.2\\nShow your work\r\n"
    " ing.\r\n"
    "URL:https://brightspace.nyu.edu/d2l/le/1/ps6\r\n"
    "END:VEVENT\r\n"
    "BEGIN:VEVENT\r\n"
    "UID:quiz@brightspace\r\n"
    "SUMMARY:Quiz 3\r\n"
    "DTSTART;TZID=America/New_York:20261210T100000\r\n"
    "END:VEVENT\r\n"
    "BEGIN:VEVENT\r\n"
    "UID:final@brightspace\r\n"
    "SUMMARY:Final exam week\r\n"
    "DTSTART;VALUE=DATE:20261215\r\n"
    "END:VEVENT\r\n"
    "BEGIN:VEVENT\r\n"
    "UID:old@brightspace\r\n"
    "SUMMARY:Problem Set 1 - Due\r\n"
    "DTSTART:20260910T035900Z\r\n"
    "END:VEVENT\r\n"
    "END:VCALENDAR\r\n"
)


def mail(id: str, sender: str = "Prof. Chen <chen@nyu.edu>", subject: str = "Office hours moved", labels=("INBOX", "CATEGORY_PERSONAL")):
    return {"id": id, "sender": sender, "subject": subject, "text": "Thursday 3-5pm instead.", "labels": list(labels)}


class Calendar(unittest.TestCase):
    def test_reads_events_with_folded_lines_escapes_and_each_kind_of_date(self) -> None:
        events = {event["uid"]: event for event in parse_calendar(FEED)}
        ps6 = events["ps6@brightspace"]
        self.assertEqual(ps6["title"], "Problem Set 6 - Due")
        self.assertEqual(ps6["course"], "MATH-UA 140 Linear Algebra")
        self.assertEqual(ps6["details"], "Submit sections 4.1, 4.2\nShow your working.")
        self.assertEqual(ps6["starts"], dt.datetime(2026, 12, 19, 4, 59, tzinfo=UTC))
        self.assertEqual(events["quiz@brightspace"]["starts"], dt.datetime(2026, 12, 10, 15, 0, tzinfo=UTC))
        self.assertEqual(events["final@brightspace"]["starts"].date(), dt.date(2026, 12, 15))
        self.assertEqual(len(events), 4)

    def test_first_look_posts_nothing(self) -> None:
        notes, seen = calendar_notes(parse_calendar(FEED), None, NOW)
        self.assertEqual(notes, [])
        self.assertEqual(len(seen), 4)

    def test_posts_new_upcoming_events_but_never_past_ones(self) -> None:
        notes, _ = calendar_notes(parse_calendar(FEED), {}, NOW)
        titles = [note.title for note in notes]
        self.assertEqual(titles, ["Problem Set 6 - Due", "Quiz 3", "Final exam week"])
        self.assertTrue(all(note.source == "brightspace" for note in notes))
        self.assertIn("New on Brightspace: Problem Set 6 - Due", notes[0].text)
        self.assertIn("MATH-UA 140", notes[0].text)
        self.assertIn("https://brightspace.nyu.edu/d2l/le/1/ps6", notes[0].text)

    def test_posts_a_changed_date_with_what_it_was_and_nothing_unchanged(self) -> None:
        _, seen = calendar_notes(parse_calendar(FEED), None, NOW)
        moved = FEED.replace("DTSTART:20261219T045900Z", "DTSTART:20261222T045900Z").replace("DTEND:20261219T045900Z", "DTEND:20261222T045900Z")
        notes, _ = calendar_notes(parse_calendar(moved), seen, NOW)
        self.assertEqual(len(notes), 1)
        self.assertIn("Changed on Brightspace: Problem Set 6 - Due is now", notes[0].text)
        self.assertIn("(was Problem Set 6 - Due,", notes[0].text)
        self.assertEqual(calendar_notes(parse_calendar(FEED), seen, NOW)[0], [])


class Mail(unittest.TestCase):
    def test_first_look_posts_nothing(self) -> None:
        self.assertEqual(mail_notes([mail("a")], None)[0], [])

    def test_posts_only_new_mail_oldest_first(self) -> None:
        _, seen = mail_notes([mail("a")], None)
        newest_first = [mail("c", subject="Grades posted"), mail("b", subject="Midterm room"), mail("a")]
        notes, seen = mail_notes(newest_first, seen)
        self.assertEqual([note.title for note in notes], ["Midterm room", "Grades posted"])
        self.assertEqual(notes[0].source, "gmail")
        self.assertEqual(mail_notes(newest_first, seen)[0], [])

    def test_a_repeat_of_the_same_notice_is_not_posted_again(self) -> None:
        _, seen = mail_notes([mail("a", sender="Anthropic", subject="Your key expires in 7 days")], None)
        notes, seen = mail_notes([mail("b", sender="Anthropic", subject="Your key expires in 7 days"), mail("a", sender="Anthropic", subject="Your key expires in 7 days")], seen)
        self.assertEqual(notes, [])
        notes, _ = mail_notes([mail("d", subject="Same"), mail("c", subject="Same")], seen)
        self.assertEqual(len(notes), 1)

    def test_bulk_mail_and_bots_never_reach_the_gatekeeper(self) -> None:
        notes, _ = mail_notes(
            [mail("a", labels=("INBOX", "CATEGORY_PROMOTIONS")), mail("b", sender='"cursor[bot]" <x@github.com>'), mail("c", labels=("INBOX", "CATEGORY_FORUMS")), mail("d", subject="Kept")],
            {},
        )
        self.assertEqual([note.title for note in notes], ["Kept"])


class Seen(unittest.TestCase):
    def test_remembers_each_watchers_last_look_across_a_restart(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "inbox.db"
            store = Inbox(path)
            self.assertIsNone(store.seen("gmail"))
            store.saw("gmail", {})
            self.assertEqual(store.seen("gmail"), {})
            store.saw("brightspace", {"ps6": "x"})
            store.close()
            store = Inbox(path)
            self.assertEqual(store.seen("gmail"), {})
            self.assertEqual(store.seen("brightspace"), {"ps6": "x"})
            store.saw("brightspace", {"quiz": "y"})
            self.assertEqual(store.seen("brightspace"), {"quiz": "y"})
            store.close()


class Watchers(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        reader.open_inbox(None)

    async def test_new_mail_lands_in_the_inbox_once(self) -> None:
        inbox = [mail("a")]

        async def fetch(*_args, **_kwargs):
            return list(inbox)

        with mock.patch.object(watch, "fetch_mail", fetch):
            self.assertEqual(await watch.check_mail(), 0)
            inbox.insert(0, mail("b", subject="Exam moved to Friday"))
            self.assertEqual(await watch.check_mail(), 1)
            self.assertEqual(await watch.check_mail(), 0)
        notes = reader.inbox.open()
        self.assertEqual([(n["source"], n["title"], n["outside"]) for n in notes], [("gmail", "Exam moved to Friday", True)])

    async def test_new_brightspace_events_land_in_the_inbox_once(self) -> None:
        feed = [e for e in parse_calendar(FEED) if e["uid"] != "quiz@brightspace"]

        async def fetch(_url):
            return list(feed)

        with mock.patch.object(watch, "fetch_calendar", fetch):
            self.assertEqual(await watch.check_brightspace(), 0)
            feed.append(next(e for e in parse_calendar(FEED) if e["uid"] == "quiz@brightspace"))
            self.assertEqual(await watch.check_brightspace(), 1)
            self.assertEqual(await watch.check_brightspace(), 0)
        self.assertEqual([n["title"] for n in reader.inbox.open()], ["Quiz 3"])


if __name__ == "__main__":
    unittest.main()
