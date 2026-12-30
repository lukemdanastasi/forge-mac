import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "build/forge"


class LaunchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="private-root ", dir=ROOT / "build")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.prefixes = self.root / ".local/prefixes"
        self.runtime = self.root / "Wine with spaces"
        shutil.copy(ROOT / "build/fixture", self.runtime)
        self.setup = self.root / "private-name $(touch injected)" / "Battle.net-Setup.exe"
        self.setup.parent.mkdir()
        self.setup.touch()
        self.env = dict(os.environ, WINEPREFIX="sentinel", WINEDLLOVERRIDES="bad", FORGE_SECRET="secret",
                        WINE_SIMULATE_WRITECOPY="bogus", D3DM_MTL4="bogus", FORGE_PRESENT_MODE="bogus",
                        FORGE_QUERY_MEMORY="bogus", CX_APPLEGPTK_LIBD3DSHARED_PATH="private-inherited-library")

    def command(self, action="smoke", name="proof", execute=True, source=None, writecopy=False, client_gpu=False,
                skip_nvapi=False, metal3=False, large_surface=False, present_mode=None, query_memory=False,
                apple_library=False, client_software=False):
        args = [CLI, action, "--prefix", name, "--runtime", self.runtime]
        if action == "setup":
            args += ["--installer", self.setup]
        if writecopy:
            args.append("--writecopy")
        if client_gpu:
            args.append("--client-gpu")
        if client_software:
            args.append("--client-software")
        if skip_nvapi:
            args.append("--no-nvapi")
        if metal3:
            args.append("--metal3")
        if apple_library:
            args.append("--apple-library")
        if large_surface:
            args.append("--surface-1440p")
        if query_memory:
            args.append("--query-memory")
        if present_mode is not None:
            args += ["--present-mode", present_mode]
        if source is not None:
            args += ["--game-source", source]
        return args + (["--run"] if execute else [])

    def invoke(self, *args, succeeds=True, **kw):
        result = subprocess.run(self.command(*args, **kw), cwd=self.root, env=self.env,
                                capture_output=True, text=True, timeout=8)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode == 0, succeeds, output)
        for token in ["private-", str(self.root), "secret"]:
            self.assertNotIn(token, output)
        self.assertEqual(self.env["WINEPREFIX"], "sentinel")
        return output

    def test_dry_run_no_writes(self):
        self.assertIn("Dry run", self.invoke("setup", execute=False))
        self.assertFalse(self.prefixes.parent.exists())

    def test_runtime_and_installer_preflight(self):
        self.setup.unlink()
        self.invoke("setup", succeeds=False)
        self.runtime.chmod(0o600)
        self.invoke(succeeds=False)
        self.runtime.write_text("bogus binary")
        self.runtime.chmod(0o700)
        self.invoke(succeeds=False)
        self.runtime.unlink()
        self.invoke(succeeds=False)
        self.assertFalse(self.prefixes.exists())

    def test_invalid_or_existing_prefix(self):
        for name in ("../escape", "/tmp", "..", "nested/child", "", "line\n"):
            self.invoke(name=name, succeeds=False)
        self.invoke()
        self.invoke(succeeds=False)
        self.invoke("launch", succeeds=False)
        self.assertEqual((self.prefixes / "proof/fixture").read_text().splitlines()[2:],
                         ["cmd.exe", "/d", "/c", "ver"])

    def test_linked_prefix(self):
        (self.root / ".local").symlink_to(self.setup.parent)
        self.invoke(succeeds=False)
        self.assertFalse((self.setup.parent / "prefixes").exists())

    def test_literal_arguments_and_battlenet_only(self):
        self.invoke("setup")
        prefix = self.prefixes / "proof"
        record = prefix / "fixture"
        self.assertEqual(record.read_text().splitlines(),
                         list(map(str, [prefix, self.setup.parent, self.setup])))
        self.assertFalse((self.setup.parent / "injected").exists())
        self.invoke("launch", succeeds=False)
        exe = prefix / "drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe"
        exe.parent.mkdir(parents=True)
        exe.symlink_to(self.setup)
        self.invoke("launch", succeeds=False)
        exe.unlink()
        exe.touch()
        self.invoke("launch")
        self.assertEqual(record.read_text().splitlines(), list(map(str, [prefix, exe.parent, exe])))
        self.runtime = self.runtime.rename(self.root / "Another Wine")
        self.invoke("launch", succeeds=False)

    def test_nonzero_exit(self):
        self.assertIn("23", self.invoke("setup", "fail-child", succeeds=False))

    def test_gpu_probe_requires_fixture_and_reports_hresult(self):
        self.invoke("probe", succeeds=False)
        (self.root / "build").mkdir()
        (self.root / "build/forge-d3d12.exe").touch()
        self.assertEqual(self.invoke("probe").count("STATS OK"), 2)
        self.assertIn("0x80004005", self.invoke("probe", "gpu-error", succeeds=False))
        self.assertIn("STATS 0x80004005", self.invoke("probe", "gpu-stats", succeeds=False))
        self.assertIn("Missing query heap", self.invoke("probe", "gpu-old", succeeds=False))
        self.assertIn("Incomplete query heap", self.invoke("probe", "gpu-short", succeeds=False))

    def test_cancel_waiting_launcher(self):
        with subprocess.Popen(self.command("setup", "wait-child"), cwd=self.root, env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            self.assertIn("Started Wine", "".join(proc.stdout.readline() for _ in range(3)))
            for _ in range(100):
                if (self.prefixes / "wait-child/fixture").exists():
                    break
                time.sleep(0.01)
            proc.send_signal(signal.SIGINT)
            output, error = proc.communicate(timeout=4)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("status 15", error)
            self.assertNotIn("private-", output + error)

    def test_presentation_requires_full_report_and_clean_exit(self):
        self.invoke("present", succeeds=False)
        (self.root / "build").mkdir()
        (self.root / "build/forge-present.exe").touch()
        self.assertIn("720 Present calls", self.invoke("present", name="metal3-test", metal3=True))
        self.assertIn("720 Present calls", self.invoke("present", name="window-full", large_surface=True))
        self.invoke("present", name="window-small", large_surface=True, succeeds=False)
        self.invoke("setup", large_surface=True, succeeds=False)
        self.assertIn("PRESN 0x887A0005", self.invoke("present", name="window-error", succeeds=False))
        for name in ("window-short", "window-private", "window-hang"):
            self.assertIn("Incomplete", self.invoke("present", name=name, succeeds=False))

    def test_presentation_checks_confirm_the_requested_schedule(self):
        (self.root / "build").mkdir()
        (self.root / "build/forge-present.exe").touch()
        for mode in ("main", "worker", "fiber", "worker-fiber"):
            result = self.invoke("present", name="schedule-" + mode, present_mode=mode, large_surface=True)
            self.assertIn("720 Present calls", result)
            self.assertIn(" · " + mode + " · ", result)
        for name in ("window-wrong", "window-old"):
            self.assertIn("Incomplete", self.invoke("present", name=name, present_mode="worker", succeeds=False))
        self.assertIn("FIBER 0x00000003", self.invoke("present", name="window-fiber-error",
                                                    present_mode="fiber", succeeds=False))

    def test_memory_query_is_opt_in_and_requires_both_segments(self):
        (self.root / "build").mkdir(exist_ok=True)
        (self.root / "build/forge-present.exe").touch()
        for action in ("setup", "launch", "smoke", "smoke32", "probe"):
            self.assertIn("standalone window", self.invoke(action, query_memory=True, succeeds=False))
        self.assertNotIn("memory queries", self.invoke("present", name="mem-off"))
        self.assertIn("Local budget nonzero, non-local budget zero",
                      self.invoke("present", name="mem-on", query_memory=True, present_mode="worker-fiber"))
        self.assertIn("Local budget zero", self.invoke("present", name="mem-zero", query_memory=True))
        for name in ("mem-omitted", "mem-invalid", "mem-bad-hr"):
            self.assertIn("Incomplete", self.invoke("present", name=name, query_memory=True, succeeds=False))
        self.assertIn("NONLC 0x80004001", self.invoke("present", name="mem-error", query_memory=True,
                                                    succeeds=False))
        self.assertIn("FIBER 0x00000008", self.invoke("present", name="window-fiber-mismatch",
                                                    present_mode="fiber", succeeds=False))

    def test_schedule_only_for_presentation_fixture(self):
        for action in ("setup", "launch", "smoke", "smoke32", "probe"):
            self.assertIn("standalone window", self.invoke(action, present_mode="main", succeeds=False))
        for mode in ("", "3", "arbitrary", "fiber\n", "--run"):
            self.invoke("present", present_mode=mode, succeeds=False)
        self.assertFalse(self.prefixes.exists())

    def game_fixture(self):
        source = self.root / "Diablo IV"
        for rel in [".build.info", "Diablo IV.exe", "Diablo IV Launcher.exe",
                    "Data/data/data.000", "Data/config/ab/cd/" + "1" * 32,
                    "Data/settings.json", "D3D12/example.dll", "BlizzardBrowser/locales/en.pak",
                    "FenrisDebug.txt", "personal.log", ".product.db", "product.db", "Accounts/user.dat",
                    "icudt71l.dat", "BlizzardBrowser/icudtl.dat", "profile.dat", "Data/data/cache.idx"]:
            file = source / rel
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"fixture content")
        return source

    def test_game_staging_is_opt_in_and_copy_on_write(self):
        source = self.game_fixture()
        self.invoke("setup", source=source, execute=False)
        self.assertFalse(self.prefixes.exists())
        self.invoke("setup", source=source)
        prefix = self.prefixes / "proof"
        game = prefix / "drive_c/Games/Diablo IV"
        for path in [".build.info", ".product.db", "Diablo IV.exe", "Data/data/data.000", "D3D12/example.dll",
                     "BlizzardBrowser/locales/en.pak", "Data/config/ab/cd/" + "1" * 32,
                     "icudt71l.dat", "BlizzardBrowser/icudtl.dat"]:
            self.assertEqual((game / path).read_bytes(), b"fixture content")
            self.assertFalse((game / path).samefile(source / path))
        for omitted in ["FenrisDebug.txt", "personal.log", "product.db", "Data/settings.json", "Accounts", "profile.dat"]:
            self.assertFalse((game / omitted).exists())
        (game / "Data/data/data.000").write_bytes(b"changed")
        self.assertEqual((source / "Data/data/data.000").read_bytes(), b"fixture content")
        self.invoke("setup", source=source, succeeds=False)
        self.assertEqual((game / "Data/data/data.000").read_bytes(), b"changed")

    def test_missing_per_game_record_stops_before_copy(self):
        source = self.game_fixture()
        (source / ".product.db").unlink()
        self.assertIn(".product.db", self.invoke("setup", source=source, succeeds=False))
        self.assertFalse(self.prefixes.exists())

    def test_reject_links_missing_content_and_unrelated_actions(self):
        source = self.game_fixture()
        self.invoke("smoke", source=source, succeeds=False)
        link = source / "Data/nested"
        link.symlink_to(self.setup.parent)
        self.invoke("setup", source=source, succeeds=False)
        link.unlink()
        (source / "Data/data/data.000").unlink()
        self.invoke("setup", source=source, succeeds=False)
        self.assertFalse(self.prefixes.exists())

    def test_reject_redirected_home_on_launch(self):
        self.invoke("setup")
        prefix = self.prefixes / "proof"
        home = prefix / ".forge-home"
        self.assertTrue((home / "Documents").is_dir())
        exe = prefix / "drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        home.rename(prefix / "previous-home")
        home.symlink_to(self.setup.parent)
        self.assertIn("private Wine home", self.invoke("launch", succeeds=False))

    def test_apple_library_requires_the_verified_kit_beside_the_loader(self):
        for action in ("smoke", "smoke32", "setup"):
            self.assertIn("Graphics options", self.invoke(action, apple_library=True, succeeds=False))
        for action in ("launch", "present", "probe"):
            self.assertIn("Apple 4.0 beta 4", self.invoke(action, apple_library=True, succeeds=False))
        self.assertFalse(self.prefixes.exists())
        lib = self.root / "runtime" / "lib"
        unix = lib / "wine/x86_64-unix"
        unix.mkdir(parents=True)
        self.runtime = Path(shutil.copy(self.runtime, unix / "wine"))
        shared = lib / "external/libd3dshared.dylib"
        shared.parent.mkdir()
        shared.symlink_to(self.runtime)
        self.assertIn("Apple 4.0 beta 4", self.invoke("present", apple_library=True, succeeds=False))
        shared.unlink()
        shutil.copy(self.runtime, shared)
        self.assertIn("Apple 4.0 beta 4", self.invoke("probe", apple_library=True, succeeds=False))
        self.assertFalse(self.prefixes.exists())

    def test_writecopy_only_on_explicit_client_launch(self):
        self.invoke("smoke", writecopy=True, succeeds=False)
        self.invoke("setup", name="compat-setup", writecopy=True)
        self.invoke("setup", name="compat-test")
        exe = self.prefixes / "compat-test/drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        self.invoke("launch", name="compat-test", succeeds=False)
        self.assertIn("write-copy", self.invoke("launch", name="compat-test", writecopy=True))
        self.invoke("smoke", name="no-compat")

    def test_browser_graphics_only_for_installed_client(self):
        for action in ("setup", "smoke", "smoke32", "probe"):
            self.invoke(action, client_gpu=True, succeeds=False)
        self.assertFalse(self.prefixes.exists())
        self.invoke("setup", name="compat-test")
        prefix = self.prefixes / "compat-test"
        exe = prefix / "drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        result = self.invoke("launch", name="compat-test", client_gpu=True, writecopy=True)
        self.assertIn("browser graphics", result)
        self.assertEqual((prefix / "fixture").read_text().splitlines()[2:], [str(exe), "--in-process-gpu"])
        self.invoke("launch", name="compat-test", writecopy=True)
        self.assertEqual((prefix / "fixture").read_text().splitlines()[2:], [str(exe)])

    def test_software_browser_switches_only_reach_battlenet(self):
        for action in ("setup", "smoke", "smoke32", "probe", "present"):
            self.invoke(action, client_software=True, succeeds=False)
        self.assertFalse(self.prefixes.exists())
        self.invoke("setup", name="browser")
        prefix = self.prefixes / "browser"
        exe = prefix / "drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        self.invoke("launch", name="browser", client_gpu=True, client_software=True, succeeds=False)
        result = self.invoke("launch", name="browser", client_software=True)
        self.assertIn("Software rendering", result)
        self.assertEqual((prefix / "fixture").read_text().splitlines()[2:],
                         [str(exe), "--in-process-gpu", "--disable-gpu"])

    def test_nvidia_interfaces_scoped_to_probe_and_client(self):
        self.invoke("setup", skip_nvapi=True, succeeds=False)
        self.invoke("smoke", skip_nvapi=True, succeeds=False)
        self.invoke("setup", name="nvapi-off")
        exe = self.prefixes / "nvapi-off/drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        self.assertIn("NVAPI", self.invoke("launch", name="nvapi-off", skip_nvapi=True))
        (self.root / "build").mkdir()
        (self.root / "build/forge-d3d12.exe").touch()
        self.assertIn("STATS OK", self.invoke("probe", name="nvapi-off-probe", skip_nvapi=True))

    def test_metal3_control_only_for_graphics(self):
        self.invoke("setup", metal3=True, succeeds=False)
        self.invoke("smoke32", metal3=True, succeeds=False)
        self.invoke("setup", name="metal3-test")
        exe = self.prefixes / "metal3-test/drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        self.assertIn("Metal 3", self.invoke("launch", name="metal3-test", metal3=True))
        (self.root / "build").mkdir()
        (self.root / "build/forge-d3d12.exe").touch()
        self.invoke("probe", name="metal3-test-nvapi-off", metal3=True, skip_nvapi=True)
