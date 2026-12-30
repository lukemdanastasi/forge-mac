import SwiftUI

@main
struct ForgeApp: App {
#if FORGE_PACKAGE
    private let validated: Result<EmbeddedRuntime, Error>

    init() {
        validated = Result { try EmbeddedRuntime(at: Bundle.main.bundleURL) }
        if CommandLine.arguments.dropFirst().elementsEqual(["--verify-package"]) {
            switch validated {
            case .success:
                print("Forge · embedded Wine 11.0 GCC · package and Apple graphics verified")
                exit(0)
            case .failure(let error):
                print((error as? Problem)?.description ?? "Unable to verify the local package.")
                exit(1)
            }
        }
    }
#endif

    var body: some Scene {
        Window(Bundle.main.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String ?? "Forge", id: "forge") {
#if FORGE_PACKAGE
            switch validated {
            case .success(let package):
                Workbench(root: package.resources, package: package)
            case .failure(let error):
                VStack(spacing: 15) {
                    Image(systemName: "exclamationmark.shield").font(.largeTitle).foregroundStyle(ember)
                    Text("Forge could not verify this app").font(.title2.bold())
                    Text((error as? Problem)?.description ?? "A packaged component is missing or damaged.")
                    Text("Use a verified copy. Your library is stored separately.").foregroundStyle(.secondary)
                    Button("Quit Forge") { NSApp.terminate(nil) }
                }.padding(36).preferredColorScheme(.dark)
            }
#else
            Workbench(root: Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent())
#endif
        }
        .windowResizability(.contentSize)
        .windowStyle(.hiddenTitleBar)
    }
}
