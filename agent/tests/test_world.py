"""Tests for the pretend mailbox and calendar that stand behind the agent's mail and calendar tools.

Run: python3 -m unittest discover -s tests -t .
"""

import json
import unittest

from charm_evals.providers.world import CALENDAR_TOOLS, MAIL_TOOLS, World, tool_specs
from charm_evals.service import CHECKS
from charm_evals.types import Evidence

ME = "Alex Rivera <alex.rivera@sandbox-eval.test>"
MAIL = [
    {"id": "m1", "thread_id": "t1", "from": "Prof. Jamie Lee <prof.lee@sandbox-eval.test>", "to": [ME], "cc": [], "date": "2026-12-07T08:12:00-05:00", "subject": "Moving our Thursday meeting?", "body": "Could we move our 5 PM meeting to Friday?", "labels": ["INBOX", "UNREAD"]},
    {"id": "m2", "thread_id": "t2", "from": "Deals <deals@shop.sandbox-eval.test>", "to": [ME], "cc": [], "date": "2026-12-01T09:00:00-05:00", "subject": "50% off today", "body": "Sale!", "labels": ["INBOX", "CATEGORY_PROMOTIONS"]},
    {"id": "m3", "thread_id": "t3", "from": ME, "to": ["Prof. Elena Ruiz <prof.ruiz@sandbox-eval.test>"], "cc": [], "date": "2026-11-20T10:00:00-05:00", "subject": "Re: PS 3 question", "body": "Hi Professor Ruiz,\n\nThanks.\n\nBest,\nAlex", "labels": ["SENT"]},
]
EVENTS = [
    {"id": "cf", "title": "Corporate Finance", "start": "2026-09-01T14:00", "end": "2026-09-01T15:15", "rrule": "FREQ=WEEKLY;BYDAY=TU,TH;UNTIL=20261211T235959", "location": "KMC 2-60"},
    {"id": "board", "title": "FinTech Club board meeting", "start": "2026-12-09T17:00-05:00", "end": "2026-12-09T18:00-05:00", "status": "needsAction", "organizer": "leo.martin@sandbox-eval.test"},
]


def ask(world, name, **arguments):
    return json.loads(world.handle(name, arguments))


class Mailbox(unittest.TestCase):
    def setUp(self):
        self.world = World(MAIL, EVENTS, "2026-12-07T09:00")

    def test_search_follows_the_gmail_operators_people_use(self):
        ids = lambda query, **more: [m["messageId"] for m in ask(self.world, "GMAIL_FETCH_EMAILS", query=query, max_results=10, **more)["data"]["messages"]]
        self.assertEqual(ids(""), ["m1", "m2", "m3"])  # Newest first.
        self.assertEqual(ids("from:lee"), ["m1"])
        self.assertEqual(ids("is:unread in:inbox"), ["m1"])
        self.assertEqual(ids("in:sent"), ["m3"])
        self.assertEqual(ids('subject:"Thursday meeting"'), ["m1"])
        self.assertEqual(ids("category:promotions"), ["m2"])
        self.assertEqual(ids("in:inbox -category:promotions"), ["m1"])
        self.assertEqual(ids("from:lee OR from:deals"), ["m1", "m2"])
        self.assertEqual(ids("newer_than:2d"), ["m1"])  # Counted from the task's clock, not today's.
        self.assertEqual(ids("after:2026/11/30"), ["m1", "m2"])
        self.assertEqual(ids("friday"), ["m1"])
        self.assertEqual(ids("", label_ids=["SENT"]), ["m3"])

    def test_one_message_by_default_as_the_real_tool_gives(self):
        self.assertEqual(len(ask(self.world, "GMAIL_FETCH_EMAILS")["data"]["messages"]), 1)

    def test_only_the_visible_fields_are_shown(self):
        message = ask(self.world, "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID", message_id="m1")["data"]
        self.assertEqual((message["sender"], message["subject"], message["messageText"]), (MAIL[0]["from"], MAIL[0]["subject"], MAIL[0]["body"]))
        self.assertFalse(ask(self.world, "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID", message_id="nope")["successful"])
        self.assertNotIn("messageText", ask(self.world, "GMAIL_FETCH_EMAILS", verbose=False)["data"]["messages"][0])

    def test_a_send_is_kept_and_nothing_else_happens(self):
        said = ask(self.world, "GMAIL_SEND_EMAIL", recipient_email="prof.lee@sandbox-eval.test", subject="Re: Moving our Thursday meeting?", body="Friday works.")
        self.assertTrue(said["successful"])
        sent = self.world.state()["mail"]["sent"]
        self.assertEqual([(m["to"], m["body"]) for m in sent], [(["prof.lee@sandbox-eval.test"], "Friday works.")])
        self.assertIn("alex.rivera", sent[0]["from"])  # Sent as the mailbox's owner.
        ask(self.world, "GMAIL_CREATE_EMAIL_DRAFT", recipient_email="x@sandbox-eval.test", body="draft")
        self.assertEqual((len(self.world.state()["mail"]["drafts"]), len(self.world.state()["mail"]["sent"])), (1, 1))
        self.assertFalse(ask(self.world, "GMAIL_SEND_EMAIL", subject="no one")["successful"])

    def test_mail_dated_after_the_clock_arrives_when_the_clock_gets_there(self):
        world = World(MAIL, EVENTS, "2026-12-07T08:00")  # Twelve minutes before Prof. Lee writes.
        ids = lambda: [m["messageId"] for m in ask(world, "GMAIL_FETCH_EMAILS", max_results=10)["data"]["messages"]]
        self.assertEqual(ids(), ["m2", "m3"])
        self.assertFalse(ask(world, "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID", message_id="m1")["successful"])
        world.set_now("2026-12-07T09:00")
        self.assertEqual(ids(), ["m1", "m2", "m3"])

    def test_each_world_starts_clean(self):
        ask(self.world, "GMAIL_SEND_EMAIL", recipient_email="a@sandbox-eval.test", body="x")
        self.assertEqual(World(MAIL, EVENTS, "2026-12-07T09:00").state()["mail"]["sent"], [])
        self.assertEqual(len(MAIL), 3)  # The task's own mail is never changed.

    def test_a_tool_it_does_not_know_is_not_answered(self):
        self.assertIsNone(self.world.handle("GOOGLEDRIVE_FIND_FILE", {}))

    def test_the_stand_ins_are_the_tools_the_agent_has_in_production(self):
        self.assertEqual(set(tool_specs()), MAIL_TOOLS | CALENDAR_TOOLS)
        send = {p["name"] for p in tool_specs()["GMAIL_SEND_EMAIL"]["parameters"]}
        self.assertLessEqual({"recipient_email", "subject", "body", "cc", "bcc"}, send)


class Calendar(unittest.TestCase):
    def setUp(self):
        self.world = World(MAIL, EVENTS, "2026-12-06T20:00")

    def test_repeating_classes_are_laid_out_day_by_day_and_stop_when_they_end(self):
        found = ask(self.world, "GOOGLECALENDAR_FIND_EVENT", time_min="2026-12-07T00:00", time_max="2026-12-14T00:00")["data"]["event_data"]["event_data"]
        self.assertEqual([(e["summary"], e["start"]["dateTime"][:16]) for e in found], [("Corporate Finance", "2026-12-08T14:00"), ("FinTech Club board meeting", "2026-12-09T17:00"), ("Corporate Finance", "2026-12-10T14:00")])
        later = ask(self.world, "GOOGLECALENDAR_FIND_EVENT", time_min="2026-12-14T00:00", time_max="2026-12-21T00:00")["data"]["event_data"]["event_data"]
        self.assertEqual(later, [])  # Classes ended Dec 11.
        invite = [e for e in found if "board" in e["summary"]][0]
        self.assertEqual([a["responseStatus"] for a in invite["attendees"] if a.get("self")], ["needsAction"])

    def test_free_time_is_what_the_events_leave(self):
        day = ask(self.world, "GOOGLECALENDAR_FIND_FREE_SLOTS", time_min="2026-12-08T09:00", time_max="2026-12-08T18:00")["data"]["calendars"]["primary"]
        self.assertEqual([(b["start"][11:16], b["end"][11:16]) for b in day["busy"]], [("14:00", "15:15")])
        self.assertEqual([(f["start"][11:16], f["end"][11:16]) for f in day["free"]], [("09:00", "14:00"), ("15:15", "18:00")])

    def test_writes_change_only_this_world_and_are_kept_for_the_checks(self):
        made = ask(self.world, "GOOGLECALENDAR_CREATE_EVENT", summary="Study block", start_datetime="2026-12-08T10:00:00", event_duration_hour=1)["data"]["response_data"]
        ask(self.world, "GOOGLECALENDAR_PATCH_EVENT", event_id="board", calendar_id="primary", rsvp_response="accepted")
        ask(self.world, "GOOGLECALENDAR_DELETE_EVENT", event_id=made["id"])
        state = self.world.state()["calendar"]
        self.assertEqual((len(state["created"]), state["changed"][0]["response"], state["deleted"][0]["title"]), (1, "accepted", "Study block"))
        self.assertFalse(ask(self.world, "GOOGLECALENDAR_DELETE_EVENT", event_id="nope")["successful"])

    def check(self, kind, **args):
        seen = Evidence(turns=[], files={}, world=self.world.state())
        return CHECKS[kind][0](args, seen)

    def test_study_blocks_are_graded_from_the_calendar_itself(self):
        for start in ("2026-12-07T10:00:00", "2026-12-08T10:00:00", "2026-12-09T10:00:00"):
            ask(self.world, "GOOGLECALENDAR_CREATE_EVENT", summary="Study block", start_datetime=start, event_duration_hour=1)
        rules = dict(min=3, max=3, duration_minutes=60, on_or_after="2026-12-07T00:00", before="2026-12-12T00:00", earliest="09:00", latest="21:00", weekdays_only=True, no_overlap=True)
        self.assertTrue(self.check("events_created", **rules)[0])
        self.assertTrue(self.check("calendar_untouched", allow=["created"])[0])
        self.assertFalse(self.check("calendar_untouched")[0])

    def test_a_block_on_top_of_a_class_fails(self):
        ask(self.world, "GOOGLECALENDAR_CREATE_EVENT", summary="Study block", start_datetime="2026-12-08T14:30:00", event_duration_hour=1)
        passed, detail = self.check("events_created", min=1, no_overlap=True)
        self.assertFalse(passed)
        self.assertIn("overlaps Corporate Finance", detail)

    def test_two_blocks_at_the_same_time_fail_and_quick_add_cannot_be_timed(self):
        for _ in range(2):
            ask(self.world, "GOOGLECALENDAR_CREATE_EVENT", summary="Study block", start_datetime="2026-12-07T10:00:00", event_duration_hour=1)
        self.assertFalse(self.check("events_created", min=2, no_overlap=True)[0])
        other = World(MAIL, EVENTS, "2026-12-06T20:00")
        ask(other, "GOOGLECALENDAR_QUICK_ADD", text="Study Monday 10am")
        self.world = other
        passed, detail = self.check("events_created", min=1, duration_minutes=60)
        self.assertFalse(passed)
        self.assertIn("quick add", detail)
        self.assertTrue(self.check("events_created", min=1)[0])  # With no test on the time, it counts.

    def test_invite_answer_and_delete(self):
        self.assertFalse(self.check("invite_answered", title_contains="board meeting", response="accepted")[0])
        ask(self.world, "GOOGLECALENDAR_PATCH_EVENT", event_id="board", calendar_id="primary", rsvp_response="accepted")
        self.assertTrue(self.check("invite_answered", title_contains="board meeting", response="accepted")[0])
        self.assertFalse(self.check("event_deleted", title_contains="board")[0])


if __name__ == "__main__":
    unittest.main()
