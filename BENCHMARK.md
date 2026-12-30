# Measure frame delivery

[Overview](README.md) · [Setup](BUILD.md) · [Report safely](PRIVACY.md)

## Run a repeatable pass

1. Record the game build, runtime, scene, warm-up time, graphics preset, scaling, frame cap, display refresh rate and audio output. Keep both desktops independent. Start at 2560 × 1440, 100% render scale and a foreground cap of 60 FPS if available. Confirm the settings in game. The drawable size alone cannot establish internal resolution.
2. In **Benchmark**, select the scene and click **Find game**. Confirm the runtime. A blank PID gives observation notes only. If the game cannot be identified, skip the comparison. Live summaries use `metalperftrace` and `/usr/bin/python3` on the Mac.
3. Leave **Memory pressure** off for a baseline. For a separate diagnostic, enable it with a recognised game. It adds system pressure and swap activity during the pass. A warning or a large amount of previously allocated swap cannot establish the cause of a hitch.
4. Click **Start pass**, return to the game during the five-second countdown and follow the same route for 70 seconds. Keep the game in front. Copy the summary before the next pass. Review it before sharing.
5. Require 60 usable seconds, consistent focus and the same measurement method. Discard incomplete passes. Keep cold starts, warm town runs, combat and app switching separate. Alternate the order and collect at least three warm runs per scene and runtime. Record visible stutters, sound, graphics errors and crashes.

The regular development panel uses aggregated Metal windows. It can show the longest display interval and slow windows. It cannot reconstruct per-frame percentiles. The optional [individual interval reader](performance/display_trial.py) requires a separately prepared instrumented launch of the reviewed player. The public app build alone cannot reproduce that capture.

## What we measured

Two foreground town samples used the same locally packaged Wine 11.0 GCC build with Metal 3, a 2560 × 1440 drawable and a 60 Hz display. The other desktop stayed connected. Each row covers one continuous series of individual display intervals.

| Wine setting | Seconds | Intervals | FPS | 1% low | Longest interval | Intervals ≥ 50 ms |
|---|---:|---:|---:|---:|---:|---:|
| Default | 64.25 | 3,843 | 59.81 | 45.88 | 83.33 ms | 2 |
| MSync trial | 64.83 | 3,875 | 59.77 | 43.33 | 66.67 ms | 3 |

For 1% low, take the slowest 1% of intervals, rounding the count up, and divide 1,000 by their mean duration in milliseconds. At 60 Hz one refresh takes about 16.67 ms. Averages alone miss rare delays.

Warm-up and movement differed between passes. MSync shortened the worst interval in this pair, yet the 1% low and count of long intervals went the other way. The default remains unchanged.

An earlier warm CrossOver 26.3 reference averaged 57.11 FPS over 62 seconds with a 33.33 ms maximum. An earlier Forge repeat reached a 233.33 ms maximum. Those runs used aggregated reports with uncertain focus and unmatched routes. **We have no controlled evidence that Forge beats CrossOver or that every stutter is resolved.**

For a useful issue report, include the build, settings, scene, measured duration, focus quality, FPS, longest interval and a brief description of what you saw or heard. Keep account information and raw traces private.
