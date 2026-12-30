import Foundation

@main
struct ProfileChecks {
    static func main() throws {
        let files = FileManager.default
        let checkout = URL(fileURLWithPath: files.currentDirectoryPath)
        let root = checkout.appendingPathComponent("build").appendingPathComponent(UUID().uuidString)
        let local = root.appendingPathComponent(".local")
        let installer = root.appendingPathComponent("Battle.net-Setup.exe")
        let loader = local.appendingPathComponent("winecx-4.9.1/Libraries/Wine/lib/wine/x86_64-unix/wine")
        try files.createDirectory(at: loader.deletingLastPathComponent(), withIntermediateDirectories: true)
        defer { try? files.removeItem(at: root) }
        try files.copyItem(at: checkout.appendingPathComponent("build/fixture"), to: loader)
        try Data().write(to: installer)
        func available() -> [PreparedLaunch] { PreparedLaunch.available(in: root) }
        precondition(available().isEmpty)
        let setup = try RuntimePlan(root: root, action: .setup, runtimePath: loader.path,
                                    prefixName: "battlenet-01", installer: installer.path)
        let child = try setup.start()
        child.waitUntilExit()
        precondition(available().isEmpty)  // Empty setup. No client yet.
        let exe = setup.prefix.appendingPathComponent("drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe")
        try files.createDirectory(at: exe.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data().write(to: exe)
        let options = available()
        precondition(options.count == 1 && options[0].prefix == "battlenet-01")
        precondition(options[0].loader.path == loader.path && options[0].browser == .inProcess)
        precondition(!options[0].metal && !options[0].explicitLibrary)
        precondition(options[0].title == "Wine 11.23 · client only")
        let names = PreparedLaunch.buildNames(options + options)
        precondition(names == [loader.path: "Wine 11.23"])
        let other = root.appendingPathComponent("other")
        try files.moveItem(at: loader, to: other)
        try files.createSymbolicLink(at: loader, withDestinationURL: other)
        precondition(available().isEmpty)
        try files.removeItem(at: loader)
        try files.moveItem(at: other, to: loader)
        var changed = try Data(contentsOf: loader)
        changed.append(0)
        try changed.write(to: loader)
        precondition(available().isEmpty)
        print("Swift prepared launch checks passed")
    }
}
