#!/bin/sh
# Use the COFF linker shipped with an existing Rust toolchain.
set -eu
lld="$(rustc --print sysroot)/lib/rustlib/$(rustc -vV | sed -n 's/^host: //p')/bin/rust-lld"
mkdir -p build
printf 'LIBRARY d3d12.dll\nEXPORTS\nD3D12CreateDevice\n' > build/d3d12.def
printf 'LIBRARY kernel32.dll\nEXPORTS\nGetStdHandle\nWriteFile\nExitProcess\n' > build/kernel32.def
for lib in d3d12 kernel32; do
    "$lld" -flavor link /lib /machine:x64 /def:build/$lib.def /out:build/$lib.lib
done
clang --target=x86_64-pc-windows-msvc -ffreestanding -O2 -Wall -Werror -c graphics/device.c -o build/device.obj
"$lld" -flavor link /machine:x64 /subsystem:console /entry:mainCRTStartup /nodefaultlib \
    /out:build/forge-d3d12.exe build/device.obj build/d3d12.lib build/kernel32.lib
