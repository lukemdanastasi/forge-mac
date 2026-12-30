"""Relate validated Metal windows to samples of cumulative CPU and read counters."""
import bisect
import math

_WINDOW_KEYS = {"start", "end", "peak_ms", "gpu_max_ms"}
_SAMPLE_KEYS = {"time", "cpu_s", "bytes_read", "foreground"}
_TOL, _EDGE, _MIB, _100_MIB = 1e-5, 0.25, 1024.0 * 1024.0, 100 * 1024 * 1024
_LOW, _HIGH = "peak_ms_lt_50", "peak_ms_ge_50"


def _bad():
    raise ValueError("invalid window or sample")


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _bad()
    try:
        number = float(value)
    except (OverflowError, ValueError):
        _bad()
    if not math.isfinite(number) or number < 0:
        _bad()
    return number


def _positive(value):
    number = _num(value)
    if number <= 0:
        _bad()
    return number


def _validate(windows, samples):
    if type(windows) is not list or type(samples) is not list:
        _bad()
    checked, previous_start, previous_end = [], None, None
    for row in windows:
        if type(row) is not dict or len(row) != 4 or set(row) != _WINDOW_KEYS:
            _bad()
        start, end = _num(row["start"]), _num(row["end"])
        if end <= start:
            _bad()
        if previous_end is not None and (start <= previous_start or end <= previous_end
                                         or abs(start - previous_end) > _TOL):
            _bad()
        gpu = row["gpu_max_ms"]
        checked.append((start, end, _positive(row["peak_ms"]), None if gpu is None else _positive(gpu)))
        previous_start, previous_end = start, end
    times, cpus, reads, foregrounds = [], [], [], []
    previous_time = previous_cpu = previous_read = None
    for row in samples:
        if type(row) is not dict or len(row) != 4 or set(row) != _SAMPLE_KEYS:
            _bad()
        time, cpu, read, foreground = _num(row["time"]), _num(row["cpu_s"]), row["bytes_read"], row["foreground"]
        if type(read) is not int or not 0 <= read < 2**64:
            _bad()
        if type(foreground) is not bool:
            _bad()
        if previous_time is not None and (time <= previous_time or cpu < previous_cpu or read < previous_read):
            _bad()
        times.append(time)
        cpus.append(cpu)
        reads.append(read)
        foregrounds.append(foreground)
        previous_time, previous_cpu, previous_read = time, cpu, read
    return checked, times, cpus, reads, foregrounds


def _median(values):
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    lower = ordered[middle - 1]
    return lower + (ordered[middle] - lower) / 2.0


def _group(rows):
    if not rows:
        return {"count": 0, "median_inner_read_mib": None, "median_outer_rate_mib_s": None,
                "median_cpu_s_per_s": None, "max_peak_ms": None, "median_gpu_max_ms": None,
                "inner_reads_ge_100mib": 0}
    gpus = [row[4] for row in rows]
    return {
        "count": len(rows),
        "median_inner_read_mib": _median([row[0] for row in rows]),
        "median_outer_rate_mib_s": _median([row[1] for row in rows]),
        "median_cpu_s_per_s": _median([row[2] for row in rows]),
        "max_peak_ms": max(row[3] for row in rows),
        "median_gpu_max_ms": _median(gpus) if all(g is not None for g in gpus) else None,
        "inner_reads_ge_100mib": sum(row[5] for row in rows),
    }


def summarize_windows(windows, samples):
    """Compare windows above and below 50 ms, excluding unreliable brackets.

    Inner totals use only samples inside the window. Outer rates include
    the edge intervals and use the actual elapsed time of the bracket.
    Adjacent outer intervals may overlap. Never sum their byte counts.
    """
    checked, times, cpus, reads, foregrounds = _validate(windows, samples)
    groups = {_LOW: [], _HIGH: []}
    excluded = 0
    for start, end, peak, gpu in checked:
        left = bisect.bisect_right(times, start) - 1
        right = bisect.bisect_left(times, end)
        if left < 0 or right == len(times):
            excluded += 1
            continue
        if start - times[left] > _EDGE or times[right] - end > _EDGE:
            excluded += 1
            continue
        if any(times[i + 1] - times[i] > _EDGE for i in range(left, right)):
            excluded += 1
            continue
        if any(not foregrounds[i] for i in range(left, right + 1)):
            excluded += 1
            continue
        first, last = bisect.bisect_left(times, start), bisect.bisect_right(times, end) - 1
        if last <= first:
            excluded += 1
            continue
        inner_bytes = reads[last] - reads[first]
        elapsed = times[right] - times[left]
        groups[_LOW if peak < 50.0 else _HIGH].append((
            inner_bytes / _MIB,
            _num((reads[right] - reads[left]) / _MIB / elapsed),
            _num((cpus[right] - cpus[left]) / elapsed),
            peak, gpu, int(inner_bytes >= _100_MIB),
        ))
    return {"total": len(checked), "excluded": excluded,
            "groups": {name: _group(rows) for name, rows in groups.items()}}
