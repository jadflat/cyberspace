"""Panel visual check: alternate full-screen colours so the panel is obviously updating.

    CZ_PANEL_ASYNC=0 python3 -B blink.py   # should blink red/green/blue
    CZ_PANEL_ASYNC=1 python3 -B blink.py   # same, through the snapshot worker
Run with the app stopped; the CRTC is restored on exit.
"""
import os, struct, sys, time

APP = "/home/pi/czapps/cyberspace"
sys.path.insert(0, APP)
import display as D

p = D.PanelDrm()
try:
    for i in range(12):
        color = (0xF800, 0x07E0, 0x001F)[i % 3]       # red, green, blue (RGB565 LE)
        row = struct.pack("<H", color) * p.w
        for y in range(p.h):
            o = y * p.stride
            p.mm[o:o + p.w * 2] = row
        t0 = time.monotonic()
        p.present((0, 0, p.w, p.h))
        print("%-6s frame %2d %5.1f ms" % (os.environ.get("CZ_PANEL_ASYNC", "0"), i,
                                           (time.monotonic() - t0) * 1000), flush=True)
        time.sleep(.35)
    if p.jobs is not None:
        p.jobs.flush()
finally:
    p.close()
print("done")
