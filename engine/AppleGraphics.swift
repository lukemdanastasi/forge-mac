import CryptoKit
import Foundation

/// Opt in only for the local Apple evaluation kit whose signatures and
/// layout we verified. Never pass a caller-supplied library path to Wine.
struct AppleGraphics {
    private static let sharedDigest = "359b318b6496b158289904fd672f45d975922bf26ab4f0a4ecf90e53d4f873ac"
    private static let frameworkDigest = "beb7b420cc60d0b1691158e7fc9875821391129d5984e0567268a1bb5de6a083"

    private static func matches(_ file: URL, _ expected: String) -> Bool {
        guard file.resolvingSymlinksInPath().path == file.path,
              let info = try? file.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey]),
              info.isRegularFile == true, let size = info.fileSize, (1...32 * 1024 * 1024).contains(size),
              let data = try? Data(contentsOf: file, options: .mappedIfSafe) else { return false }
        return SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined() == expected
    }

    static func library(for loader: URL) throws -> URL {
        let unix = loader.deletingLastPathComponent()
        let lib = unix.deletingLastPathComponent().deletingLastPathComponent()
        let shared = lib.appendingPathComponent("external/libd3dshared.dylib")
        let framework = lib.appendingPathComponent("external/D3DMetal.framework")
        let binary = framework.appendingPathComponent("Versions/A/D3DMetal")
        guard loader.path.hasSuffix("/lib/wine/x86_64-unix/wine"),
              matches(shared, sharedDigest), matches(binary, frameworkDigest),
              framework.appendingPathComponent("D3DMetal").resolvingSymlinksInPath().path == binary.path,
              ["d3d11", "d3d12", "dxgi"].allSatisfy({
                  unix.appendingPathComponent($0 + ".so").resolvingSymlinksInPath().path == shared.path
              }) else {
            throw Problem("Expected the verified Apple 4.0 beta 4 graphics files beside this WineCX build.")
        }
        return shared
    }
}
