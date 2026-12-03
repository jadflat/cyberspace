"""One-off: where do the scroll path's body pixels differ from a fresh full render?"""
import scrollcopy as S
from PIL import Image

page = S.entry
b = S.Bench(page, "down", 2 * S.C.LH, "glyph", "pil")
b.prep()
boxes = b.boxes()
dy = b.st["dy"]
print("dy", dy, "boxes", boxes, "mark0", b.st["mark0"], "mark", page.mark, "scroll", page.scroll,
      "top", getattr(page, "top", None))
b.scroll()
imgB = S.app.img.copy()
out2, scr2 = S.fresh_full()
imgR = S.app.img.copy()

pa, pb = imgB.load(), imgR.load()
pts = []
n = 0
minx, miny, maxx, maxy = 1 << 30, 1 << 30, -1, -1
for y in range(imgB.height):
    for x in range(imgB.width):
        if pa[x, y] != pb[x, y]:
            n += 1
            minx, miny = min(minx, x), min(miny, y)
            maxx, maxy = max(maxx, x), max(maxy, y)
            if len(pts) < 12:
                pts.append((x, y, pa[x, y], pb[x, y]))
print(f"{n} px differ, bbox=({minx},{miny})-({maxx},{maxy})")
for p in pts:
    print("   x=%d y=%d scroll=%s reference=%s" % (p[0], p[1], p[2], p[3]))
rows = {}
for y in range(imgB.height):
    c = sum(1 for x in range(imgB.width) if pa[x, y] != pb[x, y])
    if c:
        rows[y] = c
print("rows:", rows)

rowsv, scroll = S.entry_rows(page)
for y, h, r in rowsv:
    txt = repr(r[3])[:70] if len(r) > 3 and isinstance(r[3], str) else r[3]
    print(f"   row y={y:4d} h={h:3d} kind={r[2]} {txt}")

d = imgR.copy()
dd = d.load()
for y in range(imgB.height):
    for x in range(imgB.width):
        if pa[x, y] != pb[x, y]:
            dd[x, y] = (255, 0, 0)
d.save("debug_entry_diff.png")
