import Foundation

// Keep only the numeric summary fields. Never copy a PID, layer name, path or
// arbitrary text from the listener into the player's portable report.
private struct MetalSummary: Decodable {
    struct Windows: Decodable {
        let known_peak: Int
        let peak_at_least_50_ms: Int
        let peak_at_least_100_ms: Int
        let about_one_second: Int
        let below_55_fps: Int
    }

    struct GPU: Decodable {
        let observations: Int
        let mean_ms: Double
        let maximum_ms: Double
    }

    let windows: Int?
    let window_counts: Windows?
    let on_gpu_walltime: GPU?
    let peak_window: PeakWindow?
    let average_fps: Double
    let sample_duration_ms: Double
    let interval_count: Int
    let drawable_px: [Int]
    let skipped_frames_reported: Int
    let maximum_interval_ms: Double?
    let slowest_window_fps: Double?
    let slowest_window_duration_ms: Double?
}

func formatMetal(_ bytes: Data) -> String? {
    guard let values = try? JSONDecoder().decode(MetalSummary.self, from: bytes),
          values.drawable_px.count == 2, values.drawable_px.allSatisfy({ $0 > 0 }),
          values.interval_count > 0, values.average_fps > 0, values.sample_duration_ms > 0,
          values.skipped_frames_reported >= 0,
          abs(Double(values.interval_count) * 1000 / values.sample_duration_ms - values.average_fps) < 0.0001
    else { return nil }
    let size = values.drawable_px
    let header = "Metal drawable \(size[0]) × \(size[1]) · " +
        String(format: "%.2f FPS over %.2f s", values.average_fps, values.sample_duration_ms / 1000) +
        " · \(values.skipped_frames_reported) skipped · unscored"
    var details = [String]()
    if let peak = values.maximum_interval_ms {
        guard peak > 0, peak <= values.sample_duration_ms + 0.001 else { return nil }
        details.append(String(format: "Longest interval %.2f ms", peak))
    }
    if let slowest = values.slowest_window_fps, let duration = values.slowest_window_duration_ms {
        guard slowest > 0, (900...1100).contains(duration), duration <= values.sample_duration_ms
        else { return nil }
        details.append(String(format: "Slowest window %.2f FPS over %.0f ms", slowest, duration))
    } else if values.slowest_window_fps != nil || values.slowest_window_duration_ms != nil {
        return nil
    }
    var lines = [header]
    if !details.isEmpty { lines.append(details.joined(separator: " · ")) }
    if let counts = values.window_counts {
        guard let n = values.windows, n > 0, n <= values.interval_count,
              counts.peak_at_least_100_ms >= 0,
              counts.peak_at_least_100_ms <= counts.peak_at_least_50_ms,
              counts.peak_at_least_50_ms <= counts.known_peak, counts.known_peak <= n,
              counts.below_55_fps >= 0, counts.below_55_fps <= counts.about_one_second,
              counts.about_one_second <= n,
              (counts.known_peak == n) == (values.maximum_interval_ms != nil),
              (counts.about_one_second > 0) == (values.slowest_window_fps != nil) else { return nil }
        if counts.known_peak > 0 {
            lines.append("Windows with a long interval · ≥50 ms \(counts.peak_at_least_50_ms)" +
                         " · ≥100 ms \(counts.peak_at_least_100_ms) · coverage \(counts.known_peak)/\(n)")
        }
        if counts.about_one_second > 0 {
            lines.append("Below 55 FPS · \(counts.below_55_fps)/\(counts.about_one_second) one-second windows")
        }
    }
    if let gpu = values.on_gpu_walltime {
        guard let n = values.windows, n > 0, gpu.observations >= values.interval_count,
              gpu.observations - values.interval_count <= n, gpu.mean_ms > 0,
              gpu.maximum_ms + 0.000001 >= gpu.mean_ms else { return nil }
        lines.append(String(format: "On-GPU time · %.2f ms mean · %.2f ms max", gpu.mean_ms, gpu.maximum_ms))
    }
    return lines.joined(separator: "\n")
}

let passSeconds = 70
let leadSeconds = 5

/// Only the lead-in can move. Never pause, trim or restart a running pass.
struct PassLeadIn {
    enum Status { case countdown, waiting, ready, expired, changed }
    private let initial: PassPoint
    private var previous: Double
    private var foregroundSince: Double?

    init(_ first: PassPoint) {
        initial = first
        previous = first.time
        foregroundSince = first.focus == .game ? first.time : nil
    }

    mutating func update(_ point: PassPoint) -> Status {
        guard point.birth == initial.birth, point.time > previous else { return .changed }
        let elapsed = point.time - initial.time
        if elapsed >= Double(leadSeconds + 20) { return .expired }
        if point.time - previous > 0.5 || point.focus != .game { foregroundSince = nil }
        if point.focus == .game, foregroundSince == nil { foregroundSince = point.time }
        previous = point.time
        guard elapsed >= Double(leadSeconds) else { return .countdown }
        if let foregroundSince, point.time - foregroundSince >= 0.5 { return .ready }
        return .waiting
    }
}

private func readMetal(_ script: URL, _ id: Int32) -> Data? {
    let task = Process()
    task.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    task.arguments = ["-I", script.path, "--pid", String(id), "--app", "--seconds", String(passSeconds)]
    let output = Pipe()
    task.standardOutput = output
    task.standardError = FileHandle.nullDevice
    do { try task.run() } catch { return nil }
    let bytes = output.fileHandleForReading.readDataToEndOfFile()
    task.waitUntilExit()
    return task.terminationStatus == 0 ? bytes : nil
}

@MainActor
func measureMetal(_ script: URL, _ id: Int32, requireForeground: Bool = true, memory: Bool = false,
                  began: () -> Void = {}) async -> String {
    let unavailable = "No reliable summary. Check the game PID and layer, then repeat."
    let ended = "Game process unavailable or changed. Repeat with the current PID."
    guard id > 0, let first = PassPoint.read(id) else { return ended }
    var leadIn = PassLeadIn(first)
    var start: PassPoint
    if requireForeground {
        countdown: while true {
            do { try await Task.sleep(for: .milliseconds(250)) } catch { return unavailable }
            guard let point = PassPoint.read(id) else { return ended }
            switch leadIn.update(point) {
            case .changed: return ended
            case .expired: return "Pass did not start. Bring the game to the front and try again."
            case .ready: start = point; break countdown
            case .countdown, .waiting: continue
            }
        }
    } else {
        // The native test window is an accessory and never takes focus.
        do { try await Task.sleep(for: .seconds(leadSeconds)) } catch { return unavailable }
        guard let point = PassPoint.read(id), point.birth == first.birth else { return ended }
        start = point
    }
    if memory { start.hostMemory = MemoryCounters.current() }
    began()
    let sampler = Task { @MainActor () -> [PassPoint]? in
        var points = [start]
        while !Task.isCancelled {
            do { try await Task.sleep(for: .milliseconds(memory ? 100 : 250)) } catch { break }
            guard let point = PassPoint.read(id, memory: memory), point.birth == start.birth else { return nil }
            points.append(point)
        }
        return points
    }
    let data = await Task.detached { readMetal(script, id) }.value
    sampler.cancel()
    guard var points = await sampler.value, let last = PassPoint.read(id, memory: memory), last.birth == start.birth
    else { return ended }
    points.append(last)
    let samples = PassSamples(points: points)
    guard let data, let report = formatMetal(data),
          let metal = try? JSONDecoder().decode(MetalSummary.self, from: data) else {
        return [unavailable, samples.report(peak: nil, includeMemory: memory)].compactMap { $0 }.joined(separator: "\n")
    }
    guard let context = samples.report(peak: metal.peak_window, includeMemory: memory) else { return ended }
    let short = metal.sample_duration_ms < 60_000 ? "\nLess than 60 s measured. Repeat for comparison." : ""
    return report + "\n" + context + short
}
