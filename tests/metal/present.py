"""Start only Forge's standalone Windows fixture and validate its Metal output."""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from performance.metal import capture

# The CLI parser and the child process must accept the same switches.
SWITCHES = (
    "--writecopy",
    "--metal3",
    "--surface-1440p",
    "--query-memory",
    "--apple-library",
    "--no-nvapi",
)


def enabled_switches(args):
    return [option for option in SWITCHES if getattr(args, option[2:].replace("-", "_"))]


class FixtureFailure(Exception):
    """A specific, safe diagnostic. Never include raw listener or process output."""


def read_budgets(stream):
    # Read only the two known labels from the CLI's validated report.
    budget = re.fullmatch(
        r"DXGI memory queries passed\. Local budget (nonzero|zero), non-local budget (nonzero|zero)\.\n",
        stream.readline(120))
    if not budget:
        raise FixtureFailure("Missing validated memory query summary.")
    return budget.groups()


def verify_display(child, pid, large):
    # The independent listener can fail on a healthy fixture. Let the CLI finish
    # checking all fences and its own exit status before reporting a capture error.
    measurement = None
    try:
        measurement = capture(pid, 9)
    except (OSError, subprocess.TimeoutExpired, KeyError, ValueError, TypeError, OverflowError):
        pass
    try:
        result = child.wait(timeout=30)
    except subprocess.TimeoutExpired:
        raise FixtureFailure("Timed out waiting for the presentation fixture to exit.") from None
    if result != 0:
        raise FixtureFailure("Presentation or fixture shutdown failed. Check the last reported stage.")
    if measurement is None:
        raise FixtureFailure("720 submissions and fences passed. No reliable PID-scoped Metal sample.")
    expected = [2560, 1440] if large else [640, 360]
    if measurement["drawable_px"] != expected:
        raise FixtureFailure("720 submissions and fences passed. Metal drawable dimensions differ from DXGI.")
    return measurement


def run(args):
    command = [ROOT / "build/forge", "present", "--prefix", args.prefix, "--runtime", args.runtime,
               "--present-mode", args.present_mode, "--run"]
    command.extend(enabled_switches(args))
    with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, text=True) as child:
        try:
            for line in child.stdout:
                match = re.fullmatch(r"Fixture PID ([1-9][0-9]*)\n", line)
                if match:
                    pid = int(match[1])
                    break
            else:
                raise FixtureFailure("The fixture did not start.")
            # RuntimePlan has validated the prefix name and reserved a fresh directory.
            check = ROOT / ".local/prefixes" / args.prefix / ".forge-check"
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline and child.poll() is None:
                if check.is_symlink():
                    raise FixtureFailure("Unexpected output path.")
                if check.is_file():
                    with check.open("rb") as progress:
                        if b"FIRST 0x00000000" in progress.read(2048).splitlines():
                            break
                time.sleep(0.1)
            else:
                raise FixtureFailure("First Present was not observed before exit or timeout.")
            result = verify_display(child, pid, args.surface_1440p)
            if args.query_memory:
                local, other = read_budgets(child.stdout)
                print(f"DXGI memory queries passed. Local budget {local}, non-local budget {other}.")
            width, height = result["drawable_px"]
            print(f"Fixture only · {args.present_mode} · Metal drawable {width} × {height} · {result['interval_count']} displayed intervals "
                  f"over {result['sample_duration_ms']:.2f} ms · 720 submissions completed.")
        finally:
            if child.poll() is None:
                child.terminate()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--runtime", required=True)
    for option in SWITCHES:
        parser.add_argument(option, action="store_true")
    parser.add_argument("--present-mode", choices=("main", "worker", "fiber", "worker-fiber"), default="main")
    try:
        run(parser.parse_args())
    except FixtureFailure as error:
        parser.exit(1, str(error) + "\n")
    except (OSError, subprocess.TimeoutExpired, KeyError, ValueError, TypeError, OverflowError):
        parser.exit(1, "No verified fixture result. Check the runtime, prefix, window and Metal listener.\n")
