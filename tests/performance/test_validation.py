"""Cross-reader regressions from the independent synthetic stream review."""

import json
import unittest

from performance.metal import summarize
from performance.startup import startup_evidence
from test_metal import stream, window
from test_startup import without_configuration


class ValidationTests(unittest.TestCase):
    def reject(self, data, pid=120):
        for reader in (summarize, startup_evidence):
            with self.subTest(reader=reader.__name__), self.assertRaises(ValueError):
                reader(data, pid)

    def test_pid_must_be_positive_integer_even_for_equal_values(self):
        for requested, recorded in ((0, 0), (-1, -1), (True, 1), (120.0, 120),
                                    (120, 120.0), (1, True), ("120", "120"), (None, None)):
            row = window()
            row["PID"] = recorded
            with self.subTest(pid=requested, record=recorded):
                self.reject(stream(row), requested)

    def test_preconfiguration_identity_must_match(self):
        for key, value in (("PID", 121), ("Process", "other"), ("Process", ""),
                           ("Process", " "), ("Process", 1), ("Process", None)):
            row = without_configuration(window())
            row[key] = value
            with self.subTest(key=key, value=value):
                self.reject(stream(row, window(1)))
        row = without_configuration(window())
        del row["Process"]
        self.reject(stream(row, window(1)))

    def test_blank_layer_name_is_not_usable(self):
        for name in ("", "   "):
            row = window()
            row["Layers"][0]["Configuration"]["Name"] = name
            self.reject(stream(row))

    def test_reject_duplicate_keys_at_every_depth(self):
        source = json.dumps(window())
        for name, value in (("PID", 121), ("PID", 120), ("Process", "other"),
                            ("Name", "other"), ("Total (ms)", 1000), ("Count", 60)):
            with self.subTest(field=name, value=value):
                key = json.dumps(name) + ":"
                self.assertEqual(source.count(key), 1)
                duplicate = source.replace(key, key + json.dumps(value) + ", " + key)
                self.assertNotEqual(duplicate, source)
                self.reject(duplicate)

    def test_bad_middle_window_is_never_joined_into_an_average(self):
        for field, value in (("Max (ms)", 1001), ("Total (ms)", float("nan")),
                             ("Total (ms)", 5e-324), ("Count", True)):
            middle = window(1)
            middle["Layers"][0]["Performance Stats"]["Frame-On-Glass Interval Stats"][field] = value
            data = stream(window(), middle, window(2))
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    summarize(data, 120)
                report = startup_evidence(data, 120)
                self.assertEqual((report["valid_windows"], report["invalid_windows"]), (2, 1))
                self.assertNotIn("fps", json.dumps(report))
