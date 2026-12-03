#!/usr/bin/env python3
"""ZeroJ-style low-res base + full-res text overlay for Cyberspace's 1280x720 HDMI screen.

Local PC benchmark only: it snapshots the real app modules into ./app (read-only copies of
../../, because that tree is being edited while this runs), mocks the API (no network),
writes nothing outside perf/lowres and never touches the device.

Measured on this PC:
  A  current path  : full-res draw at 1280x720 + BGRX pack (the test-harness path; the
                     row-tile cache in tiles.py is active, as cs.py installs it)
  B  low-res base  : ui.setup(640, 360) (BIG, K = 0.5) draw, then NEAREST / BILINEAR
                     upscale 640x360 -> 1280x720 + BGRX pack
  C  text overlay  : the low-res draw's text, painted at 2x positions with 2x fonts
                     onto the upscaled base (czdj.py FastDraw/HIRES style). The base is
                     drawn with text held out (FastDraw.bitmap suppressed, so row tiles
                     bake shapes only); the overlay text is reconstructed from the
                     frame's draw ops — direct "t" text and "rc" row-tile strings — the
                     way a persistent overlay list (czdj's ovc) would carry it.

The device is estimated from the profiler's numbers (full-res feed/entry draw 45-50 ms,
full-body pack 20-30 ms) with the assumptions printed in the device section.

Run:  python perf/lowres/lowres.py
"""
import contextlib, ctypes, gc, hashlib, os, py_compile, shutil, sys, tempfile, time
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, "..", ".."))   # the live tree (native/*.dll lives here)
SNAP = os.path.join(HERE, "app")                        # frozen copy of the app under test
FILES = ("cs.py", "ui.py", "more.py", "display.py", "tiles.py")

os.makedirs(SNAP, exist_ok=True)
for _f in FILES:                                        # snapshot, then compile-check it
    shutil.copyfile(os.path.join(APP, _f), os.path.join(SNAP, _f))
    py_compile.compile(os.path.join(SNAP, _f), doraise=True)
sys.path.insert(0, SNAP)                                # the snapshot wins the import

N, WARM, COLD = 30, 6, 5                     # timed frames, warm-up frames, cold reps
NEAR, BIL = Image.Resampling.NEAREST, Image.Resampling.BILINEAR

import cs as C
TMP = tempfile.mkdtemp(prefix="cz-lowres-")
C.CONF, C.UI = os.path.join(TMP, "c.json"), os.path.join(TMP, "ui.json")   # no token, no network
C.OLD_CONF, C.OLD_UI = os.path.join(TMP, "c-old.json"), os.path.join(TMP, "ui-old.json")
import ui as U

# the side-panel clock must not tick between otherwise identical frames
_strftime = time.strftime
time.strftime = lambda fmt, *a, **k: "12:34" if fmt == "%H:%M" else _strftime(fmt, *a, **k)

# ---------------------------------------------------------------- mock API (from ../../test.py)
LONG = ("# Head\n> quoted words here\n- one\n- two\n```\ncode()\n```\n![cat](https://bunker.cyberspace.online/x.png)\n"
        "end \U0001F600\U0001F600 of it\n" + "long words " * 60)


def post(n, **k):
    return dict(postId=f"p{n}", authorUsername=f"user{n}",
                content=f"Entry {n} with **bold** text and a [link](https://example.com). " * 3,
                topics=["test"], repliesCount=n, createdAt="2026-12-01T10:00:00Z", **k)


def reply(n, words=40):
    return dict(replyId=f"r{n}", authorUsername=f"rep{n}", content="A reply. " * words,
                createdAt="2026-12-02T10:00:00Z", parentReplyId="r0" if n else None)


def raw(self, m, p, body, auth):
    b = p.split("?")[0]
    if b.endswith("/replies") and m == "GET":
        return {"data": [reply(n, 9) for n in range(3)], "cursor": None}
    if b.startswith("/v1/posts/") and m == "GET":
        return {"data": post(1)}
    if b == "/v1/posts" and m == "GET":
        return {"data": [post(n) for n in range(20)], "cursor": None}
    return {"data": {}, "cursor": None}


C.Api.raw = raw

# ---------------------------------------------------------------- the two pages, built once
C.PREF.update(theme="VT320", size="Normal", size_hdmi="Normal", rain="on")
U.setup(640, 360)                            # BIG, K = 0.5: the low-res design grid
a = U.App(640, 360)

feed = C.List(a, "Feed", "/posts", a.post_row, a.open_post)
feed.items = [post(n) for n in range(20)]
feed.items[0].update(title="A test title", content=LONG)
feed.items[1]["contentWarning"] = "spiders"
feed.items[2].update(content=None, title=None, attachments=None, topics=None)
feed.loaded, feed.busy, feed.cursor = True, False, None
a.views, a.view, a.stack = [feed], 0, []

e = C.Entry(a, "p1", post(1))
for _ in range(200):                         # let the mock reply fetch settle
    a.pump()
    if not e.busy:
        break
    time.sleep(.01)
assert not e.busy, "the mock reply fetch never settled"
e.e = dict(post(1), title="A test entry title",
           content=post(1)["content"] + "\n![cat](https://bunker.cyberspace.online/x.png)")
e.replies = [reply(n) for n in range(12)]
e.imgs["https://bunker.cyberspace.online/x.png"] = Image.new("RGB", (200, 90), (90, 120, 60))
e.busy, e.cursor, e.rows = False, None, None
e.layouts.clear()

FONTMAP = {}                                 # id(font) -> font, filled by every text() call
OVM = {}                                     # (text, id(font2x)) -> full-resolution glyph mask
F2X = {}                                     # id(font) -> the 2x font

# ---------------------------------------------------------------- font registry + hold-out
_orig_text = C.FastDraw.text


def _text(self, xy, text, fill=None, font=None, *a, **k):
    """Permanent wrapper: remembers the font objects the ops will name by id()."""
    if font is not None:
        FONTMAP[id(font)] = font
    return _orig_text(self, xy, text, fill=fill, font=font, *a, **k)


C.FastDraw.text = _text


class hold_text:
    """The base pass: FastDraw.text keeps its glyph cache, its op record and its rain-mask
    write, but paints no pixels — so chrome text and row-tile builds bake shapes only.
    (FastDraw.text is the only caller of FastDraw.bitmap in the app.)"""
    def __enter__(self):
        self._b = C.FastDraw.bitmap
        C.FastDraw.bitmap = lambda self, xy, bitmap, fill=None: None
        return self

    def __exit__(self, *exc):
        C.FastDraw.bitmap = self._b
        return False


# ---------------------------------------------------------------- full-resolution overlay text
def font2x(f):
    """The same text at full size: the low-res font doubled (the layout was measured with
    the small font, so the doubled width always fits the low-res line breaks)."""
    k = id(f)
    g = F2X.get(k)
    if g is None:
        style = (f.getname()[1] or "") if hasattr(f, "getname") else ""
        g = F2X[k] = C.mono("bold" in style.lower(), int(round(getattr(f, "size", 11) * 2)))
    return g


def glyph(t, f):
    """A cached alpha mask of t in the full-size font (cs.FastDraw.text's recipe)."""
    k = (t, id(f))
    m = OVM.get(k)
    if m is None:
        if len(OVM) > 4000:
            OVM.clear()
        m = Image.new("L", (int(f.getlength(t)) + 4, sum(f.getmetrics()) + 2))
        ImageDraw.Draw(m).text((0, 0), t, font=f, fill=255)
        OVM[k] = m
    return m


RC_OTHER = 0                                 # unrecognized "rc" op shapes (tiles.py drift)


def overlay_calls():
    """The frame's full-resolution text layer, reconstructed from the draw's ops:
    direct text ("t", ...) at its frame box, row tiles ("rc", ...) as the strings their
    builder drew (tiles._paint_list / _paint_text / _paint_head). A row drawn straight
    (some tiles.py versions do that for the selection) already carries "t" ops inside
    its box, so its "rc" damage op is skipped — the rule is the overlap, not the key
    shape, so it survives tiles.py changing. Returns (x, y, text, fill, font, clip_box)
    in low-res frame coordinates, row order."""
    global RC_OTHER
    t_boxes = [box for k, box in a.ops_all if k and k[0] == "t"]

    def straight(box):
        return any(b[0] < box[2] and box[0] < b[2] and b[1] < box[3] and box[1] < b[3]
                   for b in t_boxes)

    out = []
    for k, box in a.ops_all:
        if not k:
            continue
        if k[0] == "t":                                  # chrome, center(), straight rows
            f = FONTMAP.get(k[4])
            if f is not None and str(k[3]).strip():
                out.append((box[0], box[1], k[3], k[5], f, None))
        elif k[0] == "rc":
            if straight(box):                            # its "t" ops are already in the layer
                continue
            if len(k) == 4:                              # List row: (y, sel, row)
                x0, y0 = box[0], box[1]
                hd, rt, aa, bb = k[3]
                if str(hd).strip():
                    out.append((x0 + 5, y0 + 1, hd[:C.COLS - len(rt) - 1], C.CODE, C.FB, box))
                if str(rt).strip():
                    out.append((x0 + C.W - 5 - C.F.getlength(rt), y0 + 1, rt, C.DIM, C.F, box))
                if str(aa).strip():
                    out.append((x0 + 5, y0 + 1 + C.LH, aa[:C.COLS], C.FG, C.F, box))
                if str(bb).strip():
                    out.append((x0 + 5, y0 + 1 + 2 * C.LH, bb[:C.COLS], C.DIM, C.F, box))
            elif k[2] == "t":                            # Entry text row tile
                if str(k[4]).strip():
                    out.append((box[0] + 5, box[1], k[4], k[5], C.FB if k[6] else C.F, box))
            elif k[2] == "h":                            # Entry head row (y, "h", h, text, on)
                if str(k[4]).strip():
                    out.append((box[0] + 5, box[1], k[4][:C.COLS], C.CODE, C.FB, box))
            else:
                RC_OTHER += 1
    out.sort(key=lambda c: (c[1], c[0]))                 # row order, as the plain draw paints
    return out


def mask2x(c):
    """(pos, mask) of one overlay call at full resolution (2x position, 2x font, so the
    mask is already full-size), clipped to its row tile (the tile clipped the glyph);
    None when the glyph lies wholly outside."""
    x, y, t, fill, font, clip = c
    m = glyph(t, font2x(font))
    x, y, w, h = x * 2, y * 2, m.width, m.height
    if clip:
        x0, y0 = max(x, clip[0] * 2), max(y, clip[1] * 2)
        x1, y1 = min(x + w, clip[2] * 2), min(y + h, clip[3] * 2)
        if x1 <= x0 or y1 <= y0:
            return None
        if (x0, y0, x1, y1) != (x, y, x + w, y + h):
            m = m.crop((x0 - x, y0 - y, x1 - x, y1 - y))
            x, y = x0, y0
    return (x, y), m


def render_text(layer, lm, calls):
    """Text draw at 1280x720: every held-out string at 2x with the 2x font, into an RGB
    layer and its L mask (the czdj himask render). Returns the blits drawn."""
    d, dm = ImageDraw.Draw(layer), ImageDraw.Draw(lm)
    n = 0
    for c in calls:
        got = mask2x(c)
        if got:
            pos, m = got
            d.bitmap(pos, m, fill=c[3])
            dm.bitmap(pos, m, fill=255)
            n += 1
    return n


def paint_overlays(im, calls):
    """Composite fused with the text draw (what czdj's C compositor does): each overlay
    glyph mask blitted straight onto the upscaled base. Returns the blits drawn."""
    d = ImageDraw.Draw(im)
    n = 0
    for c in calls:
        got = mask2x(c)
        if got:
            d.bitmap(*got, fill=c[3])
            n += 1
    return n


# ---------------------------------------------------------------- plumbing
def use(size, rain=True):
    """Switch the app to one screen size (a size change restyles, as the real app does);
    a.last = 0 -> an idle frame (rain mask work included)."""
    C.PREF["rain"] = "on" if rain else "off"
    U.setup(*size, reload=False)
    a.resize(*size)
    a.restyle()
    a.last = 0.0


def set_page(which):
    a.views, a.view = [feed], 0
    a.stack = [] if which == "feed" else [e]


def clear_caches():
    C.FastDraw.cache.clear()                 # glyph bitmaps (page data caches stay warm)
    OVM.clear()
    for pg in (feed, e):                     # the row-tile cache (tiles.py, per stamp)
        book = getattr(pg, "_rc", None)
        if book is not None:
            book.clear()
    for st in a.buf.values():                # the cached frame parts (head/side/foot/body)
        st["sigs"].clear()
        st["parts"].clear()


def run(fn, n=N, warm=WARM):
    for _ in range(warm):
        fn()
    gc.collect()
    w0, c0 = time.perf_counter(), time.process_time()
    for _ in range(n):
        fn()
    return (time.perf_counter() - w0) / n * 1000, (time.process_time() - c0) / n * 1000


def cold_run(fn, reps=COLD):
    ts = []
    for _ in range(reps):
        clear_caches()
        gc.collect()
        t0 = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t0) * 1000)
    return sum(ts) / len(ts)


RESULTS = []


def bench(group, label, fn, *, size, page_, rain=True, patch=None, cold=True):
    use(size, rain)
    set_page(page_)
    with (patch() if patch else contextlib.nullcontext()):
        clear_caches()
        wall, cpu = run(fn)
        cv = cold_run(fn) if cold else None
    RESULTS.append((group, label, wall, cpu, cv))
    print(f"  {label:52s} {wall:8.2f} {cpu:8.2f} " + (f"{cv:8.2f}" if cv is not None else f"{'-':>8s}"))


# ---------------------------------------------------------------- the frame functions
def f_draw():                                a.draw()


def f_full_pack():
    return a.draw().tobytes("raw", "BGRX")


def f_low_up_pack():
    a.draw()
    return a.frame.resize((1280, 720), NEAR).tobytes("raw", "BGRX")


def make_overlay_pack(filter_):
    def fn():
        a.draw()                             # base: shapes only (text held out)
        up = a.frame.resize((1280, 720), filter_)
        paint_overlays(up, overlay_calls())
        return up.tobytes("raw", "BGRX")
    return fn


def f_base():                                # the base pass alone: shapes, text held out
    a.draw()


def main():
    print("cyberspace low-res base + full-res text overlay - PC benchmark "
          "(no device, no network, app files read-only)")
    print(f"  python {sys.version.split()[0]}, PIL {__import__('PIL').__version__}, "
          f"font {C.F.getname()} {C.F.size}px")
    for f in FILES:
        p = os.path.join(SNAP, f)
        print(f"  {f:12s} sha256 {hashlib.sha256(open(p, 'rb').read()).hexdigest()[:12]}"
              + ("  (row-tile cache, installed by cs.py)" if f == "tiles.py" else ""))
    print(f"  low-res 640x360 (BIG K=0.5): body {C.W}x{C.H}, Normal {C.SIZES['Normal']}px, "
          f"LH {C.LH}, list row {3 * C.LH + 4}px, COLS {C.COLS}")
    U.setup(1280, 720, reload=False)
    print(f"  full-res 1280x720 (K=1.0):  body {C.W}x{C.H}, Normal {C.SIZES['Normal']}px, "
          f"LH {C.LH}, list row {3 * C.LH + 4}px, COLS {C.COLS}")
    print(f"  feed 20 posts, entry 1 + 12 replies;  warmups {WARM}, timed {N}, cold {COLD} "
          f"(frame-part, glyph and row-tile caches emptied)\n")

    # -------------------------------------------------- draws, rain mask ON (as the profiler)
    print("draws, rain mask ON (steady = warm glyph + tile caches, cached chrome parts; cold = everything):")
    for page_ in ("feed", "entry"):
        bench("draw", f"current 1280x720 {page_.title()} draw", f_draw,
              size=(1280, 720), page_=page_)
    for page_ in ("feed", "entry"):
        bench("draw", f"low 640x360 {page_.title()} draw (text in base)", f_draw,
              size=(640, 360), page_=page_)
    for page_ in ("feed", "entry"):
        bench("draw", f"low base {page_.title()} (text held out)", f_base,
              size=(640, 360), page_=page_, patch=hold_text)

    # -------------------------------------------------- draws, rain OFF (key-burst path)
    print("\ndraws, rain OFF (a key burst skips the mask work):")
    for page_ in ("feed", "entry"):
        bench("draw-norain", f"current 1280x720 {page_.title()} draw (rain off)", f_draw,
              size=(1280, 720), page_=page_, rain=False)
    for page_ in ("feed", "entry"):
        bench("draw-norain", f"low 640x360 {page_.title()} draw (rain off)", f_draw,
              size=(640, 360), page_=page_, rain=False)
    for page_ in ("feed", "entry"):
        bench("draw-norain", f"low base {page_.title()} (rain off)", f_base,
              size=(640, 360), page_=page_, rain=False, patch=hold_text)

    # -------------------------------------------------- single steps
    print("\nsingle steps (steady; feed inputs, overlay calls from a full redraw):")
    use((640, 360)); set_page("feed"); clear_caches()
    with hold_text():
        a.draw()                              # every cache empty: the full text layer
        base = a.frame.copy()
        full_calls = overlay_calls()
    use((1280, 720)); set_page("feed"); clear_caches()
    a.draw()
    full = a.frame.copy()

    layer = Image.new("RGB", (1280, 720), (0, 0, 0))
    lm = Image.new("L", (1280, 720), 0)
    render_text(layer, lm, full_calls)        # warm OVM once
    up0 = base.resize((1280, 720), NEAR)
    up1 = base.resize((1280, 720), NEAR)

    def s_pack_pil():
        return full.tobytes("raw", "BGRX")

    lib, dst_buf, src_ptr = None, None, None

    def s_pack_c():
        # dst_stride is in pixels, src_stride in bytes (native/czfast.c, as display.py passes them)
        return lib.cz_pack_bgrx(dst_buf, 1280, 0, 0, 1280, 720, src_ptr, 1280 * 3)

    try:
        lib = ctypes.CDLL(os.path.join(APP, "native", "czfast.dll"))
        U8P, Z = ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t
        lib.cz_pack_bgrx.argtypes = [U8P, Z, Z, Z, Z, Z, U8P, Z]
        dst_buf = (ctypes.c_uint8 * (1280 * 720 * 4))()
        src_bytes = full.tobytes()
        src_ptr = ctypes.cast(ctypes.c_char_p(src_bytes), U8P)
        s_pack_c()                            # warm
        pil_b, nat_b = full.tobytes("raw", "BGRX"), bytes(dst_buf)
        same = (pil_b[0::4] == nat_b[0::4] and pil_b[1::4] == nat_b[1::4]
                and pil_b[2::4] == nat_b[2::4])
        print(f"  native cz_pack_bgrx RGB == PIL tobytes BGRX: {same} "
              f"(X byte: PIL {pil_b[3]}, native {nat_b[3]})")
    except (OSError, AttributeError) as ex:
        lib = None
        print(f"  native pack skipped: {ex}")

    bench("step", "pack 1280x720 (PIL tobytes BGRX)", s_pack_pil, size=(1280, 720),
          page_="feed", cold=False)
    if lib:
        bench("step", "pack 1280x720 (native cz_pack_bgrx)", s_pack_c, size=(1280, 720),
              page_="feed", cold=False)
    bench("step", "pack 640x360 (PIL tobytes BGRX)",
          lambda: base.tobytes("raw", "BGRX"), size=(640, 360), page_="feed", cold=False)
    bench("step", "upscale 640x360 -> 1280x720 NEAREST",
          lambda: base.resize((1280, 720), NEAR), size=(640, 360), page_="feed", cold=False)
    bench("step", "upscale 640x360 -> 1280x720 BILINEAR",
          lambda: base.resize((1280, 720), BIL), size=(640, 360), page_="feed", cold=False)
    bench("step", "text draw at 2x -> overlay layer",
          lambda: render_text(layer, lm, full_calls), size=(640, 360), page_="feed", cold=False)
    bench("step", "text draw at 2x, cold (glyph masks built)",
          lambda: render_text(layer, lm, full_calls), size=(640, 360), page_="feed")
    bench("step", "composite overlay layer -> base (masked paste)",
          lambda: up0.paste(layer, (0, 0), lm), size=(640, 360), page_="feed", cold=False)
    bench("step", "overlay paint onto base (fused glyph blits)",
          lambda: paint_overlays(up1, full_calls), size=(640, 360), page_="feed", cold=False)
    print(f"  overlay text calls (feed, full redraw): {len(full_calls)}")
    use((640, 360)); set_page("entry"); clear_caches()
    with hold_text():
        a.draw()
    print(f"  overlay text calls (entry, full redraw): {len(overlay_calls())}")

    # -------------------------------------------------- whole paths, end to end
    print("\nwhole paths, end to end (draw -> ... -> BGRX bytes of the 1280x720 frame):")
    for page_ in ("feed", "entry"):
        bench("path", f"CURRENT {page_.title()}: full draw + pack", f_full_pack,
              size=(1280, 720), page_=page_)
    for page_ in ("feed", "entry"):
        bench("path", f"LOW pure {page_.title()}: draw + NEAREST + pack", f_low_up_pack,
              size=(640, 360), page_=page_)
    for page_ in ("feed", "entry"):
        bench("path", f"LOW+text {page_.title()}: base + NEAREST + overlay + pack",
              make_overlay_pack(NEAR), size=(640, 360), page_=page_, patch=hold_text)
    for page_ in ("feed", "entry"):
        bench("path", f"LOW+text {page_.title()}: base + BILINEAR + overlay + pack",
              make_overlay_pack(BIL), size=(640, 360), page_=page_, patch=hold_text)

    R = {(g, l): (w, c, k) for g, l, w, c, k in RESULTS}
    get = lambda label: R[("path", label)]

    # -------------------------------------------------- ratios and bytes
    print("\nratios (PC, steady wall):")
    for page_ in ("feed", "entry"):
        cur = get(f"CURRENT {page_.title()}: full draw + pack")[0]
        low = get(f"LOW pure {page_.title()}: draw + NEAREST + pack")[0]
        ovl = get(f"LOW+text {page_.title()}: base + NEAREST + overlay + pack")[0]
        print(f"  {page_.title():6s} CURRENT {cur:6.2f} ms | LOW pure {low:6.2f} ms "
              f"({cur / low:4.2f}x) | LOW+text {ovl:6.2f} ms ({cur / ovl:4.2f}x)")
    for page_ in ("feed", "entry"):
        d_full = R[("draw", f"current 1280x720 {page_.title()} draw")][0]
        d_low = R[("draw", f"low 640x360 {page_.title()} draw (text in base)")][0]
        d_base = R[("draw", f"low base {page_.title()} (text held out)")][0]
        print(f"  {page_.title():6s} draw only: full {d_full:6.2f} ms | low {d_low:6.2f} ms "
              f"({d_full / d_low:4.2f}x) | low base (no text) {d_base:6.2f} ms "
              f"({d_full / d_base:4.2f}x)")

    print("\nbytes (one frame):")
    print(f"  640x360  RGB {640 * 360 * 3:>9,}   BGRX {640 * 360 * 4:>9,}   "
          f"L mask {640 * 360:>9,}")
    print(f"  1280x720 RGB {1280 * 720 * 3:>9,}   BGRX {1280 * 720 * 4:>9,}   "
          f"L mask {1280 * 720:>9,}")
    print(f"  the HDMI path always ships BGRX 1280x720 = {1280 * 720 * 4:,} bytes; "
          f"the low-res base is 4x smaller before the upscale")

    # -------------------------------------------------- pictures
    print("\npictures:")
    for which in ("feed", "entry"):
        p = [snapshot(which, "full"), snapshot(which, "low"), snapshot(which, "base"),
             snapshot(which, "ov"), snapshot(which, "ovb")]
        labels = ["A  current: full-res draw at 1280x720",
                  "B  low 640x360 draw -> NEAREST x2 (text stays blocky)",
                  "C  shapes-only base -> NEAREST x2 (what the overlay sits on)",
                  "D  NEAREST x2 base + full-res text overlay (the prototype)",
                  "E  BILINEAR x2 base + full-res text overlay"]
        stack(p, labels, os.path.join(HERE, f"compare-{which}.png"), box=(0, 0, 1000, 700))
        stack([p[0], p[3], p[4]], [labels[0], labels[3], labels[4]],
              os.path.join(HERE, f"zoom-{which}.png"), box=(330, 40, 730, 300), zoom=2)
        print(f"  compare-{which}.png, zoom-{which}.png")

    # -------------------------------------------------- device estimate
    device_estimate(R)

    if RC_OTHER:
        print(f"\n  note: {RC_OTHER} unrecognized row-op shapes were skipped in overlay_calls "
              f"(tiles.py changed shape?)")
    C.PREF["rain"] = "on"
    return 0


# ---------------------------------------------------------------- comparison pictures
def snapshot(which, mode):
    """One complete frame (every cache cleared) as the pictures show it."""
    clear_caches()
    if mode == "full":
        use((1280, 720)); set_page(which)
        return a.draw().copy()
    use((640, 360)); set_page(which)
    if mode == "low":
        return a.draw().resize((1280, 720), NEAR)
    with hold_text():
        a.draw()
    if mode == "base":
        return a.frame.resize((1280, 720), NEAR)
    up = a.frame.resize((1280, 720), NEAR if mode == "ov" else BIL)
    paint_overlays(up, overlay_calls())
    return up


def stack(images, labels, path, box=None, zoom=1):
    try:
        lab_f = ImageFont.truetype("DejaVuSansMono.ttf", 15)
    except OSError:
        lab_f = ImageFont.load_default()
    rows = []
    for im, lab in zip(images, labels):
        c = im.crop(box) if box else im
        if zoom != 1:
            c = c.resize((c.width * zoom, c.height * zoom), NEAR)
        bar = Image.new("RGB", (c.width, 26), (24, 24, 24))
        ImageDraw.Draw(bar).text((6, 5), lab, font=lab_f, fill=(240, 240, 240))
        rows += [bar, c]
    out = Image.new("RGB", (rows[0].width, sum(r.height for r in rows)), (0, 0, 0))
    y = 0
    for r in rows:
        out.paste(r, (0, y))
        y += r.height
    out.save(path)


# ---------------------------------------------------------------- device estimate
DEV_DRAW = (45.0, 50.0)      # profiler: feed/entry draw at 1280x720
DEV_PACK = (20.0, 30.0)      # profiler: full-body pack (Python tobytes BGRX)
DEV_CROP = 14.0              # profiler: full-body native send crops (~14 ms)


def device_estimate(R):
    g = lambda grp, lab: R[(grp, lab)][0]
    full = (g("draw", "current 1280x720 Feed draw") + g("draw", "current 1280x720 Entry draw")) / 2
    pack = g("step", "pack 1280x720 (PIL tobytes BGRX)")
    k_draw = (DEV_DRAW[0] / full, DEV_DRAW[1] / full)      # python-driven draw work
    k_pix = (DEV_PACK[0] / pack, DEV_PACK[1] / pack)       # single big PIL C operations

    def scaled(x, k):
        return x * k[0], x * k[1]

    print("\ndevice estimate (assumptions stated):")
    print("  given by the profiler on the device: full-res feed/entry draw 45-50 ms,")
    print("  full-body pack 20-30 ms (Python tobytes), send crops ~14 ms")
    print("  note: STATUS.md says 14-18 ms of that 45-50 was the feed row rebuild, now")
    print("  cached; every k_draw-scaled number below would drop ~30% with that in mind.")
    print("  assumptions:")
    print("   1. python-driven draw work scales by (45..50)/PC-draw: same code, same call mix")
    print("   2. single PIL C operations (resize, paste, tobytes) scale by (20..30)/PC-pack")
    print("   3. the pack is always of the final 1280x720 frame -> 20-30 ms unless a C")
    print("      compositor writes the framebuffer directly (czdj's hd_frame does)")
    print(f"   4. PC: full draw {full:.1f} ms -> k_draw {k_draw[0]:.1f}..{k_draw[1]:.1f}x, "
          f"pack {pack:.1f} ms -> k_pix {k_pix[0]:.1f}..{k_pix[1]:.1f}x")

    rows = []
    rows.append(("CURRENT full draw + pack (+crops)",
                 DEV_DRAW[0] + DEV_PACK[0] + DEV_CROP, DEV_DRAW[1] + DEV_PACK[1] + DEV_CROP))
    for page_ in ("Feed", "Entry"):
        d = g("draw", f"low 640x360 {page_} draw (text in base)")
        u = g("step", "upscale 640x360 -> 1280x720 NEAREST")
        dl, dh = scaled(d, k_draw)
        ul, uh = scaled(u, k_pix)
        rows.append((f"LOW pure {page_}: draw + upscale + pack",
                     dl + ul + DEV_PACK[0], dh + uh + DEV_PACK[1]))
    for page_ in ("Feed", "Entry"):
        b = g("draw", f"low base {page_} (text held out)")
        u = g("step", "upscale 640x360 -> 1280x720 NEAREST")
        p = g("step", "overlay paint onto base (fused glyph blits)")
        bl, bh = scaled(b, k_draw)
        ul, uh = scaled(u, k_pix)
        pl, ph = scaled(p, k_draw)
        rows.append((f"LOW+text {page_}: base + upscale + glyph paint + pack (all PIL)",
                     bl + ul + pl + DEV_PACK[0], bh + uh + ph + DEV_PACK[1]))
        rows.append((f"LOW+text {page_}: base + one fused C pass (scale+blend+pack)",
                     bl + 10.0, bh + 30.0))     # assumption 5 below
    print("   5. a fused C pass (nearest-scale + overlay blend + BGRX write, no Python")
    print("      round-trip) is ~10-30 ms per full frame: czdj's hd_frame composes")
    print("      1920x1020 on a device worker thread at 60 fps; 1280x720 is 0.48x that")
    print("\n  estimated device ms for one full 1280x720 frame:")
    for lab, lo, hi in rows:
        flag = "  <= 16.7?" if hi <= 16.7 else ("  <= 33.3?" if hi <= 33.3 else "")
        print(f"    {lab:56s} {lo:6.1f} .. {hi:6.1f} ms{flag}")


if __name__ == "__main__":
    sys.exit(main())
