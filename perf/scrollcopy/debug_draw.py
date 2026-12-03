"""Does the strip draw itself change pixels outside its boxes?"""
import scrollcopy as S

page = S.entry
b = S.Bench(page, "down", 2 * S.C.LH, "glyph", "pil")
b.prep()
boxes = b.boxes()
dy = b.st["dy"]
print("dy", dy, "boxes", boxes, "scroll", page.scroll)

shift_only = S.app.img.copy()
S.shift_img(S.app.img, dy)
after_shift = S.app.img.copy()

# the same draw scroll_frame does, in pieces
fboxes = [S.frame_box(x) for x in boxes]
d = S.ClipDraw(S.app.img, mask=None)
d.off, d.clip, d.boxes = (S.X0, S.Y0), (S.X0, S.Y0, S.X0 + S.BW, S.Y0 + S.BH), fboxes
for x0, y0, x1, y1 in boxes:
    d.rectangle((x0, y0, x1 - 1, y1 - 1), fill=S.C.BG)
S.U.body(page, d)
after_draw = S.app.img.copy()

out2, scr2 = S.fresh_full()
ref = S.app.img.copy()

def diff(a, b, y0=0, y1=S.C.H):
    pa, pb = a.load(), b.load()
    pts = [(x, y) for y in range(y0, y1) for x in range(S.C.W) if pa[x, y] != pb[x, y]]
    return pts

d1 = diff(after_shift, ref)
print("after shift vs reference:", len(d1), "px", sorted(set(y for x, y in d1))[:5], "...",
      sorted(set(x for x, y in d1))[:6])
d2 = diff(after_draw, ref)
print("after draw   vs reference:", len(d2), "px", sorted(set(y for x, y in d2))[:5], "...",
      sorted(set(x for x, y in d2))[:6])
d3 = diff(after_draw, after_shift)
print("draw changed:", len(d3), "px, outside the boxes:",
      [p for p in d3 if not any(x0 <= p[0] < x1 and y0 <= p[1] < y1 for x0, y0, x1, y1 in boxes)][:10])

# which text ops were not skipped?
print("ops drawn by the strip:", len(d.ops))
for k, box in d.ops:
    if k[0] == "t" and not any(x0 <= box[0] < x1 and y0 <= box[1] < y1 for x0, y0, x1, y1 in boxes):
        print("   outside-op:", box, repr(k[3])[:40])
