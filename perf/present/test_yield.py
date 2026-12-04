"""PC test for Screens.yield_screen/reclaim_screen (two-app screen handover)."""
import os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import cs as C
import ui as U
import display as D

T = tempfile.mkdtemp(); C.UI = os.path.join(T, "ui.json"); C.OLD_UI = os.path.join(T, "o.json")
C.PREF["hdmi"] = "on"


class Out:
    def __init__(self, w, h):
        self.w, self.h, self.closed = w, h, False

    def put(self, x, y, im):
        pass

    def close(self):
        self.closed = True


D.plugged = lambda: True
D.hdmi = lambda: (Out(1280, 720), False)

sc = U.Screens(Out(320, 170), panel_factory=lambda: Out(320, 170))
assert len(sc.all()) == 1 and sc.primary().w == 320
assert not sc.yield_screen("panel"), "must not yield the only screen"
sc.big = D.Screen(Out(1280, 720))
assert [s.w for s in sc.all()] == [1280, 320]
assert sc.primary().w == 1280
print("PASS setup")

assert sc.yield_screen("panel") and sc.panel is None and sc.yielded == "panel"
assert [s.w for s in sc.all()] == [1280] and sc.primary().w == 1280
assert not sc.yield_screen("panel"), "already yielded"
assert sc.reclaim_screen("panel") and sc.panel is not None and sc.yielded is None
assert [s.w for s in sc.all()] == [1280, 320]
print("PASS panel handover")

assert sc.yield_screen("hdmi") and sc.big is None and sc.yielded == "hdmi"
assert [s.w for s in sc.all()] == [320] and sc.primary().w == 320
assert not sc.yield_screen("hdmi"), "already yielded"
assert sc.reclaim_screen("hdmi") and sc.big is not None and sc.yielded is None
assert [s.w for s in sc.all()] == [1280, 320]
print("PASS hdmi handover")

sc.yield_screen("hdmi")
assert sc.sync(1e12) is False, "sync must not steal a yielded HDMI screen"
assert sc.reclaim_screen("hdmi", now=1e12) and sc.big is not None
print("PASS sync respects a yield")

sc.close()
assert sc.panel is None and sc.big is None
print("ALL PASS")
