#!/bin/sh
set -eu
lld="$(rustc --print sysroot)/lib/rustlib/$(rustc -vV | sed -n 's/^host: //p')/bin/rust-lld"
mkdir -p build/present
cd build/present
printf 'LIBRARY d3d12.dll\nEXPORTS\nD3D12CreateDevice\n' > d3d12.def
printf 'LIBRARY dxgi.dll\nEXPORTS\nCreateDXGIFactory1\n' > dxgi.def
cat > kernel32.def <<'EOF'
LIBRARY kernel32.dll
EXPORTS
GetStdHandle
WriteFile
ExitProcess
CreateEventA
WaitForSingleObject
CloseHandle
GetEnvironmentVariableA
CreateThread
GetExitCodeThread
GetTickCount64
ConvertThreadToFiber
ConvertFiberToThread
CreateFiber
SwitchToFiber
DeleteFiber
EOF
printf 'LIBRARY user32.dll\nEXPORTS\nCreateWindowExA\nDestroyWindow\nPeekMessageA\nDispatchMessageA\nMsgWaitForMultipleObjectsEx\n' > user32.def
for lib in d3d12 dxgi kernel32 user32; do
    "$lld" -flavor link /lib /machine:x64 /def:$lib.def /out:$lib.lib
done
clang --target=x86_64-pc-windows-msvc -ffreestanding -O2 -Wall -Werror -c ../../graphics/present.c -o present.obj
"$lld" -flavor link /machine:x64 /subsystem:console /entry:mainCRTStartup /nodefaultlib \
    /out:../forge-present.exe present.obj d3d12.lib dxgi.lib kernel32.lib user32.lib
