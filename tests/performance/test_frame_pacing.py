import copy
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from performance.frame_pacing import (  # noqa: E402
    INPUT_SCHEMA,
    REPORT_SCHEMA,
    ValidationError,
    analyze_run,
    build_report,
    parse_json_document,
)

ZERO_INTEGRITY = {
    "gaps": 0,
    "drops": 0,
    "missing_samples": 0,
    "display_changes": 0,
}


def make_doc(
    timestamps,
    *,
    run_kind="warm",
    refresh_hz=60.0,
    fps=60.0,
    integrity=None,
    layer_name="main",
):
    return {
        "schema": INPUT_SCHEMA,
        "units": "ms",
        "run": {"kind": run_kind},
        "target": {"refresh_hz": refresh_hz, "fps": fps},
        "layers": [
            {
                "name": layer_name,
                "timestamps_ms": list(timestamps),
                "integrity": dict(ZERO_INTEGRITY if integrity is None else integrity),
            }
        ],
    }


def make_doc_from_intervals(intervals, *, start=0.0, **kwargs):
    timestamps = [float(start)]
    for interval in intervals:
        timestamps.append(timestamps[-1] + float(interval))
    return make_doc(timestamps, **kwargs)


class ReferenceFixtureTests(unittest.TestCase):
    def test_reference_fixture_arithmetic(self):
        intervals = [16.0] * 99 + [64.0]
        report = analyze_run(make_doc_from_intervals(intervals))

        self.assertEqual(report["interval_count"], 100)
        self.assertAlmostEqual(report["sample_duration_ms"], 1648.0)
        self.assertAlmostEqual(
            report["metrics"]["average_fps"], 1000.0 * 100 / 1648.0
        )
        self.assertEqual(report["metrics"]["p95_frame_time_ms"], 16.0)
        self.assertEqual(report["metrics"]["p99_frame_time_ms"], 16.0)
        self.assertEqual(report["metrics"]["one_percent_low_fps"], 15.625)
        self.assertEqual(report["metrics"]["hitch_count"], 1)
        self.assertAlmostEqual(
            report["metrics"]["hitches_per_minute"], 60000.0 / 1648.0
        )
        self.assertEqual(report["metrics"]["long_frame_count_50ms"], 1)
        self.assertAlmostEqual(
            report["metrics"]["hitch_threshold_ms"], 2000.0 / 60.0
        )
        self.assertAlmostEqual(report["frame_budget_ms"], 1000.0 / 60.0)
        self.assertFalse(report["scored"])
        self.assertEqual(
            report["unscored_reason"], "sample_shorter_than_60_seconds"
        )

    def test_constant_60_fps(self):
        period = 1000.0 / 60.0
        timestamps = [index * period for index in range(3601)]
        report = analyze_run(make_doc(timestamps))
        metrics = report["metrics"]

        self.assertEqual(report["interval_count"], 3600)
        self.assertAlmostEqual(metrics["average_fps"], 60.0, places=9)
        self.assertAlmostEqual(metrics["p95_frame_time_ms"], period, places=9)
        self.assertAlmostEqual(metrics["p99_frame_time_ms"], period, places=9)
        self.assertAlmostEqual(metrics["one_percent_low_fps"], 60.0, places=9)
        self.assertEqual(metrics["hitch_count"], 0)
        self.assertEqual(metrics["long_frame_count_50ms"], 0)
        self.assertTrue(report["scored"])
        self.assertIsNone(report["unscored_reason"])

    def test_one_long_frame_and_percentile_ranks(self):
        intervals = [16.0] * 19 + [100.0]
        metrics = analyze_run(make_doc_from_intervals(intervals))["metrics"]

        # 20 intervals: p95 rank ceil(19) = 19, p99 rank ceil(19.8) = 20.
        self.assertEqual(metrics["p95_frame_time_ms"], 16.0)
        self.assertEqual(metrics["p99_frame_time_ms"], 100.0)
        # 1% low uses ceil(20 / 100) = 1 slowest interval.
        self.assertEqual(metrics["one_percent_low_fps"], 10.0)
        self.assertEqual(metrics["hitch_count"], 1)
        self.assertEqual(metrics["long_frame_count_50ms"], 1)

    def test_percentile_ranks_for_large_count(self):
        metrics = analyze_run(
            make_doc_from_intervals(list(range(1, 301)))
        )["metrics"]

        # 300 intervals: p95 rank 285, p99 rank 297, 1% low uses 3 slowest.
        self.assertEqual(metrics["p95_frame_time_ms"], 285.0)
        self.assertEqual(metrics["p99_frame_time_ms"], 297.0)
        self.assertAlmostEqual(metrics["one_percent_low_fps"], 1000.0 / 299.0)

    def test_single_interval_is_valid(self):
        report = analyze_run(make_doc([0.0, 16.0]))

        self.assertEqual(report["interval_count"], 1)
        self.assertEqual(report["sample_duration_ms"], 16.0)
        self.assertEqual(report["metrics"]["p95_frame_time_ms"], 16.0)
        self.assertEqual(report["metrics"]["p99_frame_time_ms"], 16.0)
        self.assertEqual(report["metrics"]["one_percent_low_fps"], 62.5)
        self.assertFalse(report["scored"])


class BoundaryTests(unittest.TestCase):
    def test_exact_60_seconds_is_scored(self):
        report = analyze_run(make_doc([0.0, 60000.0]))
        self.assertTrue(report["scored"])
        self.assertIsNone(report["unscored_reason"])

    def test_just_below_60_seconds_is_unscored(self):
        report = analyze_run(
            make_doc([0.0, math.nextafter(60000.0, 0.0)])
        )
        self.assertFalse(report["scored"])
        self.assertEqual(
            report["unscored_reason"], "sample_shorter_than_60_seconds"
        )

    def test_two_refresh_period_hitch_threshold_is_inclusive(self):
        threshold = 2000.0 / 60.0
        at_threshold = analyze_run(make_doc([0.0, threshold]))
        below_threshold = analyze_run(
            make_doc([0.0, math.nextafter(threshold, 0.0)])
        )

        self.assertEqual(at_threshold["metrics"]["hitch_count"], 1)
        self.assertEqual(below_threshold["metrics"]["hitch_count"], 0)
        self.assertAlmostEqual(
            at_threshold["metrics"]["hitch_threshold_ms"], threshold
        )

    def test_50ms_threshold_is_inclusive(self):
        at_threshold = analyze_run(make_doc([0.0, 50.0]))
        below_threshold = analyze_run(
            make_doc([0.0, math.nextafter(50.0, 0.0)])
        )

        self.assertEqual(at_threshold["metrics"]["long_frame_count_50ms"], 1)
        self.assertEqual(below_threshold["metrics"]["long_frame_count_50ms"], 0)

    def test_target_refresh_and_fps_are_independent(self):
        threshold = 2000.0 / 120.0
        report = analyze_run(
            make_doc_from_intervals(
                [threshold, 16.0], refresh_hz=120.0, fps=30.0
            )
        )

        self.assertEqual(report["target_refresh_hz"], 120.0)
        self.assertEqual(report["target_fps"], 30.0)
        self.assertAlmostEqual(
            report["frame_budget_ms"], 1000.0 / 30.0
        )
        self.assertAlmostEqual(
            report["metrics"]["hitch_threshold_ms"], threshold
        )
        self.assertEqual(report["metrics"]["hitch_count"], 1)


class ValidationTests(unittest.TestCase):
    def assertInvalid(self, document):
        with self.assertRaises(ValidationError):
            analyze_run(document)

    def test_empty_and_single_timestamp_rejected(self):
        self.assertInvalid(make_doc([]))
        self.assertInvalid(make_doc([0.0]))

    def test_invalid_units_rejected(self):
        for units in ("s", "seconds", "MS", None, 1):
            with self.subTest(units=units):
                document = make_doc([0.0, 16.0])
                document["units"] = units
                self.assertInvalid(document)

    def test_duplicate_and_decreasing_timestamps_rejected(self):
        self.assertInvalid(make_doc([0.0, 16.0, 16.0]))
        self.assertInvalid(make_doc([0.0, 16.0, 8.0]))

    def test_non_finite_or_non_numeric_timestamps_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf"), "16", True, None):
            with self.subTest(bad=bad):
                self.assertInvalid(make_doc([0.0, bad]))

    def test_missing_samples_gaps_drops_and_display_changes_rejected(self):
        for field in ("gaps", "drops", "missing_samples", "display_changes"):
            for bad in (1, -1, True, 0.0, "0"):
                with self.subTest(field=field, bad=bad):
                    integrity = dict(ZERO_INTEGRITY)
                    integrity[field] = bad
                    self.assertInvalid(
                        make_doc([0.0, 16.0], integrity=integrity)
                    )

    def test_multiple_or_missing_layers_rejected(self):
        document = make_doc([0.0, 16.0])
        layer = document["layers"][0]

        no_layers = copy.deepcopy(document)
        no_layers["layers"] = []
        self.assertInvalid(no_layers)

        two_layers = copy.deepcopy(document)
        two_layers["layers"] = [layer, copy.deepcopy(layer)]
        self.assertInvalid(two_layers)

        not_list = copy.deepcopy(document)
        not_list["layers"] = layer
        self.assertInvalid(not_list)

    def test_target_validation(self):
        for refresh_hz, fps in (
            (0, 60),
            (-60, 60),
            (60, 0),
            (60, -1),
            (float("nan"), 60),
            (60, float("inf")),
            ("60", 60),
            (60, True),
        ):
            with self.subTest(refresh_hz=refresh_hz, fps=fps):
                self.assertInvalid(
                    make_doc([0.0, 16.0], refresh_hz=refresh_hz, fps=fps)
                )

    def test_run_kind_and_schema_validation(self):
        for kind in ("cold", "First", "", None, 1):
            with self.subTest(kind=kind):
                self.assertInvalid(make_doc([0.0, 16.0], run_kind=kind))

        document = make_doc([0.0, 16.0])
        document["schema"] = "forge.frame-pacing/2"
        self.assertInvalid(document)

    def test_structural_validation_fails_closed(self):
        base = make_doc([0.0, 16.0])

        for document in (
            None,
            [],
            "input",
            {**base, "extra": 1},
            {key: value for key, value in base.items() if key != "target"},
        ):
            with self.subTest(document=document):
                self.assertInvalid(document)

        for layer in (
            None,
            {},
            {**base["layers"][0], "extra": 1},
            {**base["layers"][0], "name": ""},
            {**base["layers"][0], "name": 1},
            {**base["layers"][0], "timestamps_ms": "0,16"},
        ):
            with self.subTest(layer=layer):
                document = copy.deepcopy(base)
                document["layers"] = [layer]
                self.assertInvalid(document)

        for integrity in (
            None,
            {},
            {**ZERO_INTEGRITY, "extra": 0},
            {key: value for key, value in ZERO_INTEGRITY.items() if key != "gaps"},
        ):
            with self.subTest(integrity=integrity):
                document = copy.deepcopy(base)
                document["layers"][0]["integrity"] = integrity
                self.assertInvalid(document)

    def test_empty_run_list_rejected(self):
        with self.assertRaises(ValidationError):
            build_report([])

    def test_duplicate_keys_and_non_finite_json_rejected(self):
        with self.assertRaises(ValidationError):
            parse_json_document('{"a": 1, "a": 2}')
        with self.assertRaises(ValidationError):
            parse_json_document('{"a": NaN}')
        with self.assertRaises(ValidationError):
            parse_json_document('{"a": Infinity}')
        with self.assertRaises(ValidationError):
            parse_json_document("{")


class AggregationAndPrivacyTests(unittest.TestCase):
    def test_first_and_warm_runs_stay_distinct(self):
        first = make_doc_from_intervals([16.0] * 3750, run_kind="first")
        warm_1 = make_doc_from_intervals([20.0] * 3000, run_kind="warm")
        warm_2 = make_doc_from_intervals([25.0] * 2400, run_kind="warm")
        report = build_report([first, warm_1, warm_2])

        self.assertEqual(report["schema"], REPORT_SCHEMA)
        self.assertEqual(
            [run["run_kind"] for run in report["runs"]],
            ["first", "warm", "warm"],
        )
        first_group = report["groups"]["first"]
        warm_group = report["groups"]["warm"]
        self.assertEqual(first_group["run_count"], 1)
        self.assertEqual(first_group["scored_run_count"], 1)
        self.assertAlmostEqual(
            first_group["metrics"]["average_fps"]["median"], 62.5
        )
        self.assertEqual(warm_group["run_count"], 2)
        self.assertEqual(warm_group["scored_run_count"], 2)
        self.assertAlmostEqual(
            warm_group["metrics"]["average_fps"]["median"], 45.0
        )
        self.assertAlmostEqual(
            warm_group["metrics"]["average_fps"]["min"], 40.0
        )
        self.assertAlmostEqual(
            warm_group["metrics"]["average_fps"]["max"], 50.0
        )

    def test_unscored_runs_are_excluded_from_group_metrics(self):
        short_first = make_doc_from_intervals(
            [16.0] * 100, run_kind="first"
        )
        short_warm = make_doc_from_intervals(
            [16.0] * 100, run_kind="warm"
        )
        report = build_report([short_first, short_warm])

        for kind in ("first", "warm"):
            group = report["groups"][kind]
            self.assertEqual(group["run_count"], 1)
            self.assertEqual(group["scored_run_count"], 0)
            self.assertEqual(group["unscored_run_count"], 1)
            self.assertIsNone(group["metrics"])

    def test_report_excludes_raw_timestamps_paths_and_layer_names(self):
        sentinel_timestamp = 123456.789
        layer_name = "private-layer-name"
        document = make_doc(
            [sentinel_timestamp, sentinel_timestamp + 16.0],
            layer_name=layer_name,
        )
        report = build_report([document])
        serialized = json.dumps(report, sort_keys=True, allow_nan=False)

        self.assertNotIn(str(sentinel_timestamp), serialized)
        self.assertNotIn(layer_name, serialized)
        self.assertNotIn("timestamps", serialized)
        self.assertNotIn("path", serialized)

        def collect_keys(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    yield key
                    yield from collect_keys(child)
            elif isinstance(value, list):
                for child in value:
                    yield from collect_keys(child)

        keys = set(collect_keys(report))
        for forbidden in ("timestamps_ms", "timestamps", "layers", "layer", "name", "path"):
            self.assertNotIn(forbidden, keys)


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "performance.frame_pacing", *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )

    def test_cli_emits_aggregate_json_without_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "run.json"
            document = make_doc_from_intervals([16.0] * 100)
            path.write_text(json.dumps(document), encoding="utf-8")

            result = self.run_cli("--pretty", str(path))

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertNotIn(str(path), result.stdout)
            self.assertNotIn(directory, result.stdout)
            report = json.loads(result.stdout)
            self.assertEqual(report["schema"], REPORT_SCHEMA)
            self.assertEqual(report["runs"][0]["run_kind"], "warm")
            self.assertFalse(report["runs"][0]["scored"])
            self.assertNotIn("timestamps", result.stdout)

    def test_cli_groups_multiple_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            first_path = Path(directory) / "first.json"
            warm_path = Path(directory) / "warm.json"
            first_path.write_text(
                json.dumps(
                    make_doc_from_intervals(
                        [16.0] * 3750, run_kind="first"
                    )
                ),
                encoding="utf-8",
            )
            warm_path.write_text(
                json.dumps(
                    make_doc_from_intervals(
                        [20.0] * 3000, run_kind="warm"
                    )
                ),
                encoding="utf-8",
            )

            result = self.run_cli(str(first_path), str(warm_path))

            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["groups"]["first"]["run_count"], 1)
            self.assertEqual(report["groups"]["warm"]["run_count"], 1)
            self.assertAlmostEqual(
                report["groups"]["first"]["metrics"]["average_fps"]["median"],
                62.5,
            )
            self.assertAlmostEqual(
                report["groups"]["warm"]["metrics"]["average_fps"]["median"],
                50.0,
            )

    def test_cli_fails_closed_without_stdout(self):
        valid = make_doc_from_intervals([16.0] * 10)
        invalid_units = copy.deepcopy(valid)
        invalid_units["units"] = "s"
        duplicate_key = (
            '{"schema": "forge.frame-pacing/1", '
            '"schema": "forge.frame-pacing/1"}'
        )
        nan_token = json.dumps(valid).replace("16.0", "NaN", 1)

        with tempfile.TemporaryDirectory() as directory:
            cases = {
                "invalid_json.json": "{",
                "invalid_units.json": json.dumps(invalid_units),
                "duplicate_key.json": duplicate_key,
                "nan.json": nan_token,
            }
            for name, text in cases.items():
                with self.subTest(name=name):
                    path = Path(directory) / name
                    path.write_text(text, encoding="utf-8")
                    result = self.run_cli(str(path))
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")
                    self.assertTrue(result.stderr.startswith("error:"))
                    self.assertNotIn(directory, result.stderr)
                    self.assertNotIn(str(path), result.stderr)

    def test_cli_missing_file_fails_closed_without_leaking_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.json"
            result = self.run_cli(str(path))

            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr.startswith("error:"))
            self.assertNotIn(str(path), result.stderr)
            self.assertNotIn(directory, result.stderr)

    def test_cli_requires_an_input(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("usage:", result.stderr)


if __name__ == "__main__":
    unittest.main()
