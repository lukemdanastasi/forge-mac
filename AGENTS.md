# Agent guide for Forge

Forge is a native Mac launcher and measurement tool for the Windows Battle.net edition of Diablo IV. Prioritise reliable launch, consistent frame delivery, visual quality, audio and safe recovery. The initial goal is 1440p at 60 FPS. Treat gameplay results as observations for a specific setup.

Keep Forge, its updates and all our tools free of charge. Avoid paid tiers and subscriptions. The player supplies the game. Check third-party terms separately before distributing any components.

## Start here

1. Read [the overview](README.md), [build steps](BUILD.md) and [privacy rules](PRIVACY.md). Run `git status --short --branch` and `git log -1 --oneline`. Preserve edits already present.
2. Run `make help` and `make test-analysis` from the checkout root. These use Make and Python with local fixtures. If a prerequisite is missing, report it.
3. On a configured Mac run `make test`. This builds the CLI, development app and local fixtures, then runs Swift and Python checks. Use `build/forge --help` to inspect the CLI. No account or runtime is needed.
4. Make a focused change with a regression test, rerun the relevant checks and run `git diff --check`. Report files changed, commands, failures, skipped checks and remaining manual validation. Leave publishing to the maintainer unless explicitly requested.

## Where to work

| Change | Start with | Verify with |
|---|---|---|
| SwiftUI, process selection, reports | [Workbench](app/Workbench.swift), [monitor](app/PassMonitor.swift), [measurement](app/Measurement.swift) | `make test` and an authorised visual check |
| CLI, prefix ownership, launch options | [CLI](app/main.swift), [runtime plan](engine/Runtime.swift), [presets](engine/PreparedLaunch.swift) | `make test` |
| Runtime provenance or packaging | [build recipe](RUNTIME.md), [builder](engine/build_release.py), [packager](engine/package_app.py) | `make test` with temporary inputs |
| D3D12 startup and presentation | [device fixture](graphics/device.c), [window fixture](graphics/present.c) | `make probe present` builds standalone fixtures |
| Frame intervals and reporting | [method](BENCHMARK.md), [Metal](performance/metal.py), [intervals](performance/drawables.py), [memory](performance/memory_context.py) | `make test-analysis` |

## Keep the player in control

- Stay in the checkout. Use temporary synthetic files in tests. Keep builds, prefixes, installers, game content, traces and account data out of Git. Never request credentials or send raw diagnostics to an external service.
- The offline commands above are sufficient for a first review. Obtain the player’s agreement before downloading dependencies, opening apps, running live diagnostics, launching Wine, creating a prefix or modifying an installation. Only the player accepts terms, signs in, completes MFA and presses Play.
- `build/forge` plans by default. Adding `--run` starts a process. Other helper scripts can execute immediately. Check each entry point before running it. Never use a real prefix for automated tests.
- Keep the official launcher, update flow and integrity checks intact. Do not patch or inject into the game. Preserve path, hash, signature and ownership checks. Use a new build name and fresh prefix for a runtime experiment.
- Separate synthetic checks, graphics fixtures and real gameplay. Report the configuration and sample quality. Never infer improved performance from a build, a launch or an unmatched average.
