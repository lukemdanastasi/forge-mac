"""Compare game resource use in Metal windows above and below 50 ms."""
import argparse
from concurrent.futures import ThreadPoolExecutor, TimeoutError as WorkerTimeout
import json
from pathlib import Path
import subprocess
import sys
import time

from . import memory_context, metal
from .stage_times import summarize_stages
from .window_context import summarize_windows

ROOT = Path(__file__).resolve().parents[1]
SAMPLER = ROOT / "build/window-sampler"
RUNTIMES = ("player", "development", "crossover")
# The listener and OS can include paths and identifiers in exception text.
# Print a fixed message for known conditions, never echo the exception.
ISSUES = {
    "no matching foreground game": "No visible foreground game matched the chosen runtime and PID.",
    "build the sampler first": "Run make build/window-sampler from the checkout.",
    "invalid request": "Use a valid game PID and a duration between 10 and 180 seconds.",
    "game or sampler changed": "The selected game or sampler stopped during the pass.",
    "invalid interval coverage": "Metal reported incomplete display intervals.",
    "missing display maximum": "Metal omitted a display maximum.",
    "discontinuous reporting windows": "Metal reported a gap or overlap between windows.",
    "ambiguous layer": "Metal did not report a unique layer.",
    "layer or display changed": "Metal reported a layer or display change.",
    "empty capture": "Metal did not report any measured intervals.",
}


def parse_samples(text, memory=None):
    rows = []
    for line in text.splitlines():
        fields = line.split()
        if memory is not None:
            extras = fields[4:]
            fields = fields[:4]
            if extras == ["unavailable"]:
                memory.append(None)
            elif (len(extras) == len(memory_context.FIELDS)
                  and all(len(v) <= 20 and v.isascii() and v.isdecimal() for v in extras)):
                memory.append(dict(zip(memory_context.FIELDS, map(int, extras)), time=float(fields[0])))
            else:
                raise ValueError("invalid memory row")
        if len(fields) != 4 or fields[3] not in ("0", "1") or not fields[2].isdecimal():
            raise ValueError("invalid sampler row")
        rows.append(dict(time=float(fields[0]), cpu_s=float(fields[1]), bytes_read=int(fields[2]),
                         foreground=fields[3] == "1"))
    if len(rows) < 2:
        raise ValueError("incomplete sampler")
    return rows


def report(stream, pid, samples, *, memory=None):
    """Return no raw clock values, game identifiers, paths or per-window records."""
    summary = metal.summarize(stream, pid)
    windows, stages = [], []
    # summarize() has already required one unchanged, continuous layer. Keep
    # this optional diagnostic off the critical path of normal measurements.
    for record in metal.process_records(stream, pid):
        layer = record["Layers"][0]
        if "Configuration" not in layer:
            continue
        stats = layer["Performance Stats"]
        start, end, _, _, _, peak = metal.window_metrics(stats)
        gpu = metal.gpu_walltime(stats)
        if peak is None:
            raise ValueError("missing display maximum")
        windows.append(dict(start=start, end=end, peak_ms=peak, gpu_max_ms=gpu[2] if gpu else None))
        stages.append((peak, stats["Presented Frame Stats"]))
    if len(windows) != summary["windows"]:
        raise ValueError("inconsistent window count")
    context = summarize_windows(windows, samples)
    foreground = sum(point["foreground"] for point in samples)
    gap = max(y["time"] - x["time"] for x, y in zip(samples, samples[1:]))
    start_covered = samples[0]["time"] <= windows[0]["start"]
    end_covered = samples[-1]["time"] >= windows[-1]["end"]
    full = (context["excluded"] == 0 and foreground == len(samples) and gap <= 0.25
            and start_covered and end_covered)
    result = {
        "source": "Metal windows and process resource samples",
        "drawable_px": summary["drawable_px"],
        "samples": len(samples),
        "foreground_samples": foreground,
        "sampling_quality": {
            "maximum_gap_ms": 1000 * gap, "start_covered": start_covered, "end_covered": end_covered,
            "excluded_windows": context["excluded"],
        },
        "complete_foreground": full,
        "interval_count": summary["interval_count"] if full else None,
        "duration_ms": summary["sample_duration_ms"] if full else None,
        "average_fps": summary["average_fps"] if full else None,
        "maximum_interval_ms": summary["maximum_interval_ms"] if full else None,
        "window_context": context,
        # Do not include timings from a rejected window in either group.
        "presented_stages": summarize_stages(stages) if full else None,
        "scored": False,
    }
    if memory is not None:
        try:
            result["memory"] = memory_context.window_memory(memory, windows) if full else None
        except ValueError:
            result["memory"] = None
    return result


def sample(pid, runtime, seconds, listener, *, memory=None):
    """Check the game identity and focus before attaching any external listener."""
    if (type(pid) is not int or not 0 < pid < 2**31 or runtime not in RUNTIMES
            or type(seconds) is not int or not 10 <= seconds <= 180):
        raise ValueError("invalid request")
    if SAMPLER.resolve() != SAMPLER or not SAMPLER.is_file():
        raise ValueError("build the sampler first")
    args = [SAMPLER, str(pid), runtime, str(seconds + 6)]
    if memory is not None:
        args.append("--memory")
    with subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          stdin=subprocess.DEVNULL, text=True) as child, ThreadPoolExecutor(1) as pool:
        try:
            first = pool.submit(child.stdout.readline).result(timeout=20)
            if not first:
                raise ValueError("no matching foreground game")
            rest = pool.submit(child.stdout.read)
            # Record at least two seconds of context before attaching the
            # listener, since the first Metal record may include earlier work.
            time.sleep(2)
            stream = listener(pid, seconds)
            samples = parse_samples(first + rest.result(timeout=12), memory)
            if child.wait(timeout=3) != 0:
                raise ValueError("game or sampler changed")
        finally:
            if child.poll() is None:
                child.terminate()  # Only the child sampler. Never the game.
    return stream, samples


def capture(pid, runtime, seconds, *, memory=False):
    rows = [] if memory else None
    stream, samples = sample(pid, runtime, seconds, metal.listen, memory=rows)
    return report(stream, pid, samples, memory=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--runtime", choices=RUNTIMES, required=True)
    parser.add_argument("--seconds", type=int, default=70, help="10 to 180 seconds")
    parser.add_argument("--memory", action="store_true", help="Also sample host VM counters and game footprint")
    args = parser.parse_args()
    print("Return to the game. Sampling starts in five seconds.", file=sys.stderr, flush=True)
    try:
        time.sleep(5)
        result = capture(args.pid, args.runtime, args.seconds, memory=args.memory)
        print(json.dumps(result, indent=2, allow_nan=False))
        if args.memory and result["memory"] is None:
            print("Memory report unavailable. Check counters and focus.", file=sys.stderr)
            return 1
    except metal.ReportingDiscontinuity as error:
        kind = "gap" if error.separation_ms > 0 else "overlap"
        distance = abs(error.separation_ms)
        amount = f"{distance:.3f} ms" if distance < 1e6 else "over 999 seconds"
        print(f"No reliable report. Metal reporting {kind} of {amount}.", file=sys.stderr)
        return 1
    except (ValueError, OSError, TypeError, KeyError, IndexError, OverflowError, WorkerTimeout,
            RecursionError, subprocess.SubprocessError) as error:
        detail = ISSUES.get(str(error), "Check the foreground game, runtime and sampler.")
        print("No reliable report.", detail, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
