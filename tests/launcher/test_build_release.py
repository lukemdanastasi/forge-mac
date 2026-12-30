"""Exercise the isolated source builder without Wine, the Apple kit or downloads."""
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from engine import build_release as release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.archive = self.root / "files.tar"
        self.dest = self.root / "destination"

    def package(self, *names):
        with tarfile.open(self.archive, "w") as stream:
            for name in names:
                file = tarfile.TarInfo(name)
                if name.endswith("/"):
                    file.type = tarfile.DIRTYPE
                    stream.addfile(file)
                elif name.endswith("link"):
                    file.type, file.linkname = tarfile.SYMTYPE, "other"
                    stream.addfile(file)
                else:
                    file.size = 2
                    stream.addfile(file, io.BytesIO(b"ok"))

    def test_only_selected_support_components(self):
        gecko = "Libraries/Wine/share/wine/gecko/wine-gecko/test"
        name = "Libraries/Wine/lib/libfreetype.6.dylib"
        self.package(gecko, name, "Libraries/Wine/bin/wine", "Libraries/Wine/lib/unexpected.dylib",
                     "Libraries/Wine/share/wine/gecko2/other", "Other/libfreetype.6.dylib")
        count = release.extract_files(self.archive, self.dest, release.support_file)
        self.assertEqual(count, 2)
        self.assertEqual({str(p.relative_to(self.dest)) for p in self.dest.rglob("*") if p.is_file()}, {gecko, name})

    def test_reject_absolute_traversal_links_and_duplicates(self):
        for names in [("/absolute",), ("inside/../other",), ("subdir/link",), ("duplicate", "duplicate")]:
            with self.subTest(names=names), self.assertRaises(ValueError):
                self.package(*names)
                release.extract_files(self.archive, self.dest, lambda p: True)
        self.assertFalse((self.root / "other").exists())

    def test_mono_empty_directory_is_present_and_not_a_file(self):
        self.package("mono/lib/4.0/", "mono/lib/4.5/mscorlib.dll", "unselected/")
        count = release.extract_files(self.archive, self.dest, lambda p: p.parts[0] == "mono",
                                      keep_directories=True)
        self.assertEqual(count, 1)
        self.assertTrue((self.dest / "mono/lib/4.0").is_dir())
        self.assertFalse((self.dest / "unselected").exists())

    def test_mono_empty_directory_cannot_escape(self):
        self.dest.mkdir()
        (self.dest / "mono").symlink_to(self.root)
        self.package("mono/outside/")
        with self.assertRaisesRegex(ValueError, "Redirected"):
            release.extract_files(self.archive, self.dest, lambda p: True, keep_directories=True)
        self.assertFalse((self.root / "outside").exists())

    def test_redirected_parent_is_rejected(self):
        self.dest.symlink_to(self.root)
        self.package("outside")
        with self.assertRaisesRegex(ValueError, "Redirected"):
            release.extract_files(self.archive, self.dest, lambda p: True)
        self.assertFalse((self.root / "outside").exists())

    def test_verify_each_archive_and_reject_link(self):
        f = self.root / "fake"
        f.write_bytes(b"fixture")
        with patch.object(release, "ARCHIVES", {"fake": release.digest(f)}), \
                patch.object(release, "PACKAGES", {"tool/1": release.digest(f)}):
            tool = self.root / "tool.tar.gz"
            for data in (None, b"other"):
                if data:
                    tool.write_bytes(data)
                with self.assertRaisesRegex(ValueError, "tool.tar.gz"):
                    release.verify_archives(self.root, self.root)
            tool.write_bytes(b"fixture")
            release.verify_archives(self.root, self.root)
            f.unlink()
            f.symlink_to(tool)
            with self.assertRaisesRegex(ValueError, "fake"):
                release.verify_archives(self.root, self.root)

    def test_loader_paths_must_resolve_to_an_approved_sibling(self):
        (self.root / "libtest.dylib").touch()
        with patch.object(release, "LIBRARIES", {"libtest.dylib"}), \
                patch.object(release.subprocess, "check_output") as otool:
            otool.return_value = ("library:\n\t@loader_path/./libtest.dylib (compatibility version 1)\n"
                                  "\t/usr/lib/libSystem.B.dylib (compatibility version 1)\n")
            release.verify_support(self.root)
            for dep in ("@loader_path/../libtest.dylib", "@loader_path/other", "/tmp/libtest.dylib"):
                otool.return_value = "library:\n\t" + dep + " (compatibility version 1)\n"
                with self.assertRaisesRegex(ValueError, "dependency"):
                    release.verify_support(self.root)

    def test_failure_to_select_gcc_stops_before_make(self):
        (self.root / "lib").mkdir()
        def configure(*args, **kwargs):
            (kwargs["cwd"] / "Makefile").write_text("i386_CC = clang\nx86_64_CC = clang\n")
        with patch.object(release.subprocess, "run", side_effect=configure) as run:
            with self.assertRaisesRegex(ValueError, "Windows compiler"):
                release.compile_wine(self.root, self.root / "lib", {}, 4, None)
            self.assertEqual(run.call_count, 1)

    def test_kit_manifest_covers_windows_files_and_link_destinations(self):
        lib = self.root / "redist"
        lib.mkdir()
        binary = lib / "graphics.dll"
        binary.write_bytes(b"fixture")
        link = lib / "alias"
        link.symlink_to("graphics.dll")
        paths = [Path("alias"), Path("graphics.dll")]
        original = release.inventory_digest(lib, paths)
        self.assertEqual(original, release.inventory_digest(lib, reversed(paths)))
        with patch.object(release, "OVERLAY_DIGEST", original), patch.object(release, "verify_apple") as signed:
            self.assertEqual(set(release.verify_overlay(lib)), set(paths))
            signed.assert_called_once_with(lib)
            binary.write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "contents"):
                release.verify_overlay(lib)
            binary.write_bytes(b"fixture")
            (lib / "unexpected").touch()
            with self.assertRaisesRegex(ValueError, "contents"):
                release.verify_overlay(lib)
            link.unlink()
            link.symlink_to("../redist/graphics.dll")
            self.assertNotEqual(original, release.inventory_digest(lib, paths))
            link.unlink()
            link.symlink_to("..")
            with self.assertRaisesRegex(ValueError, "leaves"):
                release.inventory_digest(lib, paths)

    def test_exact_compilers_make_targets_and_install_root(self):
        (self.root / "lib").mkdir()
        def run(args, **kwargs):
            if args[0].endswith("configure"):
                output = kwargs["cwd"]
                (output / "tools/sfnt2fon").mkdir(parents=True)
                (output / "include").mkdir()
                (output / "include/config.h").write_text(
                    '#define SONAME_LIBGNUTLS "libgnutls.30.dylib"\n#define HAVE_GNUTLS_CIPHER_INIT 1\n'
                    '#define SONAME_LIBFREETYPE "libfreetype.6.dylib"\n#define SONAME_LIBVULKAN "libMoltenVK.dylib"\n')
                (output / "Makefile").write_text("i386_CC = i686-w64-mingw32-gcc\n"
                                                "x86_64_CC = x86_64-w64-mingw32-gcc\n"
                                                "i386_CFLAGS = -O2\nx86_64_CFLAGS = -O2\n")
        with patch.object(release.subprocess, "run", side_effect=run) as child:
            install = release.compile_wine(self.root, self.root / "lib", {}, 9, None)
        self.assertEqual(install, self.root / "stage/opt/forge")
        configure, make, stage = child.call_args_list
        self.assertEqual(configure.kwargs["env"]["CC"], "/usr/bin/clang -arch x86_64")
        self.assertIn("--with-coreaudio", configure.args[0])
        self.assertEqual(make.args[0], ("make", "-j9", release.LINK_FLAGS))
        self.assertEqual(stage.args[0], ("make", "-j4", release.LINK_FLAGS,
                                         "DESTDIR=" + str(self.root / "stage"), "install"))
