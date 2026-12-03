#!/usr/bin/env python3
"""Refresh ./app, the snapshot of ../.. this bench imports.

The app folder is edited by other sessions while this bench runs, so the modules are
copied once and the bench works from the copy.  Run this again when you want numbers
against a newer tree; cs.py's trailing "import tiles" is commented out here so the bench
can choose between the glyph path and the tile path itself.
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, "..", ".."))
DST = os.path.join(HERE, "app")
FILES = ["cs.py", "ui.py", "display.py", "more.py", "rain.py", "intro.py", "tiles.py"]
LINE = "import tiles  # installs the List/Entry row-tile cache (same folder)"

for name in FILES:
    with open(os.path.join(SRC, name), encoding="utf-8") as f:
        s = f.read()
    if name == "cs.py":
        if LINE not in s:
            raise SystemExit(f"cs.py no longer has the tiles import - update {__file__}")
        s = s.replace(LINE, "# " + LINE +
                      "   (removed by perf/scrollcopy so the bench can choose the draw path)")
    with open(os.path.join(DST, name), "w", encoding="utf-8", newline="") as f:
        f.write(s)
    print(f"  app/{name}  {len(s):7d} bytes")
print("snapshot refreshed from", SRC)
