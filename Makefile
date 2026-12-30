SWIFT = swiftc -module-cache-path .build/swift-cache
ENGINE = engine/Runtime.swift engine/AppleGraphics.swift engine/GameCopy.swift engine/EmbeddedRuntime.swift
MONITOR = app/PassMonitor.swift app/MemoryCounters.swift
APP = $(ENGINE) engine/GameStartup.swift engine/PreparedLaunch.swift app/Workbench.swift app/PlayerPanel.swift app/Measurement.swift $(MONITOR) app/ForgeApp.swift
.PHONY: all help test test-analysis probe present metal package events
all: build/forge build/Forge.app/Contents/MacOS/Forge

help:
	@printf '%s\n' 'make test-analysis  Run offline Python analysis tests with synthetic data' \
		'make all            Build the development app and CLI on macOS' \
		'make test           Build and run all offline checks on macOS' \
		'make probe present  Build optional Windows graphics fixtures with Clang and Rust' \
		'Read BUILD.md in the public snapshot for setup. No game is needed for these commands.'

test-analysis:
	python3 -B -m unittest discover -s tests/performance
	python3 -B -m unittest discover -s tests/metal

build:
	mkdir -p build

build/forge: $(ENGINE) app/main.swift | build
	$(SWIFT) $^ -o $@

build/fixture: tests/launcher/fixture.c | build
	clang -Wall -Werror $< -o $@

probe: build/forge-d3d12.exe
build/forge-d3d12.exe: graphics/device.c graphics/build-probe.sh | build
	sh graphics/build-probe.sh

present: build/forge-present.exe
build/forge-present.exe: graphics/present.c graphics/build-present.sh | build
	sh graphics/build-present.sh

events: build/forge-events.exe
build/forge-events.exe: tests/performance/event_roundtrip.c tests/performance/build-events.sh | build
	sh tests/performance/build-events.sh

metal: build/metal-probe
build/metal-probe: tests/metal/Probe.swift | build
	$(SWIFT) $< -o $@

build/measurement-checks: tests/metal/MeasurementChecks.swift app/Measurement.swift $(MONITOR) | build
	$(SWIFT) -parse-as-library $^ -o $@

build/game-startup-checks: tests/launcher/GameStartupChecks.swift engine/GameStartup.swift | build
	$(SWIFT) -parse-as-library $^ -o $@

build/profile-checks: tests/launcher/ProfileChecks.swift engine/PreparedLaunch.swift $(ENGINE) | build
	$(SWIFT) -parse-as-library $^ -o $@

build/package-checks: tests/launcher/PackageChecks.swift $(ENGINE) | build
	$(SWIFT) -parse-as-library $^ -o $@

build/check-embedded: tests/launcher/CheckEmbedded.swift $(ENGINE) app/Measurement.swift $(MONITOR) | build
	$(SWIFT) -parse-as-library $^ -o $@

build/player-trial: tests/launcher/PlayerTrial.swift $(ENGINE) | build
	$(SWIFT) -parse-as-library $^ -o $@

build/check-msync: tests/launcher/check_msync.c | build
	clang -Wall -Wextra -Werror $< -o $@

test: all build/fixture build/measurement-checks build/game-startup-checks build/profile-checks build/package-checks
	build/measurement-checks
	build/game-startup-checks
	build/profile-checks
	build/package-checks
	python3 -B -m unittest discover -s tests/launcher -v
	$(MAKE) test-analysis

build/Forge.app/Contents/MacOS/Forge: $(APP) app/Info.plist | build
	mkdir -p build/Forge.app/Contents/MacOS
	cp app/Info.plist build/Forge.app/Contents/
	$(SWIFT) -parse-as-library $(filter %.swift,$^) -o $@
	codesign --force --sign - build/Forge.app

build/forge-player: $(APP) | build
	$(SWIFT) -O -parse-as-library -D FORGE_PACKAGE $^ -o $@

build/Forge.icns: app/Icon.swift | build
	$(SWIFT) $< -o build/forge-icon
	build/forge-icon build/Forge.iconset
	iconutil -c icns -o $@ build/Forge.iconset

package: build/forge-player build/Forge.icns probe present
	python3 -m engine.package_app

build/metal-bridge: tests/metal/Bridge.swift app/Measurement.swift $(MONITOR) | build
	$(SWIFT) -parse-as-library $^ -o $@

build/window-sampler: tests/metal/WindowSampler.swift $(ENGINE) engine/PreparedLaunch.swift $(MONITOR) | build
	$(SWIFT) -parse-as-library $^ -o $@
