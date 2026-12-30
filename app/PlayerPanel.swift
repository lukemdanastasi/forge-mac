import SwiftUI

/// Player-facing controls for the single-runtime app. Keep the experimental
/// runtime and prefix selectors in the development workbench.
struct PlayerPanel: View {
    let package: EmbeddedRuntime
    let game: GameSession?
    let showBenchmark: () -> Void
    @ViewState private var library: URL
    @ViewState private var clientReady = false
    @ViewState private var empty = false
    @ViewState private var message = "Checking your Battle.net library…"
    @ViewState private var installer: URL?
    @ViewState private var source: URL?
    @ViewState private var running = false
    @ViewState private var startup: GameStartup?

    private static let libraryKey = "ForgeSelectedLibrary"

    init(package: EmbeddedRuntime, game: GameSession?, showBenchmark: @escaping () -> Void) {
        self.package = package
        self.game = game
        self.showBenchmark = showBenchmark
        let saved = UserDefaults.standard.string(forKey: Self.libraryKey)
        _library = ViewState(initialValue: saved.map { URL(fileURLWithPath: $0, isDirectory: true) }
            ?? package.suggestedLibrary)
    }

    private var blocked: Bool { running || game != nil }
    private var title: String {
        if let game {
            return game.origin == .forge(EmbeddedRuntime.build) ? "Playing on Forge" : "Another build is running"
        }
        if running { return "Opening Battle.net" }
        if clientReady { return "Ready to launch" }
        return empty ? "Set up Battle.net" : "Check your library"
    }

    private func check() {
        guard !running else { return }
        clientReady = false
        empty = false
        do {
            try EmbeddedRuntime.validate(library, outside: package.bundle)
            let prefix = library.appendingPathComponent("prefixes/" + EmbeddedRuntime.prefix)
            if !FileManager.default.fileExists(atPath: prefix.path) {
                empty = true
                message = "Choose Blizzard’s Windows installer or select a library already set up with the packaged app."
                return
            }
            _ = try package.plan(in: library)
            clientReady = true
            message = "Use Play in the official client. Battle.net handles sign-in, game updates and verification."
        } catch {
            message = (error as? Problem)?.description ?? "Unable to read the selected library."
        }
    }

    private func choose(_ title: String, folder: Bool, selected: (URL) -> Void) {
        let panel = NSOpenPanel()
        panel.title = title
        panel.canChooseDirectories = folder
        panel.canChooseFiles = !folder
        panel.canCreateDirectories = folder
        panel.showsHiddenFiles = true
        panel.allowsMultipleSelection = false
        if panel.runModal() == .OK, let selection = panel.url { selected(selection) }
    }

    private func changeLibrary(_ url: URL) {
        do {
            try EmbeddedRuntime.validate(url, outside: package.bundle)
            library = url
            UserDefaults.standard.set(url.path, forKey: Self.libraryKey)
            startup = nil
            installer = nil
            source = nil
            check()
        } catch {
            message = "Choose a separate library folder outside the app."
        }
    }

    private func start() {
        guard !blocked, clientReady || (empty && installer != nil) else { return }
        guard GameProcess.visiblePID() == nil else {
            message = "Diablo IV is already running. Quit the game and Battle.net before switching."
            return
        }
        do {
            let action = clientReady ? Action.launch : .setup
            let plan = try package.plan(in: library, action: action, installer: clientReady ? nil : installer,
                                        game: clientReady ? nil : source)
            let startTime = Date()
            let process = try plan.start()
            startup = action == .launch ? GameStartup(prefix: plan.prefix, since: startTime) : nil
            running = true
            message = "Wait for the official client. Keep Forge open during setup."
            Task {
                await Task.detached { process.waitUntilExit() }.value
                running = false
                check()
                do { message = try plan.result(process) }
                catch { message = (error as? Problem)?.description ?? "Unable to confirm client handoff." }
            }
        } catch {
            check()
            message = (error as? Problem)?.description ?? "Unable to start Wine. Check Rosetta and library access."
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Label("Diablo IV", systemImage: "gamecontroller.fill").font(.title.bold())
                Spacer()
                Text(title).font(.callout.weight(.semibold)).foregroundStyle(ember)
            }
            VStack(alignment: .leading, spacing: 15) {
                HStack {
                    Label("Included runtime", systemImage: "shippingbox")
                    Spacer()
                    Text(EmbeddedRuntime.build).fontWeight(.medium)
                }
                HStack {
                    Label("Graphics", systemImage: "display")
                    Spacer()
                    Text("D3DMetal · Metal 3").fontWeight(.medium)
                }
                HStack {
                    Label("Sound", systemImage: "speaker.wave.2")
                    Spacer()
                    Text("Core Audio").fontWeight(.medium)
                }
                Divider()
                HStack {
                    Label("Game library", systemImage: "folder")
                    Spacer()
                    Text(library.lastPathComponent).lineLimit(1).truncationMode(.middle).help(library.path)
                    Button("Choose…") {
                        choose("Choose a Forge library folder", folder: true, selected: changeLibrary)
                    }.disabled(blocked)
                }
            }.padding(18).background(.white.opacity(0.05), in: RoundedRectangle(cornerRadius: 12))
            if empty && game == nil {
                HStack {
                    Button(installer == nil ? "Choose installer…" : "Change installer…") {
                        choose("Select Battle.net-Setup.exe", folder: false) { installer = $0 }
                    }
                    if let installer {
                        Text(installer.lastPathComponent).lineLimit(1).truncationMode(.middle)
                    }
                    Spacer()
                    if source != nil {
                        Button("Remove game copy") { source = nil }
                    } else {
                        Button("Copy installed game…") {
                            choose("Select the stopped Diablo IV folder", folder: true) { source = $0 }
                        }
                    }
                }.disabled(running)
            }
            Text(game == nil ? message : "Diablo IV is open. Use Benchmark to measure a pass or return to the game.")
                .foregroundStyle(.secondary).frame(maxWidth: .infinity, minHeight: 62, alignment: .leading)
            Spacer(minLength: 0)
            HStack {
                Button("Check library") { check() }.disabled(blocked)
                if let startup, !blocked {
                    Button("Check game log") { message = startup.check().rawValue }
                }
                Spacer()
                if game == nil {
                    Button(empty ? "Start installer" : "Open Battle.net") { start() }
                        .buttonStyle(.borderedProminent)
                        .disabled(blocked || (!clientReady && (!empty || installer == nil)))
                } else {
                    Button("Open benchmark", action: showBenchmark).buttonStyle(.borderedProminent)
                }
            }.controlSize(.large)
        }
        .onAppear { check() }
        .onChange(of: game) { if game == nil { check() } }
    }
}
