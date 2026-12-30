# Build the Wine runtime locally

[Build the Mac app first](BUILD.md) · [Build script and SHA-256 pins](engine/build_release.py) · [Local data](PRIVACY.md)

This is an optional, advanced build. The app and offline tests work without it. The playable configuration used Wine 11.0 from the public CodeWeavers source archive, MinGW-w64 GCC 16.2 for Windows modules, Apple Clang for macOS and D3DMetal from Apple’s evaluation environment. A separate scripted rebuild passed 64-bit and 32-bit Windows startup, D3D12 queries and a 1440p presentation fixture. Gameplay was verified on the original build. Fresh builds still need a player check.

## Inputs

Use Apple silicon, Rosetta, Apple Command Line Tools, Python 3.12 or newer, GNU Bison 3.8.2 and a Rust toolchain with `rust-lld` and `llvm-ar`. The tested Mac used macOS 27, SDK 27.2 and Apple Clang 21. Keep spaces and shell metacharacters out of the checkout path. Supply GMP and Zstandard libraries plus GnuTLS and FreeType headers under `/opt/homebrew/opt`.

Review the publishers’ terms and obtain the following inputs yourself. Keep all downloads under the ignored `.local/` directory. The [builder](engine/build_release.py) reads local files and checks seven pinned archives. It does not fetch them. If a pinned version is unavailable, stop at the development app until that dependency has been reviewed.

| Path relative to `.local/` | Publisher and version |
|---|---|
| `downloads/crossover-sources-26.3.0.tar.gz` | [CodeWeavers public source](https://www.codeweavers.com/crossover/source) 26.3.0, Wine subtree only |
| `downloads/Libraries-4.7.3.tar.gz` | [WineCX-GPTK 4.7.3](https://github.com/dappermint/winecx-gptk/releases/tag/runtime-v4.7.3), save `Libraries.tar.gz` under the versioned name for support libraries and Gecko |
| `downloads/wine-mono-10.4.1-x86.tar.xz` | [Wine Mono 10.4.1](https://dl.winehq.org/wine/wine-mono/10.4.1/wine-mono-10.4.1-x86.tar.xz) |
| `research/min-gcc/downloads/mingw-w64.tar.gz` | [MinGW-w64](https://formulae.brew.sh/formula/mingw-w64) 14.0.0 revision 3 |
| `research/min-gcc/downloads/isl.tar.gz` | [isl](https://formulae.brew.sh/formula/isl) 0.28.1 |
| `research/min-gcc/downloads/mpfr.tar.gz` | [MPFR](https://formulae.brew.sh/formula/mpfr) 4.2.2 |
| `research/min-gcc/downloads/libmpc.tar.gz` | [libmpc](https://formulae.brew.sh/formula/libmpc) 1.4.1 |

For the last four entries use the `arm64_golden_gate` Homebrew bottles. Match the exact versions and hashes in `PACKAGES`. Newer revisions can differ. Mount the [Apple evaluation environment for Windows games](https://developer.apple.com/games/game-porting-toolkit/) 4.0 beta 4 separately. Keep the original signatures, notices and directory structure. The build checks the overlay contents and Apple signatures. Never replace a mismatch with a bypass.

## Check inputs, then build

Run from the checkout root. The example assumes Bison is installed with Homebrew. Substitute the absolute path to a trusted Bison 3.8.2 executable if needed. The name `cxgcc` selects a known profile in a fresh checkout. If the name is taken, preserve the existing runtime and use a different name and fresh prefix for the new build.

```sh
kit="/Volumes/Evaluation environment for Windows games 4.0 beta 4"
bison="$(brew --prefix bison)/bin/bison"
name=cxgcc
python3 -m engine.build_release --name "$name" --kit "$kit" --bison "$bison"
```

Wait for the seven-archive verification and dry-run message. Only then compile in the same shell.

```sh
python3 -m engine.build_release --name "$name" --kit "$kit" --bison "$bison" --build --jobs 6
```

The private build log is under `.local/builds/$name/build.log`. On failure, retain it locally for diagnosis and choose a new name for a clean retry. Avoid benchmarking during compilation.

## Check the new loader

These commands execute standalone fixtures and create fresh prefixes. Close games and clients first. Use a logged-in desktop. The printed path is the file to select in Forge.

```sh
make probe present
wine="$PWD/.local/winecx-local-$name/Libraries/Wine/lib/wine/x86_64-unix/wine"
printf '%s\n' "$wine"
"$wine" --version
build/forge smoke --runtime "$wine" --prefix "$name-x64" --run
build/forge smoke32 --runtime "$wine" --prefix "$name-x86" --run
build/forge probe --runtime "$wine" --prefix "$name-gpu" --metal3 --no-nvapi --apple-library --run
python3 tests/metal/present.py --runtime "$wine" --prefix "$name-frames" \
  --writecopy --no-nvapi --metal3 --apple-library --surface-1440p \
  --present-mode worker-fiber --query-memory
```

Stop on any failure. These checks exercise Windows startup, D3D12 and frame presentation. Once they pass, return to [step 3 of the setup guide](BUILD.md) for Battle.net. Use the development app for new builds. Packaging requires an exact reviewed inventory.
