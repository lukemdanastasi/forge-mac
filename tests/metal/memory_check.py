"""Check the sampler on itself for six seconds, without opening a client or game."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from performance import memory_context, window_trial


def check():
    path = window_trial.SAMPLER
    if path.resolve() != path or not path.is_file():
        raise ValueError("missing sampler")
    test = subprocess.run([path, "--check-memory"], cwd=ROOT, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                          timeout=14, check=True)
    rows = []
    points = window_trial.parse_samples(test.stdout, rows)
    if (len(points) != len(rows) or points[-1]["time"] - points[0]["time"] < 5.8
            or len(rows) < 25 or any(row is None for row in rows)):
        raise ValueError("incomplete memory run")
    result = memory_context.summarize_memory(rows, points[0]["time"], points[-1]["time"])
    if not result["peak_footprint_mib"]:
        raise ValueError("missing sampler footprint")
    return {"scope": "Sampler footprint and system VM counters only", "memory": result}


if __name__ == "__main__":
    try:
        print(json.dumps(check(), indent=2, allow_nan=False))
    except (ValueError, OSError, OverflowError, subprocess.SubprocessError):
        sys.exit("Memory counters unavailable. Check the sampler build and macOS permissions.")
