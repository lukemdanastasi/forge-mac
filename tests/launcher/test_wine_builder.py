"""Offline checks for the local WineCX builder. No kit or Wine required."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import build_wine as builder


STATUS = r"""cat <<\_WINE_EOF >$tmp/makefile && return
# make
x86_64_LDFLAGS = -Wl,--build-id
UNIXLDFLAGS = -Wl,-rpath,@loader_path\/
TOP_INSTALL_LIB = unrelated
SUBDIRS = \
   server unrelated
DISABLED_SUBDIRS = other
EXTERNAL_SUBDIRS = unrelated
	echo "wine-$(PACKAGE_VERSION)"
_WINE_EOF
trailer"""


class BuilderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def test_fresh_is_read_only_and_rejects_reuse(self):
        work, target = builder.fresh("testing-1", self.root)
        self.assertEqual(work, self.root / "builds/testing-1")
        self.assertEqual(target, self.root / "winecx-local-testing-1")
        self.assertEqual(list(self.root.iterdir()), [])
        work.mkdir(parents=True)
        with self.assertRaises(ValueError):
            builder.fresh("testing-1", self.root)
        (self.root / "winecx-local-two").touch()
        with self.assertRaises(ValueError):
            builder.fresh("two", self.root)

    def test_rejects_redirected_destinations_and_bad_names(self):
        for name in ("", ".", "other/work", "../a", " test", "A", "a\n", "a" * 32):
            with self.subTest(name=name), self.assertRaises(ValueError):
                builder.fresh(name, self.root)
        (self.root / "winecx-local-one").symlink_to("missing")
        with self.assertRaises(ValueError):
            builder.fresh("one", self.root)
        (self.root / "builds").symlink_to(self.root)
        with self.assertRaises(ValueError):
            builder.fresh("two", self.root)

    def test_template_includes_only_prerequisites_and_pinned_flags(self):
        text = builder.make_template(STATUS)
        self.assertNotIn("unrelated", text)
        self.assertNotIn("trailer", text)
        self.assertIn("SUBDIRS = " + builder.MODULES + "\nDISABLED_SUBDIRS =\n", text)
        self.assertIn("-Wl,-timestamp:" + str(builder.REVISION_TIME), text)
        self.assertIn("-Wl,-rpath,@loader_path/../../", text)
        self.assertIn("forge-legacy", text)
        for malformed in (STATUS * 2, STATUS.split("\n_WINE_EOF")[0], "", STATUS.replace("build-id", "other")):
            with self.assertRaises(ValueError):
                builder.make_template(malformed)

    def test_rejects_unsupported_unix_source_list(self):
        (self.root / "include").mkdir()
        (self.root / "include/Makefile.in").write_text("wine/iaccessible2.idl\nkeep\n")
        module = self.root / "dlls/ntdll/Makefile.in"
        module.parent.mkdir(parents=True)
        module.write_text("SOURCES = unix/only.c\nEXTRA_OBJS =\n")
        with self.assertRaisesRegex(ValueError, "module list"):
            builder.filter_modules(self.root)

    def test_verifies_archive_patches_and_notices_before_signatures(self):
        archive = self.root / "archive"
        archive.write_bytes(b"fixture")
        with self.assertRaisesRegex(ValueError, "archive checksum"):
            builder.verify_inputs(archive, self.root, self.root)
        with patch.object(builder, "ARCHIVE", builder.digest(archive)):
            for name in builder.PATCHES:
                (self.root / name).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "patch checksum"):
                builder.verify_inputs(archive, self.root, self.root)
            with patch.object(builder, "PATCHES", {}), patch.object(builder, "verify_apple") as verify:
                with self.assertRaisesRegex(ValueError, "notice"):
                    builder.verify_inputs(archive, self.root, self.root)
                verify.assert_not_called()
                for name in builder.NOTICES:
                    (self.root / name).write_bytes(b"fixture")
                builder.verify_inputs(archive, self.root, self.root)
                verify.assert_called_once_with(self.root / "redist/lib")

    def test_rejects_redirected_apple_file(self):
        (self.root / "external").mkdir()
        other = self.root / "redirect"
        other.write_bytes(b"fixture")
        (self.root / "external/lib").symlink_to(other)
        with patch.object(builder, "APPLE_FILES", {"lib": builder.digest(other)}):
            with self.assertRaisesRegex(ValueError, "Apple"):
                builder.verify_apple(self.root)

    def test_pair_rejects_wrong_architecture_timestamp_and_exports(self):
        module = self.root / "fixture"
        files = {builder.WINDOWS: module, builder.NATIVE: self.root / "native"}
        with patch.object(builder, "windows_api", side_effect=[{"A"}, {"B"}]):
            with self.assertRaisesRegex(ValueError, "exports"):
                builder.verify_pair(self.root, files)
        with patch.object(builder, "windows_api", return_value={"a"}), \
                patch.object(builder.subprocess, "check_output", return_value="symbol\n"):
            for machine, stamp in ((0x014c, builder.REVISION_TIME), (0x8664, 0), (0x8664, builder.REVISION_TIME)):
                module.write_bytes(bytes(60) + (64).to_bytes(4, "little") + b"PE\0\0" +
                                   machine.to_bytes(2, "little") + bytes(2) + stamp.to_bytes(4, "little"))
                if machine == 0x8664 and stamp:
                    builder.verify_pair(self.root, files)
                else:
                    with self.assertRaisesRegex(ValueError, "Win64"):
                        builder.verify_pair(self.root, files)
