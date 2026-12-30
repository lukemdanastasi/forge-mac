<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="assets/forge.png">
  <img src="assets/forge.gif" width="100%" alt="Forge — a hammer strikes a glowing anvil. Diablo IV on Apple silicon.">
</picture>

# Forge

Forge is an experimental macOS launcher for the Windows Battle.net edition of Diablo IV. It pairs a SwiftUI app with Wine, starts the official client and measures how evenly frames reach the display.

The first target is **2560 × 1440 at 60 FPS** on one 5K monitor, with a second display available for desktop use. At 60 FPS a new frame should arrive about every 16.67 ms. A fast average can still hide a visible freeze.

## What works so far

A local Wine 11.0 build reached town, survived switching apps and produced working sound in early playtests. The Windows modules were compiled with GCC 16.2 and the macOS modules with Apple Clang. The tested graphics path used Apple's evaluation environment for Windows games with D3DMetal.

| Town pass | Usable time | Average FPS | Longest display interval |
|---|---:|---:|---:|
| Forge, first pass | 67.00 s | 59.88 | 66.67 ms |
| Forge, immediate repeat | 64.93 s | 59.71 | 233.33 ms |
| CrossOver 26.3, warm reference | 62.00 s | 57.11 | 33.33 ms |

The repeat showed the problem we’re working on. A single interval lasted nearly a quarter of a second. Route, foreground history and cache state were not fully matched across runtimes. **These observations do not establish a performance win over CrossOver.** The display measurements are aggregated, so they cannot provide per-frame percentiles or 1% lows.

## Build the development app

This repository contains source code. You’ll need an Apple silicon Mac, a recent macOS SDK, Apple Command Line Tools and Python 3. The development app builds without any game or Wine files.

```sh
make test
build/forge displays
open build/Forge.app
```

[Build and playtest guide](BUILD.md) · [Privacy and local data](PRIVACY.md)

## How it fits together

- **Launcher** uses a separate Wine environment for each installation. Battle.net handles authentication, game verification and updates. The player presses Play.
- **Benchmark** checks the game process and foreground status, then reads Metal display summaries. It reports the longest interval, slowest roughly one-second window and available CPU, disk and GPU measurements.
- **Player app** packages one reviewed Wine runtime with Forge. The writable game library stays outside the app. Building this variant requires locally prepared dependencies.

The game, Battle.net installer, Apple evaluation tools, Wine binaries and account data are excluded. Use a licensed copy of the game and review the component providers’ terms before installing or packaging anything.

Forge is an independent project. It is unaffiliated with Blizzard Entertainment, Apple or CodeWeavers. Diablo IV and Battle.net are trademarks of their respective owners.
