import json
import unittest

from performance.window_context import summarize_windows

MIB = 1024 * 1024
LOW = "peak_ms_lt_50"
HIGH = "peak_ms_ge_50"


def win(start, end, peak=10.0, gpu=1.0):
    return {"start": start, "end": end, "peak_ms": peak, "gpu_max_ms": gpu}


def smp(time, cpu, read, foreground=True):
    return {"time": time, "cpu_s": cpu, "bytes_read": read, "foreground": foreground}


def by_group(result, name):
    return result["groups"][name]


class SummarizeWindowsTests(unittest.TestCase):
    def test_bracketing_is_distinct_from_the_inner_read_total(self):
        rows = [smp(0, 0, 0), smp(0.2, 0.3, 10 * MIB), smp(0.4, 0.4, 14 * MIB),
                smp(0.6, 0.5, 20 * MIB), smp(0.8, 0.8, 160 * MIB)]
        stats = summarize_windows([win(0.1, 0.7)], rows)["groups"][LOW]
        self.assertEqual(stats["median_inner_read_mib"], 10)
        self.assertEqual(stats["inner_reads_ge_100mib"], 0)
        self.assertEqual(stats["median_outer_rate_mib_s"], 200)
        self.assertEqual(stats["median_cpu_s_per_s"], 1)

    def test_reject_overflow_and_nonadvancing_boundaries(self):
        for windows, samples in [
            ([win(0, 0.5)], [smp(0, 0, 2**64)]),
            ([win(0, 1e-6), win(0, 2e-6)], []),
            ([win(0, 1e-6), win(0.5e-6, 1e-6)], []),
            ([win(0, 1e-313)], [smp(0, 0, 0), smp(1e-313, 1, MIB)]),
        ]:
            with self.assertRaises(ValueError):
                summarize_windows(windows, samples)

    def test_exact_boundaries_and_statistics(self):
        windows = [win(0.0, 0.5, 49.999, 3.0)]
        samples = [
            smp(0.0, 1.0, 0),
            smp(0.25, 1.1, 50 * MIB),
            smp(0.5, 1.25, 100 * MIB),
        ]
        result = summarize_windows(windows, samples)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["excluded"], 0)
        low = by_group(result, LOW)
        self.assertEqual(low["count"], 1)
        self.assertEqual(low["median_inner_read_mib"], 100.0)
        self.assertEqual(low["median_outer_rate_mib_s"], 200.0)
        self.assertEqual(low["median_cpu_s_per_s"], 0.5)
        self.assertEqual(low["max_peak_ms"], 49.999)
        self.assertEqual(low["median_gpu_max_ms"], 3.0)
        self.assertEqual(low["inner_reads_ge_100mib"], 1)
        high = by_group(result, HIGH)
        self.assertEqual(high["count"], 0)
        self.assertIsNone(high["median_inner_read_mib"])
        self.assertIsNone(high["max_peak_ms"])
        self.assertEqual(high["inner_reads_ge_100mib"], 0)
        json.dumps(result, allow_nan=False)

    def test_adjacent_groups_and_peak_threshold(self):
        windows = [win(0, 0.5, 49.0, 1.0), win(0.5, 1.0, 50.0, 2.0)]
        samples = [
            smp(0, 0, 0),
            smp(0.25, 0.05, 25 * MIB),
            smp(0.5, 0.1, 50 * MIB),
            smp(0.75, 0.2, 125 * MIB),
            smp(1.0, 0.3, 200 * MIB),
        ]
        result = summarize_windows(windows, samples)
        low = by_group(result, LOW)
        high = by_group(result, HIGH)
        self.assertEqual((low["count"], high["count"]), (1, 1))
        self.assertEqual(low["median_inner_read_mib"], 50.0)
        self.assertEqual(low["median_outer_rate_mib_s"], 100.0)
        self.assertEqual(low["median_cpu_s_per_s"], 0.2)
        self.assertEqual(low["max_peak_ms"], 49.0)
        self.assertEqual(low["inner_reads_ge_100mib"], 0)
        self.assertEqual(high["median_inner_read_mib"], 150.0)
        self.assertEqual(high["median_outer_rate_mib_s"], 300.0)
        self.assertAlmostEqual(high["median_cpu_s_per_s"], 0.4)
        self.assertEqual(high["max_peak_ms"], 50.0)
        self.assertEqual(high["inner_reads_ge_100mib"], 1)

    def test_even_medians_use_actual_elapsed_time(self):
        windows = [win(0, 0.5, 10, 2), win(0.5, 1, 20, 4)]
        samples = [
            smp(0, 0, 0),
            smp(0.25, 0.05, 5 * MIB),
            smp(0.5, 0.1, 10 * MIB),
            smp(0.75, 0.2, 25 * MIB),
            smp(1, 0.3, 40 * MIB),
        ]
        low = by_group(summarize_windows(windows, samples), LOW)
        self.assertEqual(low["count"], 2)
        self.assertEqual(low["median_inner_read_mib"], 20.0)
        self.assertEqual(low["median_outer_rate_mib_s"], 40.0)
        self.assertEqual(low["median_cpu_s_per_s"], 0.3)
        self.assertEqual(low["max_peak_ms"], 20.0)
        self.assertEqual(low["median_gpu_max_ms"], 3.0)

    def test_gpu_median_requires_all_group_rows(self):
        windows = [win(0, 0.5, 10, None), win(0.5, 1, 20, 4)]
        samples = [
            smp(0, 0, 0),
            smp(0.25, 0.1, 10 * MIB),
            smp(0.5, 0.2, 20 * MIB),
            smp(0.75, 0.3, 30 * MIB),
            smp(1, 0.4, 40 * MIB),
        ]
        low = by_group(summarize_windows(windows, samples), LOW)
        self.assertEqual(low["count"], 2)
        self.assertIsNone(low["median_gpu_max_ms"])
        self.assertEqual(low["median_inner_read_mib"], 20.0)

    def test_gap_background_inner_count_and_missing_data(self):
        cases = [
            ([win(0, 0.5)], [smp(0, 0, 0), smp(0.26, 1, 10 * MIB), smp(0.5, 2, 20 * MIB)]),
            ([win(0, 0.5)], [smp(0, 0, 0, False), smp(0.25, 1, 10 * MIB), smp(0.5, 2, 20 * MIB)]),
            ([win(0.4, 0.41)], [smp(0.25, 0, 0), smp(0.4, 1, 10 * MIB), smp(0.5, 2, 20 * MIB)]),
            ([win(0, 0.5)], []),
            ([win(0, 0.5)], [smp(1, 0, 0), smp(2, 1, 10 * MIB)]),
            ([win(1, 1.5)], [smp(0, 0, 0), smp(0.25, 1, 10 * MIB), smp(0.5, 2, 20 * MIB)]),
        ]
        for windows, samples in cases:
            with self.subTest(windows=windows, samples=samples):
                result = summarize_windows(windows, samples)
                self.assertEqual(result["total"], 1)
                self.assertEqual(result["excluded"], 1)
                for group in (LOW, HIGH):
                    row = by_group(result, group)
                    self.assertEqual(row["count"], 0)
                    self.assertIsNone(row["median_inner_read_mib"])
                    self.assertIsNone(row["median_outer_rate_mib_s"])
                    self.assertIsNone(row["median_cpu_s_per_s"])
                    self.assertIsNone(row["max_peak_ms"])
                    self.assertIsNone(row["median_gpu_max_ms"])
                    self.assertEqual(row["inner_reads_ge_100mib"], 0)

    def test_validation_rejects_malformed_and_identifying_fields(self):
        base_w = win(0, 0.5)
        base_s = [smp(0, 0, 0), smp(0.25, 0.1, MIB), smp(0.5, 0.2, 2 * MIB)]
        def mutated(row, key, value):
            copy = dict(row)
            copy[key] = value
            return copy
        def without(row, key):
            copy = dict(row)
            del copy[key]
            return copy
        invalid = [
            ([], "not-a-list"),
            ("not-a-list", []),
            (["not-a-dict"], base_s),
            ([base_w], ["not-a-dict"]),
            ([mutated(base_w, "label", "x")], base_s),
            ([without(base_w, "end")], base_s),
            ([base_w], [mutated(base_s[0], "id", 1)] + base_s[1:]),
            ([mutated(base_w, "start", True)], base_s),
            ([mutated(base_w, "start", -1)], base_s),
            ([mutated(base_w, "peak_ms", float("inf"))], base_s),
            ([mutated(base_w, "gpu_max_ms", 0)], base_s),
            ([mutated(base_w, "end", 0)], base_s),
            ([win(0, 0.5), win(0.6, 1)], base_s),
            ([win(0.5, 1), win(0, 0.5)], base_s),
            ([base_w], [mutated(base_s[0], "time", True)] + base_s[1:]),
            ([base_w], [mutated(base_s[0], "time", -1)] + base_s[1:]),
            ([base_w], [mutated(base_s[0], "cpu_s", True)] + base_s[1:]),
            ([base_w], [mutated(base_s[0], "cpu_s", -1)] + base_s[1:]),
            ([base_w], [mutated(base_s[0], "bytes_read", True)] + base_s[1:]),
            ([base_w], [mutated(base_s[0], "bytes_read", -1)] + base_s[1:]),
            ([base_w], [mutated(base_s[0], "bytes_read", 1.0)] + base_s[1:]),
            ([base_w], [mutated(base_s[0], "foreground", 1)] + base_s[1:]),
            ([base_w], [smp(0.5, 0, 0), smp(0.25, 1, 1), smp(0.5, 2, 2)]),
            ([base_w], [smp(0, 0.2, 0), smp(0.25, 0.1, 1), smp(0.5, 0.3, 2)]),
            ([base_w], [smp(0, 0, 2), smp(0.25, 0.1, 1), smp(0.5, 0.2, 2)]),
            ([base_w], [smp(0, 0, 0), smp(0.25, 0.1, 1), smp(0.5, 0.2, float("nan"))]),
        ]
        for windows, samples in invalid:
            with self.subTest(windows=windows, samples=samples):
                with self.assertRaises(ValueError):
                    summarize_windows(windows, samples)
