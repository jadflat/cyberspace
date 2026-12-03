"""Where exactly do baseline and prototype frames/masks differ? (helper for bench.py)"""
import bench as B
import rowcache as RC
from PIL import Image, ImageChops

NAMES = ["feed sel=0", "feed sel=1", "entry scroll=0", "entry scroll=600", "feed Light"]
base = B.snapshots()
RC.patch()
RC.clear_caches(B.feed, B.e)
prot = B.snapshots()

for name, (bf, bm), (pf, pm) in zip(NAMES, base, prot):
    if bf != pf:
        a = Image.frombytes("RGB", (1280, 720), bf)
        b = Image.frombytes("RGB", (1280, 720), pf)
        d = ImageChops.difference(a, b)
        print(f"{name}: FRAME diff bbox {d.getbbox()}")
        # the body starts at (318, 84): show a few differing pixels in body coords
        n = 0
        for y in range(720):
            for x in range(1280):
                if a.getpixel((x, y)) != b.getpixel((x, y)):
                    print(f"    px body=({x-318},{y-84}) base={a.getpixel((x,y))} cache={b.getpixel((x,y))}")
                    n += 1
                    if n >= 8:
                        break
            if n >= 8:
                break
    if bm != pm:
        a = Image.frombytes("L", (1280, 720), bm)
        b = Image.frombytes("L", (1280, 720), pm)
        print(f"{name}: MASK diff bbox {ImageChops.difference(a, b).getbbox()}")
        n = 0
        for y in range(720):
            for x in range(1280):
                if a.getpixel((x, y)) != b.getpixel((x, y)):
                    print(f"    mask body=({x-318},{y-84}) base={a.getpixel((x,y))} cache={b.getpixel((x,y))}")
                    n += 1
                    if n >= 8:
                        break
            if n >= 8:
                break
    else:
        print(f"{name}: mask same")
