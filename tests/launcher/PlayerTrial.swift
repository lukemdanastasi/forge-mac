// Single-session trials. No setup, direct game launch, persistent settings or account access.
import CoreGraphics
import Foundation

@main
struct PlayerTrial {
    static func main() {
        let args = Array(CommandLine.arguments.dropFirst())
        guard args.count >= 4, let action = Action(rawValue: args[0]), action != .setup,
              ["default", "msync"].contains(args[1]), args[2].hasPrefix("/"), args[3].hasPrefix("/"),
              Set(args.dropFirst(4)).count == args.count - 4,
              args.dropFirst(4).allSatisfy({ ["--display-events", "--run"].contains($0) })
        else {
            print("Use smoke|smoke32|probe|present|launch default|msync /app /library [--display-events] [--run]")
            exit(2)
        }
        do {
            let app = try EmbeddedRuntime(at: URL(fileURLWithPath: args[2]))
            let library = URL(fileURLWithPath: args[3], isDirectory: true)
            let trial = PlayerTrialSettings(msync: args[1] == "msync", displayEvents: args.contains("--display-events"))
            let prefix = action == .launch ? EmbeddedRuntime.prefix :
                "trial-" + args[1] + "-" + action.rawValue + (trial.displayEvents ? "-events" : "")
            let plan = try app.plan(in: library, action: action, name: prefix, trial: trial)
            print(plan.summary)
            guard args.contains("--run") else { print("Dry run only. No changes."); return }
            try checkDesktop()
            try checkIdle()
            let process = try plan.start()
            if action == .present { print("Fixture PID \(process.processIdentifier)") }
            fflush(stdout)
            process.waitUntilExit()
            print(try plan.result(process))
        } catch {
            print((error as? Problem)?.description ?? "Unable to verify or start the selected trial.")
            exit(1)
        }
    }

    private static func checkDesktop() throws {
        guard let session = CGSessionCopyCurrentDictionary() as? [String: Any],
              session["kCGSSessionOnConsoleKey"] as? Bool == true,
              session["CGSSessionScreenIsLocked"] as? Bool != true,
              CGDisplayIsActive(CGMainDisplayID()) != 0, CGDisplayIsAsleep(CGMainDisplayID()) == 0
        else { throw Problem("Start the trial on an awake, unlocked desktop.") }
    }

    private static func checkIdle() throws {
        let check = Process()
        check.executableURL = URL(fileURLWithPath: "/bin/ps")
        check.arguments = ["-A", "-o", "comm="]
        let pipe = Pipe()
        check.standardInput = FileHandle.nullDevice
        check.standardOutput = pipe
        check.standardError = FileHandle.nullDevice
        try check.run()
        let output = pipe.fileHandleForReading.readDataToEndOfFile()
        check.waitUntilExit()
        guard check.terminationReason == .exit, check.terminationStatus == 0,
              let listing = String(data: output, encoding: .utf8), PlayerTrialSettings.isIdle(listing)
        else { throw Problem("Close the game and clients and wait for Wine to exit before a trial.") }
    }
}
