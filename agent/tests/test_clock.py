"""Offline tests for the agent's clock: relative dates must follow the user's local day, not UTC.

Run: python3 -m unittest discover -s tests -t .
"""

import os
import time
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest import mock

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage, HumanMessage
    from langgraph.checkpoint.memory import InMemorySaver

    from charm_agent import service
    from tests.fakes import fake_model
    from charm_agent.service import tools
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error

from charm_agent.providers import clock  # Outside the guard: a missing clock is a failure, not a skip.

# 10:10 PM on Saturday December 5 in New York. In UTC it is already 3:10 AM on Sunday December 6.
EVENING = datetime(2026, 12, 6, 3, 10, tzinfo=timezone.utc)


@contextmanager
def machine_in(zone, pinned=None):
    """Run as if the machine's timezone were `zone`, with the eval clock pinned or left alone."""
    with mock.patch.dict(os.environ, {"TZ": zone}):
        os.environ.pop("CHARM_AGENT_NOW", None)
        if pinned:
            os.environ["CHARM_AGENT_NOW"] = pinned
        time.tzset()
        try:
            yield
        finally:
            pass
    time.tzset()


class ClockTool(unittest.TestCase):
    def test_it_reports_the_users_offset_not_utc(self):
        with machine_in("America/New_York"):
            told = datetime.fromisoformat(tools.current_time().split()[0])
        self.assertIn(told.utcoffset(), (timedelta(hours=-5), timedelta(hours=-4)))

    def test_an_evening_that_is_already_tomorrow_in_utc_is_still_today(self):
        with machine_in("America/New_York"), mock.patch.object(clock, "_utc_now", lambda: EVENING):
            self.assertEqual(tools.current_time(), "2026-12-05T22:10:00-05:00 Saturday, America/New_York")

    def test_a_morning_that_is_still_yesterday_in_utc_is_already_today(self):
        with machine_in("Asia/Tokyo"), mock.patch.object(clock, "_utc_now", lambda: datetime(2026, 12, 5, 23, 30, tzinfo=timezone.utc)):
            self.assertEqual(tools.current_time(), "2026-12-06T08:30:00+09:00 Sunday, Asia/Tokyo")

    def test_the_eval_clock_wins_and_keeps_its_own_offset(self):
        with machine_in("Asia/Tokyo", pinned="2026-12-07T10:00-05:00"), mock.patch.object(clock, "_utc_now", lambda: EVENING):
            self.assertEqual(tools.current_time(), "2026-12-07T10:00:00-05:00 Monday")

    def test_an_eval_clock_with_no_offset_is_local_time(self):
        with machine_in("America/New_York", pinned="2026-12-07T10:00"):
            self.assertEqual(tools.current_time(), "2026-12-07T10:00:00-05:00 Monday")

    def test_a_machine_with_an_unknown_zone_name_still_gives_the_offset(self):
        with machine_in("EST5EDT"), mock.patch.object(clock, "_utc_now", lambda: EVENING):
            with mock.patch.object(clock, "_zone_name", lambda: ""):
                self.assertEqual(tools.current_time(), "2026-12-05T22:10:00-05:00 Saturday")


class TimeLine(unittest.TestCase):
    """Every user message reaches the model with the user's local date and time in front."""

    def stamped(self, message, state_before=()):
        update = clock.StampTurns().before_agent({"messages": [*state_before, message]}, None)
        return update and update["messages"][0]

    def test_the_line_gives_the_local_day(self):
        with machine_in("America/New_York"), mock.patch.object(clock, "_utc_now", lambda: EVENING):
            message = self.stamped(HumanMessage("Remind me tomorrow at 9am to call the dentist.", id="m1"))
        self.assertEqual(message.content, "[Sat Dec 5, 2026, 10:10 PM ET]\nRemind me tomorrow at 9am to call the dentist.")
        self.assertEqual(message.id, "m1")  # Same id: the message is replaced, not doubled.

    def test_a_message_an_eval_already_timed_is_left_alone(self):
        with machine_in("America/New_York"), mock.patch.object(clock, "_utc_now", lambda: EVENING):
            self.assertIsNone(self.stamped(HumanMessage("[Mon Dec 7, 2026, 10:00 AM ET]\nWhat is on today?", id="m1")))

    def test_only_a_new_user_message_gets_a_line(self):
        self.assertIsNone(self.stamped(AIMessage("Done.", id="a1"), [HumanMessage("hi", id="m1")]))
        self.assertIsNone(clock.StampTurns().before_agent({"messages": []}, None))

    def test_a_message_with_a_picture_gets_the_line_as_its_first_part(self):
        picture = {"type": "image", "base64": "AAAA", "mime_type": "image/png"}
        with machine_in("America/New_York"), mock.patch.object(clock, "_utc_now", lambda: EVENING):
            message = self.stamped(HumanMessage([{"type": "text", "text": "When is this?"}, picture], id="m1"))
        self.assertEqual(message.content[0], {"type": "text", "text": "[Sat Dec 5, 2026, 10:10 PM ET]"})
        self.assertEqual(message.content[2], picture)

    def test_the_model_reads_one_line_per_turn_each_with_its_own_time(self):
        seen = []

        class Model(GenericFakeChatModel):
            def _generate(self, messages, *args, **kwargs):
                seen.append([m.content for m in messages if isinstance(m, HumanMessage)])
                return super()._generate(messages, *args, **kwargs)

        agent = create_agent(
            Model(messages=iter([AIMessage("ok"), AIMessage("ok")])),
            middleware=[clock.StampTurns()],
            checkpointer=InMemorySaver(),
        )
        thread = {"configurable": {"thread_id": "t1"}}
        with machine_in("America/New_York"):
            with mock.patch.object(clock, "_utc_now", lambda: EVENING):
                agent.invoke({"messages": [{"role": "user", "content": "first"}]}, thread)
            with mock.patch.object(clock, "_utc_now", lambda: EVENING + timedelta(hours=2)):
                agent.invoke({"messages": [{"role": "user", "content": "second"}]}, thread)
        self.assertEqual(seen[0], ["[Sat Dec 5, 2026, 10:10 PM ET]\nfirst"])
        self.assertEqual(seen[1], ["[Sat Dec 5, 2026, 10:10 PM ET]\nfirst", "[Sun Dec 6, 2026, 12:10 AM ET]\nsecond"])


class AgentWiring(unittest.TestCase):
    def test_the_agent_is_built_with_the_time_line_and_told_how_to_read_it(self):
        built = {}
        with (
            mock.patch.object(service, "create_deep_agent", lambda **kwargs: built.update(kwargs)),
            mock.patch.object(service, "build_model", fake_model),
            mock.patch.object(service, "gmail_available", lambda: False),
        ):
            service.build_agent([])
        self.assertTrue(any(isinstance(m, clock.StampTurns) for m in built["middleware"]))
        self.assertIn("never UTC", built["system_prompt"])


if __name__ == "__main__":
    unittest.main()
