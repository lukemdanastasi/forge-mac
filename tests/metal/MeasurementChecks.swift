import Foundation

@main
struct MeasurementChecks {
    static func main() throws {
        let complete: [String: Any] = [
            "average_fps": 60, "interval_count": 120, "sample_duration_ms": 2000,
            "drawable_px": [2560, 1440], "skipped_frames_reported": 1, "maximum_interval_ms": 33.3333,
            "slowest_window_fps": 58.5, "slowest_window_duration_ms": 1009,
            "Name": "private-layer", "PID": 87306
        ]
        func report(_ fields: [String: Any]) throws -> String? {
            try formatMetal(JSONSerialization.data(withJSONObject: fields))
        }
        let summary = try report(complete)
        precondition(summary?.contains("Metal drawable 2560 × 1440") == true)
        precondition(summary?.contains("Longest interval 33.33 ms") == true)
        precondition(summary?.contains("Slowest window 58.50 FPS over 1009 ms") == true)
        precondition(summary?.contains("private") == false && summary?.contains("87306") == false)
        var extended = complete
        extended["windows"] = 2
        let counts = ["known_peak": 2, "peak_at_least_50_ms": 0, "peak_at_least_100_ms": 0,
                      "about_one_second": 2, "below_55_fps": 0]
        extended["window_counts"] = counts
        extended["on_gpu_walltime"] = ["observations": 121, "mean_ms": 10, "maximum_ms": 16]
        let full = try report(extended)
        precondition(full?.contains("coverage 2/2") == true && full?.contains("0/2 one-second windows") == true)
        precondition(full?.contains("10.00 ms mean") == true)
        for (key, value) in [("known_peak", 3), ("peak_at_least_100_ms", 1), ("peak_at_least_50_ms", -1),
                             ("about_one_second", 0), ("below_55_fps", 3)] {
            var broken = counts
            broken[key] = value
            extended["window_counts"] = broken
            let result = try report(extended)
            precondition(result == nil)
        }
        extended["window_counts"] = counts
        extended["on_gpu_walltime"] = ["observations": 118, "mean_ms": 10, "maximum_ms": 16]
        let badCount = try report(extended)
        precondition(badCount == nil)
        var partial = complete
        partial["maximum_interval_ms"] = NSNull()
        partial["slowest_window_fps"] = NSNull()
        partial["slowest_window_duration_ms"] = NSNull()
        let minimal = try report(partial)
        precondition(minimal?.contains("unscored") == true && minimal?.contains("interval") == false)
        for (key, value) in [
            ("maximum_interval_ms", -1 as Any), ("drawable_px", [2560]), ("interval_count", 121),
            ("slowest_window_duration_ms", 1800), ("slowest_window_fps", NSNull()),
            ("average_fps", true), ("skipped_frames_reported", -1)
        ] {
            var invalid = complete
            invalid[key] = value
            let result = try report(invalid)
            precondition(result == nil)
        }
        print("Swift Metal report checks passed")

        let game = #"  918 C:\Games\Diablo IV\Diablo IV.exe"#
        let other = #"919 C:\Program Files (x86)\Diablo IV\Diablo IV.exe"#
        let client = #"  10 C:\Program Files (x86)\Battle.net\Battle.net.exe"#
        precondition(GameProcess.identify(client + "\n" + game, among: [10, 918]) == 918)
        precondition(GameProcess.identify(other.uppercased(), among: [919]) == 919)
        precondition(GameProcess.identify(game + "\n" + other, among: [918, 919]) == nil)
        precondition(GameProcess.identify(game + " --extra", among: [918]) == nil)
        precondition(GameProcess.identify(game, among: [919]) == nil)
        precondition(GameProcess.identify(client, among: [10]) == nil)
        precondition(GameProcess.loaderPath(0) == nil)
        precondition(GameProcess.loaderPath(getpid()) == Bundle.main.executableURL?.resolvingSymlinksInPath().path)
        let local = "/fixture/.local/runtime/lib/wine/x86_64-unix/wine"
        let control = "/Applications/CrossOver.app/Contents/SharedSupport/CrossOver/lib/wine/x86_64-unix/wine"
        func origin(_ path: String?) -> GameRuntime {
            GameRuntime.identify(path, profiles: [local: "Wine 11.0 · GCC"], home: "/home/test")
        }
        precondition(origin(local) == .forge("Wine 11.0 · GCC"))
        precondition(origin(local).description == "Forge · Wine 11.0 · GCC")
        precondition(origin(control) == .crossOver && origin("/home/test" + control) == .crossOver)
        for other in [nil, "", "wine", "/other" + control, control + ".bak", local + "/wine", "/other" + local] {
            precondition(origin(other) == .unknown && origin(other).runtime == nil)
        }

        func point(_ time: Double, _ focus: PassPoint.Focus = .game, birth: UInt64 = 22) -> PassPoint {
            PassPoint(birth: birth, time: time, cpu: time * 2, footprint: 3_145_728,
                      bytesRead: UInt64(time * 1_048_576), focus: focus)
        }
        let times = (0...8).map { point(Double($0) / 4.0) }
        let peak = PeakWindow(start: 0.25, end: 1.25, gpu_max_ms: 21.50)
        let context = PassSamples(points: times).report(peak: peak)
        precondition(context?.contains("Foreground 9/9") == true)
        precondition(context?.contains("4.00 CPU s over 2.00 s · 3 MiB") == true)
        precondition(context?.contains("2.00 CPU s and 1.0 MiB read over 1.00 s") == true)
        precondition(context?.contains("21.50 ms GPU max") == true)
        let outside = PeakWindow(start: 1.5, end: 2.5, gpu_max_ms: nil)
        precondition(PassSamples(points: times).report(peak: outside)?.contains("Around") == false)
        for invalid in [[], [point(0)], [point(1), point(0)], [point(1), point(2, birth: 23)]] {
            precondition(PassSamples(points: invalid).report(peak: peak) == nil)
        }
        for status in [PassPoint.Focus.other, .unknown] {
            let interrupted = PassSamples(points: [point(0), point(1, status), point(2)]).report(peak: peak)
            precondition(interrupted?.contains("repeat pass") == true && interrupted?.contains("Around") == false)
        }
        let gap = PassSamples(points: [point(0), point(2)]).report(peak: nil)
        precondition(gap?.contains("repeat pass") == true)
        print("Swift game discovery, focus and resource checks passed")
    }
}
