import json
import math
import unittest

from performance.stage_times import summarize_stages

KEYS = {
    "drawable_wait": "Next Drawable Wait Walltime Stats",
    "cpu": "End-to-end Walltime Stats (CPU)",
    "gpu": "End-to-end Walltime Stats (GPU)",
    "total": "End-to-end Walltime Stats (Total)",
    "gpu_completion": "GPU Done-to-Completion Walltime Stats",
    "on_gpu": "On-GPU Walltime Stats",
}


def timing(count=2, total=2.0, maximum=1.5, **extra):
    data = {"Count": count, "Total (ms)": total, "Max (ms)": maximum}
    data.update(extra)
    return data


def row(peak, frame_count=2, **specs):
    presented = {"Frame Count": frame_count}
    presented.update({KEYS[name]: timing(*spec) for name, spec in specs.items()})
    return (peak, presented)


class StageTimesTests(unittest.TestCase):
    def test_valid_groups_thresholds_and_aggregates(self):
        windows = [
            row(10.0, 2, drawable_wait=(2, 4.0, 3.0), cpu=(2, 6.0, 4.0)),
            row(49.9, 4, drawable_wait=(4, 20.0, 6.0), cpu=(4, 12.0, 5.0)),
            row(50.0, 1, drawable_wait=(1, 1.0, 1.0), cpu=(1, 5.0, 5.0),
                gpu=(1, 5.0, 5.0), total=(1, 5.0, 5.0), gpu_completion=(1, 5.0, 5.0), on_gpu=(1, 5.0, 5.0)),
        ]
        result = summarize_stages(windows)
        self.assertEqual(set(result), {"peak_ms_lt_50", "peak_ms_ge_50"})
        lt, ge = result["peak_ms_lt_50"], result["peak_ms_ge_50"]
        self.assertEqual(set(lt), {"count"} | set(KEYS))
        self.assertEqual(lt["count"], 2)
        self.assertAlmostEqual(lt["drawable_wait"]["mean_ms"], 24.0 / 6.0)
        self.assertAlmostEqual(lt["drawable_wait"]["median_peak_ms"], (3.0 + 6.0) / 2.0)
        self.assertEqual(lt["drawable_wait"]["max_peak_ms"], 6.0)
        self.assertAlmostEqual(lt["cpu"]["mean_ms"], 18.0 / 6.0)
        self.assertIsNone(lt["gpu"])
        self.assertEqual(ge["count"], 1)
        self.assertEqual(ge["cpu"]["mean_ms"], 5.0)
        self.assertEqual(ge["cpu"]["median_peak_ms"], 5.0)
        for alias in ("gpu", "total", "gpu_completion", "on_gpu"):
            self.assertEqual(ge[alias]["mean_ms"], 5.0)

    def test_metric_maxima_do_not_reuse_the_display_interval(self):
        group = summarize_stages([
            row(233, 60, on_gpu=(60, 600, 16), cpu=(60, 300, 80), drawable_wait=(60, 0, 0)),
            row(50, 60, on_gpu=(60, 660, 15), cpu=(60, 420, 100), drawable_wait=(60, 1, 1)),
            row(400, 60, on_gpu=(60, 720, 28), cpu=(60, 540, 120), drawable_wait=(60, 4, 2)),
        ])["peak_ms_ge_50"]
        self.assertEqual(group["on_gpu"], {"mean_ms": 11, "median_peak_ms": 16, "max_peak_ms": 28})
        self.assertEqual(group["cpu"], {"mean_ms": 7, "median_peak_ms": 100, "max_peak_ms": 120})
        self.assertEqual(group["drawable_wait"]["median_peak_ms"], 1)
        self.assertEqual(group["drawable_wait"]["max_peak_ms"], 2)

    def test_uneven_weighting(self):
        result = summarize_stages([
            row(10.0, 1, cpu=(1, 2.0, 2.0)),
            row(20.0, 3, cpu=(3, 12.0, 5.0)),
        ])
        metric = result["peak_ms_lt_50"]["cpu"]
        self.assertAlmostEqual(metric["mean_ms"], 14.0 / 4.0)
        self.assertEqual(metric["median_peak_ms"], 3.5)

    def test_empty_groups_and_missing_timings(self):
        empty = summarize_stages([])
        for name in ("peak_ms_lt_50", "peak_ms_ge_50"):
            self.assertEqual(empty[name]["count"], 0)
            self.assertTrue(all(empty[name][alias] is None for alias in KEYS))
        result = summarize_stages([
            row(10.0, 2, cpu=(2, 4.0, 3.0), gpu=(2, 4.0, 3.0)),
            row(20.0, 2, cpu=(2, 6.0, 4.0)),
            row(60.0, 2, cpu=(2, 8.0, 5.0), gpu=(2, 8.0, 5.0)),
        ])
        self.assertIsNotNone(result["peak_ms_lt_50"]["cpu"])
        self.assertIsNone(result["peak_ms_lt_50"]["gpu"])
        self.assertIsNotNone(result["peak_ms_ge_50"]["gpu"])

    def test_zero_drawable_wait_is_valid_but_zero_on_gpu_is_unavailable(self):
        group = summarize_stages([row(25, 2, drawable_wait=(2, 0, 0),
                                      on_gpu=(2, 0, 0))])["peak_ms_lt_50"]
        self.assertEqual(group["drawable_wait"]["mean_ms"], 0)
        self.assertIsNone(group["on_gpu"])

    def test_invalid_timings_are_isolated(self):
        bad = [
            None, {}, {"Count": 2, "Total (ms)": 4.0}, {"Count": 2, "Max (ms)": 3.0},
            {"Total (ms)": 4.0, "Max (ms)": 3.0}, timing(1, 4.0, 3.0),
            timing(True, 4.0, 3.0), timing(2, True, 3.0), timing(2, 4.0, True),
            timing(2, -1.0, 0.0), timing(2, 4.0, -1.0),
            timing(2, float("nan"), 3.0), timing(2, float("inf"), 3.0), timing(2, 4.0, float("inf")),
            timing(2, 4.0, 5.0), timing(2, 4.0, 1.0),
        ]
        for value in bad:
            windows = [(10.0, {"Frame Count": 2, KEYS["cpu"]: value,
                               KEYS["gpu"]: timing(2, 4.0, 3.0)})]
            result = summarize_stages(windows)
            self.assertIsNone(result["peak_ms_lt_50"]["cpu"])
            self.assertIsNotNone(result["peak_ms_lt_50"]["gpu"])

    def test_tolerance_nan_peaks_and_overflow(self):
        tolerant = summarize_stages([row(10.0, 3, cpu=(3, 0.30000000000000004, 0.1))])
        self.assertIsNotNone(tolerant["peak_ms_lt_50"]["cpu"])
        for peak in (float("nan"), float("inf"), True, 0.0, -1.0):
            with self.assertRaises(ValueError):
                summarize_stages([(peak, {"Frame Count": 1})])
        result = summarize_stages([
            row(10.0, 1, cpu=(1, 1e308, 1e308)),
            row(20.0, 1, cpu=(1, 1e308, 1e308)),
        ])
        metric = result["peak_ms_lt_50"]["cpu"]
        self.assertTrue(math.isfinite(metric["mean_ms"]))
        self.assertAlmostEqual(metric["mean_ms"], 1e308)
        json.dumps(result, allow_nan=False)

    def test_privacy_and_malformed_inputs(self):
        windows = [(
            10.0,
            {"Frame Count": 2, "timestamp": "private-time", "path": "/private/path",
             KEYS["cpu"]: timing(2, 4.0, 3.0, label="secret-label")},
        )]
        rendered = json.dumps(summarize_stages(windows), allow_nan=False)
        for secret in ("private-time", "/private/path", "secret-label"):
            self.assertNotIn(secret, rendered)
        with self.assertRaises(ValueError) as ctx:
            summarize_stages([(10.0, {"Frame Count": 0, "secret": "do-not-leak"})])
        self.assertEqual(str(ctx.exception), "invalid input")
        self.assertNotIn("do-not-leak", str(ctx.exception))
        bad_inputs = [
            None, [(10.0,)], [(10.0, {})], [(10.0, {}, 1)], [(10.0, [])],
            [(10.0, {"Frame Count": True})], [(10.0, {"Frame Count": 0})],
            [(10.0, {"Frame Count": 1.0})], [(10, {"Frame Count": 10**1000})],
        ]
        for bad in bad_inputs:
            with self.assertRaises(ValueError):
                summarize_stages(bad)
