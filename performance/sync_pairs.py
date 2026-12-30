"""Compare synthetic Win64 event timings in alternating AB/BA pairs.

Take nearest-rank percentiles for each run, then the median across runs.
max_us is the median of the run maxima. Count strict p99 wins on raw ticks
and compute reductions within adjacent pairs before taking their median.
"""

from fractions import Fraction
from statistics import median

__all__ = ["summarize_pairs"]

_ROW_KEYS = frozenset({"mode", "workers", "frequency_hz", "ticks"})
_MODES = frozenset({"default", "msync"})
_WORKERS = frozenset({1, 4, 8})
_MICROSECONDS_PER_SECOND = 1_000_000


def _positive_int(value, field):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError(f"{field} must be a positive signed 64-bit integer")
    return value


def _nearest_rank(sorted_ticks, percentile):
    n = len(sorted_ticks)
    rank = (percentile * n + 99) // 100
    return sorted_ticks[rank - 1]


def _validate_row(row):
    if not isinstance(row, dict):
        raise ValueError("each row must be a dict")
    if set(row.keys()) != _ROW_KEYS:
        raise ValueError(
            "each row must contain exactly mode, workers, frequency_hz, and ticks"
        )

    mode = row["mode"]
    if not isinstance(mode, str) or mode not in _MODES:
        raise ValueError("mode must be 'default' or 'msync'")

    workers = row["workers"]
    if type(workers) is not int or workers not in _WORKERS:
        raise ValueError("workers must be one of 1, 4, or 8")

    frequency_hz = _positive_int(row["frequency_hz"], "frequency_hz")

    ticks = row["ticks"]
    if not isinstance(ticks, list):
        raise ValueError("ticks must be a list")
    if len(ticks) < 100:
        raise ValueError("ticks must contain at least 100 samples")
    for tick in ticks:
        _positive_int(tick, "each tick")

    return mode, workers, frequency_hz, ticks


def summarize_pairs(rows):
    """Accept one list with matched worker count, tick rate and sample size.

    Each row has exactly mode (default or msync), workers (1, 4 or 8),
    frequency_hz and ticks (at least 100 positive QPC deltas).
    """
    if not isinstance(rows, list) or len(rows) < 8 or len(rows) % 4:
        raise ValueError("expected an even number of complete pairs, at least four")

    normalized = [_validate_row(row) for row in rows]
    _, workers, frequency_hz, first_ticks = normalized[0]
    samples_per_run = len(first_ticks)
    summaries = {mode: [] for mode in _MODES}
    previous_first = None
    reductions = []

    for first, second in zip(normalized[::2], normalized[1::2]):
        if first[0] == second[0] or first[0] == previous_first:
            raise ValueError("pair order must alternate AB BA or BA AB")
        previous_first = first[0]
        p99 = {}
        for mode, count, frequency, ticks in (first, second):
            if (count, frequency, len(ticks)) != (workers, frequency_hz, samples_per_run):
                raise ValueError("all rows must share workers, frequency and sample count")
            ordered = sorted(ticks)
            stats = {f"p{q}": _nearest_rank(ordered, q) for q in (50, 95, 99)}
            stats["max"] = ordered[-1]
            summaries[mode].append(stats)
            p99[mode] = stats["p99"]
        reductions.append(Fraction(100 * (p99["default"] - p99["msync"]), p99["default"]))

    def summary(mode):
        runs = summaries[mode]
        scale = Fraction(_MICROSECONDS_PER_SECOND, frequency_hz)
        return {key + "_us": float(median(run[key] * scale for run in runs)) for key in runs[0]}

    return {
        "pairs": len(reductions),
        "workers": workers,
        "samples_per_run": samples_per_run,
        "default": summary("default"),
        "msync": summary("msync"),
        "median_p99_reduction_pct": float(median(reductions)),
        "strict_p99_improvements": sum(change > 0 for change in reductions),
    }
