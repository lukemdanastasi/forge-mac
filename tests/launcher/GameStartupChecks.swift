import Darwin
import Foundation

@main
struct GameStartupChecks {
    static func main() throws {
        let files = FileManager.default
        // macOS's standard /var temporary path is itself a symlink.
        let root = URL(fileURLWithPath: files.currentDirectoryPath)
            .appendingPathComponent("build").appendingPathComponent(UUID().uuidString)
        let folder = root.appendingPathComponent("drive_c/Games/Diablo IV")
        try files.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? files.removeItem(at: root) }
        let log = folder.appendingPathComponent("FenrisDebug.txt")
        let zero = Date(timeIntervalSince1970: 1_700_000_000)
        let observer = GameStartup(prefix: root, since: zero.addingTimeInterval(0.25))
        let now = zero.addingTimeInterval(30)
        func check(_ expected: GameStartup.Evidence) {
            let stage = observer.check(now: now)
            precondition(stage == expected, "Unexpected stage \(stage), expected \(expected)")
            precondition(!stage.rawValue.contains("private"))
        }
        let header = "I 2023.11.14 22:13:20.250123 0\tFenris Release\nprivate-field\n"
        func put(_ text: String) throws {
            try Data(text.utf8).write(to: log)
        }
        check(.unavailable)
        try put("")
        check(.unavailable)
        try put("private-field\nSwapchain Query GPUMemoryUsageV2")
        check(.unknown)
        try put(header.replacingOccurrences(of: "250123", with: "249999") + "RWindow")
        check(.earlier) // A newly copied log can have a new mtime and an old session.
        try put(header.replacingOccurrences(of: "22:13", with: "22:14"))
        check(.unknown)
        try put(header.replacingOccurrences(of: "11.14", with: "11.31"))
        check(.unknown)
        try put(header.replacingOccurrences(of: "Fenris Release", with: "unrelated"))
        check(.unknown)
        try put(header)
        check(.started)
        let device = header + "Created DX12 Device\n"
        try put(device)
        check(.device)
        let swap = device + "Swapchain Query GPUMemoryUsageV2\n"
        try put(swap)
        check(.swapchain)
        try put(swap + "Video_driver\n")
        check(.driver)
        try put(swap + "Video_driver\nRWindow")
        check(.window)
        let wait = "E 2023.11.14 22:13:32.125123 22\t[Game] Waited at least 10s for the render thread to complete!\r\n"
        let portrait = "I 2023.11.14 22:13:44.125123 22\t[Game] RWindow GfxInit (Portrait Capture)\r\n"
        let ready = swap + "RWindow GfxInit (Main)\r\n"
        try put(ready + wait)
        check(.window)
        try put(ready + wait + wait)
        check(.renderWaits)
        try put(ready + wait + wait + portrait + wait)
        check(.portrait)
        try put(ready + portrait + wait + wait)
        check(.renderWaits)
        try put(ready + wait + wait + portrait + "Fatal Error")
        check(.fatal)
        try put(ready + "unrelated " + portrait + "private " + wait + wait)
        check(.window)
        try put(swap + "RWindow\nFatal Error")
        check(.fatal)
        try put(header + String(repeating: " ", count: 262144) + "Fatal Error")
        check(.started)
        let external = root.appendingPathComponent("private")
        try files.moveItem(at: log, to: external)
        try files.createSymbolicLink(at: log, withDestinationURL: external)
        check(.unavailable)
        try files.removeItem(at: log)
        try files.linkItem(at: external, to: log)
        check(.unavailable)
        try files.removeItem(at: log)
        precondition(mkfifo(log.path, 0o600) == 0)
        check(.unavailable)
        try files.removeItem(at: log)
        try put(header)
        let realFolder = root.appendingPathComponent("moved")
        try files.moveItem(at: folder, to: realFolder)
        try files.createSymbolicLink(at: folder, withDestinationURL: realFolder)
        check(.unavailable)
        print("Swift game startup evidence checks passed")
    }
}
