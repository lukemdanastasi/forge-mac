"""Read-only counters for the last Battle.net session in one Forge prefix."""

import argparse
import os
from pathlib import Path
import re
import stat


class Unavailable(Exception):
    pass


def read_regular(path, limit, newer_than=None):
    """Check the opened descriptor before reading any private local bytes."""
    # macOS rejects the combination of O_NOFOLLOW_ANY and O_NOFOLLOW.
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW_ANY", os.O_NOFOLLOW)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= limit
                or (newer_than is not None and info.st_mtime_ns <= newer_than)):
            raise Unavailable
        data = stream.read(limit + 1)
        if not data or len(data) > limit:
            raise Unavailable
        return data, info.st_mtime_ns


def snapshot(root, prefix=None, *, player=False):
    if player and prefix is None:
        base = root.resolve() / ".local/Forge Library/prefixes/battlenet"
    elif not player and isinstance(prefix, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", prefix):
        base = root.resolve() / ".local/prefixes" / prefix
    else:
        raise Unavailable
    marker = base / ".forge-battlenet"
    if marker.resolve() != marker or not marker.is_file():
        raise Unavailable
    since = None
    if player:
        identity, since = read_regular(marker, 256)
        if not re.fullmatch(rb"Forge\.bundle\.v1\0[0-9a-f]{64}\0[0-9a-f]{64}", identity):
            raise Unavailable
    directory = base / "drive_c/users/crossover/AppData/Local/Battle.net/Logs"
    if directory.resolve() != directory:
        raise Unavailable
    logs = list(directory.glob("battle.net-*.log"))
    if not logs or any(path.is_symlink() or not path.is_file() for path in logs):
        raise Unavailable
    latest = max(logs, key=lambda p: p.stat().st_mtime_ns)
    # A staged library can still contain the previous installation's logs.
    data, _ = read_regular(latest, 16 * 1024 * 1024, newer_than=since)
    launch = b"LaunchBinary: uid=fenris "
    retry = b"An agent error occurred: fenris, code=2123 "
    update = b"Update completed: fenris"
    last_launch = data.rfind(launch)
    return {
        "automatic renderer reloads": data.count(b"Render process was terminated and reloaded automatically."),
        "Diablo IV registrations": data.count(b"Registration complete for agentUid=fenris "),
        "Diablo IV launches": data.count(launch),
        "agent 2123 errors": data.count(retry),
        "Diablo IV updates completed": data.count(update),
        "update observed after latest launch and any 2123": (
            last_launch >= 0 and data.rfind(update) > max(last_launch, data.rfind(retry))
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--prefix")
    source.add_argument("--player", action="store_true", help="Check only this checkout's packaged library.")
    args = parser.parse_args()
    try:
        counts = snapshot(Path.cwd(), args.prefix, player=args.player)
    except (OSError, RuntimeError, Unavailable):
        parser.exit(2, "No usable local Battle.net log in this Forge prefix.\n")
    print("Most recently modified client log only. Visibility and gameplay require a separate check.")
    for name, count in counts.items():
        print(name, count)
    return int(counts["automatic renderer reloads"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
