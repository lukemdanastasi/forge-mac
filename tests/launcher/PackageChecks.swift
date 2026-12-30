import Foundation

@main
struct PackageChecks {
    private static func rejects(_ block: () throws -> Void) {
        do { try block(); preconditionFailure("Unsafe package was accepted") }
        catch is Problem { }
        catch { preconditionFailure("Unexpected verification error") }
    }

    static func main() throws {
        let files = FileManager.default
        let root = URL(fileURLWithPath: files.currentDirectoryPath)
            .appendingPathComponent("build/identity \(UUID().uuidString)")
        let bundle = root.appendingPathComponent("Forge.app")
        let library = root.appendingPathComponent("Library")
        try files.createDirectory(at: bundle, withIntermediateDirectories: true)
        defer { try? files.removeItem(at: root) }
        try EmbeddedRuntime.validate(library, outside: bundle)
        try files.createDirectory(at: library, withIntermediateDirectories: false)
        try EmbeddedRuntime.validate(library, outside: bundle)
        let link = root.appendingPathComponent("Alias")
        try files.createSymbolicLink(at: link, withDestinationURL: library)
        for path in [bundle, bundle.appendingPathComponent("Contents/New"), link,
                     root, URL(fileURLWithPath: "/")] {
            rejects { try EmbeddedRuntime.validate(path, outside: bundle) }
        }
        let identity = try EmbeddedRuntime.identity(for: EmbeddedRuntime.loaderHash)
        precondition(identity.starts(with: Data("Forge.bundle.v1\0".utf8)))
        precondition(!identity.contains(Data(root.path.utf8)))
        rejects { _ = try EmbeddedRuntime.identity(for: String(repeating: "0", count: 64)) }
        rejects { _ = try EmbeddedRuntime(at: bundle) }
        let path = root.appendingPathComponent("dist/Forge.app/Contents/SharedSupport/Runtime/wine").path
        precondition(EmbeddedRuntime.playerLabel(in: root, for: path) == nil)
        precondition(EmbeddedRuntime.playerLabel(in: root, for: "/other/wine") == nil)
        print("Swift package identity and library checks passed")

        for msync in [false, true] {
            for events in [false, true] {
                let trial = PlayerTrialSettings(msync: msync, displayEvents: events)
                for action in Action.allCases {
                    rejects { _ = try trial.environment(for: action, packaged: false) }
                    if action == .setup || (events && action != .present && action != .launch) {
                        rejects { _ = try trial.environment(for: action, packaged: true) }
                        continue
                    }
                    let env = try trial.environment(for: action, packaged: true)
                    precondition(env.count == (msync ? 1 : 0) + (events ? 1 : 0))
                    precondition(env["WINEMSYNC"] == (msync ? "1" : nil))
                    precondition(env["METAL_PERFORMANCE_PER_FRAME_SIGNPOSTS"] == (events ? "1" : nil))
                }
            }
        }
        precondition(PlayerTrialSettings.isIdle("/usr/bin/ps\n/Applications/Forge.app/Contents/MacOS/Forge"))
        for name in ["", "\n", "   ", "/tmp/wineserver", "WINEBOOT.EXE", "CROSSOVER", "Agent.exe",
                     #"C:\Games\Diablo IV\Diablo IV.exe"#, " Battle.net.exe", "Battle.net Launcher.exe"] {
            precondition(!PlayerTrialSettings.isIdle(name))
        }
        print("Swift isolated trial settings and client checks passed")
    }
}
