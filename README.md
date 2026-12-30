<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="assets/forge.png">
  <img src="assets/forge.gif" width="100%" alt="Forge — a hammer strikes a glowing anvil. Diablo IV on Apple silicon.">
</picture>

# Forge

**An experimental Mac launcher for the Windows Battle.net edition of Diablo IV.** Forge pairs a native SwiftUI app with a locally built Wine runtime. It opens the official client and measures how evenly frames reach the display.

**Forge is free of charge.** That includes the launcher, updates, benchmarks and every tool we build for Forge. You need your own copy of Diablo IV. You can run Forge without buying CrossOver.

[Build the app](BUILD.md) · [Prepare Wine](RUNTIME.md) · [Measure a run](BENCHMARK.md) · [For coding agents](AGENTS.md) · [Privacy](PRIVACY.md)

## Can I play it?

Diablo IV reached town and combat on an Apple silicon Mac. The player heard working audio and switched away from the game and back. We’re targeting **2560 × 1440 at 60 FPS** on one 5K monitor while the other stays available for desktop use. We still see occasional stutters.

**This is a source release.** There’s no ready-to-play download. We verified that a clean checkout builds the development app. A separate Wine rebuild passed Windows startup and graphics checks. Gameplay was verified on the original local build. A fresh install through to gameplay on another Mac remains unverified.

To try it on another Apple silicon Mac, first [check the required runtime versions](RUNTIME.md), including Apple’s evaluation environment 4.0 beta 4. Follow the [setup guide](BUILD.md) to build Forge, compile Wine locally and install the Windows Battle.net client. To explore the launcher alone, follow the quick start below. You can skip Wine and the game.

## Try it from a fresh checkout

On an Apple silicon Mac with Apple Command Line Tools, a recent macOS SDK and Python 3.12 or newer, clone this repository using **Code → HTTPS**. In Terminal, enter the checkout and run the following commands.

```sh
make test
build/forge --help
open build/Forge.app
```

Expect a window labelled **Development**. A fresh checkout opens on **Benchmark**. Choose **Launcher** to see the setup controls. An empty profile list is normal before you prepare a runtime. The [build guide](BUILD.md) explains each step and how to recover from common errors.

**Only interested in the analysis?** Run `make test-analysis` with Python 3 and Make. It runs synthetic tests without Swift, a GPU capture or a game install.

## How smooth is it?

One measured town pass averaged **59.81 FPS** over 64.25 seconds. Its longest display interval was **83.33 ms**, about five refresh periods on a 60 Hz display. An average near 60 can hide an obvious hitch. [See the measurements and comparison method](BENCHMARK.md) before comparing runtimes. A performance win over CrossOver remains unproven.

## Working with a coding agent

Give the agent this repository and the following prompt.

> Read the root agent guide and build guide. Check the working tree, run the offline checks supported by this machine and explain what passed and what you skipped. Leave the game, accounts and installed runtimes alone.

Review [what to leave out of a bug report](PRIVACY.md) before sharing results.

Forge is independent of Blizzard Entertainment, Apple and CodeWeavers. Diablo IV and Battle.net are trademarks of their respective owners. This snapshot has no project-wide license file. Third-party components have their own terms.
