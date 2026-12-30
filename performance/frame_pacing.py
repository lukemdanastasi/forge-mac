"""Offline frame-pacing analysis for explicit, normalised single-layer JSON.

This module deliberately does not import or parse Metal traces. It accepts a
small, strict JSON document containing one presentation layer's timestamps in
milliseconds and returns aggregate metrics only. Any malformed, incomplete or
unreliable input fails closed.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

INPUT_SCHEMA = "forge.frame-pacing/1"
REPORT_SCHEMA = "forge.frame-pacing-report/1"
MIN_SCORED_DURATION_MS = 60_000.0
LONG_FRAME_MS = 50.0
RUN_KINDS = ("first", "warm")

_ROOT_KEYS = {"schema", "units", "run", "target", "layers"}
_RUN_KEYS = {"kind"}
_TARGET_KEYS = {"refresh_hz", "fps"}
_LAYER_KEYS = {"name", "timestamps_ms", "integrity"}
_INTEGRITY_KEYS = {"gaps", "drops", "missing_samples", "display_changes"}

_SUMMARY_METRIC_KEYS = (
    "average_fps",
    "p95_frame_time_ms",
    "p99_frame_time_ms",
    "one_percent_low_fps",
    "hitches_per_minute",
    "hitch_count",
    "long_frame_count_50ms",
)


class FramePacingError(ValueError):
    """Base error for rejected input or failed analysis."""


class ValidationError(FramePacingError):
    """Raised when an input document is malformed or unreliable."""


def _require_object(value: Any, expected_keys: set[str], where: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ValidationError(f"{where} must be an object")
    keys = set(value)
    missing = sorted(expected_keys - keys)
    if missing:
        raise ValidationError(f"{where} is missing required field(s): {', '.join(missing)}")
    unknown = sorted(keys - expected_keys)
    if unknown:
        raise ValidationError(f"{where} has unexpected fields")
    return value


def _require_finite_number(value: Any, where: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{where} must be a number")
    try:
        number = float(value)
    except (OverflowError, ValueError):
        raise ValidationError(f"{where} must be a finite number") from None
    if not math.isfinite(number):
        raise ValidationError(f"{where} must be finite")
    if positive and not number > 0.0:
        raise ValidationError(f"{where} must be greater than zero")
    return number


def _require_zero_count(value: Any, where: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{where} must be an integer count")
    if value != 0:
        raise ValidationError(f"{where} must be 0 for a reliable run")


def _validate_document(document: Any) -> dict[str, Any]:
    root = _require_object(document, _ROOT_KEYS, "input")

    if root["schema"] != INPUT_SCHEMA:
        raise ValidationError(f"input.schema must be {INPUT_SCHEMA!r}")
    if root["units"] != "ms":
        raise ValidationError("input.units must be 'ms'")

    run = _require_object(root["run"], _RUN_KEYS, "input.run")
    run_kind = run["kind"]
    if not isinstance(run_kind, str) or run_kind not in RUN_KINDS:
        raise ValidationError("input.run.kind must be 'first' or 'warm'")

    target = _require_object(root["target"], _TARGET_KEYS, "input.target")
    refresh_hz = _require_finite_number(
        target["refresh_hz"], "input.target.refresh_hz", positive=True
    )
    target_fps = _require_finite_number(
        target["fps"], "input.target.fps", positive=True
    )

    layers = root["layers"]
    if not isinstance(layers, list):
        raise ValidationError("input.layers must be a list")
    if len(layers) != 1:
        raise ValidationError("input.layers must contain exactly one layer")

    layer = _require_object(layers[0], _LAYER_KEYS, "input.layers[0]")
    name = layer["name"]
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("input.layers[0].name must be a non-empty string")

    integrity = _require_object(
        layer["integrity"], _INTEGRITY_KEYS, "input.layers[0].integrity"
    )
    for field in sorted(_INTEGRITY_KEYS):
        _require_zero_count(
            integrity[field], f"input.layers[0].integrity.{field}"
        )

    raw_timestamps = layer["timestamps_ms"]
    if not isinstance(raw_timestamps, list):
        raise ValidationError("input.layers[0].timestamps_ms must be a list")
    if len(raw_timestamps) < 2:
        raise ValidationError(
            "input.layers[0].timestamps_ms must contain at least two timestamps"
        )

    timestamps: list[float] = []
    previous: float | None = None
    for index, raw in enumerate(raw_timestamps):
        current = _require_finite_number(
            raw, f"input.layers[0].timestamps_ms[{index}]"
        )
        if previous is not None and not current > previous:
            raise ValidationError(
                "input.layers[0].timestamps_ms must be strictly increasing"
            )
        timestamps.append(current)
        previous = current

    return {
        "run_kind": run_kind,
        "refresh_hz": refresh_hz,
        "target_fps": target_fps,
        "timestamps": timestamps,
    }


def _nearest_rank(sorted_values: Sequence[float], numerator: int, denominator: int) -> float:
    """Nearest-rank percentile using exact integer rank arithmetic."""
    count = len(sorted_values)
    rank = (numerator * count + denominator - 1) // denominator
    return sorted_values[rank - 1]


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    count = len(ordered)
    middle = count // 2
    if count % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def analyze_run(document: Any) -> dict[str, Any]:
    """Validate one normalised input document and return its aggregate report."""
    parsed = _validate_document(document)

    timestamps: list[float] = parsed["timestamps"]
    intervals: list[float] = []
    for index in range(1, len(timestamps)):
        interval = timestamps[index] - timestamps[index - 1]
        if not math.isfinite(interval) or not interval > 0.0:
            raise ValidationError(
                "input.layers[0].timestamps_ms produced an invalid interval"
            )
        intervals.append(interval)

    try:
        total_ms = math.fsum(intervals)
    except OverflowError:
        raise ValidationError("duration outside supported range") from None
    if not math.isfinite(total_ms) or not total_ms > 0.0:
        raise ValidationError("input.layers[0].timestamps_ms has an invalid duration")

    count = len(intervals)
    sorted_intervals = sorted(intervals)
    slowest_count = (count + 99) // 100
    slowest_mean_ms = math.fsum(sorted_intervals[-slowest_count:]) / slowest_count

    refresh_hz = parsed["refresh_hz"]
    target_fps = parsed["target_fps"]
    hitch_threshold_ms = 2000.0 / refresh_hz
    hitch_count = sum(1 for interval in intervals if interval >= hitch_threshold_ms)
    long_frame_count = sum(1 for interval in intervals if interval >= LONG_FRAME_MS)

    rates = (1000.0 / target_fps, hitch_threshold_ms, 1000.0 * count / total_ms,
             1000.0 / slowest_mean_ms, hitch_count * 60_000.0 / total_ms)
    if not all(map(math.isfinite, rates)):
        raise ValidationError("metrics outside supported range")
    scored = total_ms >= MIN_SCORED_DURATION_MS
    return {
        "run_kind": parsed["run_kind"],
        "units": "ms",
        "target_refresh_hz": refresh_hz,
        "target_fps": target_fps,
        "frame_budget_ms": 1000.0 / target_fps,
        "sample_duration_ms": total_ms,
        "interval_count": count,
        "scored": scored,
        "unscored_reason": None if scored else "sample_shorter_than_60_seconds",
        "metrics": {
            "average_fps": 1000.0 * count / total_ms,
            "p95_frame_time_ms": _nearest_rank(sorted_intervals, 95, 100),
            "p99_frame_time_ms": _nearest_rank(sorted_intervals, 99, 100),
            "one_percent_low_fps": 1000.0 / slowest_mean_ms,
            "hitch_count": hitch_count,
            "hitches_per_minute": hitch_count * 60_000.0 / total_ms,
            "hitch_threshold_ms": hitch_threshold_ms,
            "long_frame_count_50ms": long_frame_count,
        },
    }


def _summarize(values: Iterable[float]) -> dict[str, float]:
    numbers = [float(value) for value in values]
    return {
        "median": _median(numbers),
        "min": min(numbers),
        "max": max(numbers),
    }


def _group_summary(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    scored_runs = [run for run in runs if run["scored"]]
    summary: dict[str, Any] = {
        "run_count": len(runs),
        "scored_run_count": len(scored_runs),
        "unscored_run_count": len(runs) - len(scored_runs),
        "metrics": None,
    }
    if scored_runs:
        summary["metrics"] = {
            key: _summarize(run["metrics"][key] for run in scored_runs)
            for key in _SUMMARY_METRIC_KEYS
        }
    return summary


def build_report(documents: Sequence[Any]) -> dict[str, Any]:
    """Analyze one or more runs and keep first and warm runs in separate groups."""
    if not documents:
        raise ValidationError("at least one input run is required")
    runs = [analyze_run(document) for document in documents]
    if len({(r["target_refresh_hz"], r["target_fps"]) for r in runs}) != 1:
        raise ValidationError("all runs must have the same refresh rate and target FPS")
    return {
        "schema": REPORT_SCHEMA,
        "runs": runs,
        "groups": {
            kind: _group_summary([run for run in runs if run["run_kind"] == kind])
            for kind in RUN_KINDS
        },
    }


def parse_json_document(text: str) -> Any:
    """Parse strict JSON, rejecting duplicate keys and non-finite constants."""

    def reject_constant(token: str) -> Any:
        raise ValueError(f"invalid JSON constant {token}")

    def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON object key")
            result[key] = value
        return result

    try:
        return json.loads(
            text,
            parse_constant=reject_constant,
            object_pairs_hook=reject_duplicate_keys,
        )
    except (RecursionError, ValueError):
        raise ValidationError("invalid JSON input") from None


def load_document(path: str | Path) -> Any:
    """Read and parse one JSON document, without exposing its path in errors."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except UnicodeError:
        raise ValidationError("expected UTF-8 JSON") from None
    except OSError as exc:
        reason = exc.strerror or "I/O error"
        raise FramePacingError(f"cannot read input: {reason}") from None
    return parse_json_document(text)


def _dump_report(report: Mapping[str, Any], *, pretty: bool) -> str:
    if pretty:
        return json.dumps(report, indent=2, sort_keys=True, allow_nan=False)
    return json.dumps(
        report, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m performance.frame_pacing",
        description=(
            "Analyze normalised single-layer frame timestamp JSON and emit "
            "aggregate frame-pacing metrics."
        ),
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="pretty-print the aggregate JSON report",
    )
    parser.add_argument(
        "inputs",
        nargs="+",
        metavar="INPUT.json",
        help="one or more normalised frame-pacing input files",
    )
    args = parser.parse_args(argv)

    documents: list[Any] = []
    try:
        for index, path in enumerate(args.inputs, 1):
            try:
                documents.append(load_document(path))
            except FramePacingError as exc:
                raise FramePacingError(f"input #{index}: {exc}") from None
        report = build_report(documents)
    except FramePacingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(_dump_report(report, pretty=args.pretty))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
