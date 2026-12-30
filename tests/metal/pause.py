"""Compare the native probe's display callbacks to the external Metal summary."""
import argparse
import math
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from performance import metal

PROBE = ROOT / "build/metal-probe"


def parse_callbacks(data, pause):
    frames, held, initial, interval = data.split()
    count, skipped, before, peak = int(frames), int(held), int(initial), float(interval)
    if (count < 2 or before < 0 or skipped < 0 or (skipped > 0) != (pause > 0)
            or not math.isfinite(peak) or peak <= 0):
        raise ValueError("invalid callback result")
    return count, skipped, before, peak


def compare(pause):
    if type(pause) is not int or pause not in (0, 200, 1600):
        raise ValueError("unknown pause")
    if PROBE.resolve() != PROBE or not PROBE.is_file():
        raise ValueError("missing fixture")
    with subprocess.Popen([PROBE, "--pause-ms", str(pause)], cwd=ROOT,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as child:
        issue = None
        result = None
        try:
            try:
                result = metal.capture(child.pid, 13, "ForgeProbe")
            except metal.ReportingDiscontinuity as error:
                kind = "gap" if error.separation_ms > 0 else "overlap"
                issue = f"Metal reporting {kind} of {abs(error.separation_ms):.3f} ms"
            except (ValueError, KeyError, TypeError, OverflowError):
                issue = "No continuous Metal summary"
            data, _ = child.communicate(timeout=8)
        finally:
            if child.poll() is None:
                child.terminate()
    if child.returncode:
        counts = data.split()
        if (child.returncode == 3 and len(counts) == 5
                and all(x.isascii() and x.isdecimal() and len(x) <= 6 for x in counts)):
            submitted, displayed, held, before, invalid = map(int, counts)
            print(f"Invalid fixture · {submitted} submissions · {displayed} displayed · {held} draws withheld")
            print(f"{before} initial zero timestamps · {invalid} invalid callbacks")
        raise ValueError("invalid fixture result")
    frames, held, initial, peak = parse_callbacks(data, pause)
    print(f"Probe only · {pause} ms requested · {held} draws withheld · {frames} presentations")
    print(f"{initial} initial zero timestamps · longest callback interval {peak:.3f} ms")
    if result is None or result["maximum_interval_ms"] is None:
        print(issue or "Incomplete display maxima")
        return 1
    measured = result["maximum_interval_ms"]
    print(f"Metal maximum {measured:.3f} ms over {result['sample_duration_ms']:.2f} ms")
    # This is a comparison of maxima, not a timestamp match. The fixture
    # callbacks include time before and after the scope of the listener.
    if abs(measured - peak) > 0.1:
        print("Maxima differ by more than 0.1 ms. Check coverage.")
        return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pause-ms", choices=(0, 200, 1600), type=int, required=True)
    try:
        sys.exit(compare(parser.parse_args().pause_ms))
    except (OSError, ValueError, TypeError, OverflowError, subprocess.SubprocessError):
        parser.exit(2, "Check the built fixture, unlocked desktop, visible window and Metal listener.\n")
