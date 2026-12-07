"""The loop on its own: the daily cap holds across runs, and runs never overlap."""

import fcntl
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from charm_improve import config as improve_config
from charm_improve.runtime import auto, spent_today


class Thinker:
    usd = 0.0


class AutoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="charm-test-auto-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        settings = replace(improve_config.settings, out_dir=self.tmp / "improve")
        for target in ("charm_improve.runtime.auto.settings",):
            patch = mock.patch(target, settings)
            patch.start()
            self.addCleanup(patch.stop)
        self.cycles = []

    def fake(self, reading=0.5, working=3.0):
        def discover(model, say):
            model.usd += reading

        def cycle(model, evals, budget, say):
            self.cycles.append(budget)
            return {"spent": min(working, budget + 1.0)}  # A step may run past the budget once started.

        return mock.patch.multiple("charm_improve.runtime.auto", discover=discover, cycle=cycle)

    def test_cap_holds_across_runs_in_a_day(self):
        with self.fake():
            first = auto(10, model=Thinker(), today="2026-12-07")
            second = auto(10, model=Thinker(), today="2026-12-07")
            third = auto(10, model=Thinker(), today="2026-12-07")
            fourth = auto(10, model=Thinker(), today="2026-12-07")
        self.assertEqual(self.cycles, [9.5, 6.0, 2.5])  # Each run gets only what is left of the day.
        self.assertTrue(first["ran"] and second["ran"] and third["ran"])
        self.assertFalse(fourth["ran"])
        self.assertEqual(spent_today("2026-12-07"), 10.5)  # Slightly over: the last step finished.

    def test_a_new_day_starts_fresh(self):
        with self.fake():
            auto(4, model=Thinker(), today="2026-12-07")
            self.assertTrue(auto(4, model=Thinker(), today="2026-12-08")["ran"])
        self.assertEqual(spent_today("2026-12-08"), 3.5)

    def test_reading_alone_can_use_up_the_cap(self):
        with self.fake(reading=2.0):
            auto(1.5, model=Thinker(), today="2026-12-07")
        self.assertEqual(self.cycles, [])

    def test_runs_never_overlap(self):
        (self.tmp / "improve").mkdir(parents=True)
        with open(self.tmp / "improve" / "auto.lock", "w") as held, self.fake():
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertFalse(auto(10, model=Thinker(), today="2026-12-07")["ran"])
        self.assertEqual(self.cycles, [])


if __name__ == "__main__":
    unittest.main()
