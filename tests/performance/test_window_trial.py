import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from performance import window_trial as trial
from test_metal import stream, window, with_max


def records():
    rows = []
    for index, peak in enumerate((20, 75)):
        row = with_max(window(start=101 + index), peak)
        presented = row["Layers"][0]["Performance Stats"]["Presented Frame Stats"]
        presented["On-GPU Walltime Stats"] = {"Count": 60, "Total (ms)": 300, "Max (ms)": 8}
        presented["Next Drawable Wait Walltime Stats"] = {
            "Count": 60, "Total (ms)": 60 * (index + 1), "Max (ms)": 4 * (index + 1)
        }
        presented["private note"] = "private note"
        rows.append(row)
    return stream(*rows)


def readings():
    return trial.parse_samples("\n".join(f"{100 + i / 10} {i / 5} {i * 1048576} 1" for i in range(40)))


class WindowTrialTests(unittest.TestCase):
    def test_anonymous_aggregate(self):
        result = trial.report(records(), 120, readings())
        self.assertTrue(result["complete_foreground"])
        self.assertIs(result["scored"], False)
        self.assertEqual(result["drawable_px"], [5120, 2880])
        self.assertEqual(result["interval_count"], 120)
        self.assertEqual(result["average_fps"], 60)
        self.assertEqual(result["maximum_interval_ms"], 75)
        self.assertEqual(result["foreground_samples"], 40)
        groups = result["window_context"]["groups"]
        self.assertEqual(groups["peak_ms_ge_50"]["median_inner_read_mib"], 10)
        self.assertEqual(groups["peak_ms_lt_50"]["median_gpu_max_ms"], 8)
        stages = result["presented_stages"]
        for key in groups:
            self.assertEqual(stages[key]["count"], groups[key]["count"])
            self.assertEqual(stages[key]["on_gpu"]["median_peak_ms"], groups[key]["median_gpu_max_ms"])
            self.assertIsNone(stages[key]["cpu"])
        self.assertEqual(stages["peak_ms_ge_50"]["drawable_wait"]["mean_ms"], 2)
        self.assertEqual(stages["peak_ms_lt_50"]["drawable_wait"]["max_peak_ms"], 4)
        data = json.dumps(result, allow_nan=False).lower()
        for field in ("private", "layer", "pid", '"start"', '"end"', "cpu_s\"", "bytes_read", '"time"'):
            self.assertNotIn(field, data)

    def test_loss_of_focus_or_clocks_suppresses_pass_statistics(self):
        points = readings()
        interrupted = [dict(p, foreground=i != 16) for i, p in enumerate(points)]
        for samples in (interrupted, points[:12] + points[16:], points[12:], points[:-11]):
            report = trial.report(records(), 120, samples)
            self.assertFalse(report["complete_foreground"])
            for key in ("duration_ms", "average_fps", "interval_count", "maximum_interval_ms", "presented_stages"):
                self.assertIsNone(report[key])

    def test_wrong_game_discontinuous_layers_or_missing_peak_fail(self):
        for data, pid in ((records(), 212), (stream(window()), 120),
                          (stream(with_max(window(), 20), with_max(window(3), 60)), 120)):
            with self.assertRaises(ValueError):
                trial.report(data, pid, readings())

    def test_reject_corrupt_sampler(self):
        for text in ("", "1 2 3 1", "0 0 0 1\n1 1 1 2", "0 0 0 1\n1 1 1.0 1",
                     "0 0 0 1\n1 1 1 1 private", "0 0 0 1\n1 NaN 1 1"):
            with self.assertRaises(ValueError):
                trial.report(records(), 120, trial.parse_samples(text))

    def test_invalid_requests_do_not_start_a_process(self):
        with patch.object(trial.subprocess, "Popen") as start:
            for args in ((True, "player", 70), (0, "player", 70), (2**31, "player", 70),
                         (1, "unknown", 70), (1, "crossover", 9), (1, "player", 181)):
                with self.assertRaises(ValueError):
                    trial.capture(*args)
            start.assert_not_called()

    def test_aborted_listener_closes_the_sampler_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp).resolve() / "test"
            binary.touch()
            with patch.object(trial, "SAMPLER", binary), patch.object(trial.subprocess, "Popen") as open_child, \
                    patch.object(trial.metal, "listen", side_effect=ValueError("bad layer")), \
                    patch.object(trial.time, "sleep"):
                child = open_child.return_value.__enter__.return_value
                child.stdout = io.StringIO("0 0 0 1\n1 1 1 1")
                child.poll.return_value = None
                with self.assertRaises(ValueError):
                    trial.capture(120, "player", 70)
                open_child.assert_called_once()
                self.assertEqual(open_child.call_args.args[0], [binary, "120", "player", "76"])
                child.terminate.assert_called_once()

    def test_errors_hide_paths_names_and_other_raw_text(self):
        with patch.object(trial.sys, "argv", ["window_trial", "--pid", "120", "--runtime", "player"]), \
                patch.object(trial.time, "sleep"), patch.object(trial, "capture", side_effect=ValueError("private")), \
                contextlib.redirect_stderr(io.StringIO()) as errors, contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(trial.main(), 1)
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn("private", errors.getvalue())

    def test_gap_and_overlap_report_only_the_distance(self):
        for offset, kind in ((0.125, "gap"), (-0.125, "overlap"), (-1, "overlap")):
            data = stream(window(54678), window(54679 + offset))
            with self.assertRaises(trial.metal.ReportingDiscontinuity) as raised:
                trial.report(data, 120, readings())
            self.assertEqual(raised.exception.separation_ms, offset * 1000)
            with patch.object(trial.sys, "argv", ["window_trial", "--pid", "120", "--runtime", "player"]), \
                    patch.object(trial.time, "sleep"), \
                    patch.object(trial, "capture", side_effect=raised.exception), \
                    contextlib.redirect_stderr(io.StringIO()) as errors, contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(trial.main(), 1)
            self.assertEqual(out.getvalue(), "")
            self.assertIn(f"reporting {kind} of {abs(offset) * 1000:.3f} ms", errors.getvalue())
            for private in ("5467", "private", "120"):
                self.assertNotIn(private, errors.getvalue())

    def test_reporting_tolerance_does_not_mask_larger_separations(self):
        for sign in (-1, 1):
            a = with_max(window(101), 20)
            b = with_max(window(102 + sign * 0.000009), 30)
            self.assertTrue(trial.report(stream(a, b), 120, readings())["complete_foreground"])
            c = with_max(window(102 + sign * 0.000011), 30)
            with self.assertRaises(trial.metal.ReportingDiscontinuity):
                trial.report(stream(a, c), 120, readings())
