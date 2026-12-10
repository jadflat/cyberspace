#!/usr/bin/env python3
"""Video on both screens through the real ui.run, keys used while it plays.

HDMI then the small screen: open the Watching post, V (twice on a song post), pick the
screen, and once it plays press T and scroll down and up. Checks that the video keeps
playing, the keys keep being read, and the TV shows the right thing. Prints numbers
only (never post content). argv[1]: the tree to run; argv[2]: rounds (default 2)."""
import os
import sys
import time

ROOT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/czhd"
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 2
SCREENS = (sys.argv[3] if len(sys.argv) > 3 else "hdmi,panel").split(",")
sys.path.insert(0, ROOT)
import cs
import display
import more
import ui

if os.environ.get("SKIPBLACK"):            # on/off: compare the black-opening skip
    cs.PREF["videoSkipBlack"] = os.environ["SKIPBLACK"]
if os.environ.get("DEFAULTS") != "1":     # DEFAULTS=1: the package's own defaults (a .deb test)
    cs.PREF.update(videoPrefetch="on", videoWarm="on", videoHd="on", videoKeep="on")
LOG = "/tmp/hl9.log"
APP, SCR = [None], [None]
BASE = ui.App
OV = {"sent": 0}
_flush = display.MpvOut.flush


def flush(self, force=False):
    r = _flush(self, force)
    if r:
        OV["sent"] += 1
    return r


display.MpvOut.flush = flush


def log(msg):
    with open(LOG, "a") as f:
        f.write("%.2f %s\n" % (time.time(), msg))


class _RecApp(BASE):
    def __init__(self, *a, **k):
        BASE.__init__(self, *a, **k)
        APP[0] = self


SHOTS = os.environ.get("SHOTS") == "1"


def shots(sock, tag, t0, out):
    """Screenshots of what the player shows (window: with the overlay), every ~0.1 s."""
    import json
    import socket
    import threading

    def run():
        try:
            c = socket.socket(socket.AF_UNIX)
            c.connect(sock)
            c.settimeout(3)
        except OSError as e:
            out.append((0, "connect %s" % e))
            return
        f = c.makefile("rb")
        n = 0
        while time.time() - t0 < 3.0:
            n += 1
            path = "/tmp/sh_%s_%02d.jpg" % (tag, n)
            ts = time.time() - t0
            c.sendall((json.dumps({"command": ["screenshot-to-file", path, "window"],
                                   "request_id": n}) + "\n").encode())
            err = "?"
            try:
                while True:
                    m = json.loads(f.readline())
                    if m.get("request_id") == n:
                        err = m.get("error")
                        break
            except Exception as e:
                err = str(e)
            out.append((ts, path if err == "success" else err))
            time.sleep(.05)
        c.close()
    threading.Thread(target=run, daemon=True).start()


def shot_report(out):
    try:
        from PIL import Image
    except ImportError:
        return
    for ts, r in out:
        if not str(r).startswith("/tmp/"):
            log("    shot +%.2f %s" % (ts, r))
            continue
        try:
            im = Image.open(r).convert("L")
            h = im.histogram()
            tot = float(sum(h))
            lit = sum(h[24:]) / tot
            mean = sum(i * v for i, v in enumerate(h)) / tot
            log("    shot +%.2f %dx%d mean %.0f lit %.2f" % (ts, im.size[0], im.size[1], mean, lit))
        except Exception as e:
            log("    shot +%.2f bad %s" % (ts, e))


def vpos():
    v = getattr(APP[0], "video", None)
    if not v:
        return None
    try:
        return v["ipc"].get("time-pos", .5)
    except Exception:
        return None


def mem():
    m = dict(l.split(":", 1) for l in open("/proc/meminfo"))
    g = lambda k: int(m[k].split()[0]) // 1024
    return "MemAvailable %dM swap used %dM CmaFree %dM" % (
        g("MemAvailable"), g("SwapTotal") - g("SwapFree"), g("CmaFree"))


def hd_hidden():
    return getattr(getattr(SCR[0].big, "out", None), "hidden", None)


def script():
    """Yields keys (str), None (wait a pass), or a float (sleep that long)."""
    app = APP[0]
    t0 = time.time()
    while not ui._hd_is_page(SCR[0].big):
        if time.time() - t0 > 60:
            log("never adopted")
            return
        yield .5
    log("adopted after %.2fs" % (time.time() - t0))
    log("version %s videoHd=%r skipBlack=%r" % (cs.VERSION, cs.PREF.get("videoHd"), cs.PREF.get("videoSkipBlack")))
    for rnd in range(ROUNDS):
        for screen in SCREENS:
            ui.PF.update(live=False, url=None, rep=None)
            more.menu_open(app, "watching")
            yield "x"
            yield 2.0
            pg = app.page()                    # a new post can push the video row down:
            its = getattr(pg, "items", None) or []   # go to the first row with a video
            vids = [i for i, it in enumerate(its) if ui._row_yt(pg, it)]
            if vids and getattr(pg, "sel", None) != vids[0]:
                log("  video row moved: sel %r -> %d" % (getattr(pg, "sel", None), vids[0]))
                for _ in range(vids[0] - pg.sel) if vids[0] > pg.sel else ():
                    yield "x"
                    yield .3
                for _ in range(pg.sel - vids[0]) if vids[0] < pg.sel else ():
                    yield "f"
                    yield .3
                yield 1.0
            t1 = time.time()
            while not (ui.PF.get("rep") and ui.PF.get("url")) and time.time() - t1 < 20:
                yield .2
            log("%s round %d: prefetched=%r after %.1fs, page=%s" % (
                screen, rnd, bool(ui.PF.get("rep")), time.time() - t1, type(app.page()).__name__))
            if not ui.PF.get("rep"):           # why not: the state and every thread's stack
                log("  PF %r" % ({k: (v if k in ("live", "fail_at", "at") else bool(v))
                                   for k, v in ui.PF.items()},))
                log("  ROWS url %r HD pre %r skip %r WARM skip %r" % (
                    bool(ui.ROWS.get("url")), bool(ui.HD.get("pre")),
                    ui.HD.get("skip") is not None, ui.WARM.get("skip") is not None))
                pg = app.page()                # row numbers only, never the content
                its = getattr(pg, "items", None) or []
                vids = [i for i, it in enumerate(its) if ui._row_yt(pg, it)]
                log("  rows %d sel %r video rows %r" % (len(its), getattr(pg, "sel", None), vids[:5]))
                import faulthandler
                with open("/tmp/hl9.stacks", "a") as f:
                    faulthandler.dump_traceback(f, all_threads=True)
            yield "enter"
            t1 = time.time()
            while not isinstance(app.page(), cs.Entry) and time.time() - t1 < 10:
                yield .1
            yield 5.0                        # read the post a moment
            if app.video:
                log("a video is still on before V")
            if not isinstance(app.page(), cs.Entry):
                log("not on the post: %s" % type(app.page()).__name__)
            app.page().song_here = True      # a song post: skip the song, V opens the video
            log("  hd pre=%r warm=%r; %s" % (bool(ui.HD.get("pre")), bool(ui.WARM.get("ipc")), mem()))
            tv = time.time()
            yield "v"
            t1 = time.time()
            while not (isinstance(app.page(), more.Menu) and "Video" in app.page().title):
                if time.time() - t1 > 5:
                    log("no screen menu: page=%s video=%r" % (type(app.page()).__name__, bool(app.video)))
                    break
                yield .05
            if screen == "panel":
                yield "down"
            yield .3
            tm = time.time()
            SH = []
            if SHOTS:
                shots(ui._hd_sock() if screen == "hdmi" else ui._video_sock(), "%s%d" % (screen, rnd), tm, SH)
            yield "enter"
            t1 = time.time()
            while not app.video and time.time() - t1 < 30:
                yield .02
            if not app.video:
                log("%s round %d: never kept" % (screen, rnd))
                continue
            log("%s round %d: kept %.2fs after the menu, %.2fs after the first V" % (
                screen, rnd, time.time() - tm, time.time() - tv))
            vi = app.video.get("ipc")
            while not vi.get("video-out-params/w", .3) and time.time() - tm < 10:
                yield .03                    # the VO has its picture size: frames are going out
            log("  first picture %.2fs after the menu" % (time.time() - tm))
            if SHOTS:
                while time.time() - tm < 3.2:
                    yield .1
                shot_report(SH)
            log("  picture: vo=%r out w=%r; %s" % (vi.get("current-vo", .5),
                                                 vi.get("video-out-params/w", .5), mem()))
            yield 2.0
            p0, s0, a0 = vpos(), OV["sent"], time.time()
            K.gap = 0.0
            yield "t"
            yield 1.0
            log("  after T: page=%s video=%r hd hidden=%r" % (
                type(app.page()).__name__, bool(app.video), hd_hidden()))
            for k in ["down"] * 8 + ["up"] * 8:
                yield k
                yield .25
            yield 1.0
            p1, a1 = vpos(), time.time()
            log("  scrolled: time-pos %r -> %r over %.1fs, max key gap %.3fs, overlay sends %d, "
                "hd hidden=%r, video=%r" % (
                    p0 if p0 is None else round(p0, 2), p1 if p1 is None else round(p1, 2),
                    a1 - a0, K.gap, OV["sent"] - s0, hd_hidden(), bool(app.video)))
            if isinstance(p0, (int, float)) and isinstance(p1, (int, float)):
                lag = (a1 - a0) - (p1 - p0)
                log("  %s: video %s (behind the clock %.2fs)" % (
                    screen, "PLAYS" if lag < 1.0 else "STALLED", lag))
            yield "j"
            yield 1.0
            log("  after J: video=%r hd page=%r hidden=%r" % (
                bool(app.video), ui._hd_is_page(SCR[0].big), hd_hidden()))
            yield "t"
            yield 1.0
    log("done")


class K:
    dead = False
    gap = 0.0

    def __init__(self):
        self.no_repeat = set()
        self.last = None
        self.gen = None
        self.until = 0.0
        self.t0 = time.time()

    def held(self):
        return set()

    def close(self):
        pass

    def poll(self, timeout=0):
        now = time.time()
        if self.last is not None:
            K.gap = max(K.gap, now - self.last)
        if timeout:
            time.sleep(timeout)
        self.last = now = time.time()
        if APP[0] is None or APP[0].page() is None:
            return []
        if now - self.t0 > 400:
            log("timeout")
            raise SystemExit(0)
        if now < self.until:
            return []
        if self.gen is None:
            self.gen = script()
        try:
            step = next(self.gen)
        except StopIteration:
            raise SystemExit(0)
        if isinstance(step, float):
            self.until = now + step
            return []
        if isinstance(step, str):
            log("key %s" % step)
            return [step]
        return []


def main():
    open(LOG, "w").close()
    ui.App = _RecApp
    screens = ui.Screens(display.panel())
    SCR[0] = screens
    log("run start")
    try:
        ui.run(screens, K(), lambda: False)
    except SystemExit:
        pass
    finally:
        for what, fn in (("warm drop", ui._warm_drop),
                         ("hd stop", lambda: ui._hd_stop(screens)),
                         ("close", screens.close)):
            try:
                fn()
            except Exception as e:
                log("%s: %r" % (what, e))
    log("end")


main()
