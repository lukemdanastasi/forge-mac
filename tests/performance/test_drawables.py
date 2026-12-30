import json
import unittest
from unittest.mock import patch

from performance import drawables as d


def event(first=24000001, end=24400000, **fields):
    message = (
        "Total On-GPU Time = 13.120ms\nNextDrawable Wait = 9.250ms\n"
        f"__##__signpost.description#____#begin_time#_##_#{first}##__## "
        f"__##__signpost.description#____#end_time#_##_#{end}##__##"
    )
    return {**d.EVENT_FIELDS, "processID": 811, "signpostID": 12345, "eventMessage": message,
            "processImagePath": "test-private-info", **fields}


def stream(*rows):
    return b"".join(json.dumps(row).encode() + b"\n" for row in (*rows, {"finished": 1, "count": len(rows)}))


def repeat(**fields):
    return event(24400001, 24800000, **fields)


class DrawableTests(unittest.TestCase):
    def test_clock_normalization_and_privacy(self):
        rows = d.parse_events(stream(event(), repeat(), event(24800001, 29600000)), 811)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1].start, rows[0].end)
        self.assertEqual(rows[1].on_gpu_ms, 13.12)
        self.assertEqual(rows[1].wait_ms, 9.25)
        self.assertEqual(d.display_ms(rows, (125, 3)), [0, 1000 / 60, 1000 / 30, 700 / 3])
        self.assertNotIn("private", repr(rows))
        self.assertNotIn("2400000", repr(rows))

    def test_require_one_known_event_origin(self):
        for field in (*d.EVENT_FIELDS, "processID", "signpostID"):
            for value in ("private", None, True, 99):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    d.parse_events(stream(event(), repeat(**{field: value})), 811)
        for value in (0, 2 ** 64, 1.5, True, "12345"):
            with self.assertRaises(ValueError):
                d.parse_events(stream(event(signpostID=value), repeat(signpostID=value)), 811)

    def test_statistics_use_all_intervals_and_exact_thresholds(self):
        rows = []
        tick = 2**58
        for length in [16] * 98 + [50, 100]:
            rows.append(d.Interval(tick, tick + 24000 * length, 10, 4))
            tick = rows[-1].end
        result = d.summarize(rows, (125, 3))
        self.assertEqual(result["interval_count"], 100)
        self.assertAlmostEqual(result["duration_ms"], 1718)
        self.assertAlmostEqual(result["p95_ms"], 16)
        self.assertAlmostEqual(result["p99_ms"], 50)
        self.assertAlmostEqual(result["maximum_interval_ms"], 100)
        self.assertAlmostEqual(result["one_percent_low_fps"], 10)
        self.assertEqual(result["at_least_50_ms"], 2)
        self.assertEqual(result["at_least_100_ms"], 1)
        self.assertFalse(result["scored"])
        self.assertNotIn(str(tick), json.dumps(result))

    def test_no_gap_overlap_duplication_or_truncation(self):
        for raw in (b"", stream(event()), stream(event(), event()), stream(repeat(), event()),
                    stream(event(), event(24400000, 24800000)),
                    stream(event(), event(24400002, 24800000)),
                    stream(event(), event(24400001, 2**64)),
                    stream(event(), event(24400001, 24400001)),
                    stream(event(), repeat()) + b'{"event":',
                    stream(event(), repeat()).replace(b'"processID":', b'"processID": 811, "processID":'),
                    stream(event(), {"eventType": "lossEvent"}, repeat())):
            with self.assertRaises(ValueError):
                d.parse_events(raw, 811)

    def test_two_refresh_periods_are_compared_before_rounding(self):
        edges = [1, 800000, 1600000, 2400001]
        rows = [d.Interval(a, b, 8, 1) for a, b in zip(edges, edges[1:])]
        report = d.summarize(rows, (125, 3))
        self.assertEqual(report["hitch_count"], 2)
        self.assertAlmostEqual(report["hitches_per_minute"], 1200)

    def test_require_an_exact_final_listener_count(self):
        good = stream(event(), repeat())
        self.assertEqual(len(d.parse_events(b"Filtering the log data using example\n" + good, 811)), 2)
        for broken in (b"\n".join(good.splitlines()[:-1]), good + good,
                       good.replace(b'"count": 2', b'"count": 1'),
                       good.replace(b'"finished": 1', b'"finished": true'),
                       good.replace(b'"finished": 1', b'"finished": 0')):
            with self.assertRaises(ValueError):
                d.parse_events(broken, 811)

    def test_unknown_schema_fails_without_echoing_raw_data(self):
        valid = repeat()["eventMessage"]
        for message in (valid * 2, None, "private", valid.replace("end_time", "begin_time"),
                        valid.replace("9.250", "nan"), valid.replace("13.120", "-0.010"),
                        valid.replace("ms", "s"), valid + "\nTotal On-GPU Time = 0.000ms"):
            with self.assertRaises(ValueError) as failure:
                d.parse_events(stream(event(), repeat(eventMessage=message)), 811)
            self.assertNotIn("private", str(failure.exception))

    def test_listener_scopes_at_source_and_suppresses_warnings(self):
        with patch.object(d.subprocess, "run") as call:
            call.return_value.stdout = stream(event(), repeat())
            call.return_value.stderr = b""
            self.assertEqual(len(d.listen(811, 20)), 2)
            args = call.call_args.args[0]
            self.assertEqual(args[:2], ["/usr/bin/log", "stream"])
            self.assertEqual(args[args.index("--process") + 1], "811")
            self.assertEqual(args[args.index("--predicate") + 1], d.PREDICATE)
            self.assertIn("OnGlassDrawableInterval", d.PREDICATE)
            self.assertIn("com.apple.FramePacing", d.PREDICATE)
            self.assertEqual(args[args.index("--timeout") + 1], "20")
            call.return_value.stderr = b"private"
            with self.assertRaises(ValueError):
                d.listen(811, 20)

    def test_bad_parameters_and_timebase(self):
        with patch.object(d.subprocess, "run") as call:
            for pid, seconds in ((0, 20), (True, 20), (2**31, 12), (5, 3), (6, 121), (7, 30.0)):
                with self.assertRaises(ValueError):
                    d.listen(pid, seconds)
            call.assert_not_called()
        rows = d.parse_events(stream(event(), repeat()), 811)
        for ratio in ((0, 1), (10, False), (1, -2), (2**32, 1)):
            with self.assertRaises(ValueError):
                d.display_ms(rows, ratio)
        with self.assertRaises(ValueError):
            d.display_ms(rows + rows, (125, 3))
