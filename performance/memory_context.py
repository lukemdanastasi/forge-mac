"""Compare host VM counters with the measured display period. No raw data in reports."""
from bisect import bisect_left, bisect_right
import math

MIB = 1024 * 1024
PRESSURE = {1: "normal", 2: "warning", 4: "critical"}
DELTAS = {"swapins": "swapin_pages", "swapouts": "swapout_pages",
          "compressions": "compressed_pages", "decompressions": "decompressed_pages"}
FIELDS = ("footprint_bytes", "pressure", "swap_used_bytes", "compressor_bytes", *DELTAS)


def _number(value):
    return type(value) in (int, float) and 0 <= value < 2**64 and math.isfinite(value)


def _bracket(rows, start, end):
    if (type(rows) is not list or len(rows) < 2 or not _number(start) or not _number(end)
            or end <= start):
        raise ValueError("invalid memory period")
    previous = None
    times = []
    expected = {"time", *FIELDS}
    for row in rows:
        if (type(row) is not dict or set(row) != expected or not _number(row["time"])
                or any(type(row[k]) is not int or not 0 <= row[k] < 2**64 for k in FIELDS)
                or row["pressure"] not in PRESSURE):
            raise ValueError("invalid memory sample")
        if previous is not None and (row["time"] <= previous["time"] or any(
                row[field] < previous[field] for field in DELTAS)):
            raise ValueError("inconsistent memory counters")
        times.append(row["time"])
        previous = row
    left, right = bisect_right(times, start) - 1, bisect_left(times, end)
    if left < 0 or right >= len(rows) or any(times[i + 1] - times[i] > 0.25 for i in range(left, right)):
        raise ValueError("incomplete memory coverage")
    return rows[left:right + 1]


def _summary(selected):
    first, last = selected[0], selected[-1]
    return {
        "sample_count": len(selected),
        "bracket_seconds": last["time"] - first["time"],
        "pressure_samples": {label: sum(p["pressure"] == key for p in selected)
                             for key, label in PRESSURE.items()},
        "peak_footprint_mib": max(p["footprint_bytes"] for p in selected) / MIB,
        "peak_compressor_mib": max(p["compressor_bytes"] for p in selected) / MIB,
        "peak_swap_used_mib": max(p["swap_used_bytes"] for p in selected) / MIB,
        "swap_change_mib": (last["swap_used_bytes"] - first["swap_used_bytes"]) / MIB,
        **{name: last[key] - first[key] for key, name in DELTAS.items()},
    }


def summarize_memory(rows, start, end):
    """Use the outer sample bracket. Never interpolate page counts or missing readings."""
    return _summary(_bracket(rows, start, end))


def _activity(bins):
    # Each sample pair appears once. Even multiple long frames inside one
    # sample pair cannot cause the same swap operation to be counted twice.
    return {
        "sample_pairs": len(bins),
        "seconds": math.fsum(b["time"] - a["time"] for a, b in bins),
        "pairs_with_pressure": sum(a["pressure"] != 1 or b["pressure"] != 1 for a, b in bins),
        "pairs_with_swap": sum(a["swapins"] != b["swapins"] or a["swapouts"] != b["swapouts"]
                               for a, b in bins),
        **{name: sum(b[key] - a[key] for a, b in bins) for key, name in DELTAS.items()},
    }


def display_memory(rows, intervals, ratio):
    """Compare shared system activity near long frames with the rest of the same pass."""
    from .drawables import display_ms

    display_ms(intervals, ratio)  # Check monotonicity and continuity before matching clocks.
    num, den = ratio
    unit = den * 1_000_000_000
    selected = _bracket(rows, intervals[0].start * num / unit, intervals[-1].end * num / unit)
    long_frames = [(r.start * num / unit, r.end * num / unit) for r in intervals
                   if (r.end - r.start) * num >= 50_000_000 * den]
    return _partition(selected, long_frames, "overlapping_50ms_or_longer")


def window_memory(rows, windows):
    """Use reporting windows only after the Metal and foreground checks have passed."""
    selected = _bracket(rows, windows[0]["start"], windows[-1]["end"])
    slow = [(w["start"], w["end"]) for w in windows if w["peak_ms"] >= 50.0]
    return _partition(selected, slow, "overlapping_windows_with_50ms_peak")


def _partition(selected, spans, label):
    near, other = [], []
    index = 0
    for a, b in zip(selected, selected[1:]):
        while index < len(spans) and spans[index][1] <= a["time"]:
            index += 1
        overlap = index < len(spans) and spans[index][0] < b["time"]
        (near if overlap else other).append((a, b))
    return {
        **_summary(selected),
        label: _activity(near),
        "other": _activity(other),
        "scope": "Selected process footprint. Pressure, swap and compression are system-wide.",
    }
