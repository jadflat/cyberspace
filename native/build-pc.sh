#!/bin/bash
# Build czfast.c into a Windows DLL with Zig. Run from the native/ folder
# (or anywhere: this script cds to its own directory).
set -e
cd "$(dirname "$0")"

ZIG="/c/Users/djcli/AppData/Local/Microsoft/WinGet/Packages/zig.zig_Microsoft.Winget.Source_8wekyb3d8bbwe/zig-x86_64-windows-0.17.0/zig.exe"

echo "+ $ZIG cc -target x86_64-windows-gnu -O2 -shared -o czfast.dll czfast.c"
if "$ZIG" cc -target x86_64-windows-gnu -O2 -shared -o czfast.dll czfast.c; then
  echo "OK: built czfast.dll with target x86_64-windows-gnu"
else
  echo "x86_64-windows-gnu failed; retrying with x86_64-windows"
  echo "+ $ZIG cc -target x86_64-windows -O2 -shared -o czfast.dll czfast.c"
  "$ZIG" cc -target x86_64-windows -O2 -shared -o czfast.dll czfast.c
  echo "OK: built czfast.dll with target x86_64-windows"
fi
