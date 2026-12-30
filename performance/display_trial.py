"""Check individual display intervals during one foreground Diablo IV player pass."""
import argparse
from concurrent.futures import ThreadPoolExecutor, TimeoutError as WorkerTimeout
import json
import math
import statistics
import subprocess
import sys
import time

from . import drawables, memory_context, metal, window_trial

# Metal can report early windows without a layer configuration. Give it time
# on both sides of the shorter, independently timed event listener.
LEAD, TAIL = 10, 4
ISSUES = {
    "not foreground": "The game lost focus or sampling coverage.",
    "unexpected surface": "Expected one 2560 × 1440 drawable throughout.",
    "short sequence": "Fewer than 60 seconds of continuous display events.",
    "uncovered sequence": "Metal did not cover the entire event sequence.",
    "inconsistent measurements": "The two display measurements disagreed.",
    "discontinuous drawable events": "The event sequence had a gap or overlap.",
    "insufficient drawable events": "Check the opt-in launch and keep the game visible.",
}


class SamplingFailure(ValueError):
    """Report anonymous coverage evidence even when the pass has to be discarded."""

    def __init__(self, context):
        super().__init__("not foreground")
        self.quality = dict(context["sampling_quality"], samples=context["samples"],
                            foreground_samples=context["foreground_samples"])


def listen_pair(pid, total):
    if (type(pid) is not int or not 0 < pid < 2**31 or type(total) is not int
            or not 64 <= total - LEAD - TAIL <= 120):
        raise ValueError("invalid request")
    with ThreadPoolExecutor(1) as pool:
        aggregate = pool.submit(metal.listen, pid, total)
        time.sleep(LEAD)
        if aggregate.done():
            raise ValueError("listener ended early")
        try:
            intervals = drawables.listen(pid, total - LEAD - TAIL)
        except (OSError, ValueError, TypeError, OverflowError, RecursionError,
                subprocess.SubprocessError) as error:
            # Preserve the independent window measurement even if there are
            # no usable per-frame events. Never retain the underlying error.
            intervals = ISSUES.get(str(error), "No usable display event stream.")
        return aggregate.result(timeout=TAIL + 12), intervals


def stages(intervals, ratio):
    """Compare fields from the same event. These observations do not establish cause."""
    num, den = ratio
    groups = {"below_50_ms": [], "at_least_50_ms": []}
    for item in intervals:
        if any(type(value) not in (int, float) or not math.isfinite(value) or value < 0
               for value in (item.wait_ms, item.on_gpu_ms)):
            raise ValueError("invalid event duration")
        slow = (item.end - item.start) * num >= 50_000_000 * den
        groups["at_least_50_ms" if slow else "below_50_ms"].append(item)
    return {
        name: {
            "count": len(rows),
            "median_on_gpu_ms": statistics.median(r.on_gpu_ms for r in rows) if rows else None,
            "median_drawable_wait_ms": statistics.median(r.wait_ms for r in rows) if rows else None,
        } for name, rows in groups.items()
    }


def paired_summary(stream, pid, intervals, ratio):
    """Reject partial coverage. Never trim a slow frame to make the clocks agree."""
    summary = metal.summarize(stream, pid)
    individual = drawables.summarize(intervals, ratio)
    first = last = None
    for record in metal.process_records(stream, pid):
        layer = record["Layers"][0]
        if "Configuration" not in layer:
            continue
        start, last, *_ = metal.window_metrics(layer["Performance Stats"])
        if first is None:
            first = start
    num, den = ratio
    unit = den * 1_000_000_000
    start = intervals[0].start * num / unit
    end = intervals[-1].end * num / unit
    if first is None or start < first or end > last:
        raise ValueError("uncovered sequence")
    if (intervals[-1].end - intervals[0].start) * num < 60 * unit:
        raise ValueError("short sequence")
    if (len(intervals) > summary["interval_count"] or summary["maximum_interval_ms"] is None
            or individual["duration_ms"] > summary["sample_duration_ms"] + 0.001
            or individual["maximum_interval_ms"] > summary["maximum_interval_ms"] + 0.001):
        raise ValueError("inconsistent measurements")
    return {
        "drawable_px": summary["drawable_px"],
        "on_glass": individual,
        "same_event_timings": stages(intervals, ratio),
        "scored": False,
    }


def report(stream, pid, samples, intervals, ratio, *, keep_windows=False):
    context = window_trial.report(stream, pid, samples)
    if not context["complete_foreground"]:
        raise SamplingFailure(context)
    if context["drawable_px"] != [2560, 1440]:
        raise ValueError("unexpected surface")
    try:
        if isinstance(intervals, str):
            raise ValueError("insufficient drawable events")
        result = paired_summary(stream, pid, intervals, ratio)
    except ValueError as error:
        if not keep_windows:
            raise
        reason = ISSUES.get(str(error), "Unverified display intervals.")
        if isinstance(intervals, str) and intervals in ISSUES.values():
            reason = intervals
        result = {"on_glass": None, "individual_failure": reason, "scored": False}
    result["surrounding_windows"] = context
    return result


def capture(pid, seconds, *, memory=False):
    if type(seconds) is not int or not 64 <= seconds <= 120:
        raise ValueError("invalid request")
    rows = [] if memory else None
    pair, points = window_trial.sample(pid, "player", seconds + LEAD + TAIL, listen_pair, memory=rows)
    ratio = drawables.timebase()
    result = report(pair[0], pid, points, pair[1], ratio, keep_windows=True)
    if memory and result["on_glass"] is not None:
        try:
            result["memory"] = memory_context.display_memory(rows, pair[1], ratio)
        except ValueError:
            # Unavailable counters must never be interpreted as no memory pressure.
            result["memory"] = None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", required=True, type=int, help="Packaged player game process")
    parser.add_argument("--seconds", type=int, default=65, help="64 to 120 seconds of individual events")
    parser.add_argument("--memory", action="store_true", help="Also sample host VM counters and game footprint")
    args = parser.parse_args()
    print("Return to Diablo IV. Foreground checks start in five seconds.", file=sys.stderr, flush=True)
    try:
        time.sleep(5)
        result = capture(args.pid, args.seconds, memory=args.memory)
        print(json.dumps(result, allow_nan=False, indent=2))
        if result["on_glass"] is None:
            print("Aggregate windows only. Individual pass rejected.", file=sys.stderr)
            return 1
        if args.memory and result["memory"] is None:
            print("Frame summary only. Memory counters unavailable.", file=sys.stderr)
            return 1
    except SamplingFailure as error:
        print("No verified individual pass. Sampling coverage failed.", file=sys.stderr)
        print(json.dumps(error.quality, allow_nan=False), file=sys.stderr)
        return 1
    except (ValueError, OSError, TypeError, KeyError, IndexError, OverflowError, RecursionError,
            WorkerTimeout, subprocess.SubprocessError) as error:
        key = str(error)
        detail = ISSUES.get(key, window_trial.ISSUES.get(key, "Check the player, game focus and listeners."))
        if key == "invalid request":
            detail = "Use a valid game PID and 64 to 120 seconds."
        print("No verified individual pass.", detail, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
