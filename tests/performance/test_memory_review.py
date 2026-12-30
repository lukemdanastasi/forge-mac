"""Independent synthetic tests of memory coverage and counter resets."""
import unittest

from performance.memory_context import summarize_memory

MIB = 1048576


def row(t, pressure=1, footprint=0, swap=0, compressor=0,
        swapins=0, swapouts=0, compressions=0, decompressions=0):
    return {"time": t, "pressure": pressure, "footprint_bytes": footprint,
            "swap_used_bytes": swap, "compressor_bytes": compressor,
            "swapins": swapins, "swapouts": swapouts,
            "compressions": compressions, "decompressions": decompressions}


class TestSummarizeMemory(unittest.TestCase):
    def test_bracket_edges_and_counts(self):
        rows = [row(0.0), row(0.125), row(0.25), row(0.375)]
        r = summarize_memory(rows, 0.125, 0.25)
        self.assertEqual(r["sample_count"], 2)
        self.assertEqual(r["pressure_samples"], {"normal": 2, "warning": 0, "critical": 0})

    def test_closed_bracket_and_no_extrapolation(self):
        rows = [row(1.0, footprint=5 * MIB), row(1.25, footprint=7 * MIB),
                row(1.5, footprint=9 * MIB), row(1.75, footprint=10 * MIB)]
        with self.assertRaises(ValueError):
            summarize_memory(rows, 0.5, 3.5)
        r = summarize_memory(rows, 1.1, 1.45)
        self.assertEqual(r["sample_count"], 3)
        self.assertEqual(r["peak_footprint_mib"], 9.0)
        self.assertEqual(summarize_memory(rows, 1.0, 1.5)["sample_count"], 3)

    def test_preexisting_swap_balance_without_swaps(self):
        rows = [row(0.0, swap=200 * MIB, swapins=10, swapouts=5),
                row(0.25, swap=200 * MIB, swapins=10, swapouts=5)]
        r = summarize_memory(rows, 0.0, 0.25)
        self.assertEqual(r["swap_change_mib"], 0.0)
        self.assertEqual(r["swapin_pages"], 0)
        self.assertEqual(r["swapout_pages"], 0)

    def test_swap_change_during_stable_amount(self):
        rows = [row(0.0, swap=100 * MIB, swapins=10, swapouts=5),
                row(0.25, swap=100 * MIB, swapins=25, swapouts=8)]
        r = summarize_memory(rows, 0.0, 0.25)
        self.assertEqual(r["swap_change_mib"], 0.0)
        self.assertEqual(r["swapin_pages"], 15)
        self.assertEqual(r["swapout_pages"], 3)

    def test_signed_swap_change(self):
        rows = [row(0.0, swap=300 * MIB), row(0.25, swap=100 * MIB)]
        self.assertEqual(summarize_memory(rows, 0.0, 0.25)["swap_change_mib"], -200.0)

    def test_pressure_counts(self):
        rows = [row(0.0, 1), row(0.125, 2), row(0.25, 4), row(0.375, 4)]
        r = summarize_memory(rows, 0.0, 0.375)
        self.assertEqual(r["pressure_samples"], {"normal": 1, "warning": 1, "critical": 2})

    def test_counter_deltas_and_compressor(self):
        rows = [row(0.0, compressor=3 * MIB, swapins=1, swapouts=2, compressions=4, decompressions=5),
                row(0.25, compressor=9 * MIB, swapins=7, swapouts=6, compressions=10, decompressions=12)]
        r = summarize_memory(rows, 0.0, 0.25)
        self.assertEqual(r["swapin_pages"], 6)
        self.assertEqual(r["swapout_pages"], 4)
        self.assertEqual(r["peak_compressor_mib"], 9)
        self.assertEqual(r["compressed_pages"], 6)
        self.assertEqual(r["decompressed_pages"], 7)

    def test_lifetime_rollover(self):
        rows = [row(0.0, swapins=2**64 - 1), row(0.25, swapins=5)]
        with self.assertRaises(ValueError):
            summarize_memory(rows, 0.0, 0.25)

    def test_wrong_types(self):
        for bad in (True, False, -1, 1.5, "1", None):
            with self.assertRaises(ValueError):
                summarize_memory([row(0.0, footprint=bad), row(0.25)], 0.0, 0.25)

    def test_missing_points(self):
        with self.assertRaises(ValueError):
            summarize_memory([row(0.0)], 0.5, 1.0)
        with self.assertRaises(ValueError):
            summarize_memory([row(0.0), row(0.25)], 0.125, 0.125)

    def test_gap_over_quarter_second(self):
        rows = [row(0.0), row(0.3), row(0.6)]
        with self.assertRaises(ValueError):
            summarize_memory(rows, 0.0, 0.6)

    def test_require_start_before_end(self):
        rows = [row(0.0), row(0.25)]
        with self.assertRaises(ValueError):
            summarize_memory(rows, 0.25, 0.0)
