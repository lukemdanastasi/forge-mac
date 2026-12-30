// Private pipe for performance.window_trial. No names, paths or game content.
import AppKit
import Darwin

@main
struct WindowSampler {
    @MainActor
    static func main() async {
        let args = Array(CommandLine.arguments.dropFirst())
        guard isatty(STDOUT_FILENO) == 0 else { exit(2) }
        if args == ["--check-memory"] {
            guard let initial = PassPoint.read(getpid()) else { exit(2) }
            await observe(pid: getpid(), initial: initial, duration: 6, memory: true)
            return
        }
        let memory = args.count == 4 && args.last == "--memory"
        guard args.count == 3 || memory, let pid = pid_t(args[0]), pid > 0,
              let duration = Int(args[2]), (16...186).contains(duration) else { exit(2) }

        _ = NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
        let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
        let profiles: [String: String]
        switch args[1] {
        case "player":
            guard let player = try? EmbeddedRuntime(at: root.appendingPathComponent("dist/Forge.app")) else { exit(2) }
            profiles = [player.loader.path: EmbeddedRuntime.build]
        case "development":
            profiles = PreparedLaunch.buildNames(PreparedLaunch.available(in: root))
        case "crossover":
            profiles = [:]
        default: exit(2)
        }

        guard let game = GameSession.visible(profiles: profiles), game.pid == pid,
              game.origin.runtime == (args[1] == "crossover" ? "CrossOver" : "Forge"),
              let initial = PassPoint.read(pid), initial.birth == game.birth, initial.focus == .game
        else { exit(2) }
        await observe(pid: pid, initial: initial, duration: duration, memory: memory)
    }

    @MainActor
    private static func observe(pid: pid_t, initial: PassPoint, duration: Int, memory: Bool) async {
        // The first four fields are unchanged. An unavailable memory counter
        // must not cause a missed focus sample or be mistaken for zero swaps.
        let baseline = memory ? MemoryCounters.current() : nil
        while let point = PassPoint.read(pid), point.birth == initial.birth,
              point.cpu >= initial.cpu, point.bytesRead >= initial.bytesRead {
            var line = "\(point.time) \(point.cpu - initial.cpu) \(point.bytesRead - initial.bytesRead) \(point.focus == .game ? 1 : 0)"
            if memory {
                let fields = baseline.flatMap { MemoryCounters.current()?.fields(footprint: point.footprint, since: $0) }
                line += " " + (fields ?? "unavailable")
            }
            print(line)
            fflush(stdout)
            if point.time - initial.time >= Double(duration) { return }
            do { try await Task.sleep(for: .milliseconds(100)) } catch { break }
        }
        exit(3)
    }
}
