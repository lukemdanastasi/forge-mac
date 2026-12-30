"""Read PID-scoped metalperftrace summaries. Never derive percentiles from aggregates."""
import argparse
import json
import math
from pathlib import Path
import signal
import subprocess
import sys
import time


class ReportingDiscontinuity(ValueError):
    """A gap or overlap between Metal reports, not a frame interval."""

    def __init__(self, separation_seconds):
        super().__init__("discontinuous reporting windows")
        self.separation_ms = 1000 * separation_seconds


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def records(stream):
    # On macOS 27.2.1 stdout contains consecutive pretty-printed objects.
    decoder = json.JSONDecoder(object_pairs_hook=unique_fields)
    offset = 0
    while offset < len(stream):
        if stream[offset].isspace():
            offset += 1
            continue
        record, offset = decoder.raw_decode(stream, offset)
        yield record


def process_records(stream, pid):
    """Check process identity even before the first layer description."""
    if type(pid) is not int or pid <= 0:
        raise ValueError("invalid pid")
    process = None
    for record in records(stream):
        if not isinstance(record, dict) or type(record.get("PID")) is not int or record["PID"] != pid:
            raise ValueError("wrong process")
        current = record.get("Process")
        if not isinstance(current, str) or not current.strip() or (process is not None and process != current):
            raise ValueError("missing or changed process")
        process = current
        if not isinstance(record.get("Layers"), list) or not all(isinstance(x, dict) for x in record["Layers"]):
            raise ValueError("invalid layers")
        yield record


def number(value, *, integral=False):
    if (type(value) not in (int, float) or not math.isfinite(value) or value < 0
            or (integral and type(value) is not int)):
        raise ValueError("invalid measurement")
    return value


def maximum_interval(value, duration, count):
    value = number(value)
    tolerance = max(1e-9, duration * 1e-9, value * 1e-9)
    if (value <= 0 or value > duration + tolerance
            or value < duration / count - tolerance):
        raise ValueError("invalid maximum interval")
    return value


def layer_identity(record, layer):
    try:
        config = layer["Configuration"]
        process, name = record["Process"], config["Name"]
        created = number(config["Start Mach Continuous Time"], integral=True)
        pixel_format = number(config["MTL Pixel Format"], integral=True)
        width = number(config["Width (pixels)"], integral=True)
        height = number(config["Height (pixels)"], integral=True)
    except (KeyError, TypeError, OverflowError):
        raise ValueError("invalid configuration") from None
    if not (isinstance(process, str) and process and isinstance(name, str) and name.strip() and width and height):
        raise ValueError("invalid layer identity")
    return process, name, created, pixel_format, width, height


def window_metrics(stats):
    """Validate one interval summary independently of neighbouring windows."""
    start = number(stats["Start MCT Seconds"])
    end = number(stats["End MCT Seconds"])
    if end <= start:
        raise ValueError("invalid reporting window")
    glass = stats["Frame-On-Glass Interval Stats"]
    count = number(glass["Count"], integral=True)
    duration = number(glass["Total (ms)"])
    presented = number(stats["Presented Frame Stats"]["Frame Count"], integral=True)
    if not count or not duration or count not in (presented, presented - 1):
        raise ValueError("invalid interval coverage")
    if not math.isfinite(1000 * count / duration):
        raise ValueError("unrepresentable interval rate")
    skipped = number(stats["Skipped Frame Stats"]["Frame Count"], integral=True)
    peak = maximum_interval(glass["Max (ms)"], duration, count) if "Max (ms)" in glass else None
    return start, end, count, duration, skipped, peak


def gpu_walltime(stats):
    """Optional presented-frame data. Missing timings never count as zero."""
    try:
        presented = stats["Presented Frame Stats"]
        wall = presented["On-GPU Walltime Stats"]
        count = number(wall["Count"], integral=True)
        total = number(wall["Total (ms)"])
        if count != presented["Frame Count"] or not count or not total:
            return None
        peak = maximum_interval(wall["Max (ms)"], total, count)
        return count, total, peak
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def summarize(stream, pid, name=None, *, include_peak_window=False):
    previous = identity = None
    totals = []
    intervals = skipped = awaiting_configuration = 0
    maximum = slowest_fps = slowest_duration = None
    known_peaks = over_50 = over_100 = one_second = below_55 = 0
    gpu = []
    peak_window = None
    for record in process_records(stream, pid):
        layers = record["Layers"]
        # Attaching to a running game can produce statistics before the
        # first layer description. Start timing only when identified.
        if len(layers) == 1 and "Configuration" not in layers[0]:
            if identity is not None or "Performance Stats" not in layers[0]:
                raise ValueError("missing layer details")
            awaiting_configuration += 1
            continue
        if name is not None:
            layers = [layer for layer in layers if layer["Configuration"]["Name"] == name]
        if len(layers) != 1:
            raise ValueError("ambiguous layer")
        layer = layers[0]
        current = layer_identity(record, layer)
        if identity is not None and identity != current:
            raise ValueError("layer or display changed")
        identity = current
        stats = layer["Performance Stats"]
        start, end, count, duration, dropped, peak = window_metrics(stats)
        if previous is not None and abs(start - previous) > 0.00001:
            raise ReportingDiscontinuity(start - previous)
        previous = end
        skipped += dropped
        timing = gpu_walltime(stats)
        if peak is not None:
            # Each reporting window contributes at most once to each threshold.
            known_peaks += 1
            over_50 += peak >= 50
            over_100 += peak >= 100
            if maximum is None or peak > maximum:
                maximum = peak
                peak_window = {"start": start, "end": end, "gpu_max_ms": timing[2] if timing else None}
        if 900 <= duration <= 1100:
            one_second += 1
            below_55 += 1000 * count < 55 * duration
            fps = 1000 * count / duration
            if slowest_fps is None or fps < slowest_fps:
                slowest_fps = fps
                slowest_duration = duration
        if timing is not None:
            gpu.append(timing)
        totals.append(duration)
        intervals += count
    if not intervals:
        raise ValueError("empty capture")
    duration = math.fsum(totals)
    gpu_summary = None
    if len(gpu) == len(totals):
        observations = sum(n for n, _, _ in gpu)
        gpu_summary = {
            "observations": observations,
            "mean_ms": math.fsum(ms for _, ms, _ in gpu) / observations,
            "maximum_ms": max(peak for _, _, peak in gpu),
        }
    summary = {
        "source": "metalperftrace listen / frame-on-glass summaries",
        "drawable_px": list(identity[-2:]),
        "windows": len(totals),
        "initial_windows_without_configuration": awaiting_configuration,
        "interval_count": intervals,
        "sample_duration_ms": duration,
        "average_fps": number(1000 * intervals / duration),
        "maximum_interval_ms": maximum if known_peaks == len(totals) else None,
        "window_counts": {
            "known_peak": known_peaks, "peak_at_least_50_ms": over_50,
            "peak_at_least_100_ms": over_100, "about_one_second": one_second,
            "below_55_fps": below_55,
        },
        "on_gpu_walltime": gpu_summary,
        "slowest_window_fps": slowest_fps,
        "slowest_window_duration_ms": slowest_duration,
        "skipped_frames_reported": skipped,
        "scored": False,
        "limitation": "Aggregate only. No individual timestamps, percentiles, lows or hitch counts.",
    }
    if include_peak_window and known_peaks == len(totals):
        # Mach continuous time for matching the app's own in-memory samples.
        # Keep these clock values out of the usual CLI output and copied report.
        summary["peak_window"] = peak_window
    return summary


def listen(pid, seconds):
    command = ["/usr/bin/metalperftrace", "listen", "--json", "--pid", str(pid)]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as listener:
        try:
            listener.communicate(timeout=seconds)
            raise ValueError("listener ended early")
        except subprocess.TimeoutExpired:
            listener.send_signal(signal.SIGINT)
            try:
                data, _ = listener.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                listener.kill()
                raise ValueError("listener failed to close") from None
        except KeyboardInterrupt:
            listener.terminate()
            raise
        if listener.returncode:
            raise ValueError("listener failed")
    return data.decode("utf-8")


def capture(pid, seconds, name=None, *, include_peak_window=False):
    return summarize(listen(pid, seconds), pid, name, include_peak_window=include_peak_window)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pid", type=int, help="manually confirmed game process")
    source.add_argument("--probe", action="store_true", help="run the seven-second Mac test window")
    parser.add_argument("--layer", help="exact Metal layer name if already known")
    parser.add_argument("--seconds", type=int, default=65)
    parser.add_argument("--app", action="store_true",
                        help="start immediately after the Mac app countdown and return peak window clock bounds")
    args = parser.parse_args()
    if args.app and args.probe:
        parser.error("--app requires a PID")
    if (args.pid is not None and args.pid <= 0) or not 3 <= args.seconds <= 180:
        parser.error("use a positive PID and a duration from 3 to 180 seconds")
    try:
        if args.probe:
            probe = Path(__file__).resolve().parents[1] / "build/metal-probe"
            with subprocess.Popen([probe], stdout=sys.stderr) as test:
                result = capture(test.pid, 7, "ForgeProbe")
                if test.wait() != 0:
                    raise ValueError("test failed")
            result["source"] += " (Metal test window only)"
        else:
            if not args.app:
                print("Return to the game. Capture begins in five seconds.", file=sys.stderr)
                time.sleep(5)
            result = capture(args.pid, args.seconds, args.layer, include_peak_window=args.app)
        print(json.dumps(result, allow_nan=False, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        print("No reliable Metal summary. Verify PID, single stable layer, continuous play and tool availability.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
