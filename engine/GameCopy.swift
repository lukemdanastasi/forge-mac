import Darwin
import Foundation

/// A local copy of installed content for the official client's Locate Game flow.
/// Only stage into a freshly reserved prefix. Never point Wine at a live bottle.
struct GameCopy {
    private let source: URL
    private let selected: [URL]

    init(path: String) throws {
        let folder = URL(fileURLWithPath: path).standardizedFileURL
        guard path.hasPrefix("/"), folder.lastPathComponent == "Diablo IV",
              folder.resolvingSymlinksInPath().path == folder.path else {
            throw Problem("Select the installed Diablo IV folder directly, without links.")
        }
        source = folder
        let files = FileManager.default
        let children = try files.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        let content = ["Data", ".battle.net", "BlizzardBrowser", "BlizzardError", "D3D12"]
        // The per-game install record is required by Locate. Never import the
        // client's global Agent database or login profile from another prefix.
        let required = [".product.db", ".build.info", "Diablo IV.exe", "Diablo IV Launcher.exe"]
        let metadata = ["curl-ca-bundle.crt", "xess_sdk_license.txt",
                        "Diablo4Attributions_ADDITIVE_THIRD_PARTY_LICENSES.txt"]
        var planned = [URL]()
        for file in children {
            let name = file.lastPathComponent
            if content.contains(name) {
                try Self.collect(file, in: &planned)
            } else if metadata.contains(name) || required.contains(name)
                        || file.pathExtension.lowercased() == "dll" || Self.isICUData(name) {
                try Self.checkFile(file)
                planned.append(file)
            }
        }
        guard (required + ["Data/data/data.000"]).allSatisfy({ name in
            planned.contains(folder.appendingPathComponent(name))
        }) else {
            throw Problem("Select a complete Diablo IV installation with its .product.db record and Data folder.")
        }
        selected = planned
    }

    private static func isICUData(_ name: String) -> Bool {
        name.range(of: #"^icudt[0-9]*l\.dat\z"#, options: .regularExpression) != nil
    }

    private static func checkFile(_ url: URL) throws {
        let values = try url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
        guard values.isRegularFile == true, values.isSymbolicLink != true else {
            throw Problem("The game copy requires regular files without links.")
        }
    }

    private static func collect(_ directory: URL, in planned: inout [URL]) throws {
        let values = try directory.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
        guard values.isDirectory == true, values.isSymbolicLink != true else {
            throw Problem("The game content directory must not be a link.")
        }
        for file in try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil) {
            let attributes = try file.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
            guard attributes.isSymbolicLink != true else { throw Problem("Game content contains a link.") }
            if attributes.isDirectory == true {
                try collect(file, in: &planned)
            } else {
                try checkFile(file)
                let ext = file.pathExtension.lowercased()
                let dataFile = ext == "idx" || ext == "index" ||
                    (ext.count == 3 && ext.allSatisfy(\.isNumber)) ||
                    (ext.isEmpty && (["shmem", ".residency"].contains(file.lastPathComponent)
                        || (file.lastPathComponent.count == 32 && file.lastPathComponent.allSatisfy(\.isHexDigit))))
                if dataFile || ["dll", "exe", "pak", "bin"].contains(ext) || isICUData(file.lastPathComponent) {
                    planned.append(file)
                }
            }
        }
    }

    func stage(in prefix: URL) throws {
        let files = FileManager.default
        let destination = prefix.appendingPathComponent("drive_c/Games/Diablo IV", isDirectory: true)
        for dir in [prefix.appendingPathComponent("drive_c"), destination.deletingLastPathComponent(), destination] {
            try files.createDirectory(at: dir, withIntermediateDirectories: false)
        }
        for file in selected {
            let path = String(file.path.dropFirst(source.path.count + 1))
            let copy = destination.appendingPathComponent(path)
            try files.createDirectory(at: copy.deletingLastPathComponent(), withIntermediateDirectories: true)
            // No hard links and no fallback to a large physical copy on unsupported volumes.
            guard clonefile(file.path, copy.path, UInt32(CLONE_NOFOLLOW_ANY | CLONE_NOFOLLOW)) == 0 else {
                throw Problem("Cannot clone game content. Check source access and use the same APFS volume. Choose a fresh prefix to retry.")
            }
        }
    }

    var summary: String { "Clone \(selected.count) game files to C:\\Games\\Diablo IV for Battle.net verification." }
}
