"""Assemble the local player app from the verified Wine payload, never a prefix."""
import argparse
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile

from .runtime_inventory import inventory_digest
from .build_wine import ROOT, LOCAL, digest, require, verify_apple

RUNTIME = LOCAL / "winecx-local-cxgcc"
REVISION = "51220dc416dcfecd2981022f9a548930c19a978a0505dd33f257bfbadb4cc4e1"
IDENTIFIER = "local.forge.player"
# No directory copies except the exact, complete runtime inventory.
INPUTS = {
    "build/forge-player": "MacOS/Forge",
    "build/forge-d3d12.exe": "Resources/build/forge-d3d12.exe",
    "build/forge-present.exe": "Resources/build/forge-present.exe",
    "performance/metal.py": "Resources/performance/metal.py",
    "build/Forge.icns": "Resources/Forge.icns",
}


def validate_runtime(path):
    require(path.is_dir() and path.resolve() == path, "Missing or redirected local runtime.")
    items = [p.relative_to(path) for p in path.rglob("*")]
    require(len(items) == 7250 and inventory_digest(path, items) == REVISION,
            "Only the reviewed Wine 11.0 GCC runtime may be packaged.")
    wine = path / "Libraries/Wine"
    for component in ("bin/wineserver", "lib/wine/x86_64-unix/wine", "lib/wine/x86_64-unix/ntdll.so"):
        file = wine / component
        require(os.access(file, os.X_OK), "Missing executable permission in runtime.")
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", file], check=True)
    verify_apple(wine / "lib")


def destination(name, folder):
    require(re.fullmatch(r"Forge(?: [A-Za-z0-9-]{1,32})?", name), "Choose Forge or Forge followed by a test name.")
    target = folder / (name + ".app")
    require(target.resolve() == target and not os.path.lexists(target), "Destination is taken or redirected.")
    return target


def assemble(contents, root):
    for name, rel in INPUTS.items():
        source = root / name
        require(source.is_file() and source.resolve() == source, "Missing or redirected input " + name)
        target = contents / rel
        target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        target.chmod(0o755 if rel == "MacOS/Forge" else 0o644)
        require(digest(source) == digest(target), "Component changed while copying.")
    with (root / "app/Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    info.update(CFBundleIdentifier=IDENTIFIER, CFBundleName="Forge", CFBundleDisplayName="Forge",
                CFBundleShortVersionString="0.2", CFBundleVersion="2",
                CFBundleIconFile="Forge.icns", ForgeRuntimeRevision=REVISION)
    with (contents / "Info.plist").open("xb") as stream:
        plistlib.dump(info, stream)


def package(name):
    target = destination(name, ROOT / "dist")
    print("Verifying the full runtime inventory and signatures.", flush=True)
    validate_runtime(RUNTIME)
    target.parent.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".forge-build-") as scratch:
        app = Path(scratch) / "Forge.app"
        contents = app / "Contents"
        assemble(contents, ROOT)
        payload = contents / "SharedSupport/Runtime"
        payload.parent.mkdir()
        # Require an independent APFS clone. Never share writable inodes.
        subprocess.run(["/bin/cp", "-cR", RUNTIME, payload], check=True)
        validate_runtime(payload)
        print("Signing the outer app. Retaining all embedded signatures.", flush=True)
        subprocess.run(["/usr/bin/codesign", "--sign", "-", "--timestamp=none", app], check=True)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "--deep", app], check=True)
        subprocess.run([contents / "MacOS/Forge", "--verify-package"], check=True, timeout=45)
        require(not os.path.lexists(target), "Another build published this name.")
        app.rename(target)
    print("Verified local app at dist/" + target.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="Forge", help="unused app name in dist")
    try:
        package(parser.parse_args().name)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print("Packaging stopped.", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
