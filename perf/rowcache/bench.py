"""Benchmark: does a row-tile cache beat the current cs.List / cs.Entry draw at 1280x720?

Run:  python bench.py

The app modules are COPIED into ./app (their sha256 prefixes are printed at the top)
because ../../ is being edited while this runs; nothing outside perf/rowcache is touched.
The mock API, the post() builder and LONG are the ones from ../../test.py.
"""
import gc, hashlib, itertools, os, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "app"))

import cs as C

TMP = tempfile.mkdtemp()
C.CONF, C.UI = os.path.join(TMP, "c.json"), os.path.join(TMP, "ui.json")
C.OLD_CONF, C.OLD_UI = os.path.join(TMP, "c-old.json"), os.path.join(TMP, "ui-old.json")
import ui as U
import rowcache as RC

# the side-panel clock must not tick between two frames that are otherwise identical
_strftime = time.strftime
time.strftime = lambda fmt, *a, **k: "12:34" if fmt == "%H:%M" else _strftime(fmt, *a, **k)

# ---------------------------------------------------------------- the mock, from ../../test.py
LONG = ("# Head\n> quoted words here\n- one\n- two\n```\ncode()\n```\n![cat](https://bunker.cyberspace.online/x.png)\n"
        "end \U0001F600\U0001F600 of it\n" + "long words " * 60)


def post(n, **k):
    return dict(postId=f"p{n}", authorUsername=f"user{n}", content=f"Entry {n} with **bold** text and a [link](https://example.com). " * 3,
                topics=["test"], repliesCount=n, createdAt="2026-12-01T10:00:00Z", **k)


def reply(n):        # test.py's /replies row, made as long as its layout test makes it
    return dict(replyId=f"r{n}", authorUsername=f"rep{n}", content="A reply. " * 40,
                createdAt="2026-12-02T10:00:00Z", parentReplyId="r0" if n else None)


def raw(self, m, p, body, auth):
    b = p.split("?")[0]
    if b == "/v1/posts" and m == "GET":
        s = 20 if "cursor" in p else 0
        r = [post(n) for n in range(s, s + 20)]
        if not s:
            r[0].update(title="A test title", content=LONG)
            r[1]["contentWarning"] = "spiders"
            r[2].update(content=None, title=None, attachments=None, topics=None)
        return {"data": r, "cursor": None if s else "x"}
    if b.endswith("/replies") and m == "GET":
        return {"data": [dict(replyId=f"r{n}", authorUsername=f"rep{n}", content="A reply. " * 9,
                              createdAt="2026-12-02T10:00:00Z", parentReplyId="r0" if n else None) for n in range(3)],
                "cursor": None}
    return {"data": {}, "cursor": None}


C.Api.raw = raw

# ---------------------------------------------------------------- the two pages at 1280x720
C.PREF.update(theme="VT320", size="Normal", size_hdmi="Normal")
U.setup(1280, 720)
C.set_theme("Dark")
C.set_size("Normal")
a = U.App(1280, 720)

feed = C.List(a, "Feed", "/posts", a.post_row, a.open_post)
feed.items = [post(n) for n in range(20)]
feed.items[0].update(title="A test title", content=LONG)
feed.items[1]["contentWarning"] = "spiders"
feed.items[2].update(content=None, title=None, attachments=None, topics=None)
feed.loaded, feed.busy, feed.cursor = True, False, None
a.views, a.view, a.stack = [feed], 0, []

e = C.Entry(a, "p1", post(1))
for _ in range(200):
    a.pump()
    if not e.busy:
        break
    time.sleep(.01)
assert not e.busy, "the mock reply fetch never settled"
e.replies = [reply(n) for n in range(12)]
e.imgs["https://bunker.cyberspace.online/x.png"] = C.Image.new("RGB", (200, 90), (90, 120, 60))
e.busy, e.cursor, e.rows = False, None, None
e.layouts.clear()
e.layout()                            # wraps the rows now, so the scroll cycle below is known


# ---------------------------------------------------------------- scenario plumbing
def set_feed(sel=0, top=0):
    feed.sel, feed.top = sel, top
    feed.tops.clear()                 # the current draw remembers a top per screen size
    a.views, a.view, a.stack = [feed], 0, []


def set_entry(scroll=0, mark=0):
    e.scroll, e.mark = scroll, mark
    a.views, a.view, a.stack = [feed], 0, [e]


def draw_full():
    a.last = 0.0                      # an idle frame: the rain mask is drawn, as when no key was pressed
    a.draw()


def body_of(page):
    def fn():
        d = U.Draw(a.img, mask=a.mask)
        d.clip = (0, 0, C.W, C.H)
        d.rectangle((0, 0, C.W, C.H), fill=C.BG)
        page.draw(d)
    return fn


def keys_fn(keys):
    it = itertools.cycle(keys)

    def fn():
        a.key(next(it))
        a.draw()
    return fn


# whole-page steps from the top to the bottom of the entry and back, so the scroll is cyclic
M = max(1, (e.total - (C.BOT - C.TOP)) // (9 * C.LH))

SCENARIOS = [
    ("Feed  full frame",       draw_full,         lambda: set_feed()),
    ("Feed  body only",        body_of(feed),     lambda: set_feed()),
    ("Feed  selection move",   keys_fn(["down", "up"]), lambda: set_feed(3)),
    ("Feed  page scroll",      keys_fn(["right"] * 7 + ["left"] * 7), lambda: set_feed()),
    ("Entry full frame",       draw_full,         lambda: set_entry()),
    ("Entry body only",        body_of(e),        lambda: set_entry()),
    ("Entry mark move",        keys_fn(["n", "p"]), lambda: set_entry()),
    (f"Entry page scroll x{M}", keys_fn(["right"] * M + ["left"] * M), lambda: set_entry()),
]


def run(fn, setup, n=50, trials=3, warm=5):
    """n draws per trial, `trials` trials, mean ms per draw (process_time and perf_counter)."""
    hits = misses = 0
    walls, cpus = [], []
    for _ in range(trials):
        setup()
        for _ in range(warm):
            fn()
        gc.collect()
        RC.reset_stats()
        gc.disable()
        w0, c0 = time.perf_counter(), time.process_time()
        for _ in range(n):
            fn()
        w, c = time.perf_counter() - w0, time.process_time() - c0
        gc.enable()
        walls.append(w / n * 1000)
        cpus.append(c / n * 1000)
        hits += RC.STATS["hit"]
        misses += RC.STATS["miss"]
    return dict(wall=sum(walls) / len(walls), cpu=sum(cpus) / len(cpus),
                hit=(100.0 * hits / (hits + misses)) if hits + misses else None, miss=misses // trials)


def cold(fn, setup, reps=8):
    """One draw with every cache empty: the first frame after a start / theme / size change."""
    ts = []
    for _ in range(reps):
        setup()
        C.FastDraw.cache.clear()
        RC.clear_caches(feed, e)
        gc.collect()
        t0 = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t0) * 1000)
    return sum(ts) / len(ts)


class Count:
    """Counts the draw calls and the pixel-boxes a page draw really touches."""
    def __enter__(self):
        self.text, self.other, self.px = 0, 0, 0
        o = (C.FastDraw.text, C.FastDraw.rectangle, C.FastDraw.line, C.FastDraw.touch)
        self.o = o
        s = self

        def text(d, xy, t, fill=None, font=None, *a, **k):
            if t and t.strip():
                s.text += 1
                s.px += (int(font.getlength(t)) + 4) * (sum(font.getmetrics()) + 2)
            return o[0](d, xy, t, fill=fill, font=font, *a, **k)

        def rectangle(d, xy, **k):
            b = C._rect(xy)
            s.other += 1
            s.px += (b[2] - b[0] + 1) * (b[3] - b[1] + 1)
            return o[1](d, xy, **k)

        def line(d, xy, **k):
            b = C._seg(xy, k.get("width", 1))
            s.other += 1
            s.px += max(1, b[2] - b[0]) * max(1, b[3] - b[1])
            return o[2](d, xy, **k)

        def touch(d, box, key=None):
            b = tuple(int(round(v)) for v in box)
            s.other += 1
            s.px += max(1, b[2] - b[0]) * max(1, b[3] - b[1])
            return o[3](d, box, key)

        C.FastDraw.text, C.FastDraw.rectangle, C.FastDraw.line, C.FastDraw.touch = text, rectangle, line, touch
        return self

    def __exit__(self, *exc):
        C.FastDraw.text, C.FastDraw.rectangle, C.FastDraw.line, C.FastDraw.touch = self.o
        return False


def count_body(page):
    """Steady-state body draw: how many calls and pixel-ops does it cost?"""
    d = U.Draw(a.img, mask=a.mask)
    d.clip = (0, 0, C.W, C.H)
    d.rectangle((0, 0, C.W, C.H), fill=C.BG)
    page.draw(d)                      # warm: the prototype's tiles, the current draw's glyphs
    RC.reset_stats()
    with Count() as c:
        page.draw(d)                 # tiles are warm: only blits here for the prototype
    return dict(text=c.text, other=c.other, px=c.px,
                blits=RC.STATS["blits"], blit_px=RC.STATS["px"])


def shot(setup):
    """One frame's pixels + rain mask, with every cached frame part redrawn."""
    setup()
    a.last = 0.0
    a.sigs.clear()
    a.draw()
    return a.frame.tobytes(), a.mask.tobytes()


def snapshots():
    out = [shot(lambda: set_feed()), shot(lambda: set_feed(1)),
           shot(lambda: set_entry()), shot(lambda: set_entry(600))]
    C.set_theme("Light")             # a theme change must drop every tile
    out.append(shot(lambda: set_feed()))
    C.set_theme("Dark")
    return out


def cache_bytes(*pages):
    """How much RAM the tiles hold right now (RGB + the L mask)."""
    n = 0
    for p in pages:
        got = getattr(p, "_rc", None)
        if got:
            for img, msk in got[1].values():
                n += img.width * img.height * 4
    return n


def main():
    print("cyberspace row-cache benchmark, 1280x720 (HDMI path), theme Dark, size Normal")
    for f in ("cs.py", "ui.py", "more.py", "test.py"):
        p = os.path.join(HERE, "app", f)
        print(f"  app/{f:8s} sha256 {hashlib.sha256(open(p, 'rb').read()).hexdigest()[:12]}")
    print(f"  python {sys.version.split()[0]}, PIL {__import__('PIL').__version__}, "
          f"font {C.F.getname()}, body {C.W}x{C.H}, rows {3 * C.LH + 4}px, "
          f"{max(1, (C.BOT - C.TOP) // (3 * C.LH + 4))} list rows / "
          f"{(C.BOT - C.TOP) // C.LH} entry lines on screen")
    e.layout()
    print(f"  feed {len(feed.items)} posts, entry {e.total}px of text in {len(e.rows)} rows, "
          f"page {C.BOT - C.TOP}px (scroll x{M} per cycle)\n")

    # ---- baseline
    base_snaps = snapshots()
    base = [run(fn, setup) for _, fn, setup in SCENARIOS]
    base_cold = {lab: cold(fn, setup) for lab, fn, setup in SCENARIOS if "full" in lab}
    base_count = {lab: count_body(page) for lab, page in (("Feed", feed), ("Entry", e))}

    # ---- prototype
    RC.patch()
    RC.clear_caches(feed, e)
    prot_snaps = snapshots()
    prot = [run(fn, setup) for _, fn, setup in SCENARIOS]
    prot_cold = {lab: cold(fn, setup) for lab, fn, setup in SCENARIOS if "full" in lab}
    prot_count = {lab: count_body(page) for lab, page in (("Feed", feed), ("Entry", e))}

    # ---- pixels: the prototype must be bit-for-bit the current draw
    print("pixel check (frame + rain mask):")
    names = ["feed sel=0", "feed sel=1", "entry scroll=0", "entry scroll=600", "feed, Light theme"]
    ok = True
    for n_, b, p in zip(names, base_snaps, prot_snaps):
        same = b == p
        ok &= same
        print(f"  {'SAME' if same else 'DIFF'}  {n_}"
              + ("" if same else f"  (frame {b[0] == p[0]}, mask {b[1] == p[1]})"))
    print()

    # ---- results
    print(f"{'scenario':24s} {'base cpu':>8s} {'base wall':>9s} {'cache cpu':>9s} {'cache wall':>10s} "
          f"{'wall x':>7s} {'hit':>6s} {'miss':>5s}")
    for (lab, _, _), b, p in zip(SCENARIOS, base, prot):
        hit = "-" if p["hit"] is None else f"{p['hit']:.0f}%"
        print(f"{lab:24s} {b['cpu']:8.2f} {b['wall']:9.2f} {p['cpu']:9.2f} {p['wall']:10.2f} "
              f"{b['wall'] / p['wall']:6.2f}x {hit:>6s} {p['miss']:5d}")
    print(f"\ncold first draw (glyph cache + tiles empty, ms):  "
          + "  ".join(f"{k.split()[0]}: {base_cold[k]:.1f} -> {prot_cold[k]:.1f}" for k in base_cold))
    print("\nsteady-state body draw, calls and pixel-ops per frame:")
    for lab in base_count:
        b, p = base_count[lab], prot_count[lab]
        print(f"  {lab:6s} current : {b['text']:3d} text + {b['other']:3d} other calls, {b['px']:7d} px")
        print(f"  {lab:6s} cached  : {p['text']:3d} text + {p['other']:3d} other calls, "
              f"{p['blits']:3d} blits, {p['px'] + p['blit_px']:7d} px")
    print(f"\ntiles held after the last draw: {cache_bytes(feed, e) / 1e6:.1f} MB "
          f"(feed {len(getattr(feed, '_rc', ({}, {}))[1]) if hasattr(feed, '_rc') else 0} + "
          f"entry {len(getattr(e, '_rc', ({}, {}))[1]) if hasattr(e, '_rc') else 0} tiles)")
    print(f"\n{'ALL FRAMES IDENTICAL' if ok else 'FRAME DIFFERENCE FOUND'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
