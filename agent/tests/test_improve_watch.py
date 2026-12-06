"""Tests for the loop as the Harness tab sees it: the snapshot, and a run narrated by stage."""

import unittest

from charm_improve.runtime import loop_state, watched

from tests.test_improve_cycle import Base, FakeEvals, ScriptedModel, a_change, an_issue, gate


class WatchedTest(Base):
    def run_watched(self, evals, model):
        events = []
        watched("cycle", events.append, model=model, evals=evals)
        return events

    def stages(self, events):
        """The stages in the order the run entered them."""
        seen = []
        for event in events:
            if not seen or seen[-1] != event["stage"]:
                seen.append(event["stage"])
        return seen

    def test_a_run_that_promotes_walks_every_stage_in_order(self):
        self.seed(an_issue())
        events = self.run_watched(FakeEvals(replays=[gate("promote", promoted=True)]), ScriptedModel([a_change()]))
        self.assertEqual(self.stages(events), ["reproduce", "propose", "replay", "promote"])
        self.assertTrue(any("I001: promoted" in e["text"] for e in events if e["stage"] == "promote"))

    def test_checking_a_draft_stays_in_propose(self):
        self.seed(an_issue())
        evals = FakeEvals(validation=[["'soul.md' is not a harness file"], []], replays=[gate("reject")] * 3)
        events = self.run_watched(evals, ScriptedModel([a_change(path="soul.md"), a_change()]))
        # Rejected attempts go back to propose; the run never reaches promote.
        self.assertEqual(self.stages(events)[:4], ["reproduce", "propose", "replay", "propose"])
        self.assertNotIn("promote", self.stages(events))

    def test_snapshot_carries_each_attempt_with_its_proposal_and_gate(self):
        self.seed(an_issue())
        self.run_watched(FakeEvals(replays=[gate("reject"), gate("held")]), ScriptedModel([a_change()]))
        issue = loop_state()["issues"][0]
        self.assertEqual(issue["status"], "held")
        self.assertEqual([a["decision"] for a in issue["attempts"]], ["reject", "held"])
        self.assertIn("## Cause", issue["attempts"][0]["proposal"])
        self.assertEqual(issue["attempts"][1]["gate"]["decision"], "held")
        self.assertEqual(loop_state()["versions"], [])


if __name__ == "__main__":
    unittest.main()
