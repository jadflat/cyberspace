"""PC test for the Apps page and launch_guest (two-app UI)."""
import os, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import cs as C, ui as U, more as M


class Multi:
    def __init__(self):
        self.app_list = None
        self.launched = []

    def apps(self):
        self.app_list = ["Guest", "ZeroJ"]

    def launch(self, name, screen=None):
        self.launched.append((name, screen))
        return True


class Screens:
    def __init__(self, ok=True):
        self.ok, self.yielded, self.reclaimed = ok, None, []

    def yield_screen(self, name):
        if not self.ok:
            return False
        self.yielded = name
        return True

    def reclaim_screen(self, name, now=None):
        self.reclaimed.append(name)
        return True


class App:
    def __init__(self, screens, multi):
        self.screens, self.multi, self.said, self.pushed, self.dirty = screens, multi, [], [], False

    def say(self, t):
        self.said.append(t)

    def push(self, p):
        self.pushed.append(p)


m, s = Multi(), Screens()
a = App(s, m)
pg = M.AppsPage(a)
assert pg.items == [("Loading...", None)]
pg.tick(0)
assert [x[0] for x in pg.items] == ["Guest", "ZeroJ"], pg.items
print("PASS apps list")

assert U.App.launch_guest(a, "Guest", "panel") is True
assert s.yielded == "panel" and m.launched == [("Guest", "panel")]
assert "Guest" in a.said[-1], a.said
print("PASS launch on panel")

u = App(Screens(False), Multi())
assert U.App.launch_guest(u, "Guest", "hdmi") is False
assert not u.multi.launched and "Cannot give" in u.said[-1]
print("PASS refusal")

n = App(s, None)
assert U.App.launch_guest(n, "Guest", "panel") is False and "off" in n.said[-1]
print("PASS no broker")
print("ALL PASS")
