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
        self.assertTrue(counts["update observed after latest launch and any 2123"])

    def test_update_order(self):
        launch = b"LaunchBinary: uid=fenris selectedRegion=GLOBAL\n"
        retry = b"An agent error occurred: fenris, code=2123 url=private\n"
        update = b"Update completed: fenris\n"
        for data, expected in ((update, False), (launch, False), (update + launch, False),
                               (launch + update + retry, False), (launch + update + launch, False),
                               (launch + retry + update, True), (launch + update, True)):
            self.log.write_bytes(data)
            self.assertIs(snapshot(self.root, "trial")["update observed after latest launch and any 2123"], expected)

    def test_player_rejects_development_and_copied_history(self):
        target = self.root / ".local/Forge Library/prefixes/battlenet"
        target.parent.mkdir(parents=True)
        self.log.write_bytes(b"LaunchBinary: uid=fenris private\n")
        self.prefix.rename(target)
        with self.assertRaises(Unavailable):
            snapshot(self.root, player=True)
        marker = target / ".forge-battlenet"
        marker.write_bytes(b"Forge.bundle.v1\0" + b"a" * 64 + b"\0" + b"b" * 64)
        log = target / self.log.relative_to(self.prefix)
        os.utime(log, (1, 1))
        with self.assertRaises(Unavailable):
            snapshot(self.root, player=True)
        os.utime(marker, (0, 0))
        self.assertEqual(snapshot(self.root, player=True)["Diablo IV launches"], 1)
        with self.assertRaises(Unavailable):
            snapshot(self.root, "trial", player=True)
        command = [sys.executable, Path(__file__).with_name("client_check.py").resolve(), "--player"]
        result = subprocess.run(command, cwd=self.root, text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0)
        self.assertNotIn("private", result.stdout + result.stderr)
        self.assertNotIn(str(self.root), result.stdout + result.stderr)

    def test_no_hard_links_or_special_files(self):
        other = self.root / "private"
        other.write_bytes(b"not a log")
        os.link(other, self.log)
        with self.assertRaises(Unavailable):
            snapshot(self.root, "trial")
        self.log.unlink()
        os.mkfifo(self.log)
        with self.assertRaises(Unavailable):
            snapshot(self.root, "trial")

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
