import SwiftUI
// Command Line Tools ship the State property wrapper without the SwiftUI macro plugin.
typealias ViewState<Value> = SwiftUI.State<Value>

let ember = Color(red: 1, green: 0.60, blue: 0.31)

struct Workbench: View {
    let root: URL
    private let package: EmbeddedRuntime?
    private let profiles: [PreparedLaunch]
    @ViewState private var benchmark: Bool
    @ViewState private var game: GameSession?

    init(root: URL, benchmark: Bool? = nil, package: EmbeddedRuntime? = nil) {
        self.root = root
        self.package = package
        profiles = package == nil ? PreparedLaunch.available(in: root) : []
        _benchmark = ViewState(initialValue: benchmark ?? (package == nil && profiles.isEmpty))
    }

    @discardableResult
    private func checkGame() -> GameSession? {
        let builds = package.map { [$0.loader.path: EmbeddedRuntime.build] } ?? PreparedLaunch.buildNames(profiles)
        var current = GameSession.visible(profiles: builds)
        // A developer window can see the game running in the player. Verify
        // this checkout's app only when an otherwise unknown loader is inside
        // it. Keep its library out of the development launch profiles.
        if package == nil, let candidate = current, candidate.origin == .unknown,
           let path = GameProcess.loaderPath(candidate.pid),
           let label = EmbeddedRuntime.playerLabel(in: root, for: path) {
            current = GameSession.visible(profiles: [path: label])
        }
        game = current
        return current
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            HStack(spacing: 12) {
                Image(systemName: "hammer.fill").font(.system(size: 23)).foregroundStyle(ember)
                    .frame(width: 44, height: 44)
                    .background(ember.opacity(0.13), in: RoundedRectangle(cornerRadius: 12))
                VStack(alignment: .leading, spacing: 1) {
                    HStack(alignment: .center, spacing: 9) {
                        Text("Forge").font(.system(size: 26, weight: .bold, design: .rounded))
                        if package == nil {
                            Text("Development").font(.caption.weight(.semibold))
                                .foregroundStyle(ember).padding(.horizontal, 8).padding(.vertical, 3)
                                .background(ember.opacity(0.13), in: Capsule())
                        }
                    }
                    if let game {
                        Label("Diablo IV · " + game.origin.description, systemImage: "play.circle.fill")
                            .font(.callout).foregroundStyle(ember).lineLimit(1)
                    } else {
                        Text("Diablo IV   /   Battle.net").foregroundStyle(.secondary)
                    }
                }
                Spacer()
                Picker("View", selection: $benchmark) {
                    Text("Launcher").tag(false)
                    Text("Benchmark").tag(true)
                }.labelsHidden().pickerStyle(.segmented).frame(width: 220)
            }
            HStack {
                Label("1440p target · 5K display", systemImage: "display")
                Spacer()
                Text("60 FPS target").monospacedDigit()
                Spacer()
                Label("Second display free", systemImage: "rectangle.on.rectangle")
            }
            .font(.callout.weight(.medium)).foregroundStyle(ember)
            .padding(13).background(ember.opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
            // Keep both panels alive across tab switches, including an active capture.
            ZStack(alignment: .topLeading) {
                BenchmarkPanel(root: root, game: game, refresh: checkGame).opacity(benchmark ? 1 : 0)
                    .allowsHitTesting(benchmark).accessibilityHidden(!benchmark)
                Group {
                    if let package {
                        PlayerPanel(package: package, game: game) { benchmark = true }
                    } else {
                        LauncherPanel(root: root, profiles: profiles, game: game)
                    }
                }.opacity(benchmark ? 0 : 1)
                    .allowsHitTesting(!benchmark).accessibilityHidden(benchmark)
            }
        }
        .padding(26).padding(.top, 15).frame(width: 644)
        .background(LinearGradient(colors: [Color(white: 0.14), Color(white: 0.085)],
                                   startPoint: .topLeading, endPoint: .bottomTrailing))
        .preferredColorScheme(.dark).tint(ember)
        .onAppear { checkGame() }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            checkGame()
        }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.didTerminateApplicationNotification)) { event in
            if let app = event.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication,
               game?.pid == app.processIdentifier { game = nil }
        }
    }
}

private struct LauncherPanel: View {
    let root: URL
    let profiles: [PreparedLaunch]
    let game: GameSession?
    @ViewState private var action = Action.setup
    @ViewState private var name = "battlenet-01"
    @ViewState private var wine: URL?
    @ViewState private var installer: URL?
    @ViewState private var gameSource: URL?
    @ViewState private var writeCopy = true
    @ViewState private var clientGraphics = ClientGraphics.inProcess
    @ViewState private var skipNVAPI = false
    @ViewState private var metal3 = false
    @ViewState private var appleLibrary = false
    @ViewState private var largeSurface = false
    @ViewState private var running: Process?
    @ViewState private var gameStartup: GameStartup?
    @ViewState private var checked = false
    @ViewState private var status = "Check the plan before starting. Sign in only inside Battle.net."

    private var runtime: URL { wine ?? root.appendingPathComponent(".local/winecx-4.9.1/Libraries/Wine/bin/wine") }
    private var runtimeLabel: String {
        let base = root.resolvingSymlinksInPath().path + "/.local/"
        guard runtime.path.hasPrefix(base) else { return runtime.path }
        return String(runtime.path.dropFirst(base.count))
    }
    private var setup: URL { installer ?? root.appendingPathComponent(".local/downloads/Battle.net-Setup.exe") }

    private func choose(_ title: String, _ path: Binding<URL?>, directory: Bool = false) -> some View {
        Button(title) {
            let panel = NSOpenPanel()
            panel.canChooseDirectories = directory
            panel.canChooseFiles = !directory
            panel.showsHiddenFiles = true
            panel.allowsMultipleSelection = false
            if panel.runModal() == .OK { path.wrappedValue = panel.url; reset() }
        }
    }

    private func reset() {
        checked = false
        gameStartup = nil
        status = "Run a new check after changing the plan."
    }

    private func load(_ profile: PreparedLaunch) {
        wine = profile.loader
        name = profile.prefix
        action = .launch
        clientGraphics = profile.browser
        writeCopy = true
        skipNVAPI = profile.metal
        metal3 = profile.metal
        appleLibrary = profile.explicitLibrary
        reset()
    }

    private func execute(_ launch: Bool) {
        do {
            let plan = try RuntimePlan(root: root, action: action, runtimePath: runtime.path,
                                       prefixName: name, installer: action == .setup ? setup.path : nil,
                                       gameSource: action == .setup ? gameSource?.path : nil,
                                       writeCopy: (action == .launch || action == .setup || action == .present) && writeCopy,
                                       clientGraphics: action == .launch ? clientGraphics : .automatic,
                                       skipNVAPI: (action == .launch || action.graphicsCheck) && skipNVAPI,
                                       metal3: (action == .launch || action.graphicsCheck) && metal3,
                                       largeSurface: action == .present && largeSurface,
                                       useAppleLibrary: (action == .launch || action.graphicsCheck) && appleLibrary)
            if !launch {
                status = "Dry run passed. " + plan.summary
                checked = true
                return
            }
            checked = false
            if GameProcess.visiblePID() != nil {
                status = "Diablo IV is already running. Quit the game and Battle.net before another launch."
                return
            }
            let startTime = Date()
            let child = try plan.start()
            gameStartup = action == .launch ? GameStartup(prefix: plan.prefix, since: startTime) : nil
            running = child
            status = action == .setup && gameSource != nil
                ? #"Game files staged. In Battle.net, locate C:\Games\Diablo IV and let the client verify the copy."#
                : "Wine started. Check the client for prompts. Keep this window open."
            Task {
                await Task.detached { child.waitUntilExit() }.value
                defer { running = nil }
                do { status = try plan.result(child) }
                catch { status = (error as? Problem)?.description ?? "Unable to verify child exit." }
            }
        } catch {
            checked = false
            status = (error as? Problem)?.description ?? "Check permissions, Rosetta and runtime dependencies."
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text("Windows runtime").font(.title2.bold())
                Spacer()
                if !profiles.isEmpty {
                    Menu("Load profile") {
                        ForEach(profiles, id: \.prefix) { profile in
                            Button(profile.title) { load(profile) }
                        }
                    }.fixedSize().disabled(running != nil)
                }
            }
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Text(runtimeLabel).lineLimit(2).truncationMode(.middle)
                        .textSelection(.enabled).help(runtime.path)
                    Spacer()
                    choose("Select Wine…", $wine)
                }
                Divider()
                HStack {
                    Picker("Action", selection: $action) {
                        Text("Set up Battle.net").tag(Action.setup)
                        Text("Open Battle.net").tag(Action.launch)
                        Divider()
                        Text("Windows check").tag(Action.smoke)
                        Text("32-bit check").tag(Action.smoke32)
                        Text("D3D12 query check").tag(Action.probe)
                        Text("D3D12 window check").tag(Action.present)
                    }.frame(width: 250)
                    Spacer()
                    Text("Prefix")
                    TextField("New name", text: $name).frame(width: 170)
                }
                if action == .setup {
                    HStack {
                        Text(setup.path).lineLimit(2).truncationMode(.middle).textSelection(.enabled)
                        Spacer()
                        choose("Select setup…", $installer)
                    }
                    HStack {
                        if let source = gameSource {
                            Text(source.path).lineLimit(2).truncationMode(.middle)
                            Spacer()
                            Button("Remove selection") { gameSource = nil; reset() }
                        } else {
                            Text("Optional · Quit the source client before copying.")
                                .font(.callout).foregroundStyle(.secondary)
                            Spacer()
                            choose("Copy installed game…", $gameSource, directory: true)
                        }
                    }
                }
                if action == .launch || action == .setup || action == .present {
                    Toggle("WineCX write-copy compatibility", isOn: $writeCopy)
                        .onChange(of: writeCopy) { reset() }
                }
                if action == .launch {
                    Picker("Battle.net browser", selection: $clientGraphics) {
                        Text("Automatic").tag(ClientGraphics.automatic)
                        Text("In process").tag(ClientGraphics.inProcess)
                        Text("Software").tag(ClientGraphics.software)
                    }.pickerStyle(.segmented).onChange(of: clientGraphics) { reset() }
                }
                if action == .launch || action.graphicsCheck {
                    Toggle("Skip optional NVIDIA graphics interfaces", isOn: $skipNVAPI)
                        .onChange(of: skipNVAPI) { reset() }
                    Toggle("Use Metal 3 with D3DMetal", isOn: $metal3)
                        .onChange(of: metal3) { reset() }
                    Toggle("Pass the verified Apple 4.0 beta 4 library path to WineCX", isOn: $appleLibrary)
                        .onChange(of: appleLibrary) { reset() }
                }
                if action == .present {
                    Toggle("Test 2560 × 1440 buffers in the small window", isOn: $largeSurface)
                        .onChange(of: largeSurface) { reset() }
                }
                Text(action == .launch && appleLibrary ? "Experimental launch. Confirm the display, graphics and sound in game." :
                    action == .launch ? "Only a matching Forge setup prefix can be reopened." :
                    "Creates a new prefix under .local/prefixes. Use a fresh name for each test.")
                    .font(.callout).foregroundStyle(.secondary)
            }.disabled(running != nil || game != nil)
            .onChange(of: action) { reset() }.onChange(of: name) { reset() }
            .onAppear {
                guard running == nil else { return }
                if wine == nil, name == "battlenet-01", let first = profiles.first { load(first) }
            }
            .onChange(of: game) {
                if game != nil { checked = false }
            }
            Text(game == nil ? status : "Diablo IV is running. Use Benchmark to measure a pass. Quit the game and Battle.net before switching builds.")
                .foregroundStyle(.secondary).frame(maxWidth: .infinity, minHeight: 62, alignment: .leading)
                .padding(12).background(.white.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
            HStack {
                Button("Check plan") { execute(false) }.disabled(running != nil || game != nil)
                if let gameStartup, running == nil, game == nil {
                    Button("Check game log") {
                        status = gameStartup.check().rawValue +
                            " Evidence since Battle.net opened. Check the live window separately."
                    }
                }
                Spacer()
                if game != nil {
                    Label("Game running", systemImage: "play.fill").foregroundStyle(ember)
                } else if let running {
                    Button("Stop launcher") { if running.isRunning { running.terminate() } }
                } else {
                    Button(action == .setup ? "Start installer" : action == .launch ? "Open Battle.net" : "Run check") {
                        execute(true)
                    }.buttonStyle(.borderedProminent).disabled(!checked)
                }
            }.controlSize(.large)
        }
    }
}

private struct BenchmarkPanel: View {
    let root: URL
    let game: GameSession?
    let refresh: () -> GameSession?
    @ViewState private var runtime = "CrossOver"
    @ViewState private var scene = "Town · first"
    @ViewState private var pid = ""
    @ViewState private var lookup = "Leave blank for notes only."
    @ViewState private var found: GameSession?
    @ViewState private var start: Date?
    @ViewState private var awaitingGame = false
    @ViewState private var includeMemory = false
    @ViewState private var observations: [String] = []
    @ViewState private var measurement = ""
    @ViewState private var copied = false

    private var report: String {
        (observations + (measurement.isEmpty ? [] : [measurement])).joined(separator: "\n")
    }

    private func select(_ session: GameSession?) {
        guard start == nil else { return }
        found = session
        if session?.origin.runtime == nil { includeMemory = false }
        if let session {
            pid = String(session.pid)
            if let label = session.origin.runtime {
                runtime = label
                lookup = "Matched " + session.origin.description
            } else {
                lookup = "Game found. Choose the runtime."
            }
        } else {
            pid = ""
            lookup = "No unique game. Check Activity Monitor."
        }
    }

    private func begin() {
        let useMetal = !pid.isEmpty
        let sampleMemory = includeMemory && found?.origin.runtime != nil
        if let found, PassPoint.read(found.pid)?.birth != found.birth {
            pid = ""
            self.found = nil
            lookup = "Game changed. Use Find game again."
            return
        }
        copied = false
        let label = found.flatMap { $0.origin.runtime == nil ? nil : $0.origin.description }
            ?? runtime + " (manual)"
        observations = ["\(label) · \(scene) · 1440p scene target, verify output and scale"]
        measurement = ""
        awaitingGame = useMetal
        start = Date().addingTimeInterval(Double(leadSeconds))
        Task {
            if useMetal, let id = Int32(pid), id > 0 {
                let script = root.appendingPathComponent("performance/metal.py")
                measurement = await measureMetal(script, id, memory: sampleMemory) {
                    start = Date()
                    awaitingGame = false
                }
            } else {
                try? await Task.sleep(for: .seconds(leadSeconds + passSeconds))
                measurement = "Observation only · no frame measurements"
            }
            awaitingGame = false
            start = nil
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text("Playtest").font(.title2.bold())
                Spacer()
                let trial = root.appendingPathComponent(".local/downloads/crossover-26.3.0.zip")
                if runtime == "CrossOver" && FileManager.default.fileExists(atPath: trial.path) {
                    Button("Show trial ZIP in Finder") {
                        NSWorkspace.shared.activateFileViewerSelecting([trial])
                    }.disabled(start != nil)
                }
            }
            HStack {
                Picker("Runtime", selection: $runtime) {
                    Text("CrossOver").tag("CrossOver")
                    Text("Forge").tag("Forge")
                }.disabled(found?.origin.runtime != nil)
                Picker("Scene", selection: $scene) {
                    ForEach(["Town · first", "Town · warm", "Combat", "Free play"], id: \.self) { Text($0) }
                }
                Spacer()
                Toggle("Memory pressure", isOn: $includeMemory)
                    .toggleStyle(.checkbox)
                    .disabled(found?.origin.runtime == nil)
                    .help("Use Find game to match Diablo IV. Sample system pressure and swap during this pass.")
            }.disabled(start != nil)
            HStack {
                TextField("Game PID (optional)", text: Binding(get: { pid }, set: {
                    pid = $0
                    found = nil
                    includeMemory = false
                    lookup = $0.isEmpty ? "Leave blank for notes only." : "Confirm the game PID in Activity Monitor."
                })).frame(width: 150)
                Button("Find game") {
                    select(refresh())
                }
                Text(lookup).font(.callout)
                    .foregroundStyle(.secondary)
            }.disabled(start != nil)
            HStack {
                if let start {
                    TimelineView(.periodic(from: .now, by: 1)) { tick in
                        let s = Int(floor(tick.date.timeIntervalSince(start)))
                        Text(s < 0 ? "Return to game in \(-s)s" :
                                awaitingGame ? "Waiting for game focus…" :
                                s < passSeconds ? "\(s) / \(passSeconds) s" : "Finishing…")
                            .monospacedDigit().foregroundStyle(ember)
                    }
                    Spacer()
                    ForEach(["Hitch", "Sound", "Visual"], id: \.self) { label in
                        Button(label) {
                            let elapsed = max(0, Int(Date().timeIntervalSince(start)))
                            observations.append("\(elapsed) s · \(label)")
                        }.disabled(awaitingGame)
                    }
                } else {
                    Text("\(leadSeconds) s countdown  ·  \(passSeconds) s route").foregroundStyle(.secondary)
                    Spacer()
                    Button("Start pass") { begin() }.buttonStyle(.borderedProminent)
                        .disabled(!pid.isEmpty && (Int32(pid) ?? 0) <= 0)
                }
            }.controlSize(.large).frame(height: 38)
            ScrollView {
                Text(report.isEmpty ? "Check the game resolution first. For a 1440p scene, use 100% at 2560 × 1440 or 50% at 5120 × 2880. Keep the desktop at 5K." : report)
                    .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
            }.frame(height: 175).padding(12).background(.white.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
            HStack {
                Text("Copy before the next pass. Switching focus can affect timing.")
                    .font(.callout).foregroundStyle(.secondary)
                Spacer()
                Button(copied ? "Copied" : "Copy report") {
                    NSPasteboard.general.clearContents()
                    copied = NSPasteboard.general.setString(report, forType: .string)
                }.disabled(start != nil || report.isEmpty)
            }
        }.onChange(of: game) { _, current in
            if found != nil || (current != nil && pid.isEmpty) { select(current) }
        }
    }
}
