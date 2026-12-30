import Foundation
import CoreGraphics

let usage = """
forge displays
forge smoke|smoke32|probe|present|setup|launch --runtime /absolute/path/to/wine --prefix NAME
    [--installer /path/to/Battle.net-Setup.exe] [--game-source "/path/to/Diablo IV"] [--writecopy] [--run]
    [--client-gpu | --client-software] (launch only)
    [--no-nvapi] [--metal3] [--apple-library] (launch or graphics checks)
    [--surface-1440p] [--query-memory] [--present-mode main|worker|fiber|worker-fiber] (present only)
Run from the Forge root. Dry run by default. Only setup accepts an installer.
"""

func displays() throws {
    var ids = [CGDirectDisplayID](repeating: 0, count: 16)
    var count: UInt32 = 0
    guard CGGetOnlineDisplayList(16, &ids, &count) == .success, count > 0 else {
        throw Problem("No displays visible. Check from a logged-in desktop session.")
    }
    for (index, id) in ids.prefix(Int(count)).enumerated() {
        guard let mode = CGDisplayCopyDisplayMode(id) else { throw Problem("Display mode unavailable.") }
        let hz = mode.refreshRate == 0 ? "unknown Hz" : String(format: "%.2f Hz", mode.refreshRate)
        let role = CGDisplayIsMain(id) != 0 ? "main" : "secondary"
        let mirror = CGDisplayIsInMirrorSet(id) == 0 ? "independent" : "mirrored"
        print("Display \(index+1) (\(role), \(mirror)) · \(mode.pixelWidth) × \(mode.pixelHeight) pixels · \(hz) · \(mode.width) × \(mode.height) logical")
    }
}

func run(_ args: [String]) throws {
    if args == ["displays"] { try displays(); return }
    if args.isEmpty || args == ["--help"] { print(usage); return }
    guard let action = Action(rawValue: args[0]) else { throw Problem(usage) }
    var options = [String: String]()
    var iterator = args.dropFirst().makeIterator()
    while let key = iterator.next() {
        guard options[key] == nil else { throw Problem(usage) }
        if ["--run", "--writecopy", "--client-gpu", "--client-software", "--no-nvapi", "--metal3", "--apple-library",
            "--surface-1440p", "--query-memory"].contains(key) {
            options[key] = "yes"; continue
        }
        guard ["--runtime", "--prefix", "--installer", "--game-source", "--present-mode"].contains(key),
              let value = iterator.next(), !value.hasPrefix("--") else { throw Problem(usage) }
        options[key] = value
    }
    guard let runtime = options["--runtime"], let name = options["--prefix"] else { throw Problem(usage) }
    guard options["--client-gpu"] == nil || options["--client-software"] == nil else { throw Problem(usage) }
    let browser: ClientGraphics = options["--client-software"] != nil ? .software :
        options["--client-gpu"] != nil ? .inProcess : .automatic
    let mode = try options["--present-mode"].map { value in
        guard let mode = PresentMode(rawValue: value) else { throw Problem(usage) }
        return mode
    }
    let plan = try RuntimePlan(root: URL(fileURLWithPath: FileManager.default.currentDirectoryPath),
                               action: action, runtimePath: runtime, prefixName: name,
                               installer: options["--installer"], gameSource: options["--game-source"],
                               writeCopy: options["--writecopy"] != nil, clientGraphics: browser,
                               skipNVAPI: options["--no-nvapi"] != nil, metal3: options["--metal3"] != nil,
                               largeSurface: options["--surface-1440p"] != nil, presentMode: mode,
                               queryMemory: options["--query-memory"] != nil,
                               useAppleLibrary: options["--apple-library"] != nil)
    print(plan.summary)
    guard options["--run"] != nil else { print("Dry run only. No changes."); return }
    let child = try plan.start()
    let interrupts = [SIGINT, SIGTERM].map { number in
        signal(number, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: number, queue: .global())
        source.setEventHandler { if child.isRunning { child.terminate() } }
        source.resume()
        return source
    }
    defer { for source in interrupts { source.cancel() } }
    print("Started Wine. Ctrl-C requests termination of this child only.")
    if action == .present { print("Fixture PID \(child.processIdentifier)") }
    fflush(stdout)
    child.waitUntilExit()
    print(try plan.result(child))
}

do {
    try run(Array(CommandLine.arguments.dropFirst()))
} catch {
    let message = (error as? Problem)?.description ?? "Could not start Wine. Check prefix permissions, architecture, Rosetta and runtime libraries."
    FileHandle.standardError.write(Data(("Forge: " + message + "\n").utf8))
    exit(1)
}
