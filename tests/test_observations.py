import unittest

from mq.observations import TriggerLog, trigger_indices


class Observations(unittest.TestCase):
    def test_first_and_last_steps_map_to_decision_indices(self):
        trace = TriggerLog(4)
        for step, hit in enumerate([True, False, False, True]):
            self.assertIsNone(trace.observe(step, hit))
        self.assertEqual(trace.snapshot(), "1001")
        self.assertEqual(trigger_indices(trace.snapshot(), 4), (1, 4))
        self.assertEqual(trigger_indices("0000", 4), ())

    def test_bad_observations_never_turn_into_absence(self):
        for value in (None, 0, 1, "yes", {"arbitrary": "extra data"}):
            trace = TriggerLog(2)
            trace.observe(0, value)
            trace.observe(1, False)
            self.assertIsNone(trace.snapshot())
            self.assertFalse(trace._bits)

    def test_gaps_duplicates_bad_lengths_and_corruption(self):
        for times in ([0], [0, 2], [0, 0, 1], [0, 1, 2], [False, 1]):
            trace = TriggerLog(2)
            for step in times:
                trace.observe(step, False)
            self.assertIsNone(trace.snapshot())
        for value in (None, "01", "00x", [False]*3):
            with self.assertRaises(ValueError):
                trigger_indices(value, 3)
        with self.assertRaises(ValueError):
            TriggerLog(0)
