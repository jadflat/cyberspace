#!/usr/bin/env python3
"""Why is 'compose both' slower than panel + HDMI alone?  Local PC profiling only.

Imports the real app modules from ../../ (cs, ui, more, display; tiles installs itself),
mocks the API (no network, no token), and drives ONE Compose page through one printable
key + draw + damage + show per iteration.  The outputs are FakeOut objects: a 320x170
RGB565 panel and a 1280x720 BGRX HDMI, each backed by a bytearray so display.Screen's
native fast_pack path (czfast.dll) writes into them exactly like the device's fake-mm.
Nothing outside perf/compose is written; the device is never touched; app files are not
edited (the instrumentation below only monkeypatches live objects).

Run:  python perf/compose/compose.py            # 30 iterations, native pack (device-like)
      python perf/compose/compose.py --pil      # same, but PIL fallback (pixel/send cost)
      python perf/compose/compose.py --grow     # text grows by one char per key (default: steady)
      python perf/compose/compose.py --profile  # add cProfile tables (default: on)

Four scenarios, each with a fresh warm app and the same key stream:
  panel     setup 320x170 -> key -> draw -> damage -> panel.show
  hdmi      setup 1280x720 -> key -> draw -> damage -> big.show
  both      as ui.run(): setup(active) -> key -> [setup+resize+draw+damage+show] for
            big AND panel -> setup(active)+resize(active)
  both-rev  same with panel shown first (order/cache check)

Every stage is timed with time.perf_counter(); sub-stages (setup/resize, wrap,
FastDraw.text, _hit/ops, show's fast_pack/put, etc.) are accumulated by wrappers,
and a cProfile pass gives function-level attribution.  The final section subtracts
panel+hdmi from both and attributes the difference.
"""
import argparse
import cProfile
import ctypes
import hashlib
import io
import os
import pstats
import sys
import tempfile
import time
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, APP)                         # the real app, imported read-only

N, WARM = 30, 5
KEY = "x"
GROW = True                                 # default: every key changes the text -> real damage

import cs as C
TMP = tempfile.mkdtemp(prefix="cz-compose-")
C.CONF, C.UI = os.path.join(TMP, "c.json"), os.path.join(TMP, "ui.json")
C.OLD_CONF, C.OLD_UI = os.path.join(TMP, "c-old.json"), os.path.join(TMP, "ui-old.json")
import ui as U
import display as D

# the side-bar clock must not tick between otherwise identical frames
_strftime = time.strftime
time.strftime = lambda fmt, *a, **k: "12:34" if fmt == "%H:%M" else _strftime(fmt, *a, **k)

# ---------------------------------------------------------------- mock API (from ../../test.py)
def post(n, **k):
    return dict(postId=f"p{n}", authorUsername=f"user{n}",
                content=f"Entry {n} with **bold** text and a [link](https://example.com). " * 3,
                topics=["test"], repliesCount=n, createdAt="2026-12-01T10:00:00Z", **k)


def raw(self, m, p, body, auth):
    b = p.split("?")[0]
    if b.endswith("/replies") and m == "GET":
        return {"data": [dict(replyId=f"r{k}", authorUsername="rep", content="A reply. " * 9,
                              createdAt="2026-12-02T10:00:00Z", parentReplyId=None) for k in range(3)],
                "cursor": None}
    if b.startswith("/v1/posts/") and m == "GET":
        return {"data": post(1), "cursor": None}
    if b == "/v1/posts" and m == "GET":
        return {"data": [post(k) for k in range(20)], "cursor": None}
    return {"data": {}, "cursor": None}


C.Api.raw = raw
C.Api.picture = lambda s, u, pw=0, ph=0: C.Image.new("RGB", (pw or 200, 90), (90, 120, 60))

# ---------------------------------------------------------------- fake outputs
class FakeOut:
    """A display output with a bytearray 'mm' so Screen.fast_pack() can write into it.
    put() is the PIL fallback: it counts the bytes it would have shipped."""

    def __init__(self, w, h, stride_px, bytes_per_px):
        self.w, self.h = w, h
        self.stride = stride_px * bytes_per_px
        self.mm = bytearray(self.stride * h)
        self.bytes_per_px = bytes_per_px
        self.put_calls = 0
        self.put_px = 0

    def put(self, x, y, im):
        self.put_calls += 1
        self.put_px += im.width * im.height
        n = im.width * self.bytes_per_px
        if self.bytes_per_px == 2:                # display.Fb.put's to565, abbreviated
            b = im.tobytes("raw", "RGB")
        else:                                     # display.Drm.put
            b = im.tobytes("raw", "BGRX")
        for k in range(im.height):
            o = (y + k) * self.stride + x * self.bytes_per_px
            self.mm[o:o + n] = b[k * n:k * n + n]

    def close(self):
        pass


class FakePanelOut(FakeOut, D.Fb):
    """isinstance(out, Fb) -> cz_pack_565, as on the device panel."""


class FakeBigOut(FakeOut, D.Drm):
    """not a Fb -> cz_pack_bgrx, as on the device HDMI."""


def native():
    """Load the PC build of native/czfast.c and put it where display.Screen expects it."""
    p = os.path.join(APP, "native", "czfast.dll")
    try:
        lib = ctypes.CDLL(p)
    except OSError as e:
        print(f"  native pack unavailable ({e}); using PIL fallback")
        D.FAST = None
        return None
    P, S = ctypes.c_void_p, ctypes.c_size_t
    for name in ("cz_compose_bgrx", "cz_compose_565"):
        getattr(lib, name).argtypes = [P, S, S, S, S, S, P, S, P, S, P, S]
    for name in ("cz_pack_bgrx", "cz_pack_565"):
        getattr(lib, name).argtypes = [P, S, S, S, S, S, P, S]
    D.FAST = lib
    return lib


# ---------------------------------------------------------------- instrumentation
class Stats:
    def __init__(self):
        self.d = OrderedDict()

    def add(self, key, dt, n=1):
        e = self.d.get(key)
        if e is None:
            e = self.d[key] = [0.0, 0]
        e[0] += dt * 1000.0
        e[1] += n

    def reset(self):
        self.d.clear()

    def ms(self, key):
        return self.d.get(key, [0.0, 0])[0]

    def count(self, key):
        return self.d.get(key, [0.0, 0])[1]


S = Stats()
PATCHES = []
COLD = False
WET = False
FULL = False                                # force scr.old = None: full-frame sends
MISSES = [0]


def clear_caches():
    """Cold variant: glyph masks, text lengths and the cached frame parts are gone."""
    C.FastDraw.cache.clear()
    C.FastDraw.lens.clear()
    for st in a.buf.values():
        st["sigs"].clear()
        st["parts"].clear()


def patch(obj, name, label, counter=None):
    """Wrap a live method/function; label accumulates ms, counter counts calls."""
    old = getattr(obj, name)

    def f(*a, **kw):
        t = time.perf_counter()
        r = old(*a, **kw)
        S.add(label, time.perf_counter() - t)
        if counter:
            S.add(counter, 0.0)
        return r

    f.__name__ = getattr(old, "__name__", name)
    setattr(obj, name, f)
    PATCHES.append((obj, name, old))


def unpatch():
    for obj, name, old in PATCHES:
        setattr(obj, name, old)
    PATCHES.clear()


def install():
    # coarse stages (used by the timed scenario too; these give per-call counts)
    patch(U, "setup", "setup")
    patch(U.App, "resize", "resize")
    patch(U.App, "draw", "draw")
    patch(U.App, "damage", "damage")
    patch(U.App, "key", "key")
    patch(D.Screen, "show", "show")
    # sub-stages
    patch(C, "set_size", "set_size")
    patch(C, "mono", "mono")
    patch(C, "wrap", "wrap", "wrap.calls")
    patch(C.Compose, "draw", "Compose.draw")
    old_text = C.FastDraw.text

    def text(self, xy, text, fill=None, font=None, *a, **kw):
        if (text, font) not in C.FastDraw.cache:
            MISSES[0] += 1
        t = time.perf_counter()
        r = old_text(self, xy, text, fill=fill, font=font, *a, **kw)
        S.add("FastDraw.text", time.perf_counter() - t)
        S.add("text.calls", 0.0)
        return r

    C.FastDraw.text = text
    PATCHES.append((C.FastDraw, "text", old_text))
    patch(C.FastDraw, "_hit", "_hit/ops", "ops.calls")
    patch(C.FastDraw, "textlength", "FastDraw.textlength")
    patch(U.App, "part", "App.part")

    # the send: native pack vs PIL fallback, plus rain work in show()
    old_pack = D.Screen.fast_pack

    def fast_pack(self, box, part):
        t = time.perf_counter()
        r = old_pack(self, box, part)
        S.add("fast_pack", time.perf_counter() - t)
        if r is not None:
            S.add("fast_pack.px", 0.0, r)
            S.add("fast_pack.calls", 0.0)
        return r

    D.Screen.fast_pack = fast_pack
    PATCHES.append((D.Screen, "fast_pack", old_pack))

    old_put = D.Screen.__dict__.get("put")      # Screen has no put; FakeOut does
    for cls in (FakePanelOut, FakeBigOut):
        prev = cls.put

        def put(self, x, y, im, _prev=prev):
            t = time.perf_counter()
            r = _prev(self, x, y, im)
            S.add("put/PIL", time.perf_counter() - t)
            return r

        cls.put = put
        PATCHES.append((cls, "put", prev))

    for name, label in (("mixed", "mixed/rain"), ("fast", "compose/rain"),
                        ("step", "rain.step")):
        if hasattr(D.Screen, name):
            patch(D.Screen, name, label)


# ---------------------------------------------------------------- app / page
C.PREF.update(theme="VT320", size="Normal", size_hdmi="Normal", rain="on", hdmi="on")
U.setup(1280, 720, reload=False)                # build at HDMI size, as requested
a = U.App(1280, 720)
BASE = ("Hello from the compose bench. " * 3 + "\n" +
        "A second paragraph with several wrapped lines of ordinary prose. " * 2 + "\n" +
        "Third line: " + "word " * 30)


def reset_page():
    p = C.Compose(a, "Reply", lambda app, text: None, text=BASE)
    a.stack = [p]
    a.views = [None] * len(C.VIEWS)              # truthy: the big side bar draws its labels
    a.view, a.unread = 0, 7
    a.me = {"username": "me"}
    a.toast = ("", 0)
    a.last = time.time() - 1.0                   # not in a burst until the first key
    return p


panel = D.Screen(FakePanelOut(320, 170, 320, 2))
big = D.Screen(FakeBigOut(1280, 720, 1280, 4))
for scr in (panel, big):
    scr.set_rain(True)                          # rainbg exists, like the device
    scr.show(C.Image.new("RGB", (scr.w, scr.h)), (), None, None, rain_ok=False)

# build both screen buffers and warm every cache before timing
for size in ((1280, 720), (320, 170)):
    U.setup(*size, reload=False)
    a.resize(*size)
    a.draw()


def key_stroke(grow):
    """One printable key.  Steady mode puts the text back outside the timed stages."""
    p = a.page()
    if not grow:
        p.text, p.pos, p.ask, p.err = BASE, len(BASE), False, ""
    if COLD:
        t = time.perf_counter()
        clear_caches()
        S.add("cache.clear", time.perf_counter() - t)
    a.key(KEY)
    if grow and len(p.text) > 2000:             # never grow without bound
        p.text, p.pos = BASE, len(BASE)


def rain_flag():
    return WET or not getattr(a, "mask_off", False)


def show_screen(scr):
    im = a.draw()
    box = a.damage()
    if FULL:
        scr.old = None                      # simulate a harness that forgets the previous frame
    scr.show(im, a.solid, box, a.mask, rain_ok=rain_flag())


def frame_panel():
    U.setup(320, 170, reload=False)
    a.resize(320, 170)
    key_stroke(GROW)
    im = a.draw()
    box = a.damage()
    if FULL:
        panel.old = None
    panel.show(im, a.solid, box, a.mask, rain_ok=rain_flag())
    U.setup(320, 170, reload=False)
    a.resize(320, 170)


def frame_hdmi():
    U.setup(1280, 720, reload=False)
    a.resize(1280, 720)
    key_stroke(GROW)
    im = a.draw()
    box = a.damage()
    if FULL:
        big.old = None
    big.show(im, a.solid, box, a.mask, rain_ok=rain_flag())
    U.setup(1280, 720, reload=False)
    a.resize(1280, 720)


def frame_both(reverse=False):
    """The real ui.run() sequence for a dirty key frame (screens.all(): big, panel)."""
    U.setup(1280, 720, reload=False)            # line 441: keys use the active screen
    key_stroke(GROW)
    order = (panel, big) if reverse else (big, panel)
    for scr in order:                           # ui.show() does setup+resize+draw+show
        U.setup(scr.w, scr.h, reload=False)
        a.resize(scr.w, scr.h)
        show_screen(scr)
    U.setup(1280, 720, reload=False)            # lines 459-460: back to active
    a.resize(1280, 720)


SCENARIOS = OrderedDict([
    ("panel", frame_panel),
    ("hdmi", frame_hdmi),
    ("both", lambda: frame_both(False)),
    ("both-rev", lambda: frame_both(True)),
])


# ---------------------------------------------------------------- timing
def measure(label, fn, n=N, warm=WARM):
    S.reset()                               # the next scenario's warm-up must not touch this snapshot
    for _ in range(warm):
        fn()
    S.reset()
    m0 = MISSES[0]
    t0 = time.perf_counter()
    for _ in range(n):
        fn()
    wall = (time.perf_counter() - t0) / n * 1000.0
    d = {k: list(v) for k, v in S.d.items()}
    d["cache.miss"] = [0.0, MISSES[0] - m0]
    return d, wall


def line(name, ms, count=None, width=22):
    c = f" {count:>6}" if count is not None else ""
    return f"  {name:<{width}} {ms:8.3f}{c}"


def report(name, result, order):
    d, wall = result[0], result[1]
    print(f"\n--- {name} ---  wall/iter {wall:7.3f} ms  (mean of {N} after {WARM} warm-ups)")
    for k in order:
        if k in d:
            print(line(k, d[k][0] / N, d[k][1] / N))


def profile_run(label, fn, n=N):
    pr = cProfile.Profile()
    pr.enable()
    for _ in range(n):
        fn()
    pr.disable()
    s = io.StringIO()
    pstats.Stats(pr, stream=s).strip_dirs().sort_stats("tottime").print_stats(18)
    print(f"\n=== cProfile {label} ({n} iters), top by tottime ===")
    print(s.getvalue())
    # focused: show every function we care about, sorted by cumulative time
    s2 = io.StringIO()
    st = pstats.Stats(pr, stream=s2).strip_dirs().sort_stats("cumulative")
    st.print_stats(r"cs\.py|ui\.py|display\.py|tiles\.py|~")
    text = s2.getvalue().splitlines()
    keep = [x for x in text if any(k in x for k in (
        "wrap", "FastDraw", "set_size", "mono", "resize", "setup", "draw", "damage",
        "show", "fast_pack", "put", "tobytes", "crop", "paste", "key", "Compose",
        "ncalls", "function calls", "Ordered by"))]
    print("=== cProfile focused (cumulative) ===")
    print("\n".join(keep))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pil", action="store_true", help="disable native pack (PIL fallback)")
    ap.add_argument("--steady", action="store_true", help="reset the text each key (no damage)")
    ap.add_argument("--cold", action="store_true", help="empty glyph/part caches before each key")
    ap.add_argument("--wet", action="store_true", help="show() with rain_ok=True (slow compose+send)")
    ap.add_argument("--full", action="store_true", help="force full-frame sends (scr.old=None)")
    ap.add_argument("--no-profile", action="store_true")
    args = ap.parse_args()
    global GROW, COLD, WET, FULL
    GROW, COLD, WET, FULL = not args.steady, args.cold, args.wet, args.full
    if args.pil:
        D.FAST = None
    else:
        native()

    print("cyberspace compose: both screens vs the sum of the screens - PC, local only")
    print(f"  python {sys.version.split()[0]}, PIL {__import__('PIL').__version__}, "
          f"font {C.F.getname()} {C.F.size}px, key {KEY!r}, mode "
          f"{'grow' if GROW else 'steady'}, caches {'cold' if COLD else 'warm'}, "
          f"rain_ok {'forced True' if WET else 'key-burst False'}, "
          f"send {'full frame' if FULL else 'damage box'}, "
          f"pack {'PIL' if args.pil or D.FAST is None else 'native czfast'}")
    for f in ("cs.py", "ui.py", "more.py", "display.py", "tiles.py"):
        p = os.path.join(APP, f)
        print(f"  {f:12s} sha256 {hashlib.sha256(open(p, 'rb').read()).hexdigest()[:12]}")
    U.setup(1280, 720, reload=False)
    big_dim = (C.W, C.H, C.COLS, len(C.wrap(BASE)))
    U.setup(320, 170, reload=False)
    panel_dim = (C.W, C.H, C.COLS, len(C.wrap(BASE)))
    print(f"  panel {panel.w}x{panel.h} RGB565 body {panel_dim[0]}x{panel_dim[1]} "
          f"COLS {panel_dim[2]} lines {panel_dim[3]}; "
          f"HDMI {big.w}x{big.h} BGRX body {big_dim[0]}x{big_dim[1]} "
          f"COLS {big_dim[2]} lines {big_dim[3]}")
    print(f"  compose text {len(BASE)} chars; re-wrapped on every draw of every screen")

    install()
    results = {}
    for name, fn in SCENARIOS.items():
        reset_page()
        results[name] = measure(name, fn)
    unpatch()

    stagelist = ["setup", "resize", "key", "draw", "damage", "show",
                 "set_size", "mono", "wrap", "Compose.draw", "FastDraw.text",
                 "_hit/ops", "App.part", "fast_pack", "put/PIL", "mixed/rain",
                 "compose/rain", "cache.clear", "cache.miss"]
    for name in SCENARIOS:
        report(name, results[name], stagelist)

    p, h, b = results["panel"][0], results["hdmi"][0], results["both"][0]
    get = lambda d, k: d.get(k, [0.0, 0])[0] / N
    sum_screens = get(p, "key") + get(p, "draw") + get(p, "damage") + get(p, "show") + \
        get(h, "key") + get(h, "draw") + get(h, "damage") + get(h, "show")
    both_core = get(b, "key") + get(b, "draw") + get(b, "damage") + get(b, "show")
    print("\n--- the gap ---")
    print(line("panel+hdmi core (key/draw/damage/show)", sum_screens))
    print(line("both core (one key, two screens)", both_core))
    print(line("EXTRA both - (panel+hdmi)", both_core - sum_screens))
    print(line("both wall - sum of scenario walls",
               results["both"][1] - results["panel"][1] - results["hdmi"][1]))
    print(line("both-rev wall - sum",
               results["both-rev"][1] - results["panel"][1] - results["hdmi"][1]))
    print("  (core excludes setup/resize; the wall numbers include them)")

    print("\n--- where the extra sits (per iteration, deltas both - panel - hdmi) ---")
    for k in ("setup", "resize", "key", "Compose.draw", "wrap", "FastDraw.text",
              "_hit/ops", "draw", "damage", "show", "fast_pack", "put/PIL"):
        delta = get(b, k) - get(p, k) - get(h, k)
        cn = lambda d: d.get(k, [0.0, 0])[1] / N
        print(line(k, delta,
                   cn(b) - cn(p) - cn(h) if k in ("wrap", "FastDraw.text", "_hit/ops") else None))

    print("\n--- pixels sent per iteration ---")
    for name in ("panel", "hdmi", "both"):
        d = results[name][0]
        print(f"  {name:10s} fast_pack {d.get('fast_pack.px', [0,0])[1]/N:10.0f} px "
              f"({d.get('fast_pack.calls', [0,0])[1]/N:4.1f} calls), "
              f"PIL put {d.get('put/PIL', [0,0])[1]/N:4.1f} calls, "
              f"setup {d.get('setup', [0,0])[1]/N:4.1f}, resize {d.get('resize', [0,0])[1]/N:4.1f}")

    print("\n--- per-call cost (PC ms/call; device Python work is roughly 6-10x slower) ---")
    for name in ("panel", "hdmi", "both"):
        d = results[name][0]
        def per(label):
            ms, cnt = d.get(label, [0.0, 0])
            return f"{ms/max(cnt,1):.4f}({cnt/N:.1f}/iter)"
        print(f"  {name:10s} setup {per('setup')}  resize {per('resize')}  "
              f"wrap {per('wrap')}  FastDraw.text {per('FastDraw.text')}  "
              f"Compose.draw {per('Compose.draw')}")

    if not args.no_profile:
        reset_page()
        profile_run("panel", frame_panel)
        reset_page()
        profile_run("hdmi", frame_hdmi)
        reset_page()
        profile_run("both", lambda: frame_both(False))
    time.strftime = _strftime
    return 0


if __name__ == "__main__":
    sys.exit(main())
