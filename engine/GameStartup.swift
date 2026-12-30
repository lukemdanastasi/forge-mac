import Darwin
import Foundation

/// Only the official game's log in the selected Forge prefix. An APFS copy can
/// retain a previous run's log. Even a recent modification date is insufficient.
struct GameStartup {
    enum Evidence: String {
        case unavailable = "No readable Diablo IV startup log in the Forge Games folder."
        case earlier = "The Diablo IV log predates this launch. No new startup confirmed."
        case unknown = "Unrecognized Diablo IV startup log. No startup stage confirmed."
        case started = "Diablo IV wrote a fresh startup log."
        case device = "Diablo IV logged DX12 device creation."
        case swapchain = "Diablo IV reached the swapchain memory query."
        case driver = "Diablo IV logged graphics driver information."
        case window = "Diablo IV logged window setup."
        case renderWaits = "Diablo IV reported repeated 10-second waits for the render thread."
        case portrait = "Diablo IV initialized portrait graphics. Confirm the menu on screen."
        case fatal = "Diablo IV logged a fatal error during startup."
    }

    let prefix: URL
    let since: Date

    func check(now: Date = Date()) -> Evidence {
        let file = prefix.appendingPathComponent("drive_c/Games/Diablo IV/FenrisDebug.txt")
        // Refuse links anywhere in the path, hard links and non-regular files.
        let fd = open(file.path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW_ANY)
        guard fd >= 0 else { return .unavailable }
        defer { close(fd) }
        var info = stat()
        guard fstat(fd, &info) == 0, (info.st_mode & S_IFMT) == S_IFREG,
              info.st_nlink == 1, info.st_size > 0 else { return .unavailable }
        var buffer = [UInt8](repeating: 0, count: 256 * 1024)
        let count = buffer.withUnsafeMutableBytes { read(fd, $0.baseAddress, $0.count) }
        guard count > 0 else { return .unavailable }
        let text = String(decoding: buffer.prefix(count), as: UTF8.self)
        guard text.prefix(1024).contains("Fenris Release"),
              let stamp = Self.firstTimestamp(text), stamp <= now else { return .unknown }
        guard stamp >= since else { return .earlier }
        let lower = text.lowercased()
        if lower.contains("fatal error") { return .fatal }
        // A wait can recover. Prefer later evidence that the game advanced to
        // another graphics stage, and never infer a login result from this file.
        var stage: Evidence?
        var waits = 0
        for line in text.split(whereSeparator: \.isNewline) {
            if line.hasPrefix("I ") && line.hasSuffix("\t[Game] RWindow GfxInit (Portrait Capture)") {
                stage = .portrait
                waits = 0
            } else if line.hasPrefix("E ") &&
                        line.hasSuffix("\t[Game] Waited at least 10s for the render thread to complete!") {
                waits += 1
                if waits >= 2 { stage = .renderWaits }
            }
        }
        if let stage { return stage }
        if lower.contains("rwindow") { return .window }
        if lower.contains("video_driver") { return .driver }
        if lower.contains("swapchain query gpumemoryusage") { return .swapchain }
        if lower.contains("created dx12 device") { return .device }
        return .started
    }

    private static func firstTimestamp(_ log: String) -> Date? {
        // Diablo IV 3.3.1.74542 uses UTC with six fractional digits.
        let header = String(log.prefix(29))
        guard header.range(of: #"^[A-Z] [0-9]{4}\.[0-9]{2}\.[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}\s\z"#,
                           options: .regularExpression) != nil else { return nil }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        formatter.dateFormat = "yyyy.MM.dd HH:mm:ss"
        formatter.isLenient = false
        guard let date = formatter.date(from: String(header.dropFirst(2).prefix(19))),
              let micros = Double(header.dropFirst(22).prefix(6)) else { return nil }
        return date.addingTimeInterval(micros / 1_000_000)
    }
}
