"""Headless smoke test for ui.run(): two fake screens, one scripted key stream.

Run:  python perf/runloop/test_run.py      (from the cyberspace folder)
      python perf/runloop/test_run.py

No device, no network, no token: cs.CONF and cs.UI are redirected to a tempdir,
and with no config file Api.ref is None, so App shows the Login page and never
queues a network job. The real ui.py / cs.py / more.py / display.py are imported
from ../../ (this file only adds files under perf/runloop).

What is exercised, in order:
  1. first frames on the panel only (320x170),
  2. f2 (panel size) and f4 (HDMI size),
  3. the big screen added (1280x720),
  4. an idle-rain transition (app.last set backwards) plus a rain step,
  5. the big screen dropped,
  6. two Esc at the top level (Login.key -> quit_key) to end the loop.

The fake keys.poll() yields one scripted item per call and raises the custom
Stop if the script ever runs out; here the scripted Esc quits first, so Stop is
a safety net rather than the exit path.
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, "..", ".."))       # the cyberspace folder
sys.path.insert(0, APP)

TMP = tempfile.mkdtemp(prefix="cz-runloop-")
import cs
cs.CONF = os.path.join(TMP, "c.json")       # absent -> no token, no network
cs.OLD_CONF = os.path.join(TMP, "c-old.json")
cs.OLD_UI = os.path.join(TMP, "ui-old.json")
cs.UI = os.path.join(TMP, "ui.json")
import ui

cs.PREF.update(theme="VT320", size="Normal", size_hdmi="Normal", rain="on", hdmi="on")
cs.set_theme("VT320")
cs.set_size("Normal")


class Stop(Exception):
    """Raised by FakeKeys when its script is exhausted (loop safety net)."""


class Log:
    def __init__(self):
        self.shows, self.steps, self.rain_sets = [], 0, []


class FakeScreen:
    """The part of display.Screen that ui.show/run/opening actually touch."""
    def __init__(self, w, h, label, log):
        self.w, self.h, self.label, self.log = w, h, label, log
        self.old = None                       # run() assigns scr.old = None
        self.rain = False                     # run() compares it with PREF['rain']
        self.shows = []
        self.steps = 0

    def show(self, im, solid=None, box=None, mask=None, rain_ok=None):
        self.shows.append(dict(screen=self.label, size=(self.w, self.h),
                               im=im, solid=solid, box=box, mask=mask, rain_ok=rain_ok))
        self.log.shows.append(self.shows[-1])

    def set_rain(self, on):
        self.rain = bool(on)
        self.log.rain_sets.append((self.label, bool(on)))

    def step(self):
        self.steps += 1
        self.log.steps += 1


class FakeScreens:
    """The interface run() uses: panel, big, sync, all, primary, drop, next, why, said."""
    def __init__(self, panel, log, events):
        self.panel, self.big = panel, None
        self.next, self.why, self.said = 0, "", ""
        self.events, self.log = list(events), log
        self.syncs, self.adds, self.drops = 0, 0, 0

    def sync(self, now):
        """One scheduled event per loop iteration; True means the set changed."""
        self.syncs += 1
        if not self.events:
            return False
        return bool(self.events.pop(0)(self, now))

    def all(self):
        return ([self.big] if self.big else []) + [self.panel]

    def primary(self):
        return self.big or self.panel

    def add(self, w, h):
        self.big = self.last_big = FakeScreen(w, h, "big", self.log)
        self.adds += 1

    def drop(self):
        if self.big:
            self.big = None
            self.drops += 1


class FakeKeys:
    """One yielded key per poll(); None = no key; a callable = run a side effect."""
    def __init__(self, script):
        self.script, self.i = list(script), 0
        self.fed, self.timeouts = [], []
        self.stopped = False

    def held(self):
        return set()                           # no physical keys in the script

    def poll(self, timeout=0):
        self.timeouts.append(timeout)
        if self.i >= len(self.script):
            self.stopped = True
            raise Stop("script exhausted")
        item = self.script[self.i]
        self.i += 1
        if callable(item):                     # side effect, not a key
            item()
            return
        if item is not None:                   # None means an idle poll
            self.fed.append(item)
            yield item


# Capture the one App that run() makes, and count clear() calls.
apps, clears = [], []
real_app = ui.App


def make_app(*a, **kw):
    app = real_app(*a, **kw)
    apps.append(app)
    return app


real_clear = real_app.clear


def counted_clear(self):
    clears.append((self.w, self.h))
    return real_clear(self)


ui.App = make_app
real_app.clear = counted_clear

log = Log()
panel = FakeScreen(320, 170, "panel", log)


def idle(screen, now):                         # 10 s without a key: rain resumes
    apps[0].last = time.time() - 10
    return False


events = [
    lambda s, n: False,                        # 1  panel only
    lambda s, n: False,                        # 2  f2
    lambda s, n: False,                        # 3  idle panel frame
    lambda s, n: s.add(1280, 720) or True,     # 4  HDMI appears
    lambda s, n: False,                        # 5  f4
    idle,                                      # 6  rain comes back
    lambda s, n: False,                        # 7  rain step (falls, not dirty)
    lambda s, n: False,                        # 8  big frame
    lambda s, n: (s.drop(), True)[1],          # 9  HDMI disappears
    lambda s, n: False,                        # 10 panel again
    lambda s, n: False,                        # 11 first Esc: ask
    lambda s, n: False,                        # 12 second Esc: quit
]
screens = FakeScreens(panel, log, events)

script = [
    "x",        # poll 1  skipped by intro.play (not passed to App.key)
    None,       # poll 2  first panel frames
    "f2",       # poll 3  panel text size
    None,       # poll 4
    None,       # poll 5  big screen added
    "f4",       # poll 6  HDMI text size
    None,       # poll 7  idle-rain frame
    None,       # poll 8  rain step
    None,       # poll 9
    None,       # poll 10 big screen dropped
    None,       # poll 11
    "esc",      # poll 12 ask
    "esc",      # poll 13 quit
]
keys = FakeKeys(script)

try:
    ui.run(screens, keys, lambda: False)
except Exception as exc:                       # includes our Stop safety net
    print("FAIL: ui.run() raised %s: %s" % (type(exc).__name__, exc))
    raise

# ------------------------------------------------------------------ assertions
shows = log.shows
sizes = {(sh["size"], sh["screen"]) for sh in shows}
assert (320, 170) in {sz for sz, _ in sizes}, "no panel-size show()"
assert (1280, 720) in {sz for sz, _ in sizes}, "no HDMI-size show()"
assert "panel" in {name for _, name in sizes} and "big" in {name for _, name in sizes}

flags = {sh["rain_ok"] for sh in shows if sh["rain_ok"] is not None}
assert flags == {False}, "rain is removed: rain_ok must always be False: %r" % flags

boxes = [sh["box"] for sh in shows if isinstance(sh["box"], tuple) and len(sh["box"]) == 4]
assert boxes, "no 4-tuple damage box reached show()"
masks = [sh["mask"] for sh in shows if sh["mask"] is not None]
assert not masks, "no rain: a mask reached show()"

assert cs.PREF["size"] != "Normal", "f2 did not change PREF['size']"
assert cs.PREF["size_hdmi"] != "Normal", "f4 did not change PREF['size_hdmi']"
assert log.steps == 0, "rain is removed: no rain step"
assert not any(on for _, on in log.rain_sets), "rain is removed: set_rain(on) was called"
assert len(apps) == 1, "expected exactly one App, got %d" % len(apps)
assert len(clears) == 1, "App.clear() called %d times, expected 1" % len(clears)
assert apps[0].stack == [], "App.clear() left pages on the stack"
assert not keys.stopped, "the safety-net Stop was raised (script ran out)"
assert keys.i == len(script), "only %d/%d scripted keys were fed" % (keys.i, len(script))
assert keys.fed[-2:] == ["esc", "esc"], "the script did not end with two Esc"

n_true = sum(1 for sh in shows if sh["rain_ok"] is True)
n_false = sum(1 for sh in shows if sh["rain_ok"] is False)
print("PASS: ui.run() headless smoke (panel + big, keys, rain, quit)")
print("  iterations=%d syncs=%d keys_fed=%d/%d shows=%d (panel=%d big=%d)" %
      (len(events), screens.syncs, keys.i, len(script), len(shows),
       len(panel.shows), len(screens.last_big.shows)))
print("  rain_ok True=%d False=%d  damage boxes=%d  masks=%d  rain steps=%d" %
      (n_true, n_false, len(boxes), len(masks), log.steps))
print("  size=%s size_hdmi=%s  screens added=%d dropped=%d  clear()=%d" %
      (cs.PREF["size"], cs.PREF["size_hdmi"], screens.adds, screens.drops, len(clears)))
# screen/rain_ok per show: panel frames come first, then big, then panel again
print("  shows: " + " ".join("%s%s" % (sh["screen"][0], "R" if sh["rain_ok"] else "-")
                             for sh in shows))

# Safety net: with no script at all, poll() raises Stop; run()'s finally still clears.
guard = FakeKeys([])
try:
    ui.run(FakeScreens(FakeScreen(320, 170, "guard", Log()), Log(), []), guard, lambda: False)
except Stop:
    pass
else:
    raise AssertionError("FakeKeys' Stop safety net did not fire")
assert guard.stopped and len(clears) == 2, "Stop path skipped App.clear()"
print("  Stop fallback: raised on empty script, App.clear() still ran")
