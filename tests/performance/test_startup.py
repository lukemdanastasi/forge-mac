from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

from performance.metal import summarize
from performance.startup import main, startup_evidence
from test_metal import stream, window


def without_configuration(row):
    del row["Layers"][0]["Configuration"]
    return row


class StartupEvidenceTests(unittest.TestCase):
    @patch("performance.startup.listen")
    def test_command_distinguishes_display_absence_and_invalid_data(self, listen):
        zero = window(count=0)
        cases = [(stream(zero, window(1)), 0), (stream(zero), 1), ("private-value", 2)]
        for data, expected in cases:
            listen.return_value = data
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(main(["--pid", "120", "--seconds", "6"]), expected)
            listen.assert_called_with(120, 6)
            self.assertNotIn("private", out.getvalue() + err.getvalue())
            if expected == 2:
                self.assertEqual(out.getvalue(), "")
            else:
                self.assertEqual(json.loads(out.getvalue())["displayed"], expected == 0)

    def test_first_display_is_distinct_from_a_continuous_benchmark(self):
        data = stream(window(count=0), window(1))
        self.assertTrue(startup_evidence(data, 120)["displayed"])
        with self.assertRaises(ValueError):
            summarize(data, 120)

    def test_invalid_identity_or_changed_process_before_configuration(self):
        early = without_configuration(window())
        early["Process"] = "different"
        with self.assertRaises(ValueError):
            startup_evidence(stream(early, window(1)), 120)
        for field, value in [("Name", []), ("Start Mach Continuous Time", 0.5),
                             ("MTL Pixel Format", True)]:
            row = window()
            row["Layers"][0]["Configuration"][field] = value
            with self.assertRaises(ValueError):
                startup_evidence(stream(row), 120)

    def test_no_samples_do_not_claim_display(self):
        for data in ["", " \n\t"]:
            with self.subTest(data=data):
                self.assertEqual(startup_evidence(data, 120), {
                    "displayed": False,
                    "drawable_px": None,
                    "valid_windows": 0,
                    "unidentified_windows": 0,
                    "invalid_windows": 0,
                    "first_valid_interval_count": None,
                    "first_valid_duration_ms": None,
                })

    def test_leading_unidentified_and_invalid_windows_precede_display(self):
        early = without_configuration(window(count=20))
        zero = window(1, count=0)
        result = startup_evidence(stream(early, early, zero, window(2)), 120)
        self.assertEqual(result, {
            "displayed": True,
            "drawable_px": [5120, 2880],
            "valid_windows": 1,
            "unidentified_windows": 2,
            "invalid_windows": 1,
            "first_valid_interval_count": 60,
            "first_valid_duration_ms": 1000.0,
        })

    def test_invalid_stats_windows_never_earn_credit(self):
        variants = []
        variants.append(window(count=0))
        variants.append(window(ms=0))
        variants.append(window(ms=-1))
        variants.append(window(ms=float("nan")))

        missing_stats = window()
        del missing_stats["Layers"][0]["Performance Stats"]
        variants.append(missing_stats)

        missing_glass = window()
        del missing_glass["Layers"][0]["Performance Stats"]["Frame-On-Glass Interval Stats"]
        variants.append(missing_glass)

        missing_start = window()
        del missing_start["Layers"][0]["Performance Stats"]["Start MCT Seconds"]
        variants.append(missing_start)

        bad_presented = window()
        bad_presented["Layers"][0]["Performance Stats"]["Presented Frame Stats"]["Frame Count"] = 10
        variants.append(bad_presented)

        bad_max = window()
        bad_max["Layers"][0]["Performance Stats"]["Frame-On-Glass Interval Stats"]["Max (ms)"] = 2000
        variants.append(bad_max)

        for index, row in enumerate(variants):
            with self.subTest(index=index):
                result = startup_evidence(stream(row), 120)
                self.assertFalse(result["displayed"])
                self.assertEqual(result["valid_windows"], 0)
                self.assertEqual(result["invalid_windows"], 1)
                self.assertEqual(result["unidentified_windows"], 0)
                self.assertIsNone(result["first_valid_interval_count"])
                self.assertIsNone(result["first_valid_duration_ms"])

    def test_separated_valid_windows_are_not_added_together(self):
        result = startup_evidence(
            stream(window(0, 60, 1000), window(1, 0, 1000), window(2, 30, 500)), 120)
        self.assertTrue(result["displayed"])
        self.assertEqual(result["valid_windows"], 2)
        self.assertEqual(result["invalid_windows"], 1)
        self.assertEqual(result["first_valid_interval_count"], 60)
        self.assertEqual(result["first_valid_duration_ms"], 1000)

    def test_leading_records_without_configuration_are_ignored(self):
        early = without_configuration(window(count=60))
        result = startup_evidence(stream(early, window(3)), 120)
        self.assertEqual(result["unidentified_windows"], 1)
        self.assertEqual(result["valid_windows"], 1)
        self.assertEqual(result["invalid_windows"], 0)
        self.assertEqual(result["first_valid_interval_count"], 60)
        self.assertEqual(result["first_valid_duration_ms"], 1000)

    def test_missing_configuration_after_start_is_invalid(self):
        missing = without_configuration(window(1))
        result = startup_evidence(stream(window(0), missing, window(2)), 120)
        self.assertTrue(result["displayed"])
        self.assertEqual(result["valid_windows"], 2)
        self.assertEqual(result["unidentified_windows"], 0)
        self.assertEqual(result["invalid_windows"], 1)

    def test_mixed_or_multiple_layers_are_rejected(self):
        mixed = window()
        extra = window()["Layers"][0]
        extra["Configuration"]["Name"] = "other"
        mixed["Layers"].append(extra)
        for data in [stream(mixed), stream(window(), mixed)]:
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    startup_evidence(data, 120)

    def test_bad_pids_are_rejected_anywhere(self):
        for bad in [0, -1, 120.0, "120", True, None]:
            with self.subTest(requested=bad):
                with self.assertRaises(ValueError):
                    startup_evidence(stream(window()), bad)

        wrong = window()
        wrong["PID"] = 3
        non_integral = window()
        non_integral["PID"] = 120.0
        text_pid = window()
        text_pid["PID"] = "120"
        boolean_pid = window()
        boolean_pid["PID"] = True
        no_pid = window()
        del no_pid["PID"]
        leading_wrong = without_configuration(window())
        leading_wrong["PID"] = 121
        for row in [wrong, non_integral, text_pid, boolean_pid, no_pid, leading_wrong]:
            with self.subTest(row=row):
                with self.assertRaises(ValueError):
                    startup_evidence(stream(row), 120)
        with self.assertRaises(ValueError):
            startup_evidence(stream(window(), wrong), 120)

    def test_malformed_json_is_rejected(self):
        for data in ["{", stream(window()) + " garbage", "[]", "null"]:
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    startup_evidence(data, 120)

    def test_changed_identity_is_rejected(self):
        changes = [
            ("Process", "other-process"),
            ("Name", "other-layer"),
            ("Start Mach Continuous Time", 2003),
            ("MTL Pixel Format", 81),
            ("Width (pixels)", 2560),
            ("Height (pixels)", 1440),
        ]
        for field, value in changes:
            with self.subTest(field=field):
                changed = window(1)
                if field == "Process":
                    changed["Process"] = value
                else:
                    changed["Layers"][0]["Configuration"][field] = value
                with self.assertRaises(ValueError):
                    startup_evidence(stream(window(), changed), 120)
                changed["Layers"][0].pop("Performance Stats", None)
                with self.assertRaises(ValueError):
                    startup_evidence(stream(window(), changed), 120)

    def test_malformed_dimensions_are_rejected(self):
        for field in ["Width (pixels)", "Height (pixels)"]:
            for value in [0, -1, 1.5, "5120", True, None, float("nan")]:
                with self.subTest(field=field, value=value):
                    row = window()
                    row["Layers"][0]["Configuration"][field] = value
                    with self.assertRaises(ValueError):
                        startup_evidence(stream(row), 120)
            missing = window()
            del missing["Layers"][0]["Configuration"][field]
            with self.subTest(field=field, missing=True):
                with self.assertRaises(ValueError):
                    startup_evidence(stream(missing), 120)

    def test_output_is_private_and_has_only_required_fields(self):
        result = startup_evidence(
            stream(without_configuration(window()), window(), window(1, 30, 500)), 120)
        self.assertEqual(set(result), {
            "displayed", "drawable_px", "valid_windows", "unidentified_windows",
            "invalid_windows", "first_valid_interval_count", "first_valid_duration_ms",
        })
        encoded = json.dumps(result, allow_nan=False)
        for private in ["private", "PID", "Process", "layer", "fps", "percentile", "playable"]:
            self.assertNotIn(private, encoded)
        self.assertIsInstance(result["displayed"], bool)
        self.assertIsInstance(result["drawable_px"], list)


if __name__ == "__main__":
    unittest.main()
