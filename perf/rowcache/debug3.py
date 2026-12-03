"""Inspect the built tiles and the exact pixels around the diffs."""
import bench as B
import rowcache as RC
from PIL import Image

# ---- baseline captures first (before the patch is applied)
B.set_feed()
B.a.last = 0.0
B.a.sigs.clear()
B.a.draw()
bm = Image.frombytes("L", (1280, 720), B.a.mask.tobytes())
print("baseline feed mask (1248,164..166):", [bm.getpixel((1248, y)) for y in (164, 165, 166)])

B.set_entry(0, 0)
B.a.last = 0.0
B.a.sigs.clear()
B.a.draw()
bf = Image.frombytes("RGB", (1280, 720), B.a.frame.tobytes())
print("baseline entry frame body(926,13):", bf.getpixel((318 + 926, 84 + 13)),
      " body(900,13):", bf.getpixel((318 + 900, 84 + 13)))
e = B.e
print("header row 0:", e.rows[0])
print("header text len:", len(e.rows[0][3]), "-> COLS", B.C.COLS,
      "width:", B.C.FB.getlength(e.rows[0][3][:B.C.COLS]), "-> ends at body x",
      5 + B.C.FB.getlength(e.rows[0][3][:B.C.COLS]))

# ---- now the prototype
RC.patch()
RC.clear_caches(B.feed, B.e)

B.set_feed()
B.a.last = 0.0
B.a.sigs.clear()
B.a.draw()
row = B.feed.rowof(B.feed.items[0])
img, msk = RC._tile(B.feed, (row, True), lambda: RC._list_tile(row, 3 * B.C.LH + 4, True))
print("tile", img.size, "msk[930,81]:", msk.getpixel((930, 81)),
      "msk[930,80]:", msk.getpixel((930, 80)), "msk[0,81]:", msk.getpixel((0, 81)))
pm = Image.frombytes("L", (1280, 720), B.a.mask.tobytes())
print("patched feed mask (1248,164..166):", [pm.getpixel((1248, y)) for y in (164, 165, 166)])
zeros = [x for x in range(B.C.W) if msk.getpixel((x, 81)) == 0]
print("tile line row zeros:", zeros[:20], "count", len(zeros))

B.set_entry(0, 0)
B.a.last = 0.0
B.a.sigs.clear()
B.a.draw()
pf = Image.frombytes("RGB", (1280, 720), B.a.frame.tobytes())
print("patched entry frame body(926,13):", pf.getpixel((318 + 926, 84 + 13)))
