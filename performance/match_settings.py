"""Compare two Diablo IV builds and selected graphics preferences, read-only."""
import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import stat
import sys

FIELDS = frozenset("""
AntialiasingQuality ClutterQuality DLSS DLSSG DisableTrilinearFiltering DisplayModeColorSpace
DisplayModeFlags DisplayModeHeight DisplayModeMSAALevel DisplayModeRefreshRate DisplayModeWidth
DisplayModeWindowMode Distortion FogQuality FullResReflections FurQuality GTAOQuality
HDRBlackPoint HDRBrightness HDRWhitePoint HeightFieldGeometryDetail LimitBackgroundFPS
LimitCutsceneFPS LimitForegroundFPS MaxBackgroundFPS MaxForegroundFPS Monitor
OcclusionShapesQuality ParticlesQuality PhysicsQuality QualityPreset RaytracedFoliage
RaytracedParticles RaytracedReflectionsQuality RaytracedShadowsQuality Raytracing
ReflectionQuality Reflections Reflex RenderResolutionScale ResolutionScaling ShaderQuality
ShadowQuality Sharpen TextureFilterQuality TextureQuality Vsync WaterSimQuality
""".split())
LIMIT = 128 * 1024


def read_local(path, name):
    """Require an explicit local file. Never try to discover other paths."""
    path = Path(path).absolute()
    if path.name != name or path.resolve(strict=True) != path:
        raise ValueError("unexpected file")
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW_ANY", os.O_NOFOLLOW)
    with os.fdopen(os.open(path, flags), "rb") as file:
        initial = os.fstat(file.fileno())
        if (not stat.S_ISREG(initial.st_mode) or initial.st_nlink != 1
                or not 0 < initial.st_size <= LIMIT):
            raise ValueError("unusable file")
        raw = file.read(LIMIT + 1)
        final = os.fstat(file.fileno())
        if (len(raw) != initial.st_size or initial.st_mtime_ns != final.st_mtime_ns
                or not os.path.samestat(initial, path.stat())):
            raise ValueError("file changed")
    return raw.decode("utf-8-sig").splitlines(), (initial.st_dev, initial.st_ino)


def game_version(lines):
    if not lines:
        raise ValueError("missing header")
    fields = [field.partition("!")[0] for field in lines[0].split("|")]
    if fields.count("Active") != 1 or fields.count("Version") != 1:
        raise ValueError("invalid header")
    active, version = fields.index("Active"), fields.index("Version")
    versions = []
    for line in lines[1:]:
        row = line.split("|")
        if len(row) != len(fields) or row[active] not in ("0", "1"):
            raise ValueError("invalid build row")
        if row[active] == "1":
            versions.append(row[version])
    if len(versions) != 1 or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){3}", versions[0]):
        raise ValueError("unknown active build")
    return versions[0]


def graphics(lines):
    settings = {}
    for line in lines:
        parts = line.split(maxsplit=1)
        if not parts or parts[0] not in FIELDS:
            continue
        if len(parts) != 2 or parts[0] in settings:
            raise ValueError("ambiguous preference")
        number = re.fullmatch(r'"(-?[0-9]{1,6}(?:\.[0-9]{1,12})?)"', parts[1].strip())
        if not number:
            raise ValueError("invalid preference")
        settings[parts[0]] = Decimal(number[1])
    return settings


def compare(forge_game, forge_prefs, control_game, control_prefs):
    versions, settings, identities = [], [], set()
    for game, prefs in ((forge_game, forge_prefs), (control_game, control_prefs)):
        info, game_id = read_local(Path(game) / ".build.info", ".build.info")
        lines, prefs_id = read_local(prefs, "LocalPrefs.txt")
        identities.update((game_id, prefs_id))
        versions.append(game_version(info))
        settings.append(graphics(lines))
    if len(identities) != 4:
        raise ValueError("shared inputs")
    left, right = settings
    common = left.keys() & right.keys()
    missing = sorted(FIELDS - common)
    different = sorted(key for key in common if left[key] != right[key])
    return {
        "forge_version": versions[0], "control_version": versions[1],
        "fields_checked": len(FIELDS), "fields_matched": len(common) - len(different),
        "missing": missing, "different": different,
        "saved_settings_and_version_match": not missing and not different and versions[0] == versions[1],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for role in ("forge", "control"):
        parser.add_argument("--" + role + "-game", required=True, type=Path, help="Game directory")
        parser.add_argument("--" + role + "-prefs", required=True, type=Path, help="Actual LocalPrefs.txt file")
    try:
        result = compare(**vars(parser.parse_args()))
    except (ValueError, OSError, RuntimeError):
        parser.exit(2, "Unable to compare. Check for separate, complete files and use their real paths.\n")
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["saved_settings_and_version_match"] else 1


if __name__ == "__main__":
    sys.exit(main())
