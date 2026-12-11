"""Render the README and store pictures from invented demo data: python tools/shots.py [out]

No account and no network: the API is replaced by a small demo site (made-up users and
posts), so every picture is reproducible. Writes PNGs for the 320x170 panel and the
HDMI layout, and animated GIFs of a few walks through the app.
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import cs as C
import more as M

T = tempfile.mkdtemp(prefix="cz-shots-")
C.CONF, C.UI = os.path.join(T, "c.json"), os.path.join(T, "ui.json")
C.OLD_CONF, C.OLD_UI = os.path.join(T, "c-old.json"), os.path.join(T, "ui-old.json")
C.DRAFT = os.path.join(T, "drafts.json")
C.CACHE = None
C.PICS = os.path.join(T, "pics")
C.READS = os.path.join(T, "reads.json")
import ui as U
from PIL import Image

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "screenshots")
os.makedirs(OUT, exist_ok=True)
import demo_site as DS
DS.install(C, M)


# ---- one run per screen ---------------------------------------------------------------
def run(layout):
    size = (320, 170) if layout == "panel" else (1280, 720)
    tag = "" if layout == "panel" else "hdmi-"
    C.PREF.update(theme="VT320", size="Normal", size_hdmi="Normal", videoHd="off", menuPick="",
                  menu=list(C.MENU_DEFAULT), avatars="on", pics="on")
    U.setup(*size)
    C.set_theme("VT320")
    a = U.App(*size)

    def settle(n=6):
        for _ in range(n):
            a.tick(time.time())
            a.draw()
            time.sleep(.01)
            a.pump()

    def frame():
        im = a.draw().copy()
        return im, im

    def shot(name):
        settle()
        a.toast = ("", 0)
        frame()[0].save(os.path.join(OUT, tag + name + ".png"))

    def go(*ks, rec=None, hold=4):
        for k in ks:
            a.key(k)
            settle(3)
            if rec is not None:
                for _ in range(hold):
                    rec.append(frame()[0])
                    a.tick(time.time())
                    a.pump()

    sym = {v: k for k, v in C.SYM.items()}
    plain, shifted = {v: k for k, v in C.PLAIN.items()}, {v: k for k, v in C.SHIFT.items()}

    def ty(s, rec=None):
        for c in s:
            if c in sym:
                a.key(sym[c])
            elif c in shifted:
                a.key(shifted[c], True)
            elif c in plain:
                a.key(plain[c])
            else:
                a.key(c.lower(), c.isupper())
            if rec is not None:
                rec.append(frame()[0])

    def home():
        while a.stack:
            a.pop()
        a.side_focus, a.view, a.dirty = False, 0, True
        settle()

    def gif(name, rec, ms=110):
        pal = [f.convert("P", palette=Image.ADAPTIVE, colors=64) for f in rec]
        pal[0].save(os.path.join(OUT, tag + name + ".gif"), save_all=True, append_images=pal[1:],
                    duration=ms, loop=0, optimize=True, disposal=1)

    # log in, then the first-run side-menu pick
    ty("me@example.com"); go("enter"); ty("password"); go("enter")
    settle(10)
    shot("menupick")
    pick = []
    for _ in range(6):
        pick.append(frame()[0])
    for k in ("down", "down", "down", "down", "enter", "down", "down", "down", "down", "down", "enter"):
        go(k, rec=pick, hold=3)
    gif("menupick", pick)
    a.key("esc")                                 # keep the default eight for the rest
    settle(10)
    a.av.clear() if hasattr(a.av, "clear") else None
    settle(20)
    shot("feed")

    walk = []
    for _ in range(8):
        walk.append(frame()[0])
    go("down", "down", "up", "up", rec=walk)
    go("enter", rec=walk, hold=10)
    settle(10)
    shot("entry")
    go("down", "down", "down", "down", "down", "down", rec=walk, hold=3)
    go("esc", rec=walk, hold=6)
    gif("browse", walk)

    a.view = 1; a.dirty = True; shot("topics")
    a.view = 2; a.dirty = True; shot("notices")
    a.view = 4; a.dirty = True; shot("more")
    a.view = 0; a.dirty = True; settle()
    go("n")
    ty("Restored a radio today. ")
    ty("It hums, it glows, it works.")
    shot("compose")
    home()
    M.menu_open(a, "chat"); settle(10)
    go("enter"); settle(10)
    shot("chat")
    home()

    themes = []
    for t in ("VT320", "VT220 Amber", "VT320 Green", "C64", "Matrix", "Light", "Bubblegum", "GRiD"):
        C.set_theme(t)
        a.restyle(); a.dirty = True
        settle(4)
        for _ in range(6):
            themes.append(frame()[0])
    gif("themes", themes, ms=150)
    C.set_theme("VT320")
    print(layout, "done")


run("panel")
run("hdmi")
print("pictures in", OUT)
