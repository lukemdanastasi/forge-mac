import Foundation
import CryptoKit

enum Action: String, CaseIterable {
    case smoke, smoke32, probe, present, setup, launch

    var graphicsCheck: Bool { self == .probe || self == .present }
    var standalone: Bool { graphicsCheck || self == .smoke || self == .smoke32 }
}

enum ClientGraphics: String {
    case automatic, inProcess, software

    var arguments: [String] {
        switch self {
        case .automatic: return []
        case .inProcess: return ["--in-process-gpu"]
        case .software: return ["--in-process-gpu", "--disable-gpu"]
        }
    }
}

enum PresentMode: String, CaseIterable {
    case main, worker, fiber
    case workerFiber = "worker-fiber"

    var code: Int {
        switch self {
        case .main: return 0
        case .worker: return 1
        case .fiber: return 2
        case .workerFiber: return 3
        }
    }
}

struct Problem: Error, CustomStringConvertible {
    let description: String
    init(_ message: String) { description = message }
}

/// Optional single-process settings for the private, signed player test tool.
/// Never persisted in a prefix, inherited from the terminal or enabled by the GUI.
struct PlayerTrialSettings: Equatable {
    let msync: Bool
    let displayEvents: Bool

    static func isIdle(_ listing: String) -> Bool {
        let busy = Set(["wineserver", "wineboot.exe", "crossover", "battle.net.exe",
                        "battle.net launcher.exe", "agent.exe", "diablo iv.exe"])
        let names = listing.split(whereSeparator: \.isNewline).compactMap { line -> String? in
            line.trimmingCharacters(in: .whitespaces).lowercased()
                .split(whereSeparator: { $0 == "/" || $0 == "\\" }).last.map(String.init)
        }
        return !names.isEmpty && busy.isDisjoint(with: names)
    }

    func environment(for action: Action, packaged: Bool) throws -> [String: String] {
        guard packaged, action != .setup else { throw Problem("Use the packaged test runtime after setup.") }
        guard !displayEvents || action == .present || action == .launch else {
            throw Problem("Per-frame events need a window or a client launch.")
        }
        var values = [String: String]()
        if msync { values["WINEMSYNC"] = "1" }
        if displayEvents { values["METAL_PERFORMANCE_PER_FRAME_SIGNPOSTS"] = "1" }
        return values
    }
}

// The process boundary is deliberately independent of how we obtain Wine.
// Only the plans below can populate the child argument list.
struct RuntimePlan {
    let action: Action
    let runtime: URL
    let prefix: URL
    let directory: URL
    let arguments: [String]
    private let writeCopy: Bool
    private let skipNVAPI: Bool
    private let metal3: Bool
    private let largeSurface: Bool
    private let queryMemory: Bool
    private let appleLibrary: URL?
    private let presentMode: PresentMode
    private let home: URL
    private let game: GameCopy?
    private let identity: Data
    private let trialEnvironment: [String: String]
    private static let marker = ".forge-battlenet"

    private static func regularFile(_ url: URL) -> Bool {
        (try? url.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true
    }

    init(root: URL, action: Action, runtimePath: String, prefixName: String,
         installer: String? = nil, gameSource: String? = nil, writeCopy: Bool = false,
         clientGraphics: ClientGraphics = .automatic, skipNVAPI: Bool = false, metal3: Bool = false,
         largeSurface: Bool = false, presentMode: PresentMode? = nil, queryMemory: Bool = false,
         useAppleLibrary: Bool = false, package: EmbeddedRuntime? = nil,
         trial: PlayerTrialSettings? = nil) throws {
        trialEnvironment = try trial?.environment(for: action, packaged: package != nil) ?? [:]
        guard action == .present || (!largeSurface && presentMode == nil && !queryMemory) else {
            throw Problem("Surface, scheduling and memory query options require the standalone window check.")
        }
        self.largeSurface = largeSurface
        self.queryMemory = queryMemory
        self.presentMode = presentMode ?? .main
        guard !(skipNVAPI || metal3 || useAppleLibrary) || action == .launch || action.graphicsCheck else {
            throw Problem("Graphics options require an installed client or the D3D12 probe.")
        }
        self.metal3 = metal3
        self.skipNVAPI = skipNVAPI
        guard clientGraphics == .automatic || action == .launch else {
            throw Problem("The browser graphics option applies only to the installed Battle.net client.")
        }
        guard !writeCopy || action == .launch || action == .setup || action == .present else {
            throw Problem("Write-copy compatibility requires Battle.net or the presentation fixture.")
        }
        self.writeCopy = writeCopy
        self.action = action
        let files = FileManager.default
        let root = root.resolvingSymlinksInPath()
        guard prefixName.range(of: #"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}\z"#,
                               options: .regularExpression) != nil else {
            throw Problem("Use a simple prefix name with letters, digits, underscores or hyphens.")
        }
        let local = package == nil ? root.appendingPathComponent(".local", isDirectory: true) : root
        let parent = local.appendingPathComponent("prefixes", isDirectory: true)
        prefix = parent.appendingPathComponent(prefixName, isDirectory: true)
        home = prefix.appendingPathComponent(".forge-home", isDirectory: true)
        for path in [local, parent, prefix] {
            if (try? files.destinationOfSymbolicLink(atPath: path.path)) != nil {
                throw Problem("Prefix paths cannot use symbolic links.")
            }
        }
        guard runtimePath.hasPrefix("/") else { throw Problem("Select an absolute Wine path.") }
        let runtime = URL(fileURLWithPath: runtimePath).resolvingSymlinksInPath()
        guard Self.regularFile(runtime), files.isExecutableFile(atPath: runtime.path),
              let bytes = try? Data(contentsOf: runtime, options: .mappedIfSafe) else {
            throw Problem("Wine is missing or is not executable.")
        }
        // Quick format check. The OS verifies the actual CPU slice and libraries on exec.
        let magic = Array(bytes.prefix(4))
        guard [[0xcf,0xfa,0xed,0xfe], [0xca,0xfe,0xba,0xbe], [0xca,0xfe,0xba,0xbf]].contains(magic) else {
            throw Problem("Select a 64-bit Mac Wine executable.")
        }
        self.runtime = runtime
        appleLibrary = useAppleLibrary ? try AppleGraphics.library(for: runtime) : nil
        if let package {
            guard package.loader.path == runtime.path else { throw Problem("Use the packaged Wine loader.") }
            try EmbeddedRuntime.validate(root, outside: package.bundle)
            identity = try EmbeddedRuntime.identity(for: EmbeddedRuntime.sha(bytes))
        } else {
            identity = Data(runtime.path.utf8) + Data([0]) + Data(SHA256.hash(data: bytes))
        }

        guard (action == .setup) == (installer != nil) else {
            throw Problem("Only setup requires an explicit Windows Battle.net installer.")
        }
        guard action == .setup || gameSource == nil else {
            throw Problem("A game folder can only be selected for a new Battle.net setup.")
        }
        if action != .launch && files.fileExists(atPath: prefix.path) {
            throw Problem("This prefix exists. Choose a fresh name to keep it intact.")
        }
        game = try gameSource.map { try GameCopy(path: $0) }
        switch action {
        case .smoke, .smoke32:
            directory = root
            arguments = [action == .smoke32 ? #"C:\windows\syswow64\cmd.exe"# : "cmd.exe", "/d", "/c", "ver"]
        case .probe, .present:
            let probe = (package?.resources ?? root).appendingPathComponent(
                action == .probe ? "build/forge-d3d12.exe" : "build/forge-present.exe")
            guard Self.regularFile(probe) else { throw Problem("Build the fixture with make \(action.rawValue) first.") }
            directory = probe.deletingLastPathComponent()
            arguments = [probe.path]
        case .setup:
            guard let installer, installer.hasPrefix("/") else {
                throw Problem("Select the official Windows Battle.net setup executable.")
            }
            let file = URL(fileURLWithPath: installer).resolvingSymlinksInPath()
            guard Self.regularFile(file), files.isReadableFile(atPath: file.path),
                  file.lastPathComponent.lowercased() == "battle.net-setup.exe" else {
                throw Problem("Expected a readable Battle.net-Setup.exe from Blizzard.")
            }
            directory = file.deletingLastPathComponent()
            arguments = [file.path]
        case .launch:
            let marker = prefix.appendingPathComponent(Self.marker)
            guard Self.regularFile(marker), (try? Data(contentsOf: marker)) == identity else {
                throw Problem("No Forge Battle.net prefix for this Wine build. Check the profile.")
            }
            guard home.resolvingSymlinksInPath().path == home.path,
                  (try? home.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true else {
                throw Problem("The private Wine home is missing or redirected.")
            }
            let path = prefix.appendingPathComponent("drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe")
            let file = path.resolvingSymlinksInPath()
            guard file.path.hasPrefix(prefix.path + "/"), Self.regularFile(file) else {
                throw Problem("Battle.net Launcher.exe is missing from this prefix or links outside it.")
            }
            directory = file.deletingLastPathComponent()
            arguments = [file.path] + clientGraphics.arguments
        }
    }

    var summary: String {
        "\(action.standalone ? "Forge check" : "Battle.net") · \(action.rawValue) · isolated Wine · \(arguments.count) redacted arguments\n" +
        (action == .present ? "D3D12 test · \(presentMode.rawValue) · 640 × 360 window · \(largeSurface ? "2560 × 1440" : "640 × 360") buffers · 720 presentations." :
        "Target: 2560 × 1440 at 60 FPS on the main 5K display. Verify output size in game.") +
        (writeCopy ? "\nWine write-copy compatibility enabled for this launch." : "") +
        (arguments.contains("--disable-gpu") ? "\nSoftware rendering requested for the Battle.net browser only." :
            arguments.contains("--in-process-gpu") ? "\nBattle.net browser graphics in the client process." : "") +
        (skipNVAPI ? "\nOptional NVAPI and NGX graphics interfaces disabled for this run." : "") +
        (metal3 ? "\nMetal 3 requested for D3DMetal." : "") +
        (appleLibrary == nil ? "" : "\nApple 4.0 beta 4 library verified for WineCX.") +
        (queryMemory ? "\nCheck both DXGI memory segments before the first Present." : "") +
        (trialEnvironment["WINEMSYNC"] == "1" ? "\nMSync requested for this process tree." : "") +
        (trialEnvironment["METAL_PERFORMANCE_PER_FRAME_SIGNPOSTS"] == "1" ?
            "\nPer-frame Metal timing requested for this process tree." : "") +
        (game.map { "\n" + $0.summary } ?? "")
    }

    func start() throws -> Process {
        if action != .launch {
            let files = FileManager.default
            try files.createDirectory(at: prefix.deletingLastPathComponent(), withIntermediateDirectories: true,
                                      attributes: [.posixPermissions: 0o700])
            // Atomic reservation. A concurrent launch must never take over this prefix.
            try files.createDirectory(at: prefix, withIntermediateDirectories: false,
                                      attributes: [.posixPermissions: 0o700])
            // Wine may map Windows shell folders to the Mac home on first boot.
            try files.createDirectory(at: home, withIntermediateDirectories: false,
                                      attributes: [.posixPermissions: 0o700])
            for folder in ["Documents", "Downloads", "Desktop", "Music", "Pictures", "Movies"] {
                try files.createDirectory(at: home.appendingPathComponent(folder),
                                          withIntermediateDirectories: false)
            }
            if action == .setup {
                try game?.stage(in: prefix)
                try identity.write(to: prefix.appendingPathComponent(Self.marker), options: .withoutOverwriting)
            }
        }
        let child = Process()
        child.executableURL = runtime
        child.arguments = arguments
        child.currentDirectoryURL = directory
        let inherited = ["USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL", "__CF_USER_TEXT_ENCODING"]
        var env = ProcessInfo.processInfo.environment.filter { inherited.contains($0.key) }
        env["HOME"] = home.path
        env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        env["WINEPREFIX"] = prefix.path
        if writeCopy { env["WINE_SIMULATE_WRITECOPY"] = "1" }
        if skipNVAPI { env["WINEDLLOVERRIDES"] = "nvapi64,nvngx=" }
        if metal3 { env["D3DM_MTL4"] = "0" }
        if let appleLibrary { env["CX_APPLEGPTK_LIBD3DSHARED_PATH"] = appleLibrary.path }
        if largeSurface { env["FORGE_PRESENT_1440P"] = "1" }
        if queryMemory { env["FORGE_QUERY_MEMORY"] = "1" }
        if action == .present { env["FORGE_PRESENT_MODE"] = String(presentMode.code) }
        for (key, value) in trialEnvironment { env[key] = value }
        child.environment = env
        child.standardInput = FileHandle.nullDevice
        child.standardError = FileHandle.nullDevice
        child.standardOutput = FileHandle.nullDevice
        if action.standalone {
            // A regular file avoids hanging on pipe handles held by Wine descendants.
            let output = prefix.appendingPathComponent(".forge-check")
            try Data().write(to: output, options: .withoutOverwriting)
            child.standardOutput = try FileHandle(forWritingTo: output)
        }
        try child.run()
        return child
    }

    func result(_ child: Process) throws -> String {
        let success = child.terminationReason == .exit && child.terminationStatus == 0
        if action.standalone {
            let output = prefix.appendingPathComponent(".forge-check")
            defer { try? FileManager.default.removeItem(at: output) }
            let text = String(decoding: try Data(contentsOf: output).prefix(2048), as: UTF8.self)
            if action == .present {
                let lines = text.split(whereSeparator: \.isNewline).map(String.init)
                let width = largeSurface ? "WIDTH 0x00000A00" : "WIDTH 0x00000280"
                let schedule = String(format: "SCHED 0x%08X", presentMode.code)
                var expected = [width, "CHAIN 0x00000000"]
                var memory = ""
                // Only accept the two budget-presence bits defined by the fixture.
                let flag = lines.dropLast(3).last
                let budgets = (0...3).first { flag == "BDGET 0x0000000\($0)" }
                if queryMemory, let bits = budgets {
                    expected += ["LOCAL 0x00000000", "NONLC 0x00000000", "BDGET 0x0000000\(bits)"]
                    memory = "DXGI memory queries passed. Local budget \(bits & 1 != 0 ? "nonzero" : "zero"), non-local budget \(bits & 2 != 0 ? "nonzero" : "zero").\n"
                }
                expected += ["FIRST 0x00000000", "COUNT 0x000002D0", schedule]
                guard (!queryMemory || budgets != nil), lines.suffix(expected.count).elementsEqual(expected),
                      success else {
                    let stages = ["WIN32","D3D12","FACTY","QUEUE","CHAIN","SWAP3","WIDTH","SIZED","HEAPS","BUFER","FENCE",
                                  "ALLOC","CLIST","RESET","CLOSE","INDEX","SIGNA","EVENT","WAITF","PRESN","FIRST","COUNT",
                                  "SCHED","THRED","FIBER","FACT4","ADPT3","LOCAL","NONLC","BDGET"]
                    let last = lines.last.flatMap { line -> String? in
                        guard stages.contains(String(line.prefix(5))),
                              line.range(of: #"^[A-Z0-9]{5} 0x[0-9A-F]{8}\z"#, options: .regularExpression) != nil else { return nil }
                        return line
                    }
                    throw Problem("Incomplete D3D12 presentation check. Last stage: " + (last ?? "unknown"))
                }
                return memory + "720 Present calls and GPU fences completed. Verify actual display separately."
            }
            if action == .probe {
                guard let match = text.range(of: #"D3D12 0x[0-9A-F]{8}"#, options: .regularExpression) else {
                    throw Problem("Probe did not report device creation. Check Wine and its D3D12 dependencies.")
                }
                guard text[match] == "D3D12 0x00000000" else {
                    throw Problem("Device creation failed (\(text[match])).")
                }
                guard success else { throw Problem("Device creation returned success but the probe did not exit cleanly.") }
                let details = ["LEVEL", "MODEL"].compactMap { label in
                    text.range(of: label + " 0x[0-9A-F]{8}", options: .regularExpression).map { String(text[$0]) }
                }
                let lines = text.split(whereSeparator: \.isNewline).map(String.init)
                var report = [(["D3D12 device created. Rendering untested."] + details).joined(separator: " ")]
                var statisticsFailed = false
                for count in [16, 8192] {
                    let header = String(format: "COUNT 0x%08X", count)
                    guard let offset = lines.firstIndex(of: header) else {
                        throw Problem("Missing query heap test. Rebuild with make probe.")
                    }
                    var results = [String]()
                    for (index, label) in ["OCCLU", "STAMP", "STATS", "STRMO", "COPYT"].enumerated() {
                        let row = offset + index + 1
                        guard lines.indices.contains(row), lines[row].range(
                            of: "^" + label + #" 0x[0-9A-F]{8}\z"#, options: .regularExpression
                        ) != nil else {
                            throw Problem("Incomplete query heap test. Check the probe and runtime.")
                        }
                        let code = String(lines[row].suffix(10))
                        let ok = code == "0x00000000"
                        if label == "STATS" && !ok { statisticsFailed = true }
                        results.append(label + " " + (ok ? "OK" : code))
                    }
                    report.append("\(count) queries · " + results.joined(separator: " · "))
                }
                let summary = report.joined(separator: "\n")
                guard !statisticsFailed else {
                    throw Problem("Pipeline statistics heap failed.\n" + summary)
                }
                return summary
            }
            guard success && text.contains("Windows") else {
                throw Problem("Windows version check failed (exit \(child.terminationStatus)).")
            }
            return "Windows command processor answered ver."
        }
        guard success else { throw Problem("Launcher exited with status \(child.terminationStatus).") }
        if action == .setup {
            return "Installer exited. If the client is blank, quit it after setup finishes and use Open Battle.net." +
                (game == nil ? "" : #" Locate C:\Games\Diablo IV in the client."#)
        }
        return "Launcher process exited. Confirm handoff, first frame and gameplay separately."
    }
}
