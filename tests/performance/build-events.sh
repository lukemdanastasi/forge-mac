#!/bin/sh
set -eu
lld="$(rustc --print sysroot)/lib/rustlib/$(rustc -vV | sed -n 's/^host: //p')/bin/rust-lld"
mkdir -p build/events
cd build/events
cat > kernel32.def <<'EOF'
LIBRARY kernel32.dll
EXPORTS
CreateEventA
SetEvent
WaitForSingleObject
CreateThread
GetExitCodeThread
CloseHandle
QueryPerformanceCounter
QueryPerformanceFrequency
GetStdHandle
WriteFile
GetEnvironmentVariableA
ExitProcess
EOF
"$lld" -flavor link /lib /machine:x64 /def:kernel32.def /out:kernel32.lib
clang --target=x86_64-pc-windows-msvc -ffreestanding -O2 -Wall -Werror \
    -c ../../tests/performance/event_roundtrip.c -o events.obj
"$lld" -flavor link /machine:x64 /subsystem:console /entry:mainCRTStartup /nodefaultlib \
    /out:../forge-events.exe events.obj kernel32.lib
