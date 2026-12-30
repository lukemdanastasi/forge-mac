"""Read-only counters for the last Battle.net session in one Forge prefix."""

import argparse
from pathlib import Path
import re


class Unavailable(Exception):
    pass


def snapshot(root, prefix):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", prefix):
        raise Unavailable
    base = root.resolve() / ".local/prefixes" / prefix
    marker = base / ".forge-battlenet"
    if marker.resolve() != marker or not marker.is_file():
        raise Unavailable
    directory = base / "drive_c/users/crossover/AppData/Local/Battle.net/Logs"
    if directory.resolve() != directory:
        raise Unavailable
    logs = list(directory.glob("battle.net-*.log"))
    if not logs or any(path.is_symlink() or not path.is_file() for path in logs):
        raise Unavailable
    latest = max(logs, key=lambda p: p.stat().st_mtime_ns)
    # Only emit counts. Do not expose filenames, raw messages or account data.
    limit = 16 * 1024 * 1024
    with latest.open("rb") as stream:
        data = stream.read(limit + 1)
    if not data or len(data) > limit:
        raise Unavailable
    return {
        "automatic renderer reloads": data.count(b"Render process was terminated and reloaded automatically."),
        "Diablo IV registrations": data.count(b"Registration complete for agentUid=fenris "),
        "Diablo IV launches": data.count(b"LaunchBinary: uid=fenris "),
        "agent 2123 errors": data.count(b"An agent error occurred: fenris, code=2123 "),
        "Diablo IV updates completed": data.count(b"Update completed: fenris"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", required=True)
    args = parser.parse_args()
    try:
        counts = snapshot(Path.cwd(), args.prefix)
    except (OSError, RuntimeError, Unavailable):
        parser.exit(2, "No usable local Battle.net log in this Forge prefix.\n")
    print("Most recently modified client log only. Visibility and gameplay require a separate check.")
    for name, count in counts.items():
        print(name, count)
    return int(counts["automatic renderer reloads"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
