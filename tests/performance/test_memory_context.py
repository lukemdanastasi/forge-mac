"""Independent checks of page-counter alignment with an artificial display clock."""
import contextlib
import io
import json
import subprocess
import unittest
from unittest.mock import patch

from performance import display_trial, drawables, memory_context as mem, window_trial
from test_display_trial import events, readings, records, RATIO


def example(t, swapins=0):
    return dict(time=t, pressure=1, footprint_bytes=25 * mem.MIB, swap_used_bytes=17 * mem.MIB,
                compressor_bytes=3 * mem.MIB, swapins=swapins, swapouts=12,
                compressions=100, decompressions=75)


def intervals(times):
    return [drawables.Interval(a, b, 1, 2) for a, b in zip(times, times[1:])]


class MemoryTests(unittest.TestCase):
    def test_activity_is_partitioned_once_even_with_two_hitches_per_sample(self):
        # Half-open sample pairs [0, .125), [.125, .250), [.250, .375).
        rows = [example(i / 8, n) for i, n in enumerate([3, 3, 8, 9])]
        rows[2]["pressure"] = 2
        # Two exactly 50 ms intervals are inside the middle sample pair.
        times = list(range(0, 126, 25)) + [175, 225] + list(range(250, 376, 25))
        result = mem.display_memory(rows, intervals(times), (1_000_000, 1))
        during, other = result["overlapping_50ms_or_longer"], result["other"]
        self.assertEqual(during["sample_pairs"], 1)
        self.assertEqual(other["sample_pairs"], 2)
        self.assertEqual(during["swapin_pages"], 5)
        self.assertEqual(other["swapin_pages"], 1)
        self.assertEqual(during["pairs_with_pressure"], 1)
        self.assertEqual(result["swapin_pages"], 6)
        self.assertAlmostEqual(during["seconds"] + other["seconds"], result["bracket_seconds"])

    def test_long_frame_covers_multiple_sample_pairs_without_counting_touching_edges(self):
        data = [example(i / 8, i) for i in range(6)]
        result = mem.display_memory(data, intervals([100, 125, 500, 525]), (1_000_000, 1))
        self.assertEqual(result["overlapping_50ms_or_longer"]["sample_pairs"], 3)
        self.assertEqual(result["other"]["sample_pairs"], 2)
        self.assertEqual(result["swapin_pages"], 5)

    def test_no_long_frame_no_nearby_counts(self):
        rows = [example(t) for t in (0, 0.125)]
        results = mem.display_memory(rows, intervals([1, 26, 51, 76, 101]), (1_000_000, 1))
        self.assertEqual(results["overlapping_50ms_or_longer"]["sample_pairs"], 0)
        self.assertEqual(results["other"]["sample_pairs"], 1)
        self.assertNotIn('"time"', json.dumps(results))
        self.assertNotIn("footprint_bytes", json.dumps(results))

    def test_numeric_pipe_fields_are_optional_and_strict(self):
        base = "10 0.1 12 1"
        full = base + " 1048576 1 2097152 1048576 0 0 0 0"
        buf = []
        rows = window_trial.parse_samples(full + "\n10.1 0.2 44 1 unavailable", buf)
        self.assertEqual(rows[0], {"time": 10, "cpu_s": 0.1, "bytes_read": 12, "foreground": True})
        self.assertIsNone(buf[1])
        self.assertEqual(buf[0]["footprint_bytes"], mem.MIB)
        with self.assertRaises(ValueError):
            mem.summarize_memory(buf, 10, 10.1)
        with self.assertRaises(ValueError):
            window_trial.parse_samples(full + "\n" + full)
        for invalid in (base, full + " extra", full + ".0", full.replace("1048576", "-1"),
                        full.replace("1048576", "1" * 21), full.replace("1048576", "⑥")):
            with self.assertRaises(ValueError):
                window_trial.parse_samples(invalid + "\n" + full, [])

    def test_integration_uses_inner_display_period_and_optional_data(self):
        def sample(pid, runtime, seconds, listener, *, memory):
            points = readings()
            memory.extend(example(p["time"], i) for i, p in enumerate(points))
            return (records(), events()), points
        with patch.object(window_trial, "sample", side_effect=sample), \
                patch.object(drawables, "timebase", return_value=RATIO):
            result = display_trial.capture(120, 65, memory=True)
        self.assertEqual(result["memory"]["bracket_seconds"], 60)
        self.assertEqual(result["memory"]["swapin_pages"], 600)
        self.assertEqual(result["surrounding_windows"]["duration_ms"], 62000)
        self.assertFalse(result["scored"])
        with patch.object(window_trial, "sample", return_value=((records(), events()), readings())), \
                patch.object(drawables, "timebase", return_value=RATIO):
            result = display_trial.capture(120, 65, memory=True)
            self.assertIsNone(result["memory"])
            self.assertEqual(result["on_glass"]["interval_count"], 3595)
            self.assertNotIn("memory", display_trial.capture(120, 65))

    def test_invalid_brackets_types_and_counter_changes(self):
        first = example(1)
        last = example(1.25)
        for bad in (dict(last, pressure=3), dict(last, pressure=0), dict(last, pressure=True),
                    dict(last, swapins=1.0), dict(last, compressor_bytes=2**64),
                    dict(last, decompressions=74), dict(last, time=float("inf")), dict(last, time=1),
                    dict(last, time=1.251), dict(last, swapouts=-1), dict(last, extra="private")):
            with self.assertRaises(ValueError):
                mem.summarize_memory([first, bad], 1.02, 1.21)
        for start, end in ((0, 1.25), (1, 1.251), (1, 1), (True, 1.24), (1, float("nan"))):
            with self.assertRaises(ValueError):
                mem.summarize_memory([first, last], start, end)

    def test_aggregate_windows_distinguish_long_window_from_individual_hitch(self):
        points = readings()
        rows = [example(p["time"], i) for i, p in enumerate(points)]
        result = window_trial.report(records(), 120, points, memory=rows)
        self.assertNotIn("overlapping_50ms_or_longer", result["memory"])
        slow = result["memory"]["overlapping_windows_with_50ms_peak"]
        self.assertEqual(slow["sample_pairs"], 10)
        self.assertEqual(slow["swapin_pages"], 10)
        self.assertEqual(result["memory"]["other"]["swapin_pages"], 610)
        self.assertNotIn("memory", window_trial.report(records(), 120, points))
        self.assertIsNone(window_trial.report(records(), 120, points, memory=[])["memory"])
        points[40]["foreground"] = False
        self.assertIsNone(window_trial.report(records(), 120, points, memory=rows)["memory"])

    def test_memory_mode_is_explicit_in_private_pipe(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as temp:
            binary = Path(temp).resolve() / "dummy"
            binary.touch()
            with patch.object(window_trial, "SAMPLER", binary), patch.object(subprocess, "Popen") as popen, \
                    patch.object(window_trial.time, "sleep"):
                proc = popen.return_value.__enter__.return_value
                proc.stdout = io.StringIO("10 0.1 12 1 42 1 0 0 0 0 0 0\n10.2 0.2 14 1 unavailable\n")
                proc.wait.return_value = 0
                readings_buffer = []
                value, points = window_trial.sample(120, "crossover", 15, lambda pid, s: "stream",
                                                    memory=readings_buffer)
                self.assertEqual(popen.call_args.args[0], [binary, "120", "crossover", "21", "--memory"])
                self.assertEqual(value, "stream")
                self.assertEqual(len(points), 2)
                self.assertEqual(readings_buffer[0]["footprint_bytes"], 42)
                self.assertIsNone(readings_buffer[1])

    def test_requested_but_unavailable_counters_return_nonzero(self):
        for mod, args in ((window_trial, ["--runtime", "player"]), (display_trial, [])):
            with patch.object(mod.sys, "argv", ["test", "--pid", "121", "--memory", *args]), \
                    patch.object(mod.time, "sleep"), patch.object(mod, "capture", return_value={
                        "on_glass": {"average_fps": 60}, "memory": None}) as gather, \
                    contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(mod.main(), 1)
                self.assertTrue(gather.call_args.kwargs["memory"])
                self.assertIsNone(json.loads(out.getvalue())["memory"])
