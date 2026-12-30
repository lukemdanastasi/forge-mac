import AppKit
import Darwin

enum GameRuntime: Equatable {
    case forge(String), crossOver, unknown

    // Use exact executable paths for the installed builds. Several Forge
    // prefixes can share a loader. The path does not identify the prefix.
    static func identify(_ path: String?, profiles: [String: String], home: String) -> GameRuntime {
        guard let path, path.hasPrefix("/") else { return .unknown }
        if let label = profiles[path] { return .forge(label) }
        let suffix = "/Applications/CrossOver.app/Contents/SharedSupport/CrossOver/lib/wine/x86_64-unix/wine"
        if path == home + suffix || path == suffix { return .crossOver }
        return .unknown
    }

    var runtime: String? {
        switch self {
        case .forge: return "Forge"
        case .crossOver: return "CrossOver"
        case .unknown: return nil
        }
    }

    var description: String {
        if case let .forge(label) = self { return "Forge · " + label }
        return runtime ?? "Check runtime"
    }
}

struct GameSession: Equatable {
    let pid: pid_t
    let birth: UInt64
    let origin: GameRuntime

    @MainActor
    static func visible(profiles: [String: String]) -> GameSession? {
        guard let pid = GameProcess.visiblePID(), let before = PassPoint.read(pid) else { return nil }
        let loader = GameProcess.loaderPath(pid)
        guard PassPoint.read(pid)?.birth == before.birth else { return nil }
        let origin = GameRuntime.identify(loader, profiles: profiles, home: NSHomeDirectory())
        return GameSession(pid: pid, birth: before.birth, origin: origin)
    }
}

enum GameProcess {
    static func loaderPath(_ pid: pid_t) -> String? {
        guard pid > 0 else { return nil }
        var bytes = [UInt8](repeating: 0, count: 4096)
        let count = proc_pidpath(pid, &bytes, UInt32(bytes.count))
        guard count > 0, count < bytes.count else { return nil }
        return String(bytes: bytes.prefix(Int(count)), encoding: .utf8)
    }

    static func identify(_ listing: String, among candidates: Set<pid_t>) -> pid_t? {
        let names = [#"c:\games\diablo iv\diablo iv.exe"#,
                     #"c:\program files (x86)\diablo iv\diablo iv.exe"#,
                     #"c:\program files\diablo iv\diablo iv.exe"#]
        var found = Set<pid_t>()
        for line in listing.split(whereSeparator: \.isNewline) {
            let fields = line.split(maxSplits: 1, whereSeparator: \.isWhitespace)
            guard fields.count == 2, let pid = pid_t(fields[0]), pid > 0, candidates.contains(pid),
                  names.contains(fields[1].trimmingCharacters(in: .whitespaces).lowercased())
            else { continue }
            found.insert(pid)
        }
        return found.count == 1 ? found.first : nil
    }

    static func visiblePID() -> pid_t? {
        // Only check executable names for visible Wine/game windows. Never use
        // window titles, screen pixels, process arguments or the environment.
        let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements],
                                                 kCGNullWindowID) as? [[String: Any]] ?? []
        let owners = ["wine", "wine64", "wine-preloader", "wine64-preloader", "diablo iv", "diablo iv.exe"]
        let candidates = Set(windows.compactMap { window -> pid_t? in
            guard let owner = window["kCGWindowOwnerName"] as? String, owners.contains(owner.lowercased()),
                  let pid = window["kCGWindowOwnerPID"] as? pid_t, pid > 0 else { return nil }
            return pid
        })
        guard !candidates.isEmpty else { return nil }
        let query = Process()
        query.executableURL = URL(fileURLWithPath: "/bin/ps")
        query.arguments = ["-p", candidates.map(String.init).joined(separator: ","), "-o", "pid=,comm="]
        let output = Pipe()
        query.standardOutput = output
        query.standardError = FileHandle.nullDevice
        do { try query.run() } catch { return nil }
        let data = output.fileHandleForReading.readDataToEndOfFile()
        query.waitUntilExit()
        guard query.terminationStatus == 0, let listing = String(data: data, encoding: .utf8) else { return nil }
        return identify(listing, among: candidates)
    }
}

/// One point from the selected process. Clock values are Mach continuous
/// seconds, the same domain used by Metal's reporting window boundaries.
struct PassPoint {
    enum Focus { case game, other, unknown }
    let birth: UInt64
    let time: Double
    let cpu: Double
    let footprint: UInt64
    let bytesRead: UInt64
    let focus: Focus
    var hostMemory: MemoryCounters? = nil

    private static let secondsPerTick: Double = {
        var info = mach_timebase_info_data_t()
        mach_timebase_info(&info)
        return Double(info.numer) / Double(info.denom) / 1e9
    }()

    @MainActor
    static func read(_ pid: pid_t, memory: Bool = false) -> PassPoint? {
        var usage = rusage_info_v2()
        let result = withUnsafeMutablePointer(to: &usage) { value in
            value.withMemoryRebound(to: rusage_info_t?.self, capacity: 1) {
                proc_pid_rusage(pid, RUSAGE_INFO_V2, $0)
            }
        }
        guard result == 0, usage.ri_proc_start_abstime != 0, usage.ri_proc_exit_abstime == 0 else { return nil }
        let time = Double(mach_continuous_time()) * secondsPerTick
        let cpu = (Double(usage.ri_user_time) + Double(usage.ri_system_time)) * secondsPerTick
        var focus = Focus.unknown
        if let session = CGSessionCopyCurrentDictionary() as? [String: Any],
           session["kCGSSessionOnConsoleKey"] as? Bool == true,
           session["CGSSessionScreenIsLocked"] as? Bool != true,
           CGDisplayIsActive(CGMainDisplayID()) != 0, CGDisplayIsAsleep(CGMainDisplayID()) == 0,
           let front = NSWorkspace.shared.frontmostApplication?.processIdentifier {
            focus = front == pid ? .game : .other
        }
        return PassPoint(birth: usage.ri_proc_start_abstime, time: time, cpu: cpu,
                         footprint: usage.ri_phys_footprint, bytesRead: usage.ri_diskio_bytesread, focus: focus,
                         hostMemory: memory ? MemoryCounters.current() : nil)
    }
}

struct PeakWindow: Decodable {
    let start: Double
    let end: Double
    let gpu_max_ms: Double?
}

struct PassSamples {
    let points: [PassPoint]

    func report(peak: PeakWindow?, includeMemory: Bool = false) -> String? {
        guard let first = points.first, let last = points.last, last.time > first.time else { return nil }
        var maximumGap = 0.0
        for (a, b) in zip(points, points.dropFirst()) {
            guard a.birth == b.birth, a.time < b.time, a.cpu <= b.cpu, a.bytesRead <= b.bytesRead
            else { return nil }
            maximumGap = max(maximumGap, b.time - a.time)
        }
        let foreground = points.filter { $0.focus == .game }.count
        let focus = "Foreground \(foreground)/\(points.count) samples"
        let clean = foreground == points.count && maximumGap <= 1
        let memory = (points.map(\.footprint).max() ?? 0) / 1_048_576
        var lines = [focus + (clean ? "" : " · repeat pass, focus lost or coverage incomplete")]
        lines.append(String(format: "Game process · %.2f CPU s over %.2f s · %llu MiB sampled peak",
                            last.cpu - first.cpu, last.time - first.time, memory))
        if includeMemory {
            if clean, maximumGap <= 0.25, let system = memoryReport(peak: peak) {
                lines.append(system)
            } else {
                lines.append("Memory pressure unavailable · check focus and sampling coverage")
            }
        }
        // Report only a bracket around the worst reporting window. CPU,
        // disk and GPU observations need not describe the same frame.
        if clean, let peak, peak.start < peak.end,
           let a = points.last(where: { $0.time <= peak.start }),
           let b = points.first(where: { $0.time >= peak.end }),
           peak.start - a.time <= 0.5, b.time - peak.end <= 0.5 {
            let reads = Double(b.bytesRead - a.bytesRead) / 1_048_576
            lines.append(String(format: "Around longest interval · %.2f CPU s and %.1f MiB read over %.2f s",
                                b.cpu - a.cpu, reads, b.time - a.time))
            if let gpu = peak.gpu_max_ms, gpu.isFinite, gpu > 0 {
                lines.append(String(format: "Same Metal reporting window · %.2f ms GPU max", gpu))
            }
        }
        return lines.joined(separator: "\n")
    }

    private func memoryReport(peak: PeakWindow?) -> String? {
        let readings = points.compactMap(\.hostMemory)
        guard readings.count == points.count, let first = readings.first, let last = readings.last,
              readings.allSatisfy({ [1, 2, 4].contains($0.pressure) }),
              zip(readings, readings.dropFirst()).allSatisfy({ $1.follows($0) })
        else { return nil }

        let warning = readings.filter { $0.pressure == 2 }.count
        let critical = readings.filter { $0.pressure == 4 }.count
        let normal = readings.count - warning - critical
        let swapPeak = Double(readings.map(\.swapUsed).max() ?? 0) / 1_073_741_824
        var lines = [
            "System pressure · \(normal) normal · \(warning) warning · \(critical) critical samples",
            String(format: "Swap · %.2f GiB peak use", swapPeak) +
                " · \(last.swapins - first.swapins) pages in · \(last.swapouts - first.swapouts) out"
        ]
        // Use the two outer endpoints of the entire reporting window. The
        // data cannot identify the game as the owner of any swap operation.
        if let peak, peak.start < peak.end,
           let a = points.lastIndex(where: { $0.time <= peak.start }),
           let b = points.firstIndex(where: { $0.time >= peak.end }), a < b {
            let elevated = readings[a...b].contains { $0.pressure != 1 }
            let countIn = readings[b].swapins - readings[a].swapins
            let countOut = readings[b].swapouts - readings[a].swapouts
            let pressure = elevated ? "elevated pressure" : "normal pressure"
            lines.append("Around longest interval · \(pressure) · \(countIn) pages in · \(countOut) out")
        }
        return lines.joined(separator: "\n")
    }
}
