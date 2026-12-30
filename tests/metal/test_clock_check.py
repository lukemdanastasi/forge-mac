import unittest
from unittest.mock import patch

import clock_check as clock
from performance.drawables import Interval


class ClockChecks(unittest.TestCase):
    def setUp(self):
        # Invented 24 MHz ticks. The middle interval is a 200 ms stall.
        base = 24000000
        self.ticks = [base, base + 400000, base + 5200000, base + 5600000]
        self.rows = [Interval(a, b, 1, 2) for a, b in zip(self.ticks, self.ticks[1:])]
        self.times = [n / base for n in self.ticks]

    def test_all_endpoints_including_long_interval(self):
        result = clock.verify(self.rows, [0, 0, 0.8] + self.times + [2], (125, 3))
        self.assertEqual(result["matched_intervals"], 3)
        self.assertEqual(result["initial_zeros"], 2)
        self.assertTrue(result["clean_calibration"])
        self.assertEqual(result["max_endpoint_difference_ticks"], 0)
        self.assertAlmostEqual(result["maximum_interval_ms"], 200)
        self.assertNotIn("ticks", set(result))

    def test_missed_callback_or_same_rate_different_clock_fails(self):
        for callbacks in ([], [0, 0], self.times[:-1], self.times[1:],
                          [n + 0.1 for n in self.times],
                          self.times[:1] + [self.times[1] + 0.01] + self.times[2:],
                          self.times + [float("nan")], self.times + [True], self.times + [0.25]):
            with self.assertRaises(ValueError):
                clock.verify(self.rows, callbacks, (125, 3))

    def test_unpresented_draws_fail_the_clean_check_without_shortening_the_pause(self):
        callbacks = self.times[:2] + [0, 0] + self.times[2:]
        result = clock.verify(self.rows, callbacks, (125, 3))
        self.assertFalse(result["clean_calibration"])
        self.assertEqual(result["later_zeros"], 2)
        self.assertEqual(result["matched_intervals"], 3)
        self.assertAlmostEqual(result["maximum_interval_ms"], 200)

    def test_bounds_and_invalid_pause(self):
        for difference in (1, 2):
            adjusted = self.times[:]
            adjusted[1] += difference / 24000000
            self.assertEqual(clock.verify(self.rows, adjusted, (125, 3))["max_endpoint_difference_ticks"], difference)
        with self.assertRaises(ValueError):
            clock.verify(self.rows, self.times, (1, 1))
        with patch.object(clock.subprocess, "Popen") as create:
            for pause in ("200", True, 10000):
                with self.assertRaises(ValueError):
                    clock.run(pause)
            create.assert_not_called()

    def test_different_clock_epochs_require_a_measured_offset(self):
        offset = 24000000 * 60
        rows = [Interval(e.start + offset, e.end + offset, 1, 2) for e in self.rows]
        with self.assertRaises(ValueError):
            clock.verify(rows, self.times, (125, 3))
        result = clock.verify(rows, self.times, (125, 3), offset)
        self.assertEqual(result["max_endpoint_difference_ticks"], 0)
        for bad in (offset + 3, -1, True, float("nan")):
            with self.assertRaises(ValueError):
                clock.verify(rows, self.times, (125, 3), bad)
