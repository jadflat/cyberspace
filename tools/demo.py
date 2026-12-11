"""Record a demo of the real app on the Cardputer Zero: python3 tools/demo.py [out-dir]

Runs the app's own loop on the device's screens (the panel, and HDMI when connected)
against the invented demo site (tools/demo_site.py): no account, no network. A script
presses the keys, and every frame the app sends to a screen is saved with its time, so
tools/demo_video.py can turn them into video. Stop the installed app first.
"""
import os
import queue
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import cs as C
import more as M

T = tempfile.mkdtemp(prefix="cz-demo-")
C.CONF, C.UI = os.path.join(T, "c.json"), os.path.join(T, "ui.json")
C.OLD_CONF, C.OLD_UI = os.path.join(T, "c-old.json"), os.path.join(T, "ui-old.json")
C.DRAFT = os.path.join(T, "drafts.json")
C.CACHE = None
C.PICS = os.path.join(T, "pics")
C.READS = os.path.join(T, "reads.json")
import display
import ui as U
import demo_site as DS

DS.install(C, M)
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/cz-demo")
# cs read the real ~/.config/cyberspace/ui.json at import: the script needs the defaults
C.PREF.update(theme="VT320", size="Normal+", size_hdmi="Normal", hdmi="on", side="on",
              line="normal", view=0, pos={}, keys=dict(C.KEYS_DEFAULT), preview=2,
              menu=list(C.MENU_DEFAULT), videoHd="off", menuPick="", avatars="on", pics="on")
C.set_theme("VT320")

# ---- frames: every picture a screen shows, saved by a writer thread --------------------
T0 = [None]
Q = queue.Queue(maxsize=24)                      # 1080p frames: a long queue would swap
for d in ("panel", "hdmi"):
    os.makedirs(os.path.join(OUT, d), exist_ok=True)
_show = display.Screen.show


def show(self, im, *a, **k):
    n = _show(self, im, *a, **k)
    LAST[0] = time.monotonic()
    if n and T0[0] is not None:
        kind = "panel" if self.w <= 480 else "hdmi"
        if not Q.full():                                  # no 1080p copy for a dropped frame
            try:
                Q.put_nowait((time.monotonic() - T0[0], kind, im.copy()))
            except queue.Full:
                pass
    return n


display.Screen.show = show


def writer():
    count = {"panel": 0, "hdmi": 0}
    logs = {d: open(os.path.join(OUT, d, "times.txt"), "w") for d in count}
    while True:
        item = Q.get()
        if item is None:
            break
        t, kind, im = item
        i = count[kind] = count[kind] + 1
        try:
            if kind == "panel":
                name = "%06d.png" % i
                im.save(os.path.join(OUT, kind, name))
            else:
                name = "%06d.jpg" % i
                if im.size != (1280, 720):
                    im = im.resize((1280, 720))
                im.convert("RGB").save(os.path.join(OUT, kind, name), quality=90)
        except (OSError, ValueError) as e:                # a lost frame, not a hung exit
            print("frame", kind, i, "not saved:", e, flush=True)
            continue
        logs[kind].write("%.3f %s\n" % (t, name))
        logs[kind].flush()
    for f in logs.values():
        f.close()


LAST = [time.monotonic()]
MAIN = threading.get_ident()


def watch():
    """CZDEMO_WATCH=1: prints the main thread's stack when no frame came for 2 s."""
    import traceback
    while True:
        time.sleep(1)
        if time.monotonic() - LAST[0] > 2 and T0[0] is not None:
            f = sys._current_frames().get(MAIN)
            print("STALL %.1f" % (time.monotonic() - T0[0]), "".join(traceback.format_stack(f)[-6:]), flush=True)


if os.environ.get("CZDEMO_WATCH"):
    threading.Thread(target=watch, daemon=True).start()
W = threading.Thread(target=writer, daemon=True)
W.start()

# ---- the keys: one press per poll, at the times the script gives ----------------------
APP = [None]
_init = U.App.__init__


def init(self, *a, **k):
    _init(self, *a, **k)
    APP[0] = self


U.App.__init__ = init
SY = {v: k for k, v in C.SYM.items()}                     # the device types symbols on its Sym layer


def typed(text, gap=.13):
    out = []
    for c in text:
        if c == " ":
            out.append((gap, "space", False))
        elif c in SY:
            out.append((gap, SY[c], False))
        else:
            out.append((gap, c.lower(), c.isupper()))
    return out


def keys(names, gap=.6):
    return [(gap, k, False) for k in names]


def call(gap, fn):
    return [(gap, fn, False)]


def theme(name):
    def f():
        C.set_theme(name)
        APP[0].restyle()
        APP[0].dirty = True
    return f


SCRIPT = (
    keys(["space"], gap=9.0)                                   # most of the dial-up opening
    + typed("me@example.com", .12) + keys(["enter"], .5)
    + typed("password", .1) + keys(["enter"], .6)
    + keys(["down"] * 4, .45) + keys(["enter"], .7)            # the first-login pick: More off,
    + keys(["down"] * 6, .4) + keys(["enter"], .7)             # Chat on
    + keys(["tab"], 1.4)
    + keys(["down", "down", "down", "up", "up"], .7) + keys(["enter"], .8)   # the feed, an entry
    + keys(["down"] * 9, .55) + keys(["esc"], 1.0)
    + keys(["tab"], 1.8) + keys(["down"] * 4, 1.6)             # the side menu: views switch as it moves
    + keys(["down"] * 3, .7) + keys(["enter"], .8)             # Chat
    + keys(["enter"], 2.2)                                     # a cIRC room
    + typed("hello from the cardputer", .11) + keys(["enter"], .7)
    + keys(["esc"], 3.5) + keys(["esc"], 1.2)                  # the answer comes ~2.2 s after
    + keys(["tab"], 1.4) + keys(["up"], .8) + keys(["enter"], .8)          # writing an entry
    + typed("Restored a radio today. It hums, it glows, it works.", .08)
    + keys(["esc"], 2.0) + keys(["esc"], 1.0)                  # the first Esc only asks
    + call(1.5, theme("VT220 Green")) + call(1.5, theme("C64")) + call(1.5, theme("Light"))
    + call(1.5, theme("Bubblegum")) + call(1.5, theme("VT320"))
    + call(2.5, lambda: None)
)


class ScriptKeys:
    no_repeat = set()
    dead = False

    def __init__(self):
        self.i, self.at, self.shift, self.start = 0, None, False, None

    def poll(self, timeout=0):
        now = time.monotonic()
        if self.start is None:
            self.start = T0[0] = now
            self.at = now + SCRIPT[0][0]
        if self.i >= len(SCRIPT):
            if now > self.at + 6:                              # the script is done: stop
                raise SystemExit(0)
            time.sleep(timeout)
            return
        if now < self.at:
            time.sleep(min(timeout, self.at - now))
            return
        _, k, sh = SCRIPT[self.i]
        self.i += 1
        if self.i == 2 and APP[0] is not None and not (APP[0].big_screen() and C.side_on()):
            print("demo: no HDMI side menu; the script's Tab/menu steps will go astray", flush=True)
        self.at = time.monotonic() + (SCRIPT[self.i][0] if self.i < len(SCRIPT) else 0)
        if callable(k):
            k()
            return
        self.shift = sh
        yield k

    def held(self):
        return set()

    def close(self):
        pass


K = ScriptKeys()
screens = None
try:
    screens = U.Screens(display.panel())
    U.run(screens, K, lambda: K.shift, None)
finally:
    if screens:
        U._hd_stop(screens)
        screens.close()
    Q.put(None)
    W.join(30)
    print("frames in", OUT, "script step", K.i, "of", len(SCRIPT))
