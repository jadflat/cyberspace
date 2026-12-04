"""czguest — a tiny czmulti-aware app for trying two-app mode.

Started by the broker (or by hand with CZ_SCREEN=panel|hdmi), it draws on one screen and
takes its keys from the broker.  It is a test guest for the Apps launcher; ZeroJ will
follow the same pattern.  Esc twice (or q) quits.  Without a broker it says so and waits.
"""
import os, sys, time

APP = "/home/pi/czapps/cyberspace"
sys.path.insert(0, APP)
import display as D
import czmulti as M
from PIL import Image, ImageDraw, ImageFont

SCREEN = os.environ.get("CZ_SCREEN", "panel")
NAME = os.environ.get("CZ_GUEST_NAME", "Guest")


def font(px, bold=False):
    n = "DejaVuSansMono-Bold.ttf" if bold else "DejaVuSansMono.ttf"
    for p in ("/usr/share/fonts/truetype/dejavu/" + n, n):
        try:
            return ImageFont.truetype(p, px)
        except OSError:
            pass
    return ImageFont.load_default()


out = D.hdmi()[0] if SCREEN == "hdmi" else D.panel()
W, H = out.w, out.h
BP = min(30, max(14, H // 6))
SP = min(20, max(11, H // 12))
big, small = font(BP, True), font(SP)
client = M.connect(NAME, want=SCREEN if SCREEN in M.SCREENS else None)
last, esc, shown = "-", 0.0, {}


def draw():
    im = Image.new("RGB", (W, H), (12, 6, 0))
    d = ImageDraw.Draw(im)
    focus = bool(client and client.focused)
    d.text((12, 8), ("\u25c9 " if focus else "\u25cb ") + NAME, font=big,
           fill=(77, 255, 136) if focus else (140, 100, 50))
    y = 8 + BP + 8
    d.text((12, y), "Screen: " + SCREEN, font=small, fill=(255, 176, 0))
    d.text((12, y + SP + 6), "Last key: " + last, font=small, fill=(200, 160, 90))
    if client is None:
        d.text((12, y + 2 * (SP + 6)), "Start czmultid to use this app", font=small,
               fill=(200, 80, 70))
    d.text((12, H - SP - 10), "Esc twice or q to quit", font=small, fill=(120, 90, 50))
    out.put(0, 0, im)
    if hasattr(out, "present"):
        out.present((0, 0, W, H))


draw()
while True:
    if client is not None:
        for k in client.poll():
            last, now = k, time.time()
            if k in ("esc", "q"):
                if k == "esc" and now - esc > 1.2:
                    esc = now
                else:
                    out.close()
                    client.close()
                    sys.exit(0)
            else:
                esc = 0.0
            draw()
        f = bool(client.focused)
        if shown.get("focus") != f:
            shown["focus"] = f
            draw()
    time.sleep(.03)
