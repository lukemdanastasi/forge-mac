"""Synthetic streams for the two-reader game trial. No game, window or trace required."""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from performance import display_trial as trial
from performance.drawables import Interval
from test_metal import stream, window, with_max

TICKS = 24_000_000
RATIO = (125, 3)


def records(px=(2560, 1440), peak=100):
    rows = []
    for start in range(101, 163):
        row = with_max(window(start, count=55 if start == 118 else 60), peak if start == 118 else 17)
        layer = row["Layers"][0]
        layer["Configuration"].update({"Width (pixels)": px[0], "Height (pixels)": px[1]})
        rows.append(row)
    return stream(*rows)


def readings():
    return trial.window_trial.parse_samples("\n".join(f"{100 + i / 10} {i / 5} {i * 120} 1" for i in range(641)))


def events(origin=102):
    tick = origin * TICKS
    result = []
    for i in range(3595):
        length, gpu, wait = (2400000, 15, 80) if i == 1000 else (400000, 8, 2)
        result.append(Interval(tick, tick + length, gpu, wait))
        tick += length
    return result


class DisplayTrialTests(unittest.TestCase):
    def test_only_nested_sequence_counts_not_enclosing_window_peaks(self):
        data = trial.report(records(), 120, readings(), events(), RATIO)
        self.assertFalse(data["scored"])
        self.assertTrue(data["surrounding_windows"]["complete_foreground"])
        self.assertEqual(data["surrounding_windows"]["duration_ms"], 62000)
        summary = data["on_glass"]
        self.assertEqual(summary["duration_ms"], 60000)
        self.assertEqual(summary["interval_count"], 3595)
        self.assertEqual(summary["at_least_100_ms"], 1)
        self.assertAlmostEqual(summary["p99_ms"], 1000 / 60)
        self.assertAlmostEqual(summary["maximum_interval_ms"], 100)
        self.assertEqual(data["same_event_timings"], {
            "below_50_ms": {"count": 3594, "median_on_gpu_ms": 8, "median_drawable_wait_ms": 2},
            "at_least_50_ms": {"count": 1, "median_on_gpu_ms": 15, "median_drawable_wait_ms": 80},
        })
        encoded = json.dumps(data, allow_nan=False)
        for private in ("private", "pid", str(102 * TICKS), '"start"', '"end"', '"time"', '"bytes_read"'):
            self.assertNotIn(private, encoded)

    def test_require_contiguous_focused_game_on_one_1440p_surface(self):
        unfocused = readings()
        unfocused[220]["foreground"] = False
        missing = readings()
        del missing[170:173]
        for stream_data, points in ((records((5120, 2880)), readings()), (records(), unfocused),
                                    (records(), missing), (records(), readings()[:-20])):
            with self.assertRaises(ValueError):
                trial.report(stream_data, 120, points, events(), RATIO)

    def test_disjoint_clocks_insufficient_time_or_hidden_hitch(self):
        rows = events()
        for data, pid, group in ((records(), 121, rows), (records(), 120, events(100)),
                                (records(), 120, events(104)), (records(), 120, rows[:-1]),
                                (records(), 120, rows[:10] + rows[11:]), (records(peak=99), 120, rows)):
            with self.assertRaises(ValueError):
                trial.paired_summary(data, pid, group, RATIO)

    def test_dont_infer_missing_stage_or_use_integer_rounding(self):
        rows = [Interval(0, 1199999, 7, 1), Interval(1199999, 2399998, 9, 2)]
        result = trial.stages(rows, RATIO)
        self.assertEqual(result["below_50_ms"]["count"], 2)
        self.assertEqual(result["below_50_ms"]["median_on_gpu_ms"], 8)
        self.assertIsNone(result["at_least_50_ms"]["median_drawable_wait_ms"])
        for bad in (float("nan"), -1, True, None):
            with self.assertRaises(ValueError):
                trial.stages([Interval(1, 2, bad, 2)], RATIO)

    def test_failed_events_can_only_return_independent_complete_windows(self):
        for missing in ("private message", events(104), events()[:-50]):
            result = trial.report(records(), 120, readings(), missing, RATIO, keep_windows=True)
            self.assertIsNone(result["on_glass"])
            self.assertNotIn("same_event_timings", result)
            self.assertNotIn("private", str(result))
            self.assertFalse(result["scored"])
            self.assertTrue(result["surrounding_windows"]["complete_foreground"])
        lost = readings()
        lost[40]["foreground"] = False
        with self.assertRaises(ValueError):
            trial.report(records(), 120, lost, "missing", RATIO, keep_windows=True)

    def test_failed_sampling_distinguishes_missed_points_from_a_focus_change(self):
        for lose_focus in (True, False):
            samples = readings()
            if lose_focus:
                samples[350]["foreground"] = False
            else:
                del samples[330:335]
            with self.assertRaises(trial.SamplingFailure) as issue:
                trial.report(records(), 120, samples, events(), RATIO)
            data = issue.exception.quality
            self.assertEqual(data["samples"] - data["foreground_samples"], int(lose_focus))
            self.assertEqual(data["maximum_gap_ms"] > 250, not lose_focus)
            self.assertTrue(data["start_covered"] and data["end_covered"])
            self.assertGreater(data["excluded_windows"], 0)
            for key in ("pid", "time", "cpu_s", "bytes_read", "on_glass", "average_fps"):
                self.assertNotIn(key, data)

    def test_event_failure_keeps_no_raw_values_and_cannot_pass_the_cli(self):
        with patch.object(trial, "ThreadPoolExecutor") as pool, patch.object(trial.time, "sleep"), \
                patch.object(trial.drawables, "listen", side_effect=ValueError("private error")), \
                patch.object(trial.sys, "argv", ["display_trial", "--pid", "120"]), \
                contextlib.redirect_stderr(io.StringIO()) as errors, contextlib.redirect_stdout(io.StringIO()) as out:
            job = pool.return_value.__enter__.return_value.submit.return_value
            job.done.return_value = False
            job.result.return_value = records()
            pair = trial.listen_pair(120, 79)
            self.assertNotIn("private", pair[1])
            with patch.object(trial.window_trial, "sample", return_value=(pair, readings())), \
                    patch.object(trial.drawables, "timebase", return_value=RATIO):
                self.assertEqual(trial.main(), 1)
            self.assertIsNone(json.loads(out.getvalue())["on_glass"])
            self.assertIn("Aggregate windows only", errors.getvalue())
            self.assertNotIn("private", out.getvalue() + errors.getvalue())

    def test_invalid_durations_or_pid_never_start_listeners(self):
        with patch.object(trial.subprocess, "Popen") as spawn:
            for pid, seconds in [(True, 65), (0, 65), (120, True), (120, 63), (120, 121)]:
                with self.assertRaises(ValueError):
                    trial.capture(pid, seconds)
                with self.assertRaises(ValueError):
                    trial.listen_pair(pid, seconds + trial.LEAD + trial.TAIL)
            spawn.assert_not_called()

    def test_only_selected_player_with_extra_time_on_both_sides(self):
        with patch.object(trial.window_trial, "sample", return_value=((records(), events()), readings())) as sample, \
                patch.object(trial.drawables, "timebase", return_value=RATIO):
            self.assertEqual(trial.capture(120, 65)["on_glass"]["at_least_50_ms"], 1)
            sample.assert_called_once_with(120, "player", 65 + trial.LEAD + trial.TAIL, trial.listen_pair, memory=None)

    def test_listeners_have_the_same_pid_and_nested_durations(self):
        with patch.object(trial, "ThreadPoolExecutor") as pool, patch.object(trial.time, "sleep") as sleep, \
                patch.object(trial.drawables, "listen", return_value="events") as measure:
            submit = pool.return_value.__enter__.return_value.submit
            submit.return_value.done.return_value = False
            submit.return_value.result.return_value = "stream"
            self.assertEqual(trial.listen_pair(120, 79), ("stream", "events"))
            submit.assert_called_once_with(trial.metal.listen, 120, 79)
            sleep.assert_called_once_with(10)
            measure.assert_called_once_with(120, 65)
            submit.return_value.done.return_value = True
            with self.assertRaises(ValueError):
                trial.listen_pair(120, 79)
            measure.assert_called_once()

    def test_never_echo_listener_or_sampler_errors(self):
        for error in (ValueError("private system message"), OSError("private location"), ValueError("not foreground")):
            with patch.object(trial.sys, "argv", ["display_trial", "--pid", "120"]), \
                    patch.object(trial.time, "sleep"), patch.object(trial, "capture", side_effect=error), \
                    contextlib.redirect_stderr(io.StringIO()) as errors, contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(trial.main(), 1)
                self.assertEqual(out.getvalue(), "")
                self.assertNotIn("private", errors.getvalue())
                self.assertNotIn("120", errors.getvalue())
                self.assertIn("No verified", errors.getvalue())
