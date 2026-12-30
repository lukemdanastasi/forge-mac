SWIFT = swiftc -module-cache-path .build/swift-cache
ENGINE = engine/Runtime.swift engine/AppleGraphics.swift engine/GameCopy.swift engine/EmbeddedRuntime.swift
APP = $(ENGINE) engine/GameStartup.swift engine/PreparedLaunch.swift app/Workbench.swift app/PlayerPanel.swift app/Measurement.swift app/PassMonitor.swift app/ForgeApp.swift
.PHONY: all test probe present metal package
all: build/forge build/Forge.app/Contents/MacOS/Forge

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

metal: build/metal-probe
build/metal-probe: tests/metal/Probe.swift | build
	$(SWIFT) $< -o $@

build/measurement-checks: tests/metal/MeasurementChecks.swift app/Measurement.swift app/PassMonitor.swift | build
	$(SWIFT) -parse-as-library $^ -o $@

build/game-startup-checks: tests/launcher/GameStartupChecks.swift engine/GameStartup.swift | build
	$(SWIFT) -parse-as-library $^ -o $@

build/profile-checks: tests/launcher/ProfileChecks.swift engine/PreparedLaunch.swift $(ENGINE) | build
	$(SWIFT) -parse-as-library $^ -o $@

build/package-checks: tests/launcher/PackageChecks.swift $(ENGINE) | build
	$(SWIFT) -parse-as-library $^ -o $@

build/check-embedded: tests/launcher/CheckEmbedded.swift $(ENGINE) | build
	$(SWIFT) -parse-as-library $^ -o $@

test: all build/fixture build/measurement-checks build/game-startup-checks build/profile-checks build/package-checks
	build/measurement-checks
	build/game-startup-checks
	build/profile-checks
	build/package-checks
	python3 -m unittest discover -s tests/launcher -v
	python3 -m unittest discover -s tests/performance -v
	python3 -m unittest discover -s tests/metal -v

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

build/metal-bridge: tests/metal/Bridge.swift app/Measurement.swift app/PassMonitor.swift | build
	$(SWIFT) -parse-as-library $^ -o $@
