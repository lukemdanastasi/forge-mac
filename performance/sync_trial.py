"""Run the standalone Win64 event fixture against the reviewed local player.

One isolated prefix per mode. No game launch, graphics, input or account access.
Only the summaries leave the harness. Each timed process gets a new Wine server.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from tempfile import TemporaryFile

from engine.build_wine import LOCAL, ROOT, require
from engine.package_app import validate_runtime
from .sync_pairs import summarize_pairs

APP = ROOT / "dist/Forge.app"
RUNTIME = APP / "Contents/SharedSupport/Runtime"
WINE = RUNTIME / "Libraries/Wine"
LOADER = WINE / "lib/wine/x86_64-unix/wine"
SERVER = WINE / "bin/wineserver"
CLI = ROOT / "build/forge"
FIXTURE = ROOT / "build/forge-events.exe"
MODES = ("default", "msync")
# Cyclic and reverse permutations. Each mode goes first three times. Each
# worker count occupies every position once in each first-mode group.
ORDERS = ("148", "184", "481", "418", "814", "841")
SAMPLES = 4096
BUSY = {"wineserver", "crossover", "wineboot.exe", "agent.exe",
        "battle.net.exe", "battle.net launcher.exe", "diablo iv.exe"}


def require_idle():
    # Inspect executable names only. Never log other apps or their arguments.
    names = subprocess.check_output(["/bin/ps", "-A", "-o", "comm="], timeout=5)
    names = names.decode(errors="replace").splitlines()
    require(names and any(name.strip() for name in names), "Process check was unavailable.")
    require(not any(re.split(r"[/\\]", name.strip())[-1].lower() in BUSY for name in names),
            "Close the game and clients, then let Wine exit before testing.")


def targets(name):
    require(re.fullmatch(r"[a-z][a-z0-9-]{0,22}", name), "Use a short lowercase trial name.")
    paths = {mode: LOCAL / "prefixes" / ("events-" + name + "-" + mode) for mode in MODES}
    for path in paths.values():
        require(path.resolve() == path and not os.path.lexists(path), "Use fresh, unredirected prefixes.")
    return paths


def environment(prefix, mode, order):
    require(mode in MODES and order in ORDERS, "Unknown trial configuration.")
    home = prefix / ".forge-home"
    require(home.is_dir() and home.resolve() == home, "Missing or redirected fixture home.")
    allowed = ("USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL", "__CF_USER_TEXT_ENCODING")
    env = {key: value for key, value in os.environ.items() if key in allowed}
    env.update(HOME=str(home), PATH="/usr/bin:/bin:/usr/sbin:/sbin", WINEPREFIX=str(prefix),
               WINEDEBUG="-all", FORGE_SYNC_ORDER=order)
    if mode == "msync":
        env["WINEMSYNC"] = "1"
    return env


def parse_output(output, errors, mode, order):
    require(mode in MODES and order in ORDERS, "Unknown trial configuration.")
    boot = b"msync: bootstrapped mach port on "
    active = b"msync: up and running."
    expected = int(mode == "msync")
    lines = errors.splitlines()
    require(len(errors) <= 65536 and sum(line.startswith(boot) for line in lines) == expected
            and lines.count(active) == expected and errors.count(b"msync:") == expected * 2,
            "Unexpected Wine synchronization state.")
    require(len(output) <= 3 * (SAMPLES + 2) * 21 and output.endswith(b"\n"),
            "Incomplete fixture output.")
    lines = output[:-1].split(b"\n")
    require(len(lines) == 3, "Missing or duplicate worker group.")
    rows = []
    for workers, line in zip(order, lines):
        fields = line.split(b" ")
        require(len(fields) == SAMPLES + 2 and fields[0] == workers.encode()
                and all(1 <= len(f) <= 19 and f.isdigit() and not f.startswith(b"0") for f in fields[1:]),
                "Malformed fixture reading.")
        frequency, *ticks = map(int, fields[1:])
        require(frequency < 2**63 and max(ticks) < 2**63
                and (not rows or rows[0]["frequency_hz"] == frequency), "Invalid counter values.")
        rows.append(dict(workers=int(workers), mode=mode, frequency_hz=frequency, ticks=ticks))
    return rows


def wait_for_server(prefix, env):
    subprocess.run([SERVER, "-w"], cwd=prefix, env=env, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=45)


def initialise(prefix):
    require_idle()
    subprocess.run([CLI, "smoke", "--runtime", LOADER, "--prefix", prefix.name, "--run"],
                   cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   check=True, timeout=90)
    wait_for_server(prefix, environment(prefix, "default", ORDERS[0]))


def trial(prefix, mode, order):
    require_idle()
    env = environment(prefix, mode, order)
    # A server can keep inherited pipes open. Use unlinked files and wait for
    # this prefix's server to exit naturally before reading either stream.
    with TemporaryFile() as out, TemporaryFile() as err:
        try:
            subprocess.run([LOADER, FIXTURE], env=env, cwd=prefix, stdin=subprocess.DEVNULL,
                           stdout=out, stderr=err, check=True, timeout=45)
        finally:
            wait_for_server(prefix, env)
        out.seek(0)
        err.seek(0)
        return parse_output(out.read(300000), err.read(65537), mode, order)


def measure(paths):
    results = {workers: [] for workers in (1, 4, 8)}
    for mode, prefix in paths.items():
        initialise(prefix)
        trial(prefix, mode, ORDERS[0])  # Unmeasured validation and warm-up
    for index, order in enumerate(ORDERS):
        for mode in MODES if index % 2 == 0 else reversed(MODES):
            print(f"Pair {index + 1}/{len(ORDERS)} · {mode} · order {order}", file=sys.stderr, flush=True)
            for row in trial(paths[mode], mode, order):
                results[row["workers"]].append(row)
    require_idle()
    return [summarize_pairs(rows) for rows in results.values()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--run", action="store_true", help="Create fresh test prefixes and run the trial.")
    args = parser.parse_args()
    try:
        paths = targets(args.name)
        if not args.run:
            print("Dry run · packaged Wine · two fresh prefixes · six pairs · 1, 4 and 8 workers")
            return 0
        require_idle()
        for file in (CLI, FIXTURE):
            require(file.resolve() == file and file.is_file(), "Build the CLI and event fixture first.")
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", APP], check=True, timeout=60)
        validate_runtime(RUNTIME)
        print(json.dumps(measure(paths), allow_nan=False, indent=2))
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except (OSError, subprocess.SubprocessError):
        print("Fixture, signature or server operation failed. Discard this trial.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
