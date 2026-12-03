#!/usr/bin/env python3
"""Scroll-copy benchmark for Cyberspace's 1280x720 HDMI body (bench only).

Nothing here edits the real app: the app modules are imported from ./app, a snapshot of
../.. taken when this file was written (cs.py's trailing "import tiles" is removed here
so the bench can measure both draw paths; tiles.py itself is snapshotted too).

    A  FULL     what the app does on a key today: clear the 962x572 body, draw every
                visible row with the page's own draw() (cs.FastDraw glyph path, or the
                tiles.py row cache), paste the changed boxes into the frame, send the
                damage box (pack + write).
    B  SCROLL   shift the previous body image by dy with crop/paste, redraw only the
                exposed strip plus the selection/mark/scrollbar parts a shift leaves
                behind, memmove the framebuffer's body rows by dy, pack/send only
                those boxes.
    C  PAGE     the same with a page step (List left/right = 3 rows, Entry = 9 rows).

Every frame runs in the state the app is in while scrolling: a key burst, so
mask_off is set, the rain is skipped and the screen content is exactly the app frame
(display.Screen has no rain object here, which takes show() down the same no-rain path).
"""
import ctypes
import os
import statistics
import sys
import tempfile
import time

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "app"))

import cs as C                                            # noqa: E402  (path set above)
TMP = tempfile.mkdtemp(prefix="scrollcopy-")
C.CONF, C.UI = os.path.join(TMP, "c.json"), os.path.join(TMP, "ui.json")
C.OLD_CONF, C.OLD_UI = os.path.join(TMP, "c-old.json"), os.path.join(TMP, "ui-old.json")
import display as D                                       # noqa: E402
import ui as U                                            # noqa: E402

# The side panel shows a clock; a minute tick would redraw that part mid-run and move
# the damage box under the measurement.  A fixed string keeps every sample identical.
time.strftime = lambda *a, **k: "00:00"

W0, H0 = 1280, 720                     # the screen
U.setup(W0, H0)
C.set_theme("VT320")                   # the theme/size the device runs with
C.set_size("Normal")
U.setup(W0, H0, reload=False)

X0, Y0 = U.S(U.MX + U.SIDE), U.S(U.HEAD)                  # the body's origin in the frame (286, 84)
Y1 = H0 - U.S(U.FOOT)                                     # the footer's top (656)
BW, BH = C.W, C.H                                         # the body (962x572)
assert (BW, BH, X0, Y0, Y1) == (962, 572, 286, 84, 656), (BW, BH, X0, Y0, Y1)

# ---------------------------------------------------------------- mock data (as test.py)
LONG = ("# Head\n> quoted words here\n- one\n- two\n```\ncode()\n```\n![cat](https://bunker.cyberspace.online/x.png)\n"
        "end \U0001F600\U0001F600 of it\n" + "long words " * 60)


def post(n, **k):
    return dict(postId=f"p{n}", authorUsername=f"user{n}",
                content=f"Entry {n} with **bold** text and a [link](https://example.com). " * 3,
                topics=["test"], repliesCount=n, createdAt="2026-12-01T10:00:00Z", **k)


def reply(n):
    return dict(replyId=f"r{n}", authorUsername=f"rep{n}",
                content=("A reply. " * (4 + 5 * n)), createdAt="2026-12-02T10:00:00Z",
                parentReplyId="r0" if n else None)


def raw(self, m, p, body, auth):
    b = p.split("?")[0]
    if b == "/v1/posts" and m == "GET":
        return {"data": [post(n) for n in range(20)], "cursor": None}
    if b.endswith("/replies") and m == "GET":
        return {"data": [reply(n) for n in range(10)], "cursor": None}
    if b.startswith("/v1/posts/"):
        return {"data": post(1)}
    return {"data": {}}


C.Api.raw = raw

# ---------------------------------------------------------------- app + pages
app = U.App(W0, H0)

feed = C.List(app, "Feed", "/posts", app.post_row, app.open_post)
feed.items = [post(n) for n in range(20)]
feed.items[0].update(title="A test title", content=LONG)
feed.items[1]["contentWarning"] = "spiders"
feed.loaded, feed.cursor, feed.sel, feed.top = True, None, 0, 0

entry = C.Entry(app, "p0", feed.items[0])
for _ in range(200):                        # the replies arrive on the worker thread
    app.pump()
    if entry.replies:
        break
    time.sleep(.01)
assert entry.replies, "the mock replies never arrived"
entry.busy = False

LIST_PLAIN, ENTRY_PLAIN = C.List.draw, C.Entry.draw        # the glyph path
import tiles                                                # noqa: E402  (installs the row cache)
LIST_TILE, ENTRY_TILE = C.List.draw, C.Entry.draw          # the tiles.py path
_orig_blit = tiles._blit

app.stack, app.views, app.view = [], [feed], 0


def use(mode):
    """glyph = cs.FastDraw text calls; tiles = the row-tile cache."""
    C.List.draw = LIST_TILE if mode == "tiles" else LIST_PLAIN
    C.Entry.draw = ENTRY_TILE if mode == "tiles" else ENTRY_PLAIN


# ---------------------------------------------------------------- the framebuffer stand-in
class FakeDrm:
    """display.Drm's buffer and put(), with no device: mm is a bytearray of the same layout."""

    def __init__(self, w=W0, h=H0):
        self.w, self.h, self.stride = w, h, w * 4
        self.mm = bytearray(self.stride * h)
        self.base = ctypes.addressof(ctypes.c_char.from_buffer(self.mm))

    def put(self, x, y, im):
        return D.Drm.put(self, x, y, im)                   # the app's own loop


DLL = os.path.abspath(os.path.join(HERE, "..", "..", "native", "czfast.dll"))
_lib = None
_dll_missing = False


def _bench_fast_pack(self, box, part, im=None):
    """The bench's own cz_pack_bgrx call.

    display.py's Screen.fast_pack prefers cz_pack4_bgrx, which reads the frame through
    Pillow's Imaging struct; those offsets are chosen for Pillow 11/12 (the device's) and
    cannot be trusted on this PC's Pillow 13, so the bench packs a crop with cz_pack_bgrx
    instead - one RGB copy and one crop more than the device's zero-copy path, which makes
    these numbers an upper bound for the send.
    """
    if D.FAST is None or not hasattr(self.out, "mm"):
        return None
    base = getattr(self.out, "base", None)
    if base is None:
        return None
    if part is None:                        # show() skipped the crop for the zero-copy packer
        if im is None:
            return None
        part = im.crop(box)
    w, h = part.size
    pb = part.tobytes()
    D.FAST.cz_pack_bgrx(base, self.out.stride // 4, box[0], box[1], w, h, pb, w * 3)
    return w * h


_pack_orig = D.Screen.fast_pack
_rows_orig = D.rows_of


def set_pack(mode):
    """pil = display.py's fallback (BGRX tobytes + per-row write); native = cz_pack_bgrx."""
    global _lib, _dll_missing
    D.Screen.fast_pack = _pack_orig
    D.rows_of = _rows_orig
    if mode == "native":
        if _lib is None and not _dll_missing:
            try:
                _lib = ctypes.CDLL(DLL)
                _lib.cz_pack_bgrx.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t,
                                              ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t,
                                              ctypes.c_void_p, ctypes.c_size_t]
                _lib.cz_pack_bgrx.restype = None
            except OSError as e:
                _dll_missing = True
                print(f"note: {DLL} not loadable ({e}); the 'native' rows fall back to PIL")
        if _lib is None:
            D.FAST = None
            return
        D.FAST = _lib
        D.Screen.fast_pack = _bench_fast_pack
        # rows_of() reads Pillow's Imaging struct through offsets chosen for Pillow 11/12;
        # on this PC's Pillow 13 it handed out a value ctypes rejected (see README), and
        # block()/cz_pack4 would write through it.  The bench packs itself, so the unsafe
        # zero-copy paths stay off here.
        D.rows_of = lambda im: None
    else:
        D.FAST = None


# ---------------------------------------------------------------- a frame, today's path
def fresh_screen():
    out = FakeDrm()
    return out, D.Screen(out)                               # no rain: the key-burst path


def full_frame(scr, reset_body=False):
    """ui.show() for one key: draw + damage + send (rain off, as during a burst)."""
    if reset_body:
        app.st["parts"]["body"] = None                      # forces the whole body into the frame
    app.last = time.time()
    t = time.perf_counter()
    im = app.draw()
    rec("draw", t)
    t = time.perf_counter()
    box = app.damage()
    rec("damage", t)
    t = time.perf_counter()
    px = scr.show(im, app.solid, box, app.mask, rain_ok=False)
    rec("send", t)
    return px, box


def fresh_full():
    """A brand-new output showing exactly what the app renders now (whole frame sent)."""
    out, scr = fresh_screen()
    full_frame(scr, reset_body=True)
    return out, scr


def prime(scr):
    """A synced screen with a realistic damage baseline (one untimed frame after the first)."""
    full_frame(scr, reset_body=True)
    full_frame(scr)


# ---------------------------------------------------------------- clip-aware drawing
class ClipDraw(C.FastDraw):
    """FastDraw for one redraw box.

    * boxes (body coordinates): draws whose box touches none of them are skipped - that is
      what keeps the strip draw down to the rows in the strip.
    * org: the drawing origin, body coordinates -> destination image coordinates.  The strip
      is drawn into its own box-sized picture, so PIL clips there: a row that only reaches
      into the strip is drawn only there.  Drawing a glyph over its own antialiased pixels
      would blend the edges twice, so touching a row outside the box must not happen.
    * off maps the strip-local coordinates back to frame coordinates for the recorded ops.

    With boxes=None and org=(0,0) it behaves exactly like cs.FastDraw.
    """
    boxes = None
    org = (0, 0)

    def _ok(self, box):
        bs = self.boxes
        if bs is None:
            return True
        x0, y0, x1, y1 = box
        return any(x0 < b[2] and b[0] < x1 and y0 < b[3] and b[1] < y1 for b in bs)

    def _t(self, x, y):
        return x + self.org[0], y + self.org[1]

    def text(self, xy, text, fill=None, font=None, *a, **k):
        if self.boxes is None or not text.strip():
            return C.FastDraw.text(self, xy, text, fill, font, *a, **k)
        x, y = round(xy[0]), round(xy[1])
        w = int(self.textlength(text, font=font)) + 4       # the same box FastDraw.text uses
        h = sum(font.getmetrics()) + 2
        if self._ok((x, y, x + w, y + h)):
            return C.FastDraw.text(self, self._t(x, y), text, fill, font, *a, **k)

    def rectangle(self, xy, fill=None, outline=None, width=1, **k):
        if self.boxes is None:
            return C.FastDraw.rectangle(self, xy, fill, outline, width, **k)
        b = C._rect(xy)
        if self._ok(b):
            (x, y), (x1, y1) = self._t(b[0], b[1]), self._t(b[2], b[3])
            return C.FastDraw.rectangle(self, (x, y, x1, y1), fill, outline, width, **k)

    def line(self, xy, fill=None, width=1, **k):
        if self.boxes is None:
            return C.FastDraw.line(self, xy, fill, width, **k)
        b = C._seg(xy, width)
        if not self._ok(b):
            return
        if isinstance(xy[0], (tuple, list)):
            pts = [self._t(px, py) for px, py in xy]
        else:
            pts = [c for i in range(0, len(xy), 2) for c in self._t(xy[i], xy[i + 1])]
        return C.FastDraw.line(self, pts, fill, width, **k)

    def touch(self, box, key=None):
        if self.boxes is None:
            return C.FastDraw.touch(self, box, key)
        b = tuple(int(round(v)) for v in box)
        if self._ok(b):
            return C.FastDraw.touch(self, self._t(b[0], b[1]) + self._t(b[2], b[3]), key)


def _blit_clip(d, tile, x, y, key, *a, **k):
    """tiles.py's row blit: skipped when the row touches no redraw box, else drawn into the strip."""
    bs = getattr(d, "boxes", None)
    if bs is None:
        return _orig_blit(d, tile, x, y, key, *a, **k)
    img = tile[0]
    if not any(x < b[2] and b[0] < x + img.width and y < b[3] and b[1] < y + img.height for b in bs):
        return
    ox, oy = getattr(d, "org", (0, 0))
    return _orig_blit(d, tile, x + ox, y + oy, key, *a, **k)


tiles._blit = _blit_clip

# ---------------------------------------------------------------- the shifts
def shift_img(img, dy):
    """The body picture moved by dy (dy < 0: the content moves up)."""
    if dy < 0:
        n = -dy
        img.paste(img.crop((0, n, img.width, img.height)), (0, 0))
    elif dy > 0:
        img.paste(img.crop((0, 0, img.width, img.height - dy)), (0, dy))


def shift_mm(out, dy):
    """The framebuffer's body rows moved by dy - the device does this with memmove."""
    if not dy:
        return
    base, stride, w4, x = out.base, out.stride, BW * 4, X0 * 4
    if dy < 0:
        n = -dy
        for k in range(BH - n):
            ctypes.memmove(base + (Y0 + k) * stride + x, base + (Y0 + k + n) * stride + x, w4)
    else:
        for k in range(BH - 1, dy - 1, -1):
            ctypes.memmove(base + (Y0 + k) * stride + x, base + (Y0 + k - dy) * stride + x, w4)


# ---------------------------------------------------------------- what to redraw
def list_state(page):
    rh = 3 * C.LH + 4
    n = max(1, (C.BOT - C.TOP) // rh)
    top = max(min(page.tops.get(C.look(), page.top), page.sel), page.sel - n + 1)
    return rh, n, top


def entry_rows(page):
    """The rows on screen now: [(y, h, row)] in body coordinates."""
    page.layout()
    ch = C.BOT - C.TOP
    scroll = max(0, min(page.scroll, page.total - ch))
    out = []
    for r in page.rows:
        y = C.TOP + r[0] - scroll
        if y + r[1] <= C.TOP:
            continue
        if y >= C.BOT:
            break
        out.append((y, r[1], r))
    return out, scroll


def _merge(boxes):
    """Full-width boxes that touch in y become one box (they are sent as one)."""
    wide, rest = sorted([b for b in boxes if b[0] == 0 and b[2] == C.W], key=lambda b: b[1]), \
                 [b for b in boxes if not (b[0] == 0 and b[2] == C.W)]
    out = []
    for b in wide:
        if out and b[1] <= out[-1][3]:
            out[-1] = (0, out[-1][1], C.W, max(out[-1][3], b[3]))
        else:
            out.append(b)
    return out + rest


def plan_list(page, dy, naive):
    """Body boxes for a List whose content moved by dy (dy<0: content up)."""
    rh, n, top = list_state(page)
    cb = C.TOP + min(len(page.items), n) * rh              # the bottom of the drawn rows
    if dy < 0:                                             # exposed rows at the bottom
        a = max(C.TOP, cb + dy)
        if naive:
            return [(0, a, C.W, cb)]
        # the exposed rows plus the row the selection just left (its bar/SEL must go)
        b = max(C.TOP, min(cb + dy, C.TOP + (n - 1) * rh + dy))
        return [(0, b, C.W, cb)]
    if naive:                                              # exposed rows at the top
        return [(0, C.TOP, C.W, min(cb, C.TOP + dy))]
    boxes = [(0, C.TOP, C.W, min(cb, C.TOP + dy + rh))]    # exposed rows + the deselected row
    if cb < C.H:                                           # the tail must be background again
        boxes.append((0, cb, C.W, C.H))
    return boxes


def plan_entry(page, dy, naive, mark0):
    rows, scroll = entry_rows(page)
    boxes = []
    if dy < 0:                                             # exposed rows at the bottom
        z = C.BOT + dy
        if naive:
            boxes.append((0, max(C.TOP, z), C.W, C.BOT))
        else:
            ys = [y for y, h, r in rows if y + h > z and y < C.BOT]
            boxes.append((0, max(C.TOP, min(ys) if ys else z), C.W, C.BOT))
    else:                                                  # exposed rows at the top
        z = C.TOP + dy
        if naive:
            boxes.append((0, C.TOP, C.W, min(C.BOT, z)))
        else:
            es = [y + h for y, h, r in rows if y < z and y + h > C.TOP]
            boxes.append((0, C.TOP, C.W, min(C.BOT, max(es) if es else z)))
    if naive:
        return boxes
    if page.total > C.BOT - C.TOP and page.mark != mark0:
        # The mark's highlight moved with the scroll: erase the old bar, draw the new one.
        ys = page.starts
        old = ys[mark0] - scroll + C.LH if mark0 < len(ys) else None
        new = ys[page.mark] - scroll + C.LH if page.mark < len(ys) else None
        band = max(v for v in (old, new) if v is not None)
        if band > 0:
            es = [y + h for y, h, r in rows if y < band]
            boxes = _merge(boxes + [(0, 0, C.W, min(C.BOT, max([band] + es)))])
    if page.total > C.BOT - C.TOP:                         # the scrollbar column
        boxes.append((C.W - 4, C.TOP, C.W, C.BOT))         # W-4: the thumb's hit box starts there
    return boxes


def frame_box(b):
    return (X0 + b[0], Y0 + b[1], X0 + b[2], Y0 + b[3])


# ---------------------------------------------------------------- a frame, scroll-copy
T = {}


def rec(name, t0):
    T[name] = T.get(name, 0.0) + (time.perf_counter() - t0) * 1000


def scroll_frame(scr, out, boxes, dy):
    """Shift the previous frame by dy, redraw only the boxes, send only the boxes."""
    app.last = time.time()
    app.mask_off = time.time() - app.last < C.RAIN_GAP or C.PREF["rain"] != "on"
    page = app.page()
    fboxes = [frame_box(b) for b in boxes]

    t = time.perf_counter()
    shift_img(app.img, dy)
    rec("shift_img", t)

    t = time.perf_counter()
    strips = []
    for x0, y0, x1, y1 in boxes:
        # Each box is redrawn into its own background-filled picture, so PIL clips there:
        # a row that only reaches into the box is drawn only inside it (drawing a glyph over
        # its own antialiased pixels would blend the edges a second time).
        strip = Image.new("RGB", (x1 - x0, y1 - y0), C.BG)
        d = ClipDraw(strip, mask=None)
        d.off, d.org, d.boxes = (X0 + x0, Y0 + y0), (-x0, -y0), boxes
        U.body(page, d)
        strips.append(((x0, y0), strip))
    rec("draw", t)

    t = time.perf_counter()
    for (x0, y0), strip in strips:
        app.img.paste(strip, (x0, y0))
        app.frame.paste(strip, (X0 + x0, Y0 + y0))
    # The page pasted its picture rows straight into the body while the strip covered them:
    # put them back (the bench's entry has none; a release must keep this or fall back).
    if isinstance(page, C.Entry):
        for y, h, r in entry_rows(page)[0]:
            if r[2] == "i" and any(y < b[3] and b[1] < y + h for b in boxes):
                app.img.paste(r[3], (5, y))
                app.frame.paste(r[3], (X0 + 5, Y0 + y))
    rec("frame_paste", t)

    t = time.perf_counter()
    shift_mm(out, dy)
    rec("shift_mm", t)

    t = time.perf_counter()
    sent = 0
    for fb in fboxes:
        sent += scr.show(app.frame, app.solid, fb, None, rain_ok=False)
    rec("send", t)

    t = time.perf_counter()
    sent += foot(scr)
    rec("foot", t)
    return sent


def foot(scr):
    """The footer's hint changes with the selection: redraw it and send the box the app's own
    damage() would use for it (the union of the old and new hint, not the whole footer)."""
    before = app.sigs.get("foot")
    old = set(app.st["parts"].get("foot", ()))
    p = app.page()
    t = app.toast[0] if app.toast[1] > time.time() else ""
    tip = p.hint_text() if hasattr(p, "hint_text") else p.hint()
    sig = (t or tip, bool(t), bool(getattr(p, "err", "")))
    app.part("foot", sig, (0, Y1, W0, H0), lambda d: app.foot(d, sig, Y1))
    if app.sigs.get("foot") == before:
        return 0
    diff = old ^ set(app.st["parts"].get("foot", ()))
    if not diff:
        return 0
    x0 = y0 = 1 << 30
    x1 = y1 = -1
    for _, b in diff:
        x0, y0, x1, y1 = min(x0, b[0]), min(y0, b[1]), max(x1, b[2]), max(y1, b[3])
    box = (max(0, x0), max(0, y0), min(W0, x1), min(H0, y1))
    return scr.show(app.frame, app.solid, box, None, rain_ok=False)


# ---------------------------------------------------------------- the bench
class Bench:
    """One page + one draw mode + one pack mode: prime, press a key, draw a frame."""

    def __init__(self, page, key, step, mode, pack, naive=False):
        self.page, self.key, self.step, self.mode, self.naive = page, key, step, mode, naive
        set_pack(pack)
        use(mode)
        self.scr = self.out = None
        self.st = {}
        app.stack = [page] if page is entry else []
        app.views, app.view = [feed], 0
        self.prime()

    def prime(self):
        self.out, self.scr = fresh_full()
        prime(self.scr)

    def resync(self):
        """A state jump (back to the top): one untimed full frame on this screen."""
        global T
        keep, T = T, {}                                    # a resync is not part of the profile
        full_frame(self.scr, reset_body=True)
        T = keep

    def prep(self):
        """The key press, untimed.  Records how far the content moved."""
        page, key, step = self.page, self.key, self.step
        app.last = time.time()
        if isinstance(page, C.List):
            rh = 3 * C.LH + 4
            nvis = max(1, (C.BOT - C.TOP) // rh)
            _, _, top0 = list_state(page)
            if page.sel != top0 + nvis - 1 or page.sel + step > len(page.items) - 1:
                # the selection must sit at the bottom of the window so the key scrolls
                page.top = page.tops[C.look()] = 0
                page.sel = nvis - 1
                self.resync()
                top0 = 0
            page.key(key)
            _, _, top1 = list_state(page)
            page.top = page.tops[C.look()] = top1          # what the draw would set
            self.st["dy"] = -(top1 - top0) * (3 * C.LH + 4)
            self.st["mark0"] = None
        else:
            page.layout()
            if page.scroll + step > page.total - (C.BOT - C.TOP):
                page.scroll = 0
                page.mark = max([n for n, y in enumerate(page.starts) if y <= 20] or [0])
                self.resync()
            scroll0, mark0 = page.scroll, page.mark
            page.key(key)
            self.st["dy"] = -(page.scroll - scroll0)
            self.st["mark0"] = mark0

    def boxes(self):
        if isinstance(self.page, C.List):
            return plan_list(self.page, self.st["dy"], self.naive)
        return plan_entry(self.page, self.st["dy"], self.naive, self.st["mark0"])

    def full(self):
        px, box = full_frame(self.scr)
        self.box = box
        return px

    def scroll(self):
        boxes = self.boxes()
        assert self.st["dy"], "the key did not scroll (clamped)"
        self.boxes_used = boxes
        return scroll_frame(self.scr, self.out, boxes, self.st["dy"])


def measure(fn, prep, n=40, warm=6):
    """prep() is the key press (untimed), fn() is one frame (timed)."""
    for _ in range(warm):
        prep()
        fn()
    T.clear()                                               # only the timed frames are profiled
    wall, cpu, sent = [], [], []
    for _ in range(n):
        prep()
        c0, t0 = time.process_time(), time.perf_counter()
        r = fn()
        cpu.append((time.process_time() - c0) * 1000)
        wall.append((time.perf_counter() - t0) * 1000)
        sent.append(r or 0)
    return wall, cpu, sent


def stats(v):
    return statistics.median(v), statistics.mean(v), min(v)


# ---------------------------------------------------------------- correctness checks
def diff_bytes(a, b):
    if a == b:
        return 0
    n = 0
    for i in range(0, len(a), 4):
        if a[i:i + 4] != b[i:i + 4]:
            n += 1
    return n


def diff_rgb(a, b):
    if a == b:
        return 0
    n = 0
    for i in range(0, len(a), 3):
        if a[i:i + 3] != b[i:i + 3]:
            n += 1
    return n


def check(name, page, key, step, mode, naive):
    """Scroll once from a known state and compare with a fresh full render of the result."""
    b = Bench(page, key, step, mode, "pil", naive=naive)
    b.prep()
    boxes = b.boxes()
    dy = b.st["dy"]
    sent = b.scroll()
    imgB, mmb = bytes(app.img.tobytes()), bytes(b.out.mm)
    out2, scr2 = fresh_full()                               # the reference at the same state
    imgR, mmR = bytes(app.img.tobytes()), bytes(out2.mm)
    dmm, dimg = diff_bytes(mmb, mmR), diff_rgb(imgB, imgR)
    kind = "naive" if naive else "fixed "
    px = sum((x2 - x0) * (y2 - y0) for x0, y0, x2, y2 in boxes)
    print(f"  {name:10s} {mode:6s} {kind}  dy={dy:+4d} boxes={boxes} "
          f"sent={sent * 4 / 1024:7.0f} kB  framebuffer diff={dmm:8d} px  body diff={dimg:8d} px"
          f"  {'OK' if not dmm and not dimg else 'MISMATCH'}")
    return dmm, dimg


# ---------------------------------------------------------------- main
def main():
    print(f"Cyberspace scroll-copy bench  {W0}x{H0}, body {BW}x{BH} at ({X0},{Y0}), "
          f"font {C.F.getname()} {C.SIZES['Normal']}px  LH={C.LH} COLS={C.COLS}")
    rh = 3 * C.LH + 4
    nvis = (C.BOT - C.TOP) // rh
    print(f"List: row height {rh}px, {nvis} rows visible ({nvis * rh}px of {BH}), "
          f"left/right moves 3 rows = {3 * rh}px")
    entry.layout()
    print(f"Entry: line height {C.LH}px, up/down {2 * C.LH}px, left/right {9 * C.LH}px, "
          f"content {entry.total}px vs page {C.BOT - C.TOP}px, mark {entry.mark}")

    # the two draw paths must show the same picture (tiles.py is built from the same calls)
    b = Bench(feed, "down", 1, "glyph", "pil")
    b.prep()
    b.full()
    g = bytes(app.img.tobytes())
    use("tiles")
    b.full()
    t = bytes(app.img.tobytes())
    same = g == t
    print(f"pixels: glyph path == tiles path: {'yes' if same else 'NO (%d differ)' % diff_rgb(g, t)}")
    if not same:
        print("        (only on the selected row: tiles.py's PIL fallback for the highlight "
              "re-blends the tile through its coverage mask, so the glyph edges blend twice. "
              "It needs display.recolor, i.e. the native library and the device's Pillow - "
              "not available in this process. Scroll-copy itself is checked per path below.)")
    use("glyph")

    cases = [("feed", feed, "down", 1), ("feedpage", feed, "right", 3),
             ("entry", entry, "down", 2 * C.LH), ("entrypage", entry, "right", 9 * C.LH)]

    print("\n== correctness: one scroll, compared with a fresh full render of the same state ==")
    bad = 0
    for cname, page, key, step in cases:
        for naive in (True, False):
            dmm, dimg = check(cname, page, key, step, "glyph", naive)
            if naive:
                bad += 0 if (dmm or dimg) else 1        # the naive strip must NOT match
                if not (dmm or dimg):
                    print("      ^ expected: the naive strip-only redraw was not wrong here")
            else:
                bad += 1 if (dmm or dimg) else 0
    for cname, page, key, step in (("feed", feed, "down", 1), ("entry", entry, "down", 2 * C.LH)):
        dmm, dimg = check(cname, page, key, step, "tiles", False)
        bad += 1 if (dmm or dimg) else 0
    print(f"correctness: {'ALL OK' if not bad else str(bad) + ' FAILED'}")

    print("\n== A: FULL (today)  vs  B: SCROLL  vs  C: PAGE step ==")
    hdr = (f"{'case':10s} {'mode':6s} {'pack':6s} {'path':6s} "
           f"{'wall ms med':>11s} {'mean':>7s} {'min':>7s} {'cpu ms':>8s} {'sent kB':>9s}")
    print(hdr)
    res = {}
    for cname, page, key, step in cases:
        for mode in ("glyph", "tiles"):
            for pack in ("pil", "native"):
                for path in ("full", "scroll"):
                    # five passes: this PC is shared with other benchmark runs, so take the
                    # median of the medians (run-to-run spread is still ~15 %)
                    walls, cpus, kbs, comps, box = [], [], [], [], None
                    for _ in range(5):
                        b = Bench(page, key, step, mode, pack)
                        wall, cpu, sent = measure(b.full if path == "full" else b.scroll, b.prep)
                        walls.append(stats(wall))
                        cpus.append(statistics.mean(cpu))
                        kbs.append(statistics.mean(sent) * 4 / 1024)
                        n = len(wall)
                        comps.append({k: v / n for k, v in T.items()})
                        box = getattr(b, "box", None)
                    med = statistics.median(w[0] for w in walls)
                    mean = statistics.median(w[1] for w in walls)
                    lo = min(w[2] for w in walls)
                    cm = statistics.median(cpus)
                    kb = statistics.median(kbs)
                    comp = {k: statistics.median(c.get(k, 0) for c in comps) for k in comps[0]}
                    res[(cname, mode, pack, path)] = (med, cm, kb)
                    print(f"{cname:10s} {mode:6s} {pack:6s} {path:6s} "
                          f"{med:11.2f} {mean:7.2f} {lo:7.2f} {cm:8.2f} {kb:9.0f}"
                          + (f"   damage box {box} = {(box[2]-box[0])}x{(box[3]-box[1])}"
                             if path == "full" and box else ""))
                    print(f"{'':40s}components: " +
                          "  ".join(f"{k}={v:.2f}" for k, v in sorted(comp.items())))

    print("\n== ratios (full / scroll, wall median) ==")
    for cname, _, _, _ in cases:
        for mode in ("glyph", "tiles"):
            f = res.get((cname, mode, "native", "full"))
            s = res.get((cname, mode, "native", "scroll"))
            p = res.get((cname, mode, "native", "full")) and res.get((cname, mode, "native", "scroll"))
            if f and s:
                print(f"  {cname:10s} {mode:6s} full {f[0]:7.2f} ms / {f[2]:6.0f} kB   "
                      f"scroll {s[0]:6.2f} ms / {s[2]:6.0f} kB   "
                      f"x{f[0] / s[0]:.1f} faster, {f[2] / max(s[2], 1):.1f}x fewer bytes")

    # what the first non-scroll key after a scroll costs (its body ops are still pre-scroll)
    b = Bench(feed, "down", 1, "glyph", "native")
    b.prep()
    b.scroll()
    px, box = full_frame(b.scr)
    print(f"\nafter one scroll, the next full frame sends {px * 4 / 1024:.0f} kB, damage box {box} "
          f"(the body's ops are still the pre-scroll ones, so that frame pastes/sends the body again)")
    return res


if __name__ == "__main__":
    main()
