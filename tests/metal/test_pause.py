import contextlib
import io
import unittest
from unittest.mock import patch

import pause


class PauseTests(unittest.TestCase):
    def run_probe(self, result, answer="800 12 3 216.6667\n", status=0):
        output = io.StringIO()
        with patch.object(pause, "PROBE") as probe, patch.object(pause.subprocess, "Popen") as create, \
                patch.object(pause.metal, "capture") as capture, contextlib.redirect_stdout(output):
            probe.resolve.return_value = probe
            probe.is_file.return_value = True
            child = create.return_value.__enter__.return_value
            child.pid, child.returncode = 120, status
            child.poll.return_value = status
            child.communicate.return_value = (answer, None)
            if isinstance(result, Exception):
                capture.side_effect = result
            else:
                capture.return_value = result
            code = pause.compare(200)
            capture.assert_called_once_with(120, 13, "ForgeProbe")
            self.assertEqual(create.call_args.args[0], [probe, "--pause-ms", "200"])
            child.terminate.assert_not_called()
        return code, output.getvalue()

    def test_same_maximum_over_different_coverage(self):
        code, message = self.run_probe({"maximum_interval_ms": 216.667, "sample_duration_ms": 9800})
        self.assertEqual(code, 0)
        self.assertIn("800 presentations", message)
        self.assertIn("Metal maximum 216.667 ms", message)

    def test_missing_different_or_discontinuous_measurements(self):
        for result in ({"maximum_interval_ms": 33.33, "sample_duration_ms": 5000},
                       {"maximum_interval_ms": None}, ValueError("private"),
                       pause.metal.ReportingDiscontinuity(0.5)):
            code, message = self.run_probe(result)
            self.assertEqual(code, 1)
            self.assertNotIn("private", message)
            self.assertIn("3 initial zero timestamps", message)
            self.assertIn("longest callback interval", message)
        self.assertIn("reporting gap of 500.000 ms", message)

    def test_reject_unreliable_fixture(self):
        for data in ("", "0 10 0 50", "100 10 0 nan", "100 0 0 50", "100 1 0 0",
                     "100 1 -1 50", "100 1 0 50 extra"):
            with self.assertRaises(ValueError):
                self.run_probe({}, answer=data)
        with self.assertRaises(ValueError):
            self.run_probe({}, status=3)
        self.assertEqual(pause.parse_callbacks("400 0 0 16.67", 0), (400, 0, 0, 16.67))

    def test_invalid_pauses_cannot_launch(self):
        with patch.object(pause.subprocess, "Popen") as create:
            for data in (None, False, 0.0, 100, -1, "1600"):
                with self.assertRaises(ValueError):
                    pause.compare(data)
            create.assert_not_called()
