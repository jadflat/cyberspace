"""Is the same Entry row rendered identically at two scroll positions?"""
import scrollcopy as S

page = S.entry
S.use("glyph")
S.app.stack, S.app.views, S.app.view = [page], [S.feed], 0


def render(scroll, mark=None):
    page.scroll = scroll
    if mark is not None:
        page.mark = mark
    S.app.last = S.time.time()
    S.app.draw()
    return S.app.img.copy()


a = render(0)
b = render(52)
rows, sc = S.entry_rows(page)
print("rows at scroll=52:")
for y, h, r in rows[:8]:
    print("   ", y, h, r)

# the row that sits at y=526 with scroll 0 and at y=474 with scroll 52
ra = a.crop((0, 526, S.C.W, 552))
rb = b.crop((0, 474, S.C.W, 500))
print("header at 526 (scroll 0) == header at 474 (scroll 52):", ra.tobytes() == rb.tobytes())
if ra.tobytes() != rb.tobytes():
    pa, pb = ra.load(), rb.load()
    n = sum(1 for y in range(26) for x in range(S.C.W) if pa[x, y] != pb[x, y])
    print("   differ:", n, "px;  samples:",
          [(x, y, pa[x, y], pb[x, y]) for y in range(26) for x in range(S.C.W)
           if pa[x, y] != pb[x, y]][:5])

# and the whole body: shift render(0) up by 52 and compare with render(52)
sh = a.copy()
S.shift_img(sh, -52)
pb = b.load()
ps = sh.load()
n = sum(1 for y in range(500) for x in range(S.C.W) if ps[x, y] != pb[x, y])
print("shift(render 0) vs render 52 over y<500:", n, "px differ")
rows2 = {}
for y in range(500):
    c = sum(1 for x in range(S.C.W) if ps[x, y] != pb[x, y])
    if c:
        rows2[y] = c
print("   rows:", rows2)
