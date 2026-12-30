"""Read the measured on-glass intervals emitted by one Metal process on macOS 27.

Only the fixture and a separately verified foreground session can supply a PID.
Do not save the system log stream. In particular, never use log arrival time,
submission time or a rolling frame rate as a substitute for a display timestamp.
"""
import ctypes
from dataclasses import dataclass
import json
import math
import re
import subprocess

from .metal import unique_fields

PREDICATE = ('type == "signpostEvent" AND subsystem == "com.apple.FramePacing" '
             'AND category == "PerDrawable" AND signpostName == "OnGlassDrawableInterval"')
CLOCK = re.compile(r"#(begin_time|end_time)#_##_#([0-9]{1,20})##__##")
EVENT_FIELDS = {"eventType": "signpostEvent", "subsystem": "com.apple.FramePacing",
                "category": "PerDrawable", "signpostName": "OnGlassDrawableInterval",
                "signpostType": "event"}


@dataclass(frozen=True, repr=False)
class Interval:
    start: int
    end: int
    on_gpu_ms: float
    wait_ms: float


def timebase():
    """Return the host Mach tick duration in nanoseconds as an integer ratio."""
    class Ratio(ctypes.Structure):
        _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]

    ratio = Ratio()
    info = ctypes.CDLL("/usr/lib/libSystem.B.dylib").mach_timebase_info
    info.argtypes = [ctypes.POINTER(Ratio)]
    info.restype = ctypes.c_int
    if info(ctypes.byref(ratio)) or not ratio.numer or not ratio.denom:
        raise ValueError("invalid Mach timebase")
    return ratio.numer, ratio.denom


def listen(pid, seconds):
    if type(pid) is not int or not 0 < pid < 2**31 or type(seconds) is not int or not 4 <= seconds <= 120:
        raise ValueError("invalid request")
    command = ["/usr/bin/log", "stream", "--signpost", "--level", "debug", "--metric",
               "--process", str(pid), "--predicate", PREDICATE, "--style", "ndjson",
               "--no-backtrace", "--timeout", str(seconds)]
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=seconds + 8, check=True)
    if result.stderr:
        raise ValueError("listener warning")
    return parse_events(result.stdout, pid)


def _duration(message, name):
    matches = re.findall(r"^" + re.escape(name) + r" = ([0-9]{1,8}\.[0-9]{3})ms$", message, re.M)
    if len(matches) != 1:
        raise ValueError("invalid duration")
    return float(matches[0])


def parse_events(raw, pid):
    """Validate one unbroken sequence. Only timing fields survive parsing."""
    if type(pid) is not int or not 0 < pid < 2**31 or not isinstance(raw, bytes) or len(raw) > 64 << 20:
        raise ValueError("invalid stream")
    intervals = []
    layer = None
    finished = False
    for line in raw.split(b"\n"):
        if not line or (not intervals and line.startswith(b"Filtering the log data using ")):
            continue
        if finished or len(line) > 32768:
            raise ValueError("unexpected record")
        row = json.loads(line, object_pairs_hook=unique_fields)
        if isinstance(row, dict) and set(row) == {"count", "finished"}:
            if (type(row["finished"]) is not int or row["finished"] != 1
                    or type(row["count"]) is not int or row["count"] != len(intervals)):
                raise ValueError("listener count mismatch")
            finished = True
            continue
        if (not isinstance(row, dict) or type(row.get("processID")) is not int or row["processID"] != pid
                or any(row.get(key) != expected for key, expected in EVENT_FIELDS.items())):
            raise ValueError("unexpected event")
        current = row.get("signpostID")
        if type(current) is not int or not 0 < current < 2**64 or (layer is not None and current != layer):
            raise ValueError("invalid layer")
        layer = current
        message = row.get("eventMessage")
        if not isinstance(message, str):
            raise ValueError("missing timing")
        fields = CLOCK.findall(message)
        if [name for name, _ in fields] != ["begin_time", "end_time"]:
            raise ValueError("invalid endpoints")
        first, last = (int(value) for _, value in fields)
        if not 1 < first < last < 2**64:
            raise ValueError("invalid interval")
        # The observed signpost range is inclusive. The next range starts
        # exactly one tick after the previous endpoint. Do not join gaps.
        if intervals and first != intervals[-1].end + 1:
            raise ValueError("discontinuous drawable events")
        intervals.append(Interval(first - 1, last, _duration(message, "Total On-GPU Time"),
                                  _duration(message, "NextDrawable Wait")))
    if not finished or len(intervals) < 2:
        raise ValueError("insufficient drawable events")
    return intervals


def display_ms(intervals, ratio):
    """Normalise before converting to float so large host clocks do not lose precision."""
    numerator, denominator = ratio
    if not intervals or any(type(k) is not int or not 0 < k < 2**32 for k in ratio):
        raise ValueError("invalid clock or sequence")
    base = previous = intervals[0].start
    result = [0.0]
    for interval in intervals:
        if interval.start != previous or interval.end <= previous:
            raise ValueError("invalid sequence")
        stamp = (interval.end - base) * numerator / (denominator * 1_000_000)
        if not math.isfinite(stamp) or stamp <= result[-1]:
            raise ValueError("unusable clock")
        result.append(stamp)
        previous = interval.end
    return result


def summarize(intervals, ratio):
    """Diagnostic intervals for the 60 Hz test. Never expose raw events."""
    duration_ms = display_ms(intervals, ratio)[-1]
    num, den = ratio
    ticks = [event.end - event.start for event in intervals]
    ordered = sorted(ticks)
    size = len(ordered)
    slowest = (size + 99) // 100
    scale = num / (den * 1_000_000)

    def rank(percent):
        return ordered[(size * percent + 99) // 100 - 1] * scale

    # Test thresholds as integer ratios, independent of decimal rounding.
    def count_ms(bound):
        return sum(t * num >= bound * den * 1_000_000 for t in ticks)

    # Match the offline definition at the 60 Hz target without rounding a
    # two-refresh interval to 33.33 ms before testing it.
    hitches = sum(t * num * 60 >= 2_000_000_000 * den for t in ticks)
    return {
        "source": "Metal on-glass drawable intervals",
        "interval_count": size, "duration_ms": duration_ms,
        "average_fps": 1000 * size / duration_ms,
        "p95_ms": rank(95), "p99_ms": rank(99),
        "one_percent_low_fps": 1000 * slowest / (sum(ordered[-slowest:]) * scale),
        "maximum_interval_ms": ordered[-1] * scale,
        "target_refresh_hz": 60, "hitch_count": hitches,
        "hitches_per_minute": 60_000 * hitches / duration_ms,
        "at_least_50_ms": count_ms(50), "at_least_100_ms": count_ms(100),
        "at_least_50_ms_per_minute": 60_000 * count_ms(50) / duration_ms,
        "scored": False,
    }
