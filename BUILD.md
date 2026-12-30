# Build and playtest

## Development app

The initial target is Apple silicon running macOS 27 with a current Swift toolchain, the macOS SDK, Make and Python 3. Use Rosetta for x86_64 Wine. The optional Windows graphics fixtures require Clang and Rust's `rust-lld`. Forge uses the system `metalperftrace` tool and `/usr/bin/python3` for live summaries.

```sh
make all test
build/forge displays
open build/Forge.app
```

Run from the checkout root. Keep the development app in place so that it can find `performance/metal.py`. Tests use fixtures and simulated data. They neither sign into Battle.net nor establish that the game works.

## Check a runtime

Supply your own trusted Wine installation. Use the actual Mac Wine loader executable. A shell wrapper or the CrossOver app is not a valid loader selection. The launcher expects a 64-bit Mach-O file. These standalone Windows checks use fresh prefix names and leave the game alone.

```sh
wine="/absolute/path/to/Libraries/Wine/lib/wine/x86_64-unix/wine"
build/forge smoke --runtime "$wine" --prefix test64 --run
build/forge smoke32 --runtime "$wine" --prefix test32 --run
make probe present
build/forge probe --runtime "$wine" --prefix testgpu --run
```

The GUI supports the same actions in **Launcher**. Use **Check plan** before executing a test. Dry runs validate local paths and the requested operation. They do not prove compatibility.

## Official client

1. Obtain the [official Windows Battle.net installer](https://download.battle.net/en-us/desktop). In **Launcher**, choose the Wine executable, a fresh prefix name and **Set up Battle.net**. Select `Battle.net-Setup.exe` and check the plan.
2. To save another download, **Copy installed game…** accepts a complete stopped Diablo IV installation on the same APFS volume. Forge clones selected game content, including its install record. It excludes the global client database and account folders.
3. Finish the official installation and sign in privately. If reusing content, locate `C:\Games\Diablo IV` and allow the client to verify it. Keep each installation independent.
4. Quit the client normally after updates finish. Reopen it with the same Wine loader and prefix via **Open Battle.net**. Use **Software** for the Battle.net browser if necessary. This controls browser rendering only.
5. Launch Diablo IV from Battle.net. Leave the game and its integrity mechanisms intact. Quit the game, wait for updates and close Battle.net before switching runtimes.

## Graphics and packaging

The tested configuration uses Wine 11.0 from the [public CodeWeavers 26.3 source archive](https://www.codeweavers.com/crossover/source), with MinGW-w64 GCC for Windows, Apple Clang for macOS and [Apple's evaluation environment](https://developer.apple.com/games/game-porting-toolkit/) 4.0 beta 4. The working profile requests write-copy compatibility, the software client browser, Metal 3, the verified Apple library path and no optional NVIDIA interfaces. Other combinations are experimental.

`make package` expects the exact locally reviewed runtime inventory and its original notices. The packager checks the complete tree and Apple signatures before signing `dist/Forge.app`. It refuses an unknown payload or an existing destination. A fresh source checkout alone cannot produce this specific package. There is no public runtime download here. The package has a local ad hoc signature and is intended for testing.

## Measure a pass

Choose **Benchmark**, check the runtime, select a scene and press **Find game**. Confirm the correct game window and display. Start a pass and return to the game within five seconds. Play the same route for 70 seconds. Copy the summary before starting the next pass.

Compare the same build, resolution, scaling, graphics settings, frame cap, displays and sound output. Keep focus on the game. Separate cold and warm passes, alternate the order and collect at least three warm repetitions per scene and runtime. Require at least 60 measured seconds per pass. Keep combat and town separate. Report stalls, focus recovery, visual errors and audio issues alongside FPS. A 1440p Metal drawable alone cannot confirm the game's internal scene resolution.
