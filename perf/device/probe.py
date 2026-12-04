"""Hold the panel on one solid colour until killed: a visual yes/no for the async sender.

    CZ_PANEL_ASYNC=1 python3 -B probe.py magenta
Stop with SIGTERM (or Ctrl+C); the launcher CRTC is restored.
"""
import os, signal, struct, sys, time

APP = "/home/pi/czapps/cyberspace"
sys.path.insert(0, APP)
import display as D

COLORS = {"red": 0xF800, "green": 0x07E0, "blue": 0x001F, "magenta": 0xF81F, "white": 0xFFFF}
color = COLORS.get(sys.argv[1] if len(sys.argv) > 1 else "magenta", 0xF81F)
p = D.PanelDrm()


def stop(*_):
    p.close()
    sys.exit(0)


for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
    signal.signal(s, stop)

row = struct.pack("<H", color) * p.w
for y in range(p.h):
    o = y * p.stride
    p.mm[o:o + p.w * 2] = row
p.present((0, 0, p.w, p.h))
print("HOLDING", sys.argv[1] if len(sys.argv) > 1 else "magenta", "async=",
      os.environ.get("CZ_PANEL_ASYNC", "0"), flush=True)
while True:
    time.sleep(1)
