"""Check a single Metal drawable for displayed intervals during startup."""
import argparse
import json
import sys

from .metal import layer_identity, listen, process_records, window_metrics


def startup_evidence(stream, pid):
    identity = None
    valid = unidentified = invalid = 0
    first_count = first_duration = None

    for record in process_records(stream, pid):
        layers = record["Layers"]
        if len(layers) > 1:
            raise ValueError("ambiguous layer")
        if not layers:
            invalid += 1
            continue

        layer = layers[0]
        if "Configuration" not in layer:
            if identity is None and "Performance Stats" in layer:
                unidentified += 1
            else:
                invalid += 1
            continue

        current = layer_identity(record, layer)
        if identity is None:
            identity = current
        elif current != identity:
            raise ValueError("layer or display changed")

        # A first drawable may exist before any presentation. Give credit
        # only to individual validated windows. Never join them for FPS.
        try:
            _, _, count, duration, _, _ = window_metrics(layer["Performance Stats"])
        except (ValueError, KeyError, TypeError, OverflowError):
            invalid += 1
            continue

        valid += 1
        if first_count is None:
            first_count, first_duration = count, duration

    return {
        "displayed": valid > 0,
        "drawable_px": list(identity[-2:]) if identity else None,
        "valid_windows": valid,
        "unidentified_windows": unidentified,
        "invalid_windows": invalid,
        "first_valid_interval_count": first_count,
        "first_valid_duration_ms": first_duration,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, required=True, help="confirmed game PID")
    parser.add_argument("--seconds", type=int, default=12)
    args = parser.parse_args(argv)
    if args.pid <= 0 or not 3 <= args.seconds <= 180:
        parser.error("use a positive PID and 3 to 180 seconds")
    try:
        evidence = startup_evidence(listen(args.pid, args.seconds), args.pid)
        print(json.dumps(evidence, allow_nan=False, indent=2))
        return 0 if evidence["displayed"] else 1
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        print("No reliable startup evidence. Check the game PID and Metal layer.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
