"""Per-field presented-frame timings grouped by display interval maximum."""
import math

ALIASES = {
    "Next Drawable Wait Walltime Stats": "drawable_wait",
    "End-to-end Walltime Stats (CPU)": "cpu",
    "End-to-end Walltime Stats (GPU)": "gpu",
    "End-to-end Walltime Stats (Total)": "total",
    "GPU Done-to-Completion Walltime Stats": "gpu_completion",
    "On-GPU Walltime Stats": "on_gpu",
}
TOLERANCE, ERROR = 1e-9, "invalid input"


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except (OverflowError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _positive_int(value):
    return type(value) is int and 0 < value < 2**64


def _validate(windows):
    if not isinstance(windows, list):
        raise ValueError(ERROR)
    rows = []
    for row in windows:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise ValueError(ERROR)
        peak, presented = row
        peak = _finite(peak)
        if peak is None or peak <= 0 or not isinstance(presented, dict):
            raise ValueError(ERROR)
        frame_count = presented.get("Frame Count")
        if not _positive_int(frame_count):
            raise ValueError(ERROR)
        rows.append((peak, presented, frame_count))
    return rows


def _timing(presented, key, frame_count):
    timing = presented.get(key)
    if not isinstance(timing, dict):
        return None
    count = timing.get("Count")
    total = _finite(timing.get("Total (ms)"))
    maximum = _finite(timing.get("Max (ms)"))
    if (not _positive_int(count) or count != frame_count or total is None
            or maximum is None or total < 0 or maximum < 0):
        return None
    if key == "On-GPU Walltime Stats" and not total:
        return None
    tolerance = TOLERANCE * max(total, maximum)
    if maximum < total / count - tolerance or maximum > total + tolerance:
        return None
    return total, count, maximum


def _summary(rows, key):
    if not rows:
        return None
    timings = [_timing(presented, key, frame_count) for _, presented, frame_count in rows]
    if any(timing is None for timing in timings):
        return None
    totals, counts, maxima = zip(*timings)
    count_sum = sum(counts)
    try:
        mean = math.fsum(totals) / count_sum
    except OverflowError:
        try:
            mean = math.fsum(total / count_sum for total in totals)
        except OverflowError:
            return None
    if not math.isfinite(mean):
        return None
    # Use the maximum of this specific timing. Screen intervals define the
    # groups, but they say nothing about the time spent in each stage.
    ordered = sorted(maxima)
    middle = len(ordered) // 2
    median = ordered[middle]
    if len(ordered) % 2 == 0:
        lower = ordered[middle - 1]
        median = lower + (median - lower) / 2.0
    return {"mean_ms": mean, "median_peak_ms": median, "max_peak_ms": ordered[-1]}


def summarize_stages(windows):
    """Require every presentation in a group to have a timing before reporting it."""
    rows = _validate(windows)
    result = {}
    for name, less_than_50 in (("peak_ms_lt_50", True), ("peak_ms_ge_50", False)):
        selected = [row for row in rows if (row[0] < 50.0) == less_than_50]
        group = {"count": len(selected)}
        for key, alias in ALIASES.items():
            group[alias] = _summary(selected, key)
        result[name] = group
    return result
