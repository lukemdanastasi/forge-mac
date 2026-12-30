// Manual on-device checks. No setup, game launch or account handling.
import Foundation

@main
struct CheckEmbedded {
    static func main() throws {
        let args = Array(CommandLine.arguments.dropFirst())
        guard args.count == 3, ["verify", "smoke", "smoke32", "probe", "present", "ready"].contains(args[0]),
              args[1].hasPrefix("/"), args[2].hasPrefix("/") else {
            print("Use verify|smoke|smoke32|probe|present|ready, an absolute app path and an absolute library path.")
            exit(2)
        }
        do {
            let package = try EmbeddedRuntime(at: URL(fileURLWithPath: args[1]))
            let library = URL(fileURLWithPath: args[2], isDirectory: true)
            if args[0] == "ready" {
                let plan = try package.plan(in: library)
                guard plan.action == .launch, plan.runtime == package.loader,
                      plan.arguments.suffix(2) == ["--in-process-gpu", "--disable-gpu"],
                      plan.directory.path.hasPrefix(library.path + "/") else { exit(2) }
                print("Battle.net launch verified, dry run only.")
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
