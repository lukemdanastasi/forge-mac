import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from performance import match_settings as check

BUILD = "Active!DEC:1|Version!STRING:0|Other\n1|1.2.3.456|not-for-output\n"
PREFS = "\n".join(f'{key} "1"' for key in sorted(check.FIELDS)) + '\nOther "private"\n'


class SettingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.paths = []
        for label in ("private-player", "private-control"):
            game = self.root / label
            game.mkdir()
            (game / ".build.info").write_text(BUILD)
            prefs = game / "LocalPrefs.txt"
            prefs.write_text(PREFS)
            self.paths.extend((game, prefs))

    def test_only_selected_settings_and_numeric_version(self):
        self.paths[3].write_text(PREFS.replace('"1"', '"1.0000"').replace("private", "hidden"))
        result = check.compare(*self.paths)
        self.assertTrue(result["saved_settings_and_version_match"])
        self.assertEqual(result["fields_checked"], 48)
        self.assertEqual(result["fields_matched"], 48)
        for value in ("private", "hidden", "not-for-output", "LocalPrefs", "Other", str(self.root)):
            self.assertNotIn(value, json.dumps(result))

    def test_mismatch_and_missing_are_distinct(self):
        self.paths[1].write_text(PREFS.replace('Vsync "1"', 'Vsync "0"').replace('DLSSG "1"', ''))
        result = check.compare(*self.paths)
        self.assertFalse(result["saved_settings_and_version_match"])
        self.assertEqual(result["missing"], ["DLSSG"])
        self.assertEqual(result["different"], ["Vsync"])
        self.assertEqual(result["fields_matched"], 46)

    def test_missing_from_both_and_build_change_are_not_matches(self):
        for file in (self.paths[1], self.paths[3]):
            file.write_text(PREFS.replace('LimitCutsceneFPS "1"', ''))
        result = check.compare(*self.paths)
        self.assertFalse(result["saved_settings_and_version_match"])
        self.assertEqual(result["missing"], ["LimitCutsceneFPS"])
        for file in (self.paths[1], self.paths[3]):
            file.write_text(PREFS)
        (self.paths[0] / ".build.info").write_text(BUILD.replace("456", "457"))
        self.assertFalse(check.compare(*self.paths)["saved_settings_and_version_match"])

    def test_reject_ambiguous_or_malformed_sources(self):
        for info in ("", BUILD.replace("Version", "Other"), BUILD + "1|1.0.0.0|abc\n",
                     BUILD.replace("456", "private"), BUILD.replace("1|1.2", "0|1.2"),
                     BUILD.replace("Other", "Version"), BUILD + "1|2"):
            with self.assertRaises(ValueError):
                check.game_version(info.splitlines())
        for prefs in (PREFS + 'Vsync "1"', "DLSS", 'Vsync "NaN"', 'DisplayModeWidth "99999999"'):
            with self.assertRaises(ValueError):
                check.graphics(prefs.splitlines())

    def test_refuse_shared_file_link_redirect_fifo_and_large_input(self):
        with self.assertRaises(ValueError):
            check.compare(*self.paths[:2], *self.paths[:2])
        path = self.paths[1]
        path.unlink()
        path.symlink_to(self.paths[3])
        with self.assertRaises(ValueError):
            check.compare(*self.paths)
        path.unlink()
        os.link(self.paths[3], path)
        with self.assertRaises(ValueError):
            check.compare(*self.paths)
        path.unlink()
        os.mkfifo(path)
        with self.assertRaises((ValueError, OSError)):
            check.compare(*self.paths)
        path.unlink()
        path.write_bytes(b"x" * (check.LIMIT + 1))
        with self.assertRaises(ValueError):
            check.compare(*self.paths)

    def test_cli_failure_does_not_print_file_paths(self):
        self.paths[1].unlink()
        command = ["match_settings", "--forge-game", str(self.paths[0]), "--forge-prefs", str(self.paths[1]),
                   "--control-game", str(self.paths[2]), "--control-prefs", str(self.paths[3])]
        with patch.object(sys, "argv", command), contextlib.redirect_stderr(io.StringIO()) as errors, \
                self.assertRaises(SystemExit) as result:
            check.main()
        self.assertEqual(result.exception.code, 2)
        self.assertNotIn("private-player", errors.getvalue())
        self.assertNotIn(str(self.root), errors.getvalue())
