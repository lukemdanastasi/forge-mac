"""Synthetic checks only. No test window or real log access."""
import unittest
from pathlib import Path
from unittest.mock import patch

import player_display as p


class PlayerDisplayChecks(unittest.TestCase):
    def test_both_listeners_must_target_the_same_process(self):
        events = [p.drawables.Interval(n, n + 400000, 8, 2) for n in (1, 400001)]
        summary = {"drawable_px": [2560, 1440], "interval_count": 60,
                   "sample_duration_ms": 1000.0, "Name": "private"}
        with patch.object(p.metal, "capture", return_value=summary) as summary_reader, \
                patch.object(p.drawables, "listen", return_value=events) as frames, \
                patch.object(p.drawables, "timebase", return_value=(125, 3)):
            result = p.inspect(80)
            summary_reader.assert_called_once_with(80, 9)
            frames.assert_called_once_with(80, 8)
            self.assertTrue(result["fixture_only"])
            self.assertNotIn("private", str(result))
            self.assertEqual(result["metal_intervals"], 60)
            self.assertEqual(result["on_glass"]["interval_count"], 2)
            self.assertFalse(result["on_glass"]["scored"])
            summary["drawable_px"] = [640, 360]
            with self.assertRaises(ValueError):
                p.inspect(80)

    def test_bad_request_never_runs_wine(self):
        with patch.object(p.subprocess, "Popen") as proc:
            for path, mode in [(Path("relative"), "default"), (Path.cwd(), "unknown")]:
                with self.assertRaises(ValueError):
                    p.run(path, mode)
            proc.assert_not_called()
