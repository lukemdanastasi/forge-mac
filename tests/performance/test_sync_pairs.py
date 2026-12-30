"""Tests for performance.sync_pairs.summarize_pairs."""

import json
import unittest

from performance.sync_pairs import summarize_pairs


def _ticks(value, count=100):
    return [value] * count


def _row(mode, ticks, workers=4, frequency_hz=1_000_000):
    return {
        "mode": mode,
        "workers": workers,
        "frequency_hz": frequency_hz,
        "ticks": list(ticks),
    }


def _rows_for_first_modes(
    first_modes,
    default_ticks,
    msync_ticks,
    workers=4,
    frequency_hz=1_000_000,
):
    rows = []
    for first_mode in first_modes:
        second_mode = "msync" if first_mode == "default" else "default"
        for mode in (first_mode, second_mode):
            ticks = default_ticks if mode == "default" else msync_ticks
            rows.append(_row(mode, ticks, workers=workers, frequency_hz=frequency_hz))
    return rows


def _valid_rows():
    return _rows_for_first_modes(
        ["default", "msync", "default", "msync"],
        _ticks(100),
        _ticks(90),
    )


class SummarizePairsTests(unittest.TestCase):
    def test_balanced_summary_and_json_safety(self):
        rows = _rows_for_first_modes(
            ["default", "msync", "default", "msync"],
            _ticks(100),
            _ticks(90),
            workers=4,
            frequency_hz=1_000_000,
        )

        result = summarize_pairs(rows)

        self.assertEqual(
            result,
            {
                "pairs": 4,
                "workers": 4,
                "samples_per_run": 100,
                "default": {
                    "p50_us": 100.0,
                    "p95_us": 100.0,
                    "p99_us": 100.0,
                    "max_us": 100.0,
                },
                "msync": {
                    "p50_us": 90.0,
                    "p95_us": 90.0,
                    "p99_us": 90.0,
                    "max_us": 90.0,
                },
                "median_p99_reduction_pct": 10.0,
                "strict_p99_improvements": 4,
            },
        )
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_nearest_rank_quantiles_and_tick_conversion(self):
        default_ticks = list(range(1, 102))
        msync_ticks = list(range(1, 100)) + [99, 99]
        rows = _rows_for_first_modes(
            ["default", "msync", "default", "msync"],
            default_ticks,
            msync_ticks,
            workers=8,
            frequency_hz=2_000_000,
        )

        result = summarize_pairs(rows)

        self.assertEqual(result["pairs"], 4)
        self.assertEqual(result["workers"], 8)
        self.assertEqual(result["samples_per_run"], 101)
        self.assertEqual(
            result["default"],
            {
                "p50_us": 25.5,
                "p95_us": 48.0,
                "p99_us": 50.0,
                "max_us": 50.5,
            },
        )
        self.assertEqual(
            result["msync"],
            {
                "p50_us": 25.5,
                "p95_us": 48.0,
                "p99_us": 49.5,
                "max_us": 49.5,
            },
        )
        self.assertAlmostEqual(result["median_p99_reduction_pct"], 1.0)
        self.assertEqual(result["strict_p99_improvements"], 4)

    def test_median_across_runs_and_pair_reduction_rules(self):
        runs = [
            ("msync", _ticks(900)),
            ("default", _ticks(1000)),
            ("default", _ticks(2000)),
            ("msync", _ticks(1900)),
            ("msync", _ticks(3300)),
            ("default", _ticks(3000)),
            ("default", _ticks(4000)),
            ("msync", _ticks(4000)),
        ]
        rows = [
            _row(mode, ticks, workers=1, frequency_hz=1_000_000)
            for mode, ticks in runs
        ]

        result = summarize_pairs(rows)

        self.assertEqual(result["pairs"], 4)
        self.assertEqual(result["workers"], 1)
        self.assertEqual(result["default"]["p50_us"], 2500.0)
        self.assertEqual(result["default"]["p99_us"], 2500.0)
        self.assertEqual(result["msync"]["p99_us"], 2600.0)
        self.assertEqual(result["msync"]["max_us"], 2600.0)
        self.assertEqual(result["median_p99_reduction_pct"], 2.5)
        self.assertEqual(result["strict_p99_improvements"], 2)

    def test_pooling_would_change_p99_but_per_run_median_is_reported(self):
        runs = [
            ("default", _ticks(10)),
            ("msync", _ticks(9)),
            ("msync", _ticks(9)),
            ("default", _ticks(10)),
            ("default", _ticks(10)),
            ("msync", _ticks(9)),
            ("msync", _ticks(9)),
            ("default", _ticks(1000)),
        ]
        rows = [
            _row(mode, ticks, workers=4, frequency_hz=1_000_000)
            for mode, ticks in runs
        ]

        result = summarize_pairs(rows)

        pooled_default = sorted(
            tick for mode, ticks in runs if mode == "default" for tick in ticks
        )
        pooled_p99 = pooled_default[
            (99 * len(pooled_default) + 99) // 100 - 1
        ]
        self.assertEqual(pooled_p99, 1000)

        self.assertEqual(result["default"]["p99_us"], 10.0)
        self.assertEqual(result["default"]["max_us"], 10.0)
        self.assertEqual(result["msync"]["p99_us"], 9.0)
        self.assertEqual(result["median_p99_reduction_pct"], 10.0)
        self.assertEqual(result["strict_p99_improvements"], 4)

    def test_order_bias_and_unbalanced_pairs_are_rejected(self):
        invalid_first_modes = [
            ["default", "default", "msync", "msync"],
            ["default", "msync", "default", "default"],
            ["msync", "msync", "default", "default"],
            ["default", "msync", "default", "msync", "default"],
        ]
        for first_modes in invalid_first_modes:
            with self.subTest(first_modes=first_modes):
                rows = _rows_for_first_modes(
                    first_modes, _ticks(100), _ticks(90)
                )
                with self.assertRaises(ValueError):
                    summarize_pairs(rows)

        rows = _valid_rows()
        rows[1]["mode"] = "default"
        with self.assertRaises(ValueError):
            summarize_pairs(rows)

    def test_apples_to_oranges_comparisons_are_rejected(self):
        cases = [
            ("workers", {"workers": 8}),
            ("frequency_hz", {"frequency_hz": 2_000_000}),
            ("samples", {"ticks": _ticks(100, 101)}),
        ]
        for label, changes in cases:
            with self.subTest(label=label):
                rows = _valid_rows()
                rows[1].update(changes)
                with self.assertRaises(ValueError):
                    summarize_pairs(rows)

    def test_malformed_inputs_are_rejected(self):
        rows = _valid_rows()
        with self.assertRaises(ValueError):
            summarize_pairs(tuple(rows))

        with self.assertRaises(ValueError):
            summarize_pairs(rows[:6])

        with self.assertRaises(ValueError):
            summarize_pairs(rows + [_row("default", _ticks(100))])

        with self.assertRaises(ValueError):
            summarize_pairs([None] + rows[1:])

        rows = _valid_rows()
        rows[0]["run_id"] = "trace-1"
        with self.assertRaises(ValueError):
            summarize_pairs(rows)

        rows = _valid_rows()
        rows[2]["host"] = "machine-a"
        with self.assertRaises(ValueError):
            summarize_pairs(rows)

        rows = _valid_rows()
        del rows[0]["ticks"]
        with self.assertRaises(ValueError):
            summarize_pairs(rows)

        for mode in ("baseline", "Default", "", 1, None, True):
            with self.subTest(mode=mode):
                rows = _valid_rows()
                rows[0]["mode"] = mode
                with self.assertRaises(ValueError):
                    summarize_pairs(rows)

        invalid = (0, -1, 2**63, True, False, 1.0, float("nan"), float("inf"), float("-inf"), "1", None)
        for value in invalid:
            for field in ("workers", "frequency_hz", "ticks"):
                with self.subTest(field=field, value=value):
                    rows = _valid_rows()
                    if field == "ticks":
                        rows[0][field][50] = value
                    else:
                        rows[0][field] = value
                    with self.assertRaises(ValueError):
                        summarize_pairs(rows)
        for count in (2, 3, 4.0, 16):
            with self.assertRaises(ValueError):
                summarize_pairs([dict(r, workers=count) for r in _valid_rows()])

        for ticks in (
            tuple(_ticks(100)),
            _ticks(100)[:99],
            "x" * 100,
            100,
            None,
        ):
            with self.subTest(ticks=ticks):
                rows = _valid_rows()
                rows[0]["ticks"] = ticks
                with self.assertRaises(ValueError):
                    summarize_pairs(rows)

    def test_count_strict_wins_before_floating_point_conversion(self):
        rows = _rows_for_first_modes(
            ["default", "msync"] * 3, _ticks(2**62), _ticks(2**62 - 1)
        )
        result = summarize_pairs(rows)
        self.assertEqual(result["strict_p99_improvements"], 6)
        self.assertGreater(result["median_p99_reduction_pct"], 0)



if __name__ == "__main__":
    unittest.main()
