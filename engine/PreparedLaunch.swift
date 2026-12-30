import Foundation

// Fixed local experiments only. Resolve and validate the entire launch plan
// before offering a shortcut. The selected prefix may contain player settings.
struct PreparedLaunch {
    let build: String
    let experiment: String
    var title: String { build + " · " + experiment }
    let prefix: String
    let loader: URL
    let browser: ClientGraphics
    let metal: Bool
    let explicitLibrary: Bool

    static func buildNames(_ profiles: [PreparedLaunch]) -> [String: String] {
        Dictionary(profiles.map { ($0.loader.path, $0.build) },
                   uniquingKeysWith: { a, b in a == b ? a : "Local Wine" })
    }

    static func available(in root: URL) -> [PreparedLaunch] {
        let local = root.resolvingSymlinksInPath().appendingPathComponent(".local")
        func candidate(_ build: String, _ experiment: String, _ directory: String, _ name: String,
                       _ browser: ClientGraphics = .inProcess, library: Bool = true,
                       metal: Bool = true) -> PreparedLaunch? {
            let loader = local.appendingPathComponent(directory + "/Libraries/Wine/lib/wine/x86_64-unix/wine")
            guard loader.resolvingSymlinksInPath().path == loader.path,
                  (try? RuntimePlan(root: root, action: .launch, runtimePath: loader.path,
                                    prefixName: name, writeCopy: true, clientGraphics: browser,
                                    skipNVAPI: metal, metal3: metal, useAppleLibrary: library)) != nil
            else { return nil }
            return PreparedLaunch(build: build, experiment: experiment, prefix: name, loader: loader, browser: browser,
                                  metal: metal, explicitLibrary: library)
        }
        return [
            candidate("Wine 11.0 · GCC", "1440p test", "winecx-local-cxgcc", "battlenet-cxgcc-01", .software),
            candidate("Wine 11.17", "60 FPS test", "winecx-4.7.3-gptk4b4", "battlenet-wine117-01"),
            candidate("Wine 11.23", "60 FPS test", "winecx-local-legacy", "battlenet-matched-01"),
            candidate("Wine 11.23", "login test", "winecx-local-legacy", "battlenet-scaling-01"),
            candidate("Wine 11.23", "first frames", "winecx-local-legacy", "battlenet-legacy-01"),
            candidate("Wine 11.0 · Clang", "startup test", "winecx-local-cx263full", "battlenet-cx263-01", .software),
            candidate("Wine 11.23", "stock Metal", "winecx-4.9.1-gptk4b4", "battlenet-metal-01", library: false),
            candidate("Wine 11.23", "client only", "winecx-4.9.1", "battlenet-01", library: false, metal: false)
        ].compactMap { $0 }
    }
}
