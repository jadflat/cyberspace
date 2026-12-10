#!/usr/bin/env python3
"""The persistent HDMI player with the app as its overlay, through the real ui.run:
start (keys must stay alive), Watching -> first post -> V x3 (J between), timings.
Prints numbers only (never post content). argv[1]: the tree to run."""
import os
import sys
import time

ROOT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/czhd"
sys.path.insert(0, ROOT)
import cs
import display
import more
import ui

cs.PREF.update(videoScreen="hdmi", videoPrefetch="on", videoWarm="on", videoHd="on",
               videoKeep="on")
LOG = "/tmp/hl8.log"
APP = [None]
SCR = [None]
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


class K:
    dead = False

    def __init__(self):
        self.no_repeat = set()
        self.t0 = time.time()
        self.ph = 0
        self.at = 0.0
        self.last_poll = None
        self.gap = 0.0                   # the longest the UI loop went without reading keys
        self.gap_start = 0.0             # ...while the player was starting
        self.v = 0
        self.vt = 0.0

    def held(self):
        return set()

    def close(self):
        pass

    def press(self, k, why=""):
        self.at = time.time()
        log("key %s ph=%d %s" % (k, self.ph, why))
        return [k]

    def poll(self, timeout=0):
        now = time.time()
        if self.last_poll is not None:
            g = now - self.last_poll
            self.gap = max(self.gap, g)
            if ui.HD.get("starting"):
                self.gap_start = max(self.gap_start, g)
        if timeout:
            time.sleep(timeout)
        self.last_poll = time.time()
        now = self.last_poll
        app = APP[0]
        page = app.page() if app else None
        scr = SCR[0]
        if app is None or page is None:
            return []
        if now - self.t0 > 200:
            log("timeout")
            raise SystemExit(0)
        if self.ph == 0:                 # wait for the player to be adopted, pressing keys
            if ui._hd_is_page(scr.big):
                log("adopted after %.2fs; max key gap while starting %.3fs" % (
                    now - self.t0, self.gap_start))
                self.ph = 1
                more.menu_open(app, "watching")
                return self.press("x")
            if now - self.at > 0.5 and now - self.t0 > 1:
                return self.press("down" if int(now) % 2 else "up", "while starting")
            return []
        if isinstance(page, more.Menu) and "Video" in page.title:
            if self.v == 2 and getattr(page, "sel", 0) == 0 and now - self.at > 0.4:
                return self.press("down", "menu: small screen")
            if now - self.at > 0.4:
                return self.press("enter", "menu")
            return []
        if self.ph == 1:
            if ui.PF.get("rep") or now - self.at > 15:
                self.ph = 2
                return self.press("enter", "open row (prefetched=%r)" % bool(ui.PF.get("rep")))
            return []
        if self.ph == 2 and isinstance(page, cs.Entry):
            if not app.video and now - self.at > 8.0:
                self.v += 1
                self.ph = 3
                self.vt = now
                if self.v == 3:              # cold: nothing resolved or preloaded
                    ui.PF.update(live=False, url=None, rep=None, dwell=None, since=now + 60)
                    ui.HD["pre"] = None
                    ui.HD["ipc"].cmd("stop")
                log("V #%d hidden=%r" % (self.v, getattr(scr.big.out, "hidden", None)))
                return self.press("v")
            return []
        if self.ph == 3:
            if app.video and now - self.vt > 10:
                ipc = ui.HD.get("ipc")
                vi = app.video.get("ipc")
                log("before J (%s): time-pos=%r pause=%r mute=%r cache=%r hd hidden=%r; %s" % (
                    app.video.get("name"), vi.get("time-pos", .5), vi.get("pause", .5),
                    vi.get("mute", .5), vi.get("demuxer-cache-duration", .5),
                    getattr(getattr(SCR[0].big, "out", None), "hidden", None), _cma()))
                self.ph = 4
                return self.press("j", "stop video %d" % self.v)
            if getattr(page, "song_here", False) and not app.video and now - self.at > 1.5:
                return self.press("v", "song here: V again")
            if now - self.vt > 40:
                log("V #%d never kept" % self.v)
                self.ph = 4
            return []
        if self.ph == 4:
            if now - self.at > 1.0:
                out = getattr(scr.big, "out", None)
                log("after J: page=%r hidden=%r overlays sent=%d" % (
                    ui._hd_is_page(scr.big), getattr(out, "hidden", None), OV["sent"]))
                if self.v >= 3:
                    log("done; max key gap overall %.3fs" % self.gap)
                    self.ph, self.t5, self.s5 = 5, now, None
                    return []
                self.ph = 2
            return []
        if self.ph == 5:                 # idle with a video preloaded under the page
            if now - self.t5 > 20 and self.s5 is None:
                self.s5 = (now, _ticks())
            if now - self.t5 > 40:
                t, a = self.s5
                b = _ticks()
                hz = os.sysconf("SC_CLK_TCK")
                log("idle: mpv cpu %.1f%%, app cpu %.1f%%, pre=%r" % (
                    100.0 * (b[0] - a[0]) / hz / (now - t), 100.0 * (b[1] - a[1]) / hz / (now - t),
                    bool(ui.HD.get("pre"))))
                log("idle: mpv rss %s; %s; temp %s" % (_rss(), _cma(), _temp()))
                cs.PREF["videoHd"] = "off"       # no preload: the bare GL window's cost
                ui.HD["pre"] = None
                ui.HD["ipc"].cmd("stop")
                self.ph, self.t5 = 6, now
            return []
        if self.ph == 6:
            if now - self.t5 > 8:
                log("no preload: mpv rss %s; %s" % (_rss(), _cma()))
                raise SystemExit(0)
        return []


def _pid():
    p = ui.HD.get("proc")
    return p.pid if p is not None else None


def _ticks():
    def t(pid):
        try:
            f = open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()
            return int(f[11]) + int(f[12])
        except Exception:
            return 0
    return t(_pid() or 0), t(os.getpid())


def _rss():
    try:
        for l in open("/proc/%d/status" % _pid()):
            if l.startswith("VmRSS"):
                return l.split(None, 1)[1].strip()
    except Exception:
        return "?"


def _cma():
    m = dict(l.split(":", 1) for l in open("/proc/meminfo"))
    return "CmaFree %s / CmaTotal %s, MemAvailable %s" % (
        m["CmaFree"].strip(), m["CmaTotal"].strip(), m["MemAvailable"].strip())


def _temp():
    try:
        return "%.1fC" % (int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000.0)
    except Exception:
        return "?"


def main():
    open(LOG, "w").close()
    ui.App = _RecApp
    screens = ui.Screens(display.panel())
    SCR[0] = screens
    log("run start")
    try:
        ui.run(screens, K(), lambda: False)
    except SystemExit:
        log("run stopped")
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
