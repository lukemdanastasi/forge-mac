// Manual on-device checks. No setup, game launch or account handling.
import AppKit

@main
struct CheckEmbedded {
    @MainActor
    static func main() async {
        let args = Array(CommandLine.arguments.dropFirst())
        let operations = ["verify", "smoke", "smoke32", "probe", "present", "ready", "active", "measure"]
        guard args.count == 3, operations.contains(args[0]),
              args[1].hasPrefix("/"), args[2].hasPrefix("/") else {
            print("Use " + operations.joined(separator: "|") + ", an absolute app path and an absolute library path.")
            exit(2)
        }
        do {
            let package = try EmbeddedRuntime(at: URL(fileURLWithPath: args[1]))
            let library = URL(fileURLWithPath: args[2], isDirectory: true)
            if ["ready", "active", "measure"].contains(args[0]) {
                let plan = try package.plan(in: library)
                guard plan.action == .launch, plan.runtime == package.loader,
                      plan.arguments.suffix(2) == ["--in-process-gpu", "--disable-gpu"],
                      plan.directory.path.hasPrefix(library.path + "/") else { exit(2) }
                if args[0] == "ready" {
                    print("Battle.net launch verified, dry run only.")
                    return
                }
                // Match the *active* loader independently. A valid library
                // on disk alone says nothing about the process in front.
                _ = NSApplication.shared
                NSApp.setActivationPolicy(.accessory)
                let profiles = [package.loader.path: EmbeddedRuntime.build]
                guard let game = GameSession.visible(profiles: profiles),
                      game.origin == .forge(EmbeddedRuntime.build),
                      let point = PassPoint.read(game.pid), point.birth == game.birth else {
                    throw Problem("No unique visible Diablo IV game using this app’s Wine loader.")
                }
                print("Visible Diablo IV process matches the packaged Wine loader.")
                if args[0] == "measure" {
                    guard point.focus == .game else { throw Problem("Return to the game before measuring.") }
                    print("Measuring a diagnostic pass with the bundled listener.")
                    fflush(stdout)
                    let script = package.resources.appendingPathComponent("performance/metal.py")
                    let result = await measureMetal(script, game.pid)
                    guard PassPoint.read(game.pid)?.birth == game.birth else {
                        throw Problem("The game changed during the measurement.")
                    }
                    print(result)
                }
                return
            }
            let actions: [Action] = [.smoke, .smoke32, .probe, .present]
            for action in actions where args[0] == "verify" || action.rawValue == args[0] {
                let plan = try package.plan(in: library, action: action, name: "check-" + action.rawValue)
                guard plan.prefix.path.hasPrefix(library.path + "/prefixes/"), plan.runtime == package.loader,
                      !plan.prefix.path.hasPrefix(package.bundle.path + "/") else { exit(2) }
                if action.graphicsCheck {
                    guard plan.arguments.count == 1, plan.arguments[0].hasPrefix(package.resources.path + "/build/")
                    else { exit(2) }
                }
                if args[0] == "verify" {
                    print("Embedded plan verified · " + action.rawValue)
                    continue
                }
                let child = try plan.start()
                child.waitUntilExit()
                print(try plan.result(child))
            }
        } catch {
            print((error as? Problem)?.description ?? "Package or fixture operation failed.")
            exit(1)
        }
    }
}
