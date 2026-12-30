# Privacy and local data

Forge launches the official Battle.net client. Enter your credentials and any verification codes there. The launcher does not ask for your password, capture the login window or handle payment details. Battle.net, Diablo IV, Wine and macOS have their own network and diagnostic behaviour.

## Where data lives

The development app keeps runtime files and Windows environments under the ignored `.local` directory, including `.local/prefixes/`. The packaged app keeps its library outside the signed bundle. A user-selected folder is remembered in the app's preferences. The default is the local Forge library for development packages or `~/Library/Application Support/Forge` elsewhere.

Treat the whole library as private. It may contain account sessions, settings, game data and logs. Wine prefixes separate Windows state but do not restrict access to other readable files on the Mac. Only launch software you trust.

## What Forge observes

- Game detection checks window owner IDs, executable names and the matching process's loader path. It does not record screen pixels, audio, keyboard input or process arguments.
- A timed measurement checks the selected PID, foreground activity, elapsed CPU time, memory footprint and disk reads. It reads process-scoped Metal statistics and keeps the pass in memory.
- The optional **Memory pressure** checkbox adds host-wide pressure and swap counters. These include activity from other apps. Leave it off for a baseline.
- The optional startup check reads the first 256 KiB of the selected installation's game log and displays a startup stage. It does not include raw log text in a benchmark report.
- **Copy report** puts the summary on the system clipboard. Forge does not upload it. Review anything you choose to share.

The developer tools include separate, opt-in readers for game settings, update status and display events. Keep their inputs and diagnostics local. The offline test suites use synthetic inputs.

## Reporting issues

Use the app version, runtime family, resolution, general scene and numeric measurements. Omit names, account identifiers, chat, device serial numbers, receipts, paths, process IDs and raw traces. Never attach an entire Wine environment, login screen or account file. Review screenshots and image metadata before sharing.
