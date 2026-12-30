# Build and run Forge

[Overview](README.md) · [Wine recipe](RUNTIME.md) · [Benchmark guide](BENCHMARK.md) · [Privacy](PRIVACY.md)

## 1. Build the development app

Use an Apple silicon Mac with Apple Command Line Tools, Swift, Clang, the macOS SDK, Make and Python 3.12 or later. The tested host used macOS 27 and SDK 27.2. Other combinations need validation. For the optional runtime build, choose a checkout path without spaces.

Clone with the HTTPS URL from GitHub’s **Code** menu or unpack the source ZIP. In Terminal, change into the folder containing `Makefile`. No package manager install, game download or account is required for the offline checks.

```sh
make help
make test
build/forge --help
```

Expect Swift checks to print `passed` and each Python suite to finish with `OK`. The launcher tests create temporary mock installations and run a local test program. To build only, use `make all`. For the Python analysis tests alone, run `make test-analysis`.

From a logged-in desktop, run the following.

```sh
build/forge displays
open build/Forge.app
```

The CLI lists online displays. Keep the development app under `build/` so it can find [the Metal reader](performance/metal.py). A clean checkout starts on **Benchmark**. Switch to **Launcher** to inspect the controls. You can stop here if you only want to explore the app.

## 2. Prepare a runtime

Follow the [Wine build and checks](RUNTIME.md) before opening the client. Rosetta is needed to run the x86_64 components on Apple silicon. Use the actual Mach-O Wine loader. A shell wrapper or an app bundle will fail validation.

The rest of this guide assumes a new runtime named `cxgcc`. A prefix is a directory containing the Windows installation for one Wine build. Each new setup needs a fresh prefix. Keep a working prefix and its matching loader together.

## 3. Set up the official client

1. Obtain the [Windows Battle.net installer](https://download.battle.net/en-us/desktop). Choose the **Windows** download and check the filename is `Battle.net-Setup.exe`.
2. Choose **Launcher → Select Wine…**. Press **Command–Shift–G** in the file picker to enter the full loader path printed by the runtime guide. Choose **Set up Battle.net**, enter `battlenet-cxgcc-01` under **Prefix** and select the installer with **Select setup…**. Leave write-copy compatibility on.
3. Optionally choose **Copy installed game…** and select a complete, stopped `Diablo IV` folder on the same APFS volume. Forge clones selected content and the game’s install record. It skips account folders and the global client database. Otherwise install normally in Battle.net.
4. Click **Check plan**, review the paths and start setup. Keep the default Windows client location. The player handles prompts, terms and sign-in. If the client is blank after installation, let updates finish, quit normally and reopen with the settings below.
5. For copied content, use Battle.net’s Locate option on `C:\Games\Diablo IV` and let it verify the game. If a full download is unexpected, pause and check the folder. Quit Battle.net normally once updates finish.

## 4. Reopen and play

Restart the development app and choose **Launcher → Load profile → Wine 11.0 · GCC · 1440p test** if available. Otherwise choose the same Wine executable and prefix, select **Open Battle.net**, set the browser to **Software**, enable write-copy compatibility, skip optional NVIDIA interfaces, enable Metal 3 and select the verified Apple library path. Software rendering here affects the client browser only.

Click **Check plan** and review it before opening Battle.net. Sign in privately and press **Play** in the official client. Confirm resolution, audio and graphics in the game. When finished, exit Diablo IV, wait for updates and quit the client before changing configurations.

### Equivalent CLI plans

Run setup only once, using either the GUI or CLI. The following commands are previews. Adjust the installer location as needed. Append `--run` to the relevant command only when you want to execute it. Keep the same shell or set the variables again.

```sh
wine="$PWD/.local/winecx-local-cxgcc/Libraries/Wine/lib/wine/x86_64-unix/wine"
prefix=battlenet-cxgcc-01
build/forge setup --runtime "$wine" --prefix "$prefix" --writecopy \
  --installer "$HOME/Downloads/Battle.net-Setup.exe"
```

After the client is installed and closed, preview the repeatable launch.

```sh
build/forge launch --runtime "$wine" --prefix "$prefix" --writecopy \
  --client-software --no-nvapi --metal3 --apple-library
```

## Troubleshooting

| Symptom | Next step |
|---|---|
| Swift or SDK missing | Check `xcode-select -p`, `xcrun --find swiftc` and `xcrun --sdk macosx --show-sdk-version`. Use the Python checks while configuring the Mac. |
| No profile appears | Presets require the matching runtime directory, setup marker, installed launcher and validated libraries. Restart Forge after setup. Select custom paths manually. |
| Prefix exists or belongs to another build | Return to the original loader for that prefix or use a fresh name for setup. Never edit the marker or remove an existing installation as a shortcut. |
| Play returns to Update | Let the official client finish updates. Check the selected installation and use its repair tools if needed. A launcher exit alone says nothing about gameplay. |
| Package rejects a rebuilt runtime | Use `build/Forge.app`. The optional `make package` target requires an exact previously reviewed payload. A rebuild can differ in timestamps and hashes. Keep the checks intact. |

If an experiment fails, quit its client and reselect the previous loader and prefix. Review the [privacy checklist](PRIVACY.md) before reporting the failure.
