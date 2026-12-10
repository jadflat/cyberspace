#!/bin/bash
# Build czfast.c into a Windows DLL with Zig. Run from the native/ folder
# (or anywhere: this script cds to its own directory).
set -e
cd "$(dirname "$0")"

ZIG="${ZIG:-zig}"        # zig on PATH, or set ZIG

echo "+ $ZIG cc -target x86_64-windows-gnu -O2 -shared -o czfast.dll czfast.c"
if "$ZIG" cc -target x86_64-windows-gnu -O2 -shared -o czfast.dll czfast.c; then
  echo "OK: built czfast.dll with target x86_64-windows-gnu"
else
  echo "x86_64-windows-gnu failed; retrying with x86_64-windows"
  echo "+ $ZIG cc -target x86_64-windows -O2 -shared -o czfast.dll czfast.c"
  "$ZIG" cc -target x86_64-windows -O2 -shared -o czfast.dll czfast.c
  echo "OK: built czfast.dll with target x86_64-windows"
fi
