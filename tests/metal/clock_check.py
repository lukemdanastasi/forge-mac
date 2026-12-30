"""Calibrate external display events against this fixture's Metal callbacks."""
import argparse
from bisect import bisect_left
import json
import math
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from performance import display_trial, drawables

PROBE = ROOT / "build/metal-probe"


def verify(intervals, callbacks, ratio, offset=0):
    """Match every endpoint by host time. Never search for similar frame rates."""
    if (type(offset) is not int or not 0 <= offset < 2**63
            or not isinstance(callbacks, list) or not 2 <= len(callbacks) <= 8192
            or any(type(t) not in (float, int) or not math.isfinite(t) or t < 0 for t in callbacks)):
        raise ValueError("invalid callbacks")
    times = drawables.display_ms(intervals, ratio)
    num, den = ratio
    scale = 1_000_000_000 * den / num
    ticks = [round(t * scale) + offset for t in callbacks if t]
    if len(ticks) < 2 or any(b <= a for a, b in zip(ticks, ticks[1:])):
        raise ValueError("unordered callbacks")
    # Count unpresented drawables. Keep the entire interval across them and
    # compare both endpoints. A mid-pass zero still fails the clean check.
    zeros = len(callbacks) - len(ticks)
    before = next(i for i, value in enumerate(callbacks) if value > 0)
    endpoints = [intervals[0].start] + [row.end for row in intervals]
    first = bisect_left(ticks, endpoints[0] - 2)
    subset = ticks[first:first + len(endpoints)]
    if len(subset) != len(endpoints) or any(abs(a - b) > 2 for a, b in zip(subset, endpoints)):
        raise ValueError("callback timestamps disagree")
    return {
        "source": "Native Metal test window only",
        "matched_intervals": len(intervals), "initial_zeros": before,
        "later_zeros": zeros - before, "clean_calibration": zeros == before,
        "max_endpoint_difference_ticks": max(abs(a - b) for a, b in zip(subset, endpoints)),
        "maximum_interval_ms": max(b - a for a, b in zip(times, times[1:])),
        "duration_ms": times[-1],
    }


def run(pause, paired=False):
    if type(pause) is not int or pause not in (0, 200, 1600) or PROBE.resolve() != PROBE or not PROBE.is_file():
        raise ValueError("invalid fixture")
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "FORGE_COMPARE_GLASS": "1",
           "METAL_PERFORMANCE_PER_FRAME_SIGNPOSTS": "1"}
    if paired:
        env["FORGE_PAIRED_LISTENERS"] = "1"
    with subprocess.Popen([PROBE, "--pause-ms", str(pause)], env=env, cwd=ROOT,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        try:
            time.sleep(1.25)
            if child.poll() is not None:
                raise ValueError("probe ended")
            if paired:
                stream, events = display_trial.listen_pair(child.pid, 65 + display_trial.LEAD + display_trial.TAIL)
                if isinstance(events, str):
                    raise ValueError("missing paired events")
            else:
                events = drawables.listen(child.pid, 11)
            raw, _ = child.communicate(timeout=8)
        finally:
            if child.poll() is None:
                child.terminate()
    if child.returncode:
        raise ValueError("fixture failed")
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {"samples", "offset"}:
        raise ValueError("invalid calibration")
    ratio = drawables.timebase()
    result = verify(events, data["samples"], ratio, data["offset"])
    if paired:
        summary = display_trial.paired_summary(stream, child.pid, events, ratio)
        if summary["drawable_px"] != [2560, 1440] or (pause and not summary["on_glass"]["at_least_100_ms"]):
            raise ValueError("missing fixture evidence")
        result["paired"] = summary
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pause-ms", choices=(0, 200, 1600), type=int, required=True)
    parser.add_argument("--paired", action="store_true", help="Use both listeners on an 84-second 1440p test.")
    try:
        args = parser.parse_args()
        result = run(args.pause_ms, args.paired)
        print(json.dumps(result, allow_nan=False, indent=2))
        if not result["clean_calibration"]:
            sys.exit(1)
    except (OSError, ValueError, TypeError, OverflowError, RecursionError, subprocess.SubprocessError):
        parser.exit(1, "No verified display events. Check the test window and the scoped system listener.\n")
