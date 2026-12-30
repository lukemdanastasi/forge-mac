from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

from client_check import Unavailable, snapshot


class ClientChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.prefix = self.root / ".local/prefixes/trial"
        self.logs = self.prefix / "drive_c/users/crossover/AppData/Local/Battle.net/Logs"
        self.logs.mkdir(parents=True)
        (self.prefix / ".forge-battlenet").touch()
        self.log = self.logs / "battle.net-secret.log"

    def test_private_counters_and_exit_code(self):
        self.log.write_bytes(b"secret\xff Render process was terminated and reloaded automatically.\r\n" * 10)
        command = [sys.executable, Path(__file__).with_name("client_check.py").resolve(), "--prefix", "trial"]
        result = subprocess.run(command, cwd=self.root, text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        self.assertIn("automatic renderer reloads 10", result.stdout)
        self.assertNotIn("secret", result.stdout + result.stderr)
        os.utime(self.log, (0, 0))
        (self.logs / "battle.net-next.log").write_bytes(
            b"LaunchBinary: uid=fenris selectedRegion=GLOBAL\nAn agent error occurred: fenris, code=2123 url=private\n"
            b"Update completed: fenris\nRegistration complete for agentUid=fenris and region=us")
        counts = snapshot(self.root, "trial")
        self.assertEqual(counts["automatic renderer reloads"], 0)
        self.assertEqual(counts["Diablo IV launches"], 1)
        self.assertEqual(counts["Diablo IV registrations"], 1)
        self.assertEqual(counts["agent 2123 errors"], 1)
        self.assertEqual(counts["Diablo IV updates completed"], 1)

    def test_reject_missing_empty_redirected_and_foreign_inputs(self):
        for prefix in ["trial", "../trial", "trial/subdir"]:
            with self.assertRaises(Unavailable):
                snapshot(self.root, prefix)
        self.log.touch()
        with self.assertRaises(Unavailable):
            snapshot(self.root, "trial")
        self.log.unlink()
        self.log.symlink_to(self.prefix / ".forge-battlenet")
        with self.assertRaises(Unavailable):
            snapshot(self.root, "trial")
        self.log.unlink()
        self.log.write_bytes(b"one session")
        (self.prefix / ".forge-battlenet").unlink()
        with self.assertRaises(Unavailable):
            snapshot(self.root, "trial")
