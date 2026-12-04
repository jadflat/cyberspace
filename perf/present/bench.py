#!/usr/bin/env python3
"""What the panel's blocking KMS present costs on the both-screens key path (PC, local only).

display.Screen.show() ends with `out.present(box)` when the output has one.  On the device
that is display.PanelDrm.present(): a blocking DRM_IOCTL_MODE_DIRTYFB whose ioctl completes
with the SPI transfer - HANDOVER/CHANGELOG calibrate it at 0.5 ms for a two-row strip and
~25 ms for the whole 320x170 body.  The HDMI Drm output has no present, and ui.run() shows
HDMI first, then the panel, so the panel's present is the last thing a key frame waits for.

This bench gives a FakeOut panel a calibrated present(box): it sleeps area * 0.00046 ms/px
with a 0.15 ms floor (640 px two-row strip -> 0.294 ms, 54400 px full frame -> 25.024 ms).
The FakeOut HDMI (1280x720 BGRX) has no present.  Three real pages - a 20-post Feed, an
Entry with 3 replies, a Compose page - are each driven through exactly what ui.show() does
for both screens (HDMI first, then panel) after one row-changing key, 20 keys per page
("down" on entry and compose; "down" x19 + "up" on the feed, whose 20th down would clamp
without moving): the key, then U.setup + App.resize + App.draw + App.damage +
display.Screen.show(frame, solid, box, mask, rain_ok=False) into FakeOut bytearrays, then
back to the active screen, exactly as ui.run() does around the key and after the screens.

Imports the real app modules from ../.. (cs, ui, more, display; tiles installs itself).
test.py executes on import, so its mock API (post(), raw(), LONG) is copied here.  The App
builds at 1280x720 with C.CACHE off and C.READS/C.DRAFT in a temp dir; every cache is warmed
with 5 frames per page before its 20 timed keys.

Every run does both passes - present on and present off - and asserts the frames are
byte-identical either way (per key: crc32 of both framebuffers plus both damage boxes):
the sleep may change the wall clock, never the pixels.  Nothing outside perf/present is
written, the device is never touched, no app file is edited (the instrumentation only
wraps live methods).

Run:  python perf/present/bench.py                 # present ON is reported; the OFF pass asserts
      python perf/present/bench.py --no-present    # present OFF is reported; the ON pass asserts
      python perf/present/bench.py --n 40 --warm 8 # more keys / warm frames per page
"""
import argparse
import ctypes
import hashlib
import os
import statistics
import sys
import tempfile
import time
import zlib
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, APP)                         # the real app, imported read-only

N, WARM = 20, 5                                 # timed keys and warm frames per page
MS_PX = 0.00046                                 # ms of blocking present per damaged pixel
MIN_MS = 0.15                                   # the ioctl's floor cost
PRESENT = True                                  # --no-present turns the sleep off

import cs as C
TMP = tempfile.mkdtemp(prefix="cz-present-")
C.CONF, C.UI = os.path.join(TMP, "c.json"), os.path.join(TMP, "ui.json")
C.OLD_CONF, C.OLD_UI = os.path.join(TMP, "c-old.json"), os.path.join(TMP, "ui-old.json")
C.DRAFT, C.READS = os.path.join(TMP, "drafts.json"), os.path.join(TMP, "reads.json")
C.CACHE = None                                  # no disk cache: this is the key path
import ui as U
import display as D
import more as M                                # the real module, as ui.py loads it

# the side-bar clock must not tick between otherwise identical frames
_strftime = time.strftime
time.strftime = lambda fmt, *a, **k: "12:34" if fmt == "%H:%M" else _strftime(fmt, *a, **k)

# ---------------------------------------------------------------- mock API (from ../../test.py)
LONG = ("# Head\n> quoted words here\n- one\n- two\n```\ncode()\n```\n![cat](https://bunker.cyberspace.online/x.png)\n"
        "end \U0001F600\U0001F600 of it\n" + "long words " * 60)


def post(n, **k):
    return dict(postId=f"p{n}", authorUsername=f"user{n}", content=f"Entry {n} with **bold** text and a [link](https://example.com). " * 3,
                topics=["test"], repliesCount=n, createdAt="2026-12-01T10:00:00Z", **k)


log, state = [], {"exp": False, "down": False}


def raw(self, m, p, body, auth):
    log.append((m, p, body))
    b = p.split("?")[0]
    if state["down"]:
        raise C.Err("No network")
    if b == "/v1/auth/login":
        if body["password"] != "Pw_1":
            raise C.Err("Invalid email or password", 401)
        return {"data": {"idToken": "a", "refreshToken": "r"}}
    if b == "/v1/auth/refresh":
        if state["exp"] == "dead":
            raise C.Err("bad", 401)
        state["exp"] = False
        return {"data": {"idToken": "b"}}
    if state["exp"]:
        raise C.Err("expired", 401)
    if b == "/v1/posts" and m == "GET":
        s = 20 if "cursor" in p else 0
        r = [post(n) for n in range(s, s + 20)]
        if not s:
            r[0].update(title="A test title", content=LONG)
            r[1]["contentWarning"] = "spiders"
            r[2].update(content=None, title=None, attachments=None, topics=None)
        return {"data": r, "cursor": None if s else "x"}
    if b.endswith("/replies") and m == "GET":
        return {"data": [dict(replyId=f"r{n}", authorUsername=f"rep{n}", content="A reply. " * 9, createdAt="2026-12-02T10:00:00Z",
                              parentReplyId="r0" if n else None) for n in range(3)], "cursor": None}
    if b == "/v1/topics":
        return {"data": [{"slug": "music", "postCount": 12}, {"name": "linux"}]}
    if b == "/v1/notifications":
        return {"data": [dict(id="n1", type="reply", actorUsername="bob", targetId="p1", targetType="post", read=False,
                              createdAt="2026-12-02T10:00:00Z", metadata={"replyContent": "hi"}),
                         dict(id="n2", type="system_ban_lifted", read=True)]}
    if b == "/v1/bookmarks" and m == "GET":
        return {"data": [dict(id="b1", type="post", postId="p1")], "cursor": None}
    if b.startswith("/v1/posts/"):
        return {"data": post(1)}
    if b.endswith("/posts") and m == "GET":
        return {"data": [post(5)], "cursor": None}
    X = {"/v1/circ": [dict(id="lobby", slug="lobby", name="Lobby", onlineCount=12, lastMessageAt=1764700000000)],
         "/v1/circ/lobby/users": [dict(username="bob", lastSeen=1764700000000, lastActivity=1764700000000)],
         "/v1/circ/lobby": [dict(id="m%d" % n, username="bob", content="hello there " * n, timestamp=1764700000000 + n * 60000) for n in range(1, 9)],
         "/v1/cmail": [dict(conversationId="c1", otherUser={"username": "bob"}, lastMessage={"content": "hi"}, unreadCount=2, lastMessageAt=1764700000000)],
         "/v1/guilds": [dict(id="g", name="Cats", bio="We like cats", memberCount=4)],
         "/v1/users/me/guilds": [dict(slug="cats", name="Cats", role="member")],
         "/v1/guilds/cats/members": [dict(username="bob", role="founder")],
         "/v1/notes": [dict(noteId="n1", content="A private note", topics=["todo"])],
         "/v1/notes/n1/revisions": [dict(content="older")],
         "/v1/watches": [dict(postId="p1", createdAt=1764700000000)],
         "/v1/follows": [dict(followedId="u", username="bob", displayName="Bob")],
         "/v1/search": [dict(type="user", username="bob", displayName="Bob")] if "type=users" in p else [post(7, type="post")],
         "/v1/programs": [dict(id="pr", name="Clock", ownerUsername="bob", description="tells time", publishedAt=1764700000000)]}
    if m == "GET" and b in X:
        return {"data": X[b], "cursor": None}
    if m == "POST" and b == "/v1/cmail":
        return {"data": {"conversationId": "c1"}}
    if m == "GET" and b == "/v1/cmail/c1":
        return {"data": {"messages": [dict(id="d1", senderUsername="bob", content="psst", timestamp=1764700000000)]}}
    if b == "/v1/settings" and m == "GET":
        return {"data": {"notifications": {"poke": True}, "followedTopics": ["a"], "mutedTopics": []}}
    if b == "/v1/notifications/unread-count":
        return {"data": {"count": 120}}
    if b == "/v1/programs/pr/source":
        return {"data": {"source": "print(1)"}}
    if b.startswith("/v1/users/"):
        return {"data": {"username": "me", "userId": "u", "bio": "A bio."}}
    return {"data": {}}


C.Api.raw = raw
C.Api.picture = lambda s, u, pw=0, ph=0: C.Image.new("RGB", (pw or 200, 90), (90, 120, 60))


# ---------------------------------------------------------------- native packer
def native():
    """Load the PC build of native/czfast.c with the declarations display.py uses for
    libczfast.so: on Windows the .so is absent, so display.py never sets them and they
    must go here before any pack/shift/copy/rotates run."""
    p = os.path.join(APP, "native", "czfast.dll")
    try:
        lib = ctypes.CDLL(p)
    except OSError as e:
        print(f"  native pack unavailable ({e}); using PIL fallback")
        D.FAST = None
        return None
    P, S, U8 = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint8
    decls = {
        "cz_compose_bgrx": [P, S, S, S, S, S, P, S, P, S, P, S],
        "cz_compose_565": [P, S, S, S, S, S, P, S, P, S, P, S],
        "cz_pack_bgrx": [P, S, S, S, S, S, P, S],
        "cz_pack_565": [P, S, S, S, S, S, P, S],
        "cz_pack4_bgrx": [P, S, S, S, S, S, P],
        "cz_pack4_565": [P, S, S, S, S, S, P],
        "cz_recolor": [P, S, S, S, S, U8, U8, U8, U8, U8, U8],
        "cz_copy4": [P, S, S, P, S, S, S, S],
        "cz_shift_buf": [P, S, S, S, S, S, ctypes.c_long, S],
        "cz_rotate4": [P, S, S, ctypes.c_long],
    }
    for name, args in decls.items():
        f = getattr(lib, name)
        f.argtypes, f.restype = args, None
    D.FAST = lib
    return lib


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


P_PX, P_MS = [0], [0]                 # the present's last box area / measured ms


class FakePanelOut(FakeOut, D.Fb):
    """isinstance(out, Fb) -> cz_pack_565, as on the device panel, plus the blocking
    present: PanelDrm.present(box) sleeps area * MS_PX (calibrated on the device)."""

    def present(self, box):
        x0, y0 = max(0, int(box[0])), max(0, int(box[1]))
        x1, y1 = min(self.w, int(box[2])), min(self.h, int(box[3]))
        px = max(0, x1 - x0) * max(0, y1 - y0)
        P_PX[0] = px
        if not px:
            P_MS[0] = 0.0
            return
        t = time.perf_counter()
        if PRESENT:
            time.sleep(max(MIN_MS, px * MS_PX) / 1000.0)   # the blocking DIRTYFB ioctl
        P_MS[0] = (time.perf_counter() - t) * 1000.0


class FakeBigOut(FakeOut, D.Drm):
    """not a Fb -> cz_pack_bgrx, as on the device HDMI; Drm has no present()."""


# ---------------------------------------------------------------- instrumentation
SHOWT, SENT, BOX = {"big": 0.0, "panel": 0.0}, {"big": 0, "panel": 0}, {"big": None, "panel": None}
_old_show = D.Screen.show


def _show(self, im, solid=(), box=None, mask=None, rain_ok=True):
    t = time.perf_counter()
    r = _old_show(self, im, solid, box, mask, rain_ok=rain_ok)
    k = "big" if self.w == 1280 else "panel"
    SHOWT[k], SENT[k], BOX[k] = (time.perf_counter() - t) * 1000.0, (r or 0), box
    return r


D.Screen.show = _show

# ---------------------------------------------------------------- app and pages
C.PREF.update(theme="VT320", size="Normal", size_hdmi="Normal")
U.setup(1280, 720, reload=False)                # build at HDMI size, as requested
a = U.App(1280, 720)
a.me, a.opts, a.unread, a.toast = {"username": "me"}, {}, 7, ("", 0)
a.last = time.time() - 10.0                     # not in a burst until the first key

feed = C.List(a, "Feed", "/posts", a.post_row, a.open_post)
feed.items = [post(n) for n in range(20)]
feed.items[0].update(title="A test title", content=LONG)
feed.items[1]["contentWarning"] = "spiders"
feed.items[2].update(content=None, title=None, attachments=None, topics=None)
feed.loaded, feed.busy = True, False

# A long body: twenty "down" steps (2 rows each) must all still scroll the viewport.
ENTRY = ("Entry 1 with a long body of plain prose that has to wrap over many lines so "
         "that twenty downs of scrolling still move the view. ") * 40
entry_post = post(1)
entry_post["content"] = ENTRY
entry = C.Entry(a, "p1", entry_post)
# ... a long text: twenty "down" steps (one COLS each) must all still move the caret.
CTEXT = "Hello from the present bench. " * 3 + "\n" + "long words " * 190
compose = C.Compose(a, "Reply", lambda app, text: None, text=CTEXT)

# the replies job is queued by Entry(); settle the worker before anything is timed
_end = time.time() + 5
while entry.busy and time.time() < _end:
    a.pump()
    time.sleep(0.005)
a.pump()
assert not entry.busy and len(entry.replies) == 3, (entry.busy, len(entry.replies))

panel = D.Screen(FakePanelOut(320, 170, 320, 2))
big = D.Screen(FakeBigOut(1280, 720, 1280, 4))
screens = SimpleNamespace(big=big, panel=panel)   # ui.show() only reads screens.big
PAGES = [("feed", feed), ("entry", entry), ("compose", compose)]


def activate(page):
    a.views, a.view = [feed], 0
    a.stack = [] if page is feed else [page]


def reset(page):
    """The start state of a page, identical for the present-on and present-off pass.

    The row-tile books go too: pass 1 builds a tile the first time a row scrolls into
    view, and pass 2 must build it at the same key or the two passes would take
    different draw paths (scroll-shift vs full paint) for the same frame."""
    activate(page)
    if page is feed:
        feed.sel = feed.top = 0
        feed.tops.clear()
        feed.err = ""
    elif page is entry:
        entry.scroll = entry.mark = 0
        entry.shown = set()
    else:
        compose.pos, compose.ask, compose.err = 0, False, ""
    for p in (feed, entry):
        for attr in ("_rc", "_prevs"):
            if hasattr(p, attr):
                delattr(p, attr)
    for scr in (big, panel):
        scr.old = None                           # one full frame over the previous page


def frame(press, kname="down"):
    """One key frame: exactly what ui.run() + ui.show() do for both screens (HDMI first)."""
    t0 = time.perf_counter()
    U.setup(1280, 720, reload=False)             # ui.run: the keys use the active screen
    if press:
        assert a.key(kname) is not False, "the key quit the app"
    t1 = time.perf_counter()
    U.show(a, screens, big)                      # screens.all(): HDMI first
    t2 = time.perf_counter()
    P_PX[0], P_MS[0] = 0, 0.0                    # the panel may not present at all
    U.show(a, screens, panel)                    # then the panel; its present blocks here
    t3 = time.perf_counter()
    U.setup(1280, 720, reload=False)             # ui.run: back to the active screen
    a.resize(1280, 720)
    t4 = time.perf_counter()
    return {
        "key": (t1 - t0) * 1000.0, "hdmi": (t2 - t1) * 1000.0,
        "panel": (t3 - t2) * 1000.0, "tail": (t4 - t3) * 1000.0,
        "wall": (t4 - t0) * 1000.0,
        "send_hdmi": SHOWT["big"], "send_panel": SHOWT["panel"],
        "present": P_MS[0], "ppx": P_PX[0], "hpx": SENT["big"],
        "box_hdmi": BOX["big"], "box_panel": BOX["panel"],
    }


def page_keys(name):
    """20 keys that each change one row.  The feed has 20 items, so its 20th 'down'
    would clamp without moving anything: the last key is an 'up' instead."""
    if name == "feed":
        return ["down"] * (N - 1) + ["up"]
    return ["down"] * N


def run_pass(present_on):
    global PRESENT
    PRESENT = present_on
    res = {}
    for name, page in PAGES:
        reset(page)
        for _ in range(WARM):                    # warm every cache: 5 draws per screen
            frame(False)
        keys, digs = [], []
        for i, kname in enumerate(page_keys(name)):
            k = frame(True, kname)
            keys.append(k)
            digs.append((zlib.crc32(big.out.mm), zlib.crc32(panel.out.mm),
                         k["box_hdmi"], k["box_panel"]))
            assert k["box_hdmi"], f"{name} key {i} ({kname}): HDMI damage box {k['box_hdmi']!r} is empty"
            assert k["box_panel"], f"{name} key {i} ({kname}): panel damage box {k['box_panel']!r} is empty"
        res[name] = (keys, digs)
    return res


def med(xs):
    return statistics.median(xs)


def report(res, tag):
    print(f"\n--- pass present {tag.upper()} (reported) ---")
    print(f"  medians of {N} keys per page; each stage includes its U.setup/App.resize")
    print("  {:<7} {:>8} {:>8} {:>10} {:>9} {:>8} {:>8} {:>7}".format(
        "page", "wall", "present", "panel d+s", "HDMI d+s", "async", "max(ds)", "key"))
    for name, _ in PAGES:
        keys = res[name][0]
        walls = [k["wall"] for k in keys]
        pres = [k["present"] for k in keys]
        pds = [k["panel"] - k["present"] for k in keys]
        hds = [k["hdmi"] for k in keys]
        asy = [k["wall"] - k["present"] for k in keys]
        # draw side: key + tail + both screens' setup/resize/draw/damage;
        # send side: both screens' Screen.show minus the panel present (it goes async).
        draw = [k["key"] + k["tail"] + (k["hdmi"] - k["send_hdmi"]) + (k["panel"] - k["send_panel"])
                for k in keys]
        send = [k["send_hdmi"] + k["send_panel"] - k["present"] for k in keys]
        floor = [max(x, y) for x, y in zip(draw, send)]
        keys_ms = [k["key"] for k in keys]
        print("  {:<7} {:8.3f} {:8.3f} {:10.3f} {:9.3f} {:8.3f} {:8.3f} {:7.3f}".format(
            name, med(walls), med(pres), med(pds), med(hds), med(asy), med(floor), med(keys_ms)))
        print("  {:<7} draw/send sides {:6.3f}/{:6.3f}   damage px panel {:>6} hdmi {:>7}   "
              "present {:.1f}..{:.1f} ms".format(
                  name, med(draw), med(send), int(med([k["ppx"] for k in keys])),
                  int(med([k["hpx"] for k in keys])), min(pres), max(pres)))


def first_diff(one, two):
    for name, _ in PAGES:
        for i, (x, y) in enumerate(zip(one[name][1], two[name][1])):
            if x != y:
                return f"{name} key {i}: {x} != {y}"
    return None


def main():
    global N, WARM
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-present", action="store_true",
                    help="run the no-sleep pass first (it is the one reported)")
    ap.add_argument("--n", type=int, default=N, help="timed keys per page")
    ap.add_argument("--warm", type=int, default=WARM, help="warm frames per page")
    args = ap.parse_args()
    N, WARM = args.n, args.warm
    native()

    U.setup(1280, 720, reload=False)
    hd = (C.W, C.H, C.COLS, C.F.getname(), C.F.size)
    U.setup(320, 170, reload=False)
    pn = (C.W, C.H, C.COLS, C.F.size)
    U.setup(1280, 720, reload=False)             # back to the active screen
    entry.layout()                               # the HDMI rows, for the header

    print("cyberspace present: the panel's blocking KMS present on the both-screens key path - PC, local only")
    print(f"  python {sys.version.split()[0]}, PIL {__import__('PIL').__version__}, "
          f"font {hd[3]} {hd[4]}px, keys 'down' (feed: x19 + 'up'), {N} keys x {len(PAGES)} pages, "
          f"{WARM} warm frames/page, pack "
          f"{'native czfast' if D.FAST is not None else 'PIL fallback'}")
    for f in ("cs.py", "ui.py", "more.py", "display.py", "tiles.py"):
        p = os.path.join(APP, f)
        print(f"  {f:12s} sha256 {hashlib.sha256(open(p, 'rb').read()).hexdigest()[:12]}")
    print(f"  panel {panel.w}x{panel.h} RGB565 body {pn[0]}x{pn[1]} COLS {pn[2]}: "
          f"present(box) sleeps area * {MS_PX} ms/px (min {MIN_MS} ms) "
          f"-> 640 px strip {640 * MS_PX:.3f} ms, {panel.w * panel.h} px full {panel.w * panel.h * MS_PX:.3f} ms")
    print(f"  HDMI {big.w}x{big.h} BGRX body {hd[0]}x{hd[1]} COLS {hd[2]}: no present")
    print(f"  pages: feed 20 posts / entry 3 replies, {len(entry.rows)} rows (HDMI) / "
          f"compose {len(CTEXT)} chars")
    print("  ui.show() order per key: HDMI (big) then panel, damage box, mask off, "
          "rain_ok=False, native output shift on scroll")

    first_tag, first_on = ("off", False) if args.no_present else ("on", True)
    second_tag, second_on = ("on", True) if args.no_present else ("off", False)
    first = run_pass(first_on)
    report(first, first_tag)
    second = run_pass(second_on)
    diff = first_diff(first, second)

    print(f"\n--- pass present {second_tag.upper()} (frame-identity assertion) ---")
    print(f"  frames identical with and without the present sleep: {diff is None}")
    print(f"    ({N} keys x 2 screens per page: crc32 of both framebuffers and both "
          f"damage boxes, pass {first_tag.upper()} vs pass {second_tag.upper()})")
    assert diff is None, diff
    walls = {}
    for tag, res in ((first_tag, first), (second_tag, second)):
        walls[tag] = {name: med([k["wall"] for k in res[name][0]]) for name, _ in PAGES}
    print("  wall medians ON/OFF (ms): " + "  ".join(
        f"{name} {walls['on'][name]:.3f}/{walls['off'][name]:.3f}" for name, _ in PAGES))
    time.strftime = _strftime
    return 0


if __name__ == "__main__":
    sys.exit(main())
