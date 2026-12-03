#!/bin/bash
# Build czscale.c into a Windows DLL with Zig (same flags as native/build-pc.sh).
# Run from the perf/upscale/ folder (or anywhere: this script cds to its own directory).
set -e
cd "$(dirname "$0")"

ZIG="/c/Users/djcli/AppData/Local/Microsoft/WinGet/Packages/zig.zig_Microsoft.Winget.Source_8wekyb3d8bbwe/zig-x86_64-windows-0.17.0/zig.exe"

echo "+ $ZIG cc -target x86_64-windows-gnu -O2 -shared -o czscale.dll czscale.c"
if "$ZIG" cc -target x86_64-windows-gnu -O2 -shared -o czscale.dll czscale.c; then
  echo "OK: built czscale.dll with target x86_64-windows-gnu"
else
  echo "x86_64-windows-gnu failed; retrying with x86_64-windows"
  echo "+ $ZIG cc -target x86_64-windows -O2 -shared -o czscale.dll czscale.c"
  "$ZIG" cc -target x86_64-windows -O2 -shared -o czscale.dll czscale.c
  echo "OK: built czscale.dll with target x86_64-windows"
fi
