"""Offline package assembly tests. Never use a real client, game, or Apple kit."""
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine import package_app as pack


class PackageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "app").mkdir()
        (self.root / "app/Info.plist").write_bytes(plistlib.dumps({
            "CFBundleName": "Forge Dev", "CFBundleDisplayName": "Forge Development"
        }))
        for name in pack.INPUTS:
            source = self.root / name
            source.parent.mkdir(exist_ok=True, parents=True)
            source.write_bytes(b"synthetic tool")

    def test_output_has_only_selected_files(self):
        for other in (".local/prefixes/lab/drive_c/Game.exe", "build/private.log", "performance/cache"):
            path = self.root / other
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"private")
        contents = self.root / "New App/Contents"
        pack.assemble(contents, self.root)
        actual = {str(file.relative_to(contents)) for file in contents.rglob("*") if file.is_file()}
        self.assertEqual(actual, set(pack.INPUTS.values()) | {"Info.plist"})
        self.assertTrue((contents / "MacOS/Forge").stat().st_mode & 0o100)
        info = plistlib.loads((contents / "Info.plist").read_bytes())
        self.assertEqual(info["CFBundleName"], "Forge")
        self.assertEqual(info["CFBundleDisplayName"], "Forge")
        self.assertEqual(info["CFBundleIdentifier"], "local.forge.player")
        self.assertEqual(info["ForgeRuntimeRevision"], pack.REVISION)
        self.assertNotIn(str(self.root), str(info))

    def test_redirected_tool_rejected(self):
        source = self.root / "performance/metal.py"
        source.unlink()
        source.symlink_to(self.root / "build/forge-player")
        with self.assertRaisesRegex(ValueError, "redirected"):
            pack.assemble(self.root / "bundle", self.root)

    def test_refuse_overwrites_and_path_escapes(self):
        self.assertEqual(pack.destination("Forge Test", self.root), self.root / "Forge Test.app")
        for name in ("../Forge", "Forge /Other", "Forge.app", "", "Forge ..", "Forge Test\n"):
            with self.assertRaises(ValueError):
                pack.destination(name, self.root)
        target = self.root / "Forge.app"
        target.mkdir()
        with self.assertRaisesRegex(ValueError, "taken"):
            pack.destination("Forge", self.root)
        alias = self.root / "alias"
        alias.symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, "redirected"):
            pack.destination("Forge Test", alias)

    def test_unreviewed_inventory_stops_before_signature_or_copy(self):
        with patch.object(pack.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "reviewed"):
                pack.validate_runtime(self.root)
            run.assert_not_called()

    def test_app_and_packager_share_revision(self):
        source = (pack.ROOT / "engine/EmbeddedRuntime.swift").read_text()
        self.assertIn('static let revision = "' + pack.REVISION + '"', source)
        self.assertIn('static let identifier = "' + pack.IDENTIFIER + '"', source)
