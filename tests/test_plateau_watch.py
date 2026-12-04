"""The plateau watcher must stop on five flat epochs in a row, and must end with the instance gone."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import plateau_watch


class PlateauTest(unittest.TestCase):
    def test_five_flat_epochs_in_a_row_is_a_plateau(self):
        self.assertTrue(
            plateau_watch.plateau([66.9, 67.0, 67.005, 67.01, 67.0, 67.01, 67.015])
        )

    def test_one_real_gain_in_the_window_resets_it(self):
        self.assertFalse(
            plateau_watch.plateau([66.9, 67.0, 67.005, 67.2, 67.0, 67.01, 67.015])
        )

    def test_drops_count_as_flat(self):
        self.assertTrue(plateau_watch.plateau([67.1, 67.0, 66.9, 66.9, 66.8, 66.7]))

    def test_needs_five_changes_so_six_epochs(self):
        self.assertFalse(plateau_watch.plateau([67.0, 67.0, 67.0, 67.0, 67.0]))
        self.assertTrue(plateau_watch.plateau([67.0] * 6))

    def test_exactly_the_threshold_counts_as_flat(self):
        self.assertTrue(
            plateau_watch.plateau(
                [67.00, 67.01, 67.02, 67.03, 67.04, 67.05], threshold=0.0100001
            )
        )

    def test_a_gain_just_over_the_threshold_is_not_flat(self):
        self.assertFalse(plateau_watch.plateau([67.0, 67.0, 67.0, 67.0, 67.0, 67.02]))


class WatchTest(unittest.TestCase):
    def watch(self, metric_history, *, alive_after_stop=False):
        events = []
        history = iter(metric_history)
        state = {"current": []}

        def read():
            try:
                state["current"] = next(history)
            except StopIteration:
                raise AssertionError(
                    "watcher kept polling after it should have stopped"
                ) from None
            return state["current"]

        alive = {"launcher": True, "instance": True}

        def terminate():
            events.append("terminate")
            alive["launcher"] = False
            alive["instance"] = alive_after_stop

        def destroy():
            events.append("destroy")
            alive["instance"] = False

        plateau_watch.watch(
            read,
            terminate=terminate,
            launcher_running=lambda: alive["launcher"],
            instance_exists=lambda: alive["instance"],
            destroy=destroy,
            pause=lambda seconds: None,
        )
        return events, alive

    def test_stops_the_launcher_once_the_plateau_appears(self):
        rising = [[1, 2, 3], [1, 2, 3, 4]]
        flat = [[1, 2, 3, 4, 4, 4, 4, 4, 4]]
        events, alive = self.watch(rising + flat)
        self.assertEqual(events, ["terminate"])
        self.assertFalse(alive["instance"])

    def test_destroys_the_instance_itself_if_the_launcher_left_it(self):
        events, alive = self.watch([[5] * 7], alive_after_stop=True)
        self.assertEqual(events, ["terminate", "destroy"])
        self.assertFalse(alive["instance"])


if __name__ == "__main__":
    unittest.main()
