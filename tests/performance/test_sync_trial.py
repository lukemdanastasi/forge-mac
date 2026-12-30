"""Exercise the timing runner offline without starting any clients."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from performance import sync_trial as sync


ACTIVE = b"msync: bootstrapped mach port on test.\nmsync: up and running.\n"


def trace(order="148"):
    return b"".join(w.encode() + b" 10000000" + b" 15" * sync.SAMPLES + b"\n" for w in order)


class SyncTrialTests(unittest.TestCase):
    def test_parse_and_activation_are_strict(self):
        data = trace("814")
        for mode, banner in (("default", b""), ("msync", ACTIVE)):
            rows = sync.parse_output(data, banner, mode, "814")
            self.assertEqual([r["workers"] for r in rows], [8, 1, 4])
            self.assertEqual(rows[0]["ticks"], [15] * 4096)
            for bad in (ACTIVE if not banner else b"", ACTIVE * 2, b"msync: up and running.\n",
                        b"msync: failure\n", b"?" * 65537):
                with self.assertRaises(ValueError):
                    sync.parse_output(data, bad, mode, "814")

    def test_incomplete_corrupt_and_mixed_rows_fail(self):
        data = trace()
        for bad in (b"", data[:-1], data + b"\n", data + data, trace("184"), trace("141"),
                    data.replace(b" 15", b"", 1), data.replace(b" 15", b" 15 15", 1),
                    data.replace(b" 15", b" 0", 1), data.replace(b" 15", b" -5", 1),
                    data.replace(b" 15", b" 9223372036854775808", 1),
                    data.replace(b" 10000000", b" 123", 1)):
            with self.assertRaises(ValueError):
                sync.parse_output(bad, b"", "default", "148")

    def test_balanced_order_and_unmeasured_setup(self):
        seen = []

        def trial(prefix, mode, order):
            self.assertEqual(prefix, "events-" + mode)
            seen.append((mode, order))
            return sync.parse_output(trace(order), ACTIVE if mode == "msync" else b"", mode, order)

        paths = {mode: "events-" + mode for mode in sync.MODES}
        with patch.object(sync, "trial", trial), patch.object(sync, "require_idle"), \
                patch.object(sync, "initialise") as setup, contextlib.redirect_stderr(io.StringIO()):
            summary = sync.measure(paths)
        self.assertEqual(setup.call_count, 2)
        self.assertEqual(len(seen), 14)
        for first in [seen[2::4], seen[4::4]]:
            self.assertEqual(len({mode for mode, _ in first}), 1)
            for pos in range(3):
                self.assertEqual({order[pos] for _, order in first}, set("148"))
        for a, b in zip(seen[2::2], seen[3::2]):
            self.assertEqual(a[1], b[1])
            self.assertNotEqual(a[0], b[0])
        self.assertEqual([row["workers"] for row in summary], [1, 4, 8])
        self.assertTrue(all(row["pairs"] == 6 and row["default"]["p99_us"] == 1.5 for row in summary))

    def test_closed_client_required(self):
        for name in (b"", b"/Applications/CrossOver", b"C:\\Games\\Diablo IV\\Diablo IV.exe",
                     b"  C:\\test\\Battle.net Launcher.exe\n", b"/build/bin/wineserver", b"Agent.exe"):
            with patch.object(sync.subprocess, "check_output", return_value=name), self.assertRaises(ValueError):
                sync.require_idle()

    def test_isolation_and_no_inherited_wine_settings(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sync, "LOCAL", Path(tmp).resolve()), \
                patch.dict(os.environ, {"WINEMSYNC": "1", "WINEPREFIX": "/other", "TOKEN": "private"}):
            for name in ("", "/absolute", "../parent", "a/b", "a" * 24):
                with self.assertRaises(ValueError):
                    sync.targets(name)
            prefix = sync.targets("first")["default"]
            (prefix / ".forge-home").mkdir(parents=True)
            env = sync.environment(prefix, "default", "148")
            self.assertNotIn("TOKEN", env)
            self.assertNotIn("WINEMSYNC", env)
            self.assertEqual(env["WINEPREFIX"], str(prefix))
            self.assertEqual(env["HOME"], str(prefix / ".forge-home"))
            self.assertEqual(sync.environment(prefix, "msync", "148"), dict(env, WINEMSYNC="1"))
            with self.assertRaises(ValueError):
                sync.targets("first")
            sync.targets("second")["msync"].symlink_to(prefix)
            with self.assertRaises(ValueError):
                sync.targets("second")

    def test_timeout_aborts_and_waits_only_for_own_server(self):
        with patch.object(sync, "require_idle"), patch.object(sync, "environment", return_value={}), \
                patch.object(sync.subprocess, "run", side_effect=[subprocess.TimeoutExpired("fixture", 45), None]) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                sync.trial("isolated", "msync", "148")
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args.args[0], [sync.SERVER, "-w"])
            self.assertEqual(run.call_args.kwargs["cwd"], "isolated")


if __name__ == "__main__":
    unittest.main()
