import CryptoKit
import Foundation

/// The signed, read-only half of the private app. The library is always
/// external. There is no search for Wine in PATH or on another installation.
struct EmbeddedRuntime {
    static let identifier = "local.forge.player"
    static let revision = "51220dc416dcfecd2981022f9a548930c19a978a0505dd33f257bfbadb4cc4e1"
    static let loaderHash = "ca97388bab846499f301327b0426eb711dac8b655408ad6d40694fdc7a8e842d"
    static let prefix = "battlenet"
    static let build = "Wine 11.0 · GCC"
    let bundle: URL
    let loader: URL
    let resources: URL

    static func playerLabel(in root: URL, for loaderPath: String) -> String? {
        let app = root.resolvingSymlinksInPath().appendingPathComponent("dist/Forge.app")
        guard loaderPath.hasPrefix(app.path + "/Contents/SharedSupport/Runtime/"),
              app.resolvingSymlinksInPath().path == app.path,
              let player = try? EmbeddedRuntime(at: app), player.loader.path == loaderPath else { return nil }
        return "Packaged · " + build
    }

    // Store a package identity in *new* libraries. Moving a verified copy of
    // Forge.app must not orphan the library. Never accept a developer marker.
    static func identity(for hash: String) throws -> Data {
        guard hash == loaderHash else { throw Problem("The bundled Wine loader has changed.") }
        return Data("Forge.bundle.v1\0\(revision)\0\(hash)".utf8)
    }

    init(at location: URL) throws {
        let bundle = location.resolvingSymlinksInPath()
        let contents = bundle.appendingPathComponent("Contents")
        let resources = contents.appendingPathComponent("Resources")
        let runtime = contents.appendingPathComponent("SharedSupport/Runtime")
        let loader = runtime.appendingPathComponent("Libraries/Wine/lib/wine/x86_64-unix/wine")
        let infoURL = contents.appendingPathComponent("Info.plist")
        guard let info = try? Data(contentsOf: infoURL),
              let plist = try? PropertyListSerialization.propertyList(from: info, format: nil) as? [String: Any],
              plist["CFBundleIdentifier"] as? String == Self.identifier,
              plist["ForgeRuntimeRevision"] as? String == Self.revision else {
            throw Problem("This copy of Forge is missing its packaged runtime information.")
        }
        for file in [infoURL, loader, runtime.appendingPathComponent("Libraries/Wine/bin/wineserver"),
                     resources.appendingPathComponent("performance/metal.py"),
                     resources.appendingPathComponent("build/forge-d3d12.exe"),
                     resources.appendingPathComponent("build/forge-present.exe")] {
            guard file.resolvingSymlinksInPath().path == file.path,
                  (try? file.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true
            else { throw Problem("An embedded component is missing or redirected.") }
        }
        try Self.checkSignature(bundle)
        let lib = runtime.appendingPathComponent("Libraries/Wine/lib/external")
        for name in ["D3DMetal.framework", "libd3dshared.dylib"] {
            try Self.checkSignature(lib.appendingPathComponent(name), apple: true)
        }
        let data = try Data(contentsOf: loader, options: .mappedIfSafe)
        _ = try Self.identity(for: Self.sha(data))
        _ = try AppleGraphics.library(for: loader)
        self.bundle = bundle
        self.loader = loader
        self.resources = resources
    }

    static func sha(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    private static func checkSignature(_ path: URL, apple: Bool = false) throws {
        let check = Process()
        check.executableURL = URL(fileURLWithPath: "/usr/bin/codesign")
        check.arguments = ["--verify", "--strict"] + (apple ? ["-R=anchor apple"] : []) + [path.path]
        check.standardInput = FileHandle.nullDevice
        check.standardError = FileHandle.nullDevice
        check.standardOutput = FileHandle.nullDevice
        try check.run()
        check.waitUntilExit()
        guard check.terminationReason == .exit && check.terminationStatus == 0 else {
            throw Problem(apple ? "Apple graphics signature check failed." : "Forge failed its signature check.")
        }
    }

    var suggestedLibrary: URL {
        let folder = bundle.deletingLastPathComponent()
        // Keep the developer's local evaluation and its game in this repo.
        // The app itself has no dependency on any source or build directory.
        let local = folder.deletingLastPathComponent().appendingPathComponent(".local")
        if folder.lastPathComponent == "dist", local.resolvingSymlinksInPath().path == local.path,
           (try? local.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true {
            return local.appendingPathComponent("Forge Library", isDirectory: true)
        }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Forge", isDirectory: true)
    }

    static func validate(_ library: URL, outside bundle: URL) throws {
        let path = library.standardizedFileURL.path
        guard library.isFileURL, path == library.resolvingSymlinksInPath().path, path != "/",
              path != bundle.path, !path.hasPrefix(bundle.path + "/"),
              !bundle.path.hasPrefix(path + "/") else {
            throw Problem("Choose a separate library outside Forge.app, without symbolic links.")
        }
    }

    func plan(in library: URL, action: Action = .launch, name: String = prefix,
              installer: URL? = nil, game: URL? = nil, trial: PlayerTrialSettings? = nil) throws -> RuntimePlan {
        try Self.validate(library, outside: bundle)
        let graphics = action.graphicsCheck || action == .launch
        return try RuntimePlan(root: library, action: action, runtimePath: loader.path, prefixName: name,
                               installer: installer?.path, gameSource: game?.path,
                               writeCopy: action == .launch || action == .setup || action == .present,
                               clientGraphics: action == .launch ? .software : .automatic,
                               skipNVAPI: graphics, metal3: graphics, largeSurface: action == .present,
                               presentMode: action == .present ? .workerFiber : nil,
                               queryMemory: action == .present, useAppleLibrary: graphics, package: self,
                               trial: trial)
    }
}
