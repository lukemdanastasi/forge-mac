"""Run the signed player's own test window and check two concurrent scoped listeners."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from performance import drawables, metal


def inspect(pid, seconds=8):
    with ThreadPoolExecutor(1) as runner:
        aggregate = runner.submit(metal.capture, pid, seconds + 1)
        events = drawables.listen(pid, seconds)
        summary = aggregate.result(timeout=15)
    if summary["drawable_px"] != [2560, 1440]:
        raise ValueError("unexpected surface")
    timing = drawables.summarize(events, drawables.timebase())
    return {"fixture_only": True, "drawable_px": summary["drawable_px"],
            "metal_intervals": summary["interval_count"], "metal_duration_ms": summary["sample_duration_ms"],
            "on_glass": timing}


def run(library, mode):
    driver = ROOT / "build/player-trial"
    app = ROOT / "dist/Forge.app"
    if mode not in ("default", "msync") or driver.resolve() != driver or not library.is_absolute():
        raise ValueError("invalid test")
    prefix = library / "prefixes" / ("trial-" + mode + "-present-events")
    if prefix.exists() or prefix.resolve() != prefix:
        raise ValueError("use a fresh location")
    command = [driver, "present", mode, app, library, "--display-events", "--run"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, cwd=ROOT, text=True) as child:
        try:
            for line in child.stdout:
                match = re.fullmatch(r"Fixture PID ([1-9][0-9]*)\n", line)
                if match:
                    pid = int(match[1])
                    break
            else:
                raise ValueError("fixture not started")
            progress = prefix / ".forge-check"
            deadline = time.monotonic() + 80
            while child.poll() is None and time.monotonic() < deadline:
                if progress.resolve() != progress:
                    raise ValueError("unsafe file")
                if progress.is_file():
                    with progress.open("rb") as data:
                        if b"FIRST 0x00000000" in data.read(2048).splitlines():
                            break
                time.sleep(0.1)
            else:
                raise ValueError("no presentation")
            try:
                report = inspect(pid)
            finally:
                result = child.wait(timeout=30)
            if result != 0:
                raise ValueError("fixture failure")
        finally:
            if child.poll() is None:
                child.terminate()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True, help="Absolute path to a fresh test library.")
    parser.add_argument("--mode", choices=("default", "msync"), required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.library, args.mode), indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, OverflowError, TypeError, RecursionError, subprocess.SubprocessError):
        parser.exit(1, "No verified fixture report. Check the signed player, unused library and awake desktop.\n")
