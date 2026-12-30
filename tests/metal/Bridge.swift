// Manual end-to-end exercise of the same timed path as the Mac app.
import Foundation

@main
struct Bridge {
    static func main() async throws {
        let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
        let fixture = Process()
        fixture.executableURL = root.appendingPathComponent("build/metal-probe")
        fixture.arguments = ["--full"]
        try fixture.run()
        let summary = await measureMetal(root.appendingPathComponent("performance/metal.py"), fixture.processIdentifier,
                                         requireForeground: false)
        print("Test window only · " + summary)
        fixture.waitUntilExit()
        guard summary.hasPrefix("Metal drawable "), summary.contains("CPU s over"),
              fixture.terminationStatus == 0 else { exit(1) }
    }
}
