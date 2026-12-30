"""Offline checks for the standalone runner. No Wine or display is opened."""
from io import StringIO
import argparse
import subprocess
import unittest
from unittest.mock import Mock, patch

import present


class PresentationResultTests(unittest.TestCase):
    def test_each_graphics_switch_round_trips(self):
        parser = argparse.ArgumentParser()
        for option in present.SWITCHES:
            parser.add_argument(option, action="store_true")
        self.assertEqual(present.enabled_switches(parser.parse_args([])), [])
        self.assertEqual(len(set(present.SWITCHES)), 6)
        for option in present.SWITCHES:
            self.assertEqual(present.enabled_switches(parser.parse_args([option])), [option])

    def test_memory_check_only_returns_verified_budget_labels(self):
        text = "DXGI memory queries passed. Local budget nonzero, non-local budget zero.\n"
        self.assertEqual(present.read_budgets(StringIO(text + "private\n")), ("nonzero", "zero"))
        for bad in ("", text[:-2], text.replace("nonzero", "private"), "private " + text):
            with self.assertRaisesRegex(present.FixtureFailure, "Missing validated") as error:
                present.read_budgets(StringIO(bad))
            self.assertNotIn("private", str(error.exception))

    @patch.object(present, "capture")
    def test_requires_success_and_the_requested_drawable(self, capture):
        for large, size in ((True, [2560, 1440]), (False, [640, 360])):
            child = Mock()
            child.wait.return_value = 0
            capture.return_value = {"drawable_px": size}
            self.assertIs(present.verify_display(child, 27, large), capture.return_value)
            capture.assert_called_with(27, 9)
            child.wait.assert_called_once_with(timeout=30)
            with self.assertRaisesRegex(present.FixtureFailure, "dimensions differ"):
                present.verify_display(child, 27, not large)

    @patch.object(present, "capture", side_effect=ValueError("private trace detail"))
    def test_missed_capture_still_checks_submission_and_exit(self, capture):
        for code, message in ((0, "No reliable"), (1, "shutdown failed")):
            child = Mock()
            child.wait.return_value = code
            with self.assertRaisesRegex(present.FixtureFailure, message) as error:
                present.verify_display(child, 28, True)
            self.assertNotIn("private", str(error.exception))
            child.wait.assert_called_once_with(timeout=30)

    @patch.object(present, "capture", return_value={"drawable_px": [2560, 1440]})
    def test_listener_cannot_mask_failure_or_hang(self, capture):
        child = Mock()
        child.wait.return_value = 1
        with self.assertRaisesRegex(present.FixtureFailure, "shutdown failed"):
            present.verify_display(child, 29, True)
        child.wait.side_effect = subprocess.TimeoutExpired("private command", 30)
        with self.assertRaisesRegex(present.FixtureFailure, "Timed out") as error:
            present.verify_display(child, 29, True)
        self.assertNotIn("private", str(error.exception))
