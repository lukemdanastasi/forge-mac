import json
import tempfile
import unittest
from pathlib import Path

from performance.frame_pacing import ValidationError, load_document, build_report
from performance.metal import summarize
from test_frame_pacing import make_doc


def window(start=0, count=60, ms=1000):
    return {"PID": 120, "Process": "private-process", "Layers": [{
        "Configuration": {
            "Name": "private-layer", "Start Mach Continuous Time": 2002, "MTL Pixel Format": 80,
            "Width (pixels)": 5120, "Height (pixels)": 2880,
        },
        "Performance Stats": {
            "Start MCT Seconds": start, "End MCT Seconds": start + ms / 1000,
            "Presented Frame Stats": {"Frame Count": count},
            "Skipped Frame Stats": {"Frame Count": 1},
            "Frame-On-Glass Interval Stats": {"Count": count, "Total (ms)": ms},
        }
    }]}


def stream(*rows):
    return "\n".join(json.dumps(row, indent=2) for row in rows)


def with_max(row, value):
    row["Layers"][0]["Performance Stats"]["Frame-On-Glass Interval Stats"]["Max (ms)"] = value
    return row


class MetalTests(unittest.TestCase):
    def test_peak_window_is_opt_in_and_needs_complete_maxima(self):
        a, b = with_max(window(), 35), with_max(window(1), 60)
        self.assertNotIn("peak_window", summarize(stream(a, b), 120))
        result = summarize(stream(a, b), 120, include_peak_window=True)
        self.assertEqual(result["peak_window"], {"start": 1, "end": 2, "gpu_max_ms": None})
        partial = summarize(stream(window(), b), 120, include_peak_window=True)
        self.assertNotIn("peak_window", partial)

    def test_peak_thresholds_count_distinct_windows_and_preserve_missing_data(self):
        data = stream(with_max(window(), 49.999), with_max(window(1), 50),
                      with_max(window(2), 99.999), with_max(window(3), 100), window(4),
                      with_max(window(5, 1, 2500), 2500))
        report = summarize(data, 120)
        self.assertIsNone(report["maximum_interval_ms"])
        self.assertEqual(report["window_counts"], {
            "known_peak": 5, "peak_at_least_50_ms": 4, "peak_at_least_100_ms": 2,
            "about_one_second": 5, "below_55_fps": 0,
        })

    def test_approximate_one_second_bounds_and_strict_rate_threshold(self):
        rows = []
        t = 0
        for count, duration in [(55, 1000), (54, 1000), (50, 900), (49, 900), (61, 1100),
                                (60, 1100), (1, 899.999), (1, 1100.001), (110, 2000)]:
            rows.append(window(t, count, duration))
            t += duration / 1000
        result = summarize(stream(*rows), 120)["window_counts"]
        self.assertEqual(result["about_one_second"], 6)
        self.assertEqual(result["below_55_fps"], 3)
        self.assertEqual(result["known_peak"], 0)

    def test_gpu_uses_presented_counts_and_requires_complete_coverage(self):
        a, b = window(count=59), window(1, 40)
        def add_gpu(row, observations, total, peak):
            stats = row["Layers"][0]["Performance Stats"]["Presented Frame Stats"]
            stats["On-GPU Walltime Stats"] = {"Count": observations, "Total (ms)": total, "Max (ms)": peak}
        a["Layers"][0]["Performance Stats"]["Presented Frame Stats"]["Frame Count"] = 60
        add_gpu(a, 60, 300, 8)
        self.assertIsNone(summarize(stream(a, b), 120)["on_gpu_walltime"])
        add_gpu(b, 40, 400, 12)
        summary = summarize(stream(a, b), 120)
        self.assertEqual(summary["interval_count"], 99)
        self.assertEqual(summary["on_gpu_walltime"], {"observations": 100, "mean_ms": 7, "maximum_ms": 12})
        for invalid in [(40, 400, 9), (True, 1, 1), (41, 400, 12), (40, 0, 0), (40, 400, 401),
                        (40, None, 12), (40, 400, float("nan"))]:
            add_gpu(b, *invalid)
            self.assertIsNone(summarize(stream(a, b), 120)["on_gpu_walltime"])

    def test_wait_for_layer_configuration_without_using_earlier_stats(self):
        early = window(count=20)
        del early["Layers"][0]["Configuration"]
        for name in [None, "private-layer"]:
            result = summarize(stream(early, early, window(2), window(3)), 120, name)
            self.assertEqual(result["initial_windows_without_configuration"], 2)
            self.assertEqual(result["sample_duration_ms"], 2000)
            self.assertEqual(result["interval_count"], 120)
            self.assertEqual(result["skipped_frames_reported"], 2)
            self.assertEqual(result["average_fps"], 60)

    def test_reject_missing_configuration_after_start_or_for_whole_capture(self):
        missing = window(1)
        del missing["Layers"][0]["Configuration"]
        for data in [stream(missing), stream(window(), missing, window(2))]:
            with self.assertRaises(ValueError):
                summarize(data, 120)

    def test_weight_intervals_without_inventing_percentiles(self):
        result = summarize(stream(window(), window(1, 60, 2000)), 120)
        self.assertEqual(result["average_fps"], 40)
        self.assertEqual(result["skipped_frames_reported"], 2)
        self.assertEqual(result["drawable_px"], [5120, 2880])
        self.assertFalse(result["scored"])
        self.assertNotIn("private", json.dumps(result))
        self.assertNotIn("p99", json.dumps(result))

    def test_ambiguous_or_missing_layer(self):
        mixed = window()
        extra = window()["Layers"][0]
        extra["Configuration"]["Name"] = "other"
        mixed["Layers"].append(extra)
        with self.assertRaises(ValueError):
            summarize(stream(mixed), 120)
        with self.assertRaises(ValueError):
            summarize(stream(mixed), 120, "absent")
        self.assertEqual(summarize(stream(mixed), 120, "other")["interval_count"], 60)

    def test_reject_discontinuous_invalid_or_mixed_capture(self):
        changed = window(1)
        changed["Layers"][0]["Configuration"]["Width (pixels)"] = 2560
        wrong = window()
        wrong["PID"] = 3
        for data in ["", "{", stream(wrong), stream(window(), changed),
                     stream(window(), window()), stream(window(), window(2)),
                     stream(window(count=0)), stream(window(ms=float("nan")))]:
            with self.assertRaises(ValueError):
                summarize(data, 120)

    def test_exclude_mismatched_targets_and_unrepresentable_metrics(self):
        with self.assertRaises(ValidationError):
            build_report([make_doc([0, 12]), make_doc([0, 12], refresh_hz=75)])
        with self.assertRaises(ValidationError):
            build_report([make_doc([0, 1e-320])])

    def test_reject_invalid_encoding_and_redact_unknown_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private"
            path.write_bytes(b"\xff")
            with self.assertRaises(ValidationError):
                load_document(path)
        with self.assertRaises(ValidationError) as error:
            build_report([{**make_doc([0, 12]), "private": True}])
        self.assertNotIn("private", str(error.exception))

    def test_maximum_interval_requires_every_included_window(self):
        result = summarize(
            stream(with_max(window(0, 54, 900), 31), with_max(window(0.9, 66, 1100), 24.5)), 120)
        self.assertEqual(result["maximum_interval_ms"], 31)
        self.assertEqual(result["average_fps"], 60)

        missing_last = summarize(
            stream(with_max(window(0, 54, 900), 31), window(0.9, 66, 1100)), 120)
        self.assertIsNone(missing_last["maximum_interval_ms"])
        self.assertEqual(missing_last["slowest_window_fps"], 60)

        missing_first = summarize(
            stream(window(0, 54, 900), with_max(window(0.9, 66, 1100), 31)), 120)
        self.assertIsNone(missing_first["maximum_interval_ms"])

        no_maxima = summarize(stream(window(), window(1)), 120)
        self.assertIsNone(no_maxima["maximum_interval_ms"])

    def test_maximum_interval_ignores_early_and_filtered_windows(self):
        early = with_max(window(count=20), 900)
        del early["Layers"][0]["Configuration"]
        plain_early = window(count=20)
        del plain_early["Layers"][0]["Configuration"]
        result = summarize(
            stream(early, plain_early, with_max(window(2), 20), with_max(window(3), 30)), 120)
        self.assertEqual(result["initial_windows_without_configuration"], 2)
        self.assertEqual(result["maximum_interval_ms"], 30)

        mixed = with_max(window(0, 54, 900), 25)
        extra = window()["Layers"][0]
        extra["Configuration"]["Name"] = "other"
        extra["Performance Stats"]["Frame-On-Glass Interval Stats"]["Max (ms)"] = 10
        mixed["Layers"].append(extra)
        self.assertEqual(
            summarize(stream(mixed), 120, "private-layer")["maximum_interval_ms"], 25)

    def test_maximum_interval_rejects_invalid_or_inconsistent_values(self):
        for value in [None, True, "20", -1, 0, float("nan"), float("inf"), 10, 1000.01]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    summarize(stream(with_max(window(), value)), 120)
        with self.assertRaises(ValueError):
            summarize(stream(with_max(window(), 20), with_max(window(1), 10)), 120)

    def test_maximum_interval_tolerance_and_single_interval(self):
        average = 1000 / 60
        for value in [average - 1e-9, average, 1000, 1000 + 1e-9]:
            with self.subTest(value=value):
                result = summarize(stream(with_max(window(), value)), 120)
                self.assertEqual(result["maximum_interval_ms"], value)
        for value in [average - 0.01, 1000 + 0.01]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    summarize(stream(with_max(window(), value)), 120)
        single = summarize(stream(with_max(window(count=1), 1000)), 120)
        self.assertEqual(single["maximum_interval_ms"], 1000)
        for value in [999.99, 1000.01]:
            with self.subTest(single=value):
                with self.assertRaises(ValueError):
                    summarize(stream(with_max(window(count=1), value)), 120)

    def test_slowest_window_uses_only_reasonably_complete_windows(self):
        result = summarize(
            stream(window(0, 30, 500), window(0.5, 50, 1000), window(1.5, 120, 2000)), 120)
        self.assertEqual(result["slowest_window_fps"], 50)
        self.assertEqual(result["slowest_window_duration_ms"], 1000)
        self.assertEqual(result["sample_duration_ms"], 3500)
        self.assertEqual(result["average_fps"], 1000 * 200 / 3500)
        self.assertIsNone(result["maximum_interval_ms"])

        none = summarize(stream(window(0, 30, 500), window(0.5, 120, 2000)), 120)
        self.assertIsNone(none["slowest_window_fps"])
        self.assertIsNone(none["slowest_window_duration_ms"])

    def test_slowest_window_uses_measured_totals_and_unequal_durations(self):
        result = summarize(stream(window(0, 90, 900), window(0.9, 44, 1100)), 120)
        self.assertEqual(result["slowest_window_fps"], 40)
        self.assertEqual(result["slowest_window_duration_ms"], 1100)
        self.assertEqual(result["average_fps"], 1000 * 134 / 2000)

        excluded = window(0, 60, 1000)
        excluded["Layers"][0]["Performance Stats"]["Frame-On-Glass Interval Stats"]["Total (ms)"] = 800
        included = window(1, 60, 1000)
        included["Layers"][0]["Performance Stats"]["Frame-On-Glass Interval Stats"]["Total (ms)"] = 950
        measured = summarize(stream(excluded, included), 120)
        self.assertEqual(measured["slowest_window_fps"], 1000 * 60 / 950)
        self.assertEqual(measured["slowest_window_duration_ms"], 950)
        self.assertEqual(measured["sample_duration_ms"], 1750)

    def test_slowest_window_ties_keep_first_matching_pair(self):
        result = summarize(stream(window(0, 54, 900), window(0.9, 66, 1100)), 120)
        self.assertEqual(result["slowest_window_fps"], 60)
        self.assertEqual(result["slowest_window_duration_ms"], 900)

        reverse = summarize(stream(window(0, 66, 1100), window(1.1, 54, 900)), 120)
        self.assertEqual(reverse["slowest_window_fps"], 60)
        self.assertEqual(reverse["slowest_window_duration_ms"], 1100)

    def test_extensions_preserve_privacy_and_existing_summary(self):
        result = summarize(
            stream(with_max(window(0, 54, 900), 25), with_max(window(0.9, 66, 1100), 40)), 120)
        encoded = json.dumps(result, allow_nan=False)
        self.assertNotIn("private", encoded)
        self.assertNotIn("Max (ms)", encoded)
        self.assertNotIn("Total (ms)", encoded)
        self.assertEqual(result["source"], "metalperftrace listen / frame-on-glass summaries")
        self.assertEqual(result["drawable_px"], [5120, 2880])
        self.assertEqual(result["windows"], 2)
        self.assertEqual(result["interval_count"], 120)
        self.assertEqual(result["sample_duration_ms"], 2000)
        self.assertEqual(result["average_fps"], 60)
        self.assertEqual(result["maximum_interval_ms"], 40)
        self.assertEqual(result["slowest_window_fps"], 60)
        self.assertEqual(result["slowest_window_duration_ms"], 900)
        self.assertEqual(result["skipped_frames_reported"], 2)
        self.assertFalse(result["scored"])
