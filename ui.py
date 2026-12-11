"""The two screens of Cyberspace: the 320x170 panel always, and 1280x720 on HDMI when one is connected.
The pages (cs.py, more.py) are the same; this file gives each screen its sizes, draws what is around
them and runs the main loop."""
import os, random, select, signal, json, socket, sys, time, types
from collections import OrderedDict
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
from PIL import Image, ImageDraw, ImageFont
import cs, more, display, resolver

W, H, MX = 1280, 720, 32                         # MX, 24 px above and below: TVs cut the edges
SIDE, HEAD, FOOT = 254, 84, 64
SIZES = {"Small": 18, "Small+": 20, "Small++": 20, "Small+++": 20, "Normal": 21, "Normal+": 23, "Large": 25, "Large+": 26, "Huge": 28,
         "Huge+": 31, "Max": 34}
PANEL = (cs.SIZES, cs.mono, cs.PICW)
K = 1.0                                          # the screen's size against 1280x720
BIG = False
S = lambda v: round(v * K)


def mono(bold=False, px=11):
    key = (bool(bold), int(px))
    f = FONTS.get(key)
    if f is None:
        n = "DejaVuSansMono-Bold.ttf" if bold else "DejaVuSansMono.ttf"
        for p in ("/usr/share/fonts/truetype/dejavu/" + n, n):
            try:
                f = ImageFont.truetype(p, px, layout_engine=ImageFont.Layout.BASIC)
                break
            except OSError:
                pass
        FONTS[key] = f or ImageFont.load_default()
    return FONTS[key]


FONTS = {}


def setup(w=W, h=H, reload=True):
    """Gives the pages one screen's numbers. reload=False just re-reads the size (cheap, for switching)."""
    global K, BIG, UF, UFB, HF
    BIG = w >= 640
    cs.SIZE_KEY = "size_hdmi" if BIG else "size"
    if BIG:
        K = min(w / W, h / H)
        sw = SIDE if cs.side_on() else 0
        cs.W = w - S(sw + 2 * MX)            # full width when the side panel is hidden
        cs.H, cs.TOP, cs.BOT = h - S(HEAD + FOOT), 0, h - S(HEAD + FOOT)
        cs.SIZES, cs.mono, cs.PICW = {k: S(v) for k, v in SIZES.items()}, mono, S(720)
    else:
        cs.W, cs.H, cs.TOP, cs.BOT = w, h, 17, h - 15
        cs.SIZES, cs.mono, cs.PICW = PANEL
    cs.EDGE = S(24) if BIG else 10
    if reload:
        cs.load_ui()
    else:
        cs.set_size(cs.PREF[cs.SIZE_KEY])
    UF, UFB, HF = cs.F, cs.FB, cs.FB            # every label uses the chosen text size


Draw = cs.FastDraw


def fit(t, font, w):
    if font.getlength(t) <= w:
        return t
    n = max(1, int(w / font.getlength("M")) - 1)
    return t[:n].rstrip() + "…"


def bar(d, first, shown, total):
    if total > shown:
        h = max(S(24), cs.BOT * shown // total)
        y = (cs.BOT - h) * first // (total - shown)
        d.rectangle((cs.W - S(6), y, cs.W - 1, y + h), fill=cs.DIM)


def login(p, d):
    u, w = cs.LH, min(cs.W - 1, S(760))
    d.text((S(5), S(4)), "cyberspace.online", font=cs.FB, fill=cs.CODE)
    d.text((S(5), S(8) + u), fit("Accounts are made on the website.", cs.F, cs.W - S(10)), font=cs.F, fill=cs.DIM)
    for k, lab in enumerate(("Email", "Password")):
        y = S(40) + 2 * u + k * (2 * u + S(40))
        d.text((S(5), y), lab, font=cs.F, fill=cs.CODE if k == p.f else cs.DIM)
        d.rectangle((S(5), y + u + S(4), w, y + 2 * u + S(16)), outline=cs.CODE if k == p.f else cs.LINE, width=S(2))
        t = ("*" * len(p.v[k]) if k else p.v[k]) + (cs.CUR if k == p.f else "")
        d.text((S(16), y + u + S(10)), t[-int((w - S(34)) / cs.F.getlength("M")):], font=cs.F, fill=cs.FG)


def body(p, d):
    """The page itself, drawn by its own code, and what the big screen adds."""
    if isinstance(p, cs.Login):
        return login(p, d)
    p.draw(d)
    if isinstance(p, cs.List) and p.items and not getattr(p, "info", False):
        import tiles
        mk = getattr(p, "marker", None)
        if mk is not None:                      # full-post mode: the row's own position
            y, mh = mk[0] + cs.TOP, mk[1]
        else:
            y = (p.sel - p.top) * tiles.row_h()  # the same height the rows are drawn with
            mh = tiles.row_h()
        d.rectangle((0, y, S(3) - 1, y + mh - 2), fill=cs.CODE)
    elif isinstance(p, more.Menu) and not isinstance(p, more.Themes):
        n = cs.BOT // (cs.LH + 2)
        bar(d, max(0, min(p.sel - n // 2, len(p.items) - n)), n, len(p.items))
    elif isinstance(p, more.Form):
        n = cs.BOT // (cs.LH + 3)
        bar(d, max(0, min(p.sel - n // 2, len(p.f) - n)), n, len(p.f))
    elif isinstance(p, more.Text) and p.rows:
        bar(d, getattr(p, "view_y", p.y), cs.BOT // cs.LH, len(p.rows))
    elif isinstance(p, more.Chat) and p.rows:
        n = (cs.BOT - cs.LH - 3) // cs.LH
        up = getattr(p, "view_up", p.up)
        bar(d, max(0, len(p.rows) - up - n), n, len(p.rows))


class App(cs.App):
    def __init__(self, w=W, h=H):
        super().__init__()
        self.buf = {}
        self.resize(w, h)

    def push(self, p):
        if isinstance(p, cs.Entry):                   # only the open entry keeps its pictures
            for x in self.stack:
                if isinstance(x, cs.Entry) and x.imgs:
                    x.drop_pics()
                    x.layouts.clear()
        super().push(p)

    def center(self, d, t, c):
        if not BIG:
            return super().center(d, t, c)
        ls = cs.wrap(t)[:6]
        y = (cs.BOT - len(ls) * cs.LH) // 2
        for k, x in enumerate(ls):
            d.text(((cs.W - d.textlength(x, font=cs.F)) / 2, y + k * cs.LH), x, font=cs.F, fill=c)

    def part(self, name, sig, box, fn):
        """Draws one part of the frame, if what it shows changed."""
        sig = (sig, cs.PREF["theme"])
        if self.sigs.get(name) != sig:
            self.sigs[name] = sig
            d = Draw(self.frame, mask=None if getattr(self, "mask_off", False) else self.st["mask"])
            d.clip = box
            d.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=cs.BG)
            fn(d)
            self.st["parts"][name] = set(d.ops)

    def draw(self):
        if not BIG:
            im = super().draw()
            self.ops_all = self.ops
            return im
        p, w, h = self.page(), self.w, self.h
        self.mask_off = True            # no rain: never build a rain mask
        self.serials[cs.look()] = self.serials.get(cs.look(), 0) + 1
        self.solid = []
        x0 = (w - cs.W) // 2 if not cs.side_on() else S(MX + SIDE)
        y0, y1 = S(HEAD), h - S(FOOT)
        self.part("gap", 0, (0, 0, w, h), lambda d: None)     # a new theme: everything again
        d = Draw(self.img, mask=None if self.mask_off else self.st["mask"])
        d.clip = (x0, y0, x0 + cs.W, y0 + cs.H)
        d.off = (x0, y0)
        self.body_off = (x0, y0)
        if not getattr(p, "covers_body", False):
            d.rectangle((0, 0, cs.W, cs.H), fill=cs.BG)
        body(p, d)
        scrolled = getattr(p, "scrolled", None)
        ops = set(d.ops)
        old = self.st["parts"].get("body")
        self.st["parts"]["body"] = ops
        self.solid = [(a + x0, b + y0, c + x0, e + y0) for a, b, c, e in self.solid]
        title = cs.clean(p.title) if self.stack else cs.VIEWS[self.view]
        m = getattr(self, "multi", None)
        mf = bool(m and m.focused)
        cnt = p.count() if hasattr(p, "count") else ""
        mh = p.media_hint() if hasattr(p, "media_hint") else ""
        n = "99+" if self.unread > 99 else str(self.unread or "")
        me = cs.clean(self.me.get("username")) if self.me.get("username") else ""
        if cs.side_on():
            side = (bool(self.views), self.view, n, me, time.strftime("%H:%M"),
                    tuple(cs.menu_keys()), bool(self.side_focus), int(self.side_sel))
            self.part("side", side, (0, y0, x0 - S(14), y1), lambda d: self.side(d, side, y0, y1))
        else:
            self.st["parts"].pop("side", None)
            self.sigs.pop("side", None)
        t = self.toast[0] if self.toast[1] > time.time() else ""
        tip = p.hint_text() if hasattr(p, "hint_text") else p.hint()
        at = self.video_tip() or self.audio_tip()   # the player controls or the download bar, on every page
        if at:
            tip = at
        if t or getattr(p, "typing", False):
            segs = ()
        elif getattr(UF, "size", 21) >= 30:       # the biggest sizes keep the hint readable
            segs = (("?", "Help"),)
        elif self.side_focus:                    # 1-8 pick a side-menu entry only while focused
            segs = (("1-8", "Pick"), ("Tab", "Back"))
        else:
            segs = (("1-4", "Size"), ("5", "Side"), ("?", "Help"))
        vol = ("vol %d%%" % cs.VOL) if cs.VOL is not None else ""
        # the counter changes on every move: a fixed slot of its own (the font is monospaced),
        # so a move redraws that slot, not the whole header
        cw = int(UF.getlength("0" * max(7, len(cnt)))) if cnt else 0
        self.part("head", (title, bool(m), mf, cw, segs, mh, vol), (0, 0, w, y0),
                  lambda d: self.head(d, title, x0, y0, cw, segs, mh, vol))
        cb = getattr(self, "cnt_box", None)
        if cnt and cb:
            self.part("cnt", (cnt, cb, self.sigs.get("head")), cb,
                      lambda d: d.text((cb[2] - int(d.textlength(cnt, font=UF)), S(33)), cnt,
                                       font=UF, fill=cs.DIM))
        else:
            self.st["parts"].pop("cnt", None)
            self.sigs.pop("cnt", None)
        foot = (t or tip, bool(t), bool(getattr(p, "err", "")))
        self.part("foot", foot, (0, y1, w, h), lambda d: self.foot(d, foot, y1))
        self.ops_all = set().union(*self.st["parts"].values())
        prev = self.st.get("ops") or set()
        changed = self.ops_all ^ prev
        strip_ok = False
        if scrolled and old is not None and changed:
            dy, strip = scrolled
            # nothing outside the body may change (the bars are not shifted)
            strip_ok = not any(b[1] < y0 - 4 or b[3] > y0 + cs.H + 4 for _, b in changed)
        if strip_ok:
            q = (x0, y0 + strip[1], x0 + cs.W, y0 + strip[3])
            if not display.block(self.frame, self.img, q):
                self.frame.paste(self.img.crop((0, strip[1], cs.W, strip[3])), (x0, y0 + strip[1]))
            self.st["force"] = q
            self.st["shift"] = dy          # only this path moves the output rows
        elif old is None:
            if not display.block(self.frame, self.img, (x0, y0, x0 + cs.W, y0 + cs.H)):
                self.frame.paste(self.img, (x0, y0))
        else:
            diff = ops ^ old
            if diff:
                ux0 = uy0 = 1 << 30
                ux1 = uy1 = -1
                for _, q in diff:
                    ux0, uy0, ux1, uy1 = min(ux0, q[0]), min(uy0, q[1]), max(ux1, q[2]), max(uy1, q[3])
                q = (max(x0, ux0), max(y0, uy0), min(x0 + cs.W, ux1), min(y0 + cs.H, uy1))
                if q[2] > q[0] and q[3] > q[1]:
                    if not display.block(self.frame, self.img, q, (x0, y0)):
                        self.frame.paste(self.img.crop((q[0] - x0, q[1] - y0, q[2] - x0, q[3] - y0)), q[:2])

        self.ops = self.ops_all
        return self.frame

    def damage(self):
        """The screen box whose drawing changed since this screen was last drawn (None: unknown, (): none)."""
        forced = self.st.pop("force", None)
        old, cur = self.st.get("ops"), self.ops_all
        self.st["ops"] = cur
        if forced is not None:
            return forced
        if old is None:
            return None
        diff = cur ^ old
        if not diff:
            return ()
        x0 = y0 = 1 << 30
        x1 = y1 = -1
        for _, b in diff:
            x0, y0, x1, y1 = min(x0, b[0]), min(y0, b[1]), max(x1, b[2]), max(y1, b[3])
        return (x0, y0, x1, y1)

    def head(self, d, title, x0, y0, cw=0, segs=(), mh="", vol=""):
        brand = "cyberspace.online"
        d.text((S(MX), S(26)), brand, font=HF, fill=cs.FG)
        m = getattr(self, "multi", None)
        mf = bool(m and m.focused)
        ver = (("◉ " if mf else "○ ") + "v" + cs.VERSION) if m else ("v" + cs.VERSION)
        vw = UF.getlength(ver)
        x = self.w - S(MX) - vw
        d.text((x, S(33)), ver, font=UF, fill=cs.CODE if mf else cs.DIM)
        mw = int(d.textlength(mh, font=UF)) if mh else 0
        self.cnt_box = None
        if cw:                               # the page counter's slot: draw() fills it
            x -= S(20) + cw
            self.cnt_box = (x, S(28), x + cw, min(y0 - S(10), S(33) + UF.size + S(4)))
        if mh:                               # the media keys too: the footer keeps the page's
            x -= S(20) + mw
            d.text((x, S(33)), mh, font=UF, fill=cs.DIM)
        if vol:                              # 6/7: the output volume, always in view
            vw2 = int(d.textlength(vol, font=UF))
            x -= S(20) + vw2
            d.text((x, S(33)), vol, font=UF, fill=cs.DIM)
        for key, lab in reversed(segs):       # the key legend, moved up from the footer
            t = key + " " + lab
            tw = int(d.textlength(t, font=UF))
            x -= S(22) + tw
            d.text((x, S(33)), t, font=UF, fill=cs.DIM)
        # Keep the title clear of the logo when the side panel is off and the body is centred.
        tx = max(x0 + S(5), S(MX) + HF.getlength(brand) + S(24))
        d.text((tx, S(26)), fit(title, HF, x - tx - S(16)), font=HF, fill=cs.CODE)
        d.line((S(MX), y0 - S(8), self.w - S(MX), y0 - S(8)), fill=cs.LINE, width=S(2))

    def side(self, d, side, y0, y1):
        views, view, n, me, clock, keys, focus, sel = side
        x, w = S(MX), S(SIDE - 24)
        tab = more.menu_table()
        cur = cs.VIEW_KEYS[view] if views and 0 <= view < len(cs.VIEW_KEYS) else None
        sel = min(sel, max(0, len(keys) - 1)) if keys else 0
        for k, key in enumerate(keys if views else ()):
            lab = tab.get(key, (key.title(), None))[0]
            y = y0 + S(6) + k * S(58)
            on = (k == sel) if focus else (key == cur)      # Tab: the cursor, else the view
            if on:
                d.rectangle((x, y, x + w, y + S(46)), fill=cs.CODE if focus else cs.FG)
            c = cs.BG if on else cs.FG
            if focus and k == sel:
                lab = "> " + lab
            d.text((x + S(14), y + S(8)), fit(lab, UFB, w - S(22)), font=UFB, fill=c)
            if key == "notices" and n:
                d.text((x + w - S(12) - UFB.getlength(n), y + S(8)), n, font=UFB,
                       fill=c if on else cs.CODE)
        if me:
            name, f = "@" + me, mono(False, S(16))
            per = max(1, int(w / f.getlength("M")))
            lines = [name[i:i + per] for i in range(0, len(name), per)]
            if len(lines) > 2:
                lines = lines[:2]
                lines[1] = lines[1][:max(1, per - 1)] + "…"
            for i, ln in enumerate(lines):
                d.text((x, y1 - S(78) + i * S(18)), ln, font=f, fill=cs.DIM)
        d.text((x, y1 - S(38)), clock, font=UF, fill=cs.DIM)

    def foot(self, d, foot, y1):
        t, toast, bad = foot
        y = y1 + S(8)
        if toast:
            d.rectangle((S(MX) - S(8), y, self.w - S(MX) + S(8), y + S(34)), fill=cs.FG)
        else:
            d.line((S(MX), y1 + S(4), self.w - S(MX), y1 + S(4)), fill=cs.LINE, width=S(2))
        room = self.w - 2 * S(MX)                  # the keys moved to the header: the line is ours
        d.text((S(MX), y + S(4)), fit(cs.clean(t).replace("\n", " "), UF, room),
               font=UF, fill=cs.BG if toast else cs.BAD if bad else cs.DIM)

    def launch_guest(self, name, screen):
        """Yield one screen and ask the broker to start an app there (any app)."""
        c, scr = getattr(self, "multi", None), getattr(self, "screens", None)
        if c is None or scr is None:
            self.say("Two-app mode is off")
            return False
        if screen not in ("panel", "hdmi"):
            return False
        if not scr.yield_screen(screen):
            self.say("Cannot give the " + screen + " screen")
            return False
        if not c.launch(name, screen=screen):
            scr.reclaim_screen(screen, time.time())
            self.say("Could not start " + name)
            return False
        self.guest_running = screen
        self.say(name + " on the " + screen.title() + "; Alt+Tab switches")
        return True

    def quit_key(self):
        if getattr(self, "guest_running", None):
            self.say("Alt+Tab, Esc twice")
            return True
        return super().quit_key()

    def toggle_side(self):
        """Hide/show the HDMI side panel and make the whole frame redraw at the new width."""
        cs.set_side(not cs.side_on())
        self.buf.clear()
        self.sigs.clear()
        self.st["parts"].clear()
        self.restyle()
        self.dirty, self.last = True, time.time()
        self.say("Side panel " + ("on" if cs.side_on() else "off"))

    def key(self, k, shift=False):
        if k != "esc":
            self.ask = 0
        p = self.key_page()
        typing = bool(getattr(p, "typing", False))
        if not typing and not getattr(p, "rawkeys", False):
            k = cs.keymap().get(k, k)        # a remapped arrow wins over S / ? / Fn
        if k == "s" and BIG and not typing and not getattr(p, "rawkeys", False) \
                and not isinstance(p, cs.Entry):     # an entry keeps S for save
            self.toggle_side()
            return True
        if (k == "question" or (k == "slash" and shift)) and not typing \
                and not getattr(p, "rawkeys", False):
            from help import Help, open_help
            if isinstance(p, Help):
                self.pop(p)
            else:
                open_help(self)
            return True
        # The number row can arrive as f1..f5. F1-F4 are the panel/HDMI size keys above;
        # F5 stays F5 so the base key handler can use it for the side panel.
        if not typing and not self.stack and k in ("f6", "f7", "f8"):
            k = k[1:]
        if k in ("f1", "f2", "f3", "f4"):
            key = "size" if k in ("f1", "f2") else "size_hdmi"
            z = list(cs.SIZES)
            cur = cs.PREF[key]
            if cur not in z:
                cur = "Normal"
            n = max(0, min(len(z) - 1, z.index(cur) + (-1 if k in ("f1", "f3") else 1)))
            cs.set_size(z[n], key)
            cs.save_ui()
            self.restyle()
            self.say(("Text size: ") + z[n])
            self.last = time.time()
            return True
        # The Cardputer Zero has no -/= keys: its printed - and + are on the Sym layer and
        # arrive as kp7 and kp8 (the official keymap turns 71/72 into - and +).
        if k in ("equal", "minus", "kpplus", "kpminus", "kp7", "kp8") and not getattr(p, "typing", False) \
                and not getattr(p, "zoomkeys", False):
            z = list(cs.SIZES)
            cur = cs.PREF[cs.SIZE_KEY]
            if cur not in z:
                cur = "Normal"
            n = max(0, min(len(z) - 1, z.index(cur) + (1 if k in ("equal", "kpplus", "kp8") else -1)))
            cs.set_size(z[n])
            cs.save_ui()
            self.restyle()
            self.say("Text size: " + z[n])
            self.last = time.time()
            return True
        return super().key(k, shift)

    def restyle(self):
        """A size or theme change: rebuild wrapped text and the cached frame parts on both screens."""
        super().restyle()
        for st in self.buf.values():
            st["sigs"].clear()
            st["parts"].clear()      # the gap part wipes the frame: force a full body paste

    def resize(self, w, h):
        """Switches to this screen's picture buffers (setup() must have run for its size)."""
        self.w, self.h = w, h
        st = self.buf.get((w, h))
        if st is None:
            st = self.buf[(w, h)] = {"frame": Image.new("RGB", (w, h)) if BIG else None,
                                     "img": Image.new("RGB", (cs.W, cs.H)), "sigs": {}, "parts": {},
                                     "mask": Image.new("L", (w, h))}
        self.frame, self.img, self.sigs, self.st = st["frame"], st["img"], st["sigs"], st
        self.mask = st["mask"]
        self.ops_all = set()


def opening(screens, keys, fallback=4.5, app=None):
    """The opening on every screen at once: one loop, one clock, one key poll.

    Each screen gets its own Intro (its fonts and status band are sized for it), but
    both frames are drawn from the same t, so the screens stay in step and the opening
    costs one span instead of one per screen.  span() starts modem.wav once; without
    sound the same loop runs a short version with no status lines.  Any key skips it.
    """
    import intro as small
    span = small.span()                    # starts the modem sound once; 0 when it cannot play
    end = span or fallback
    intros = []
    for scr in screens.all():
        scr.set_rain(False)                # the intro draws its own rain
        layout = "hdmi" if scr is screens.big else "panel"
        intros.append((scr, small.Intro(scr.w, scr.h, layout=layout, end=end)))
    if not intros:
        return
    t0 = time.monotonic()
    try:
        while True:
            t = time.monotonic() - t0
            if t > end + 0.8:      # + short hold after "Connected 56k"
                return
            if app is not None:   # the intro's time is free: warm the feed behind it
                app.pump()
                try:
                    app.warm()
                except Exception:
                    pass
            for scr, i in intros:
                scr.show(i.frame(t))
            # Key polling with time-aware timeout
            timeout = max(0.001, 0.1 - (time.monotonic() - t0 - t))
            if any(True for _ in keys.poll(timeout)):
                return
    finally:
        small.stop()              # never let modem.wav play on into the app


def _mmss(t):
    t = max(0, int(t or 0))
    return "%d:%02d" % (t // 60, t % 60)


class MpvIPC:
    """The mpv command socket: replies matched by request id (mpv interleaves events)."""

    def __init__(self, path, timeout=2.0):
        self.path, self.timeout = path, timeout
        self.sock = None
        self.buf = b""
        self.n = 0

    def connect(self, wait=15.0, alive=None, tick=None):
        """Connect once mpv has made the socket; False when it never does (or dies).

        tick: called between tries (keys while the player starts); False stops the wait."""
        end = time.time() + wait
        while time.time() < end:
            if alive is not None and not alive():
                return False
            if tick is not None and not tick():
                return False
            try:
                self.sock = socket.socket(socket.AF_UNIX)
                self.sock.connect(self.path)
                self.sock.settimeout(self.timeout)
                return True
            except OSError:
                try:
                    if self.sock is not None:
                        self.sock.close()
                except OSError:
                    pass
                self.sock = None
                time.sleep(.1)
        return False

    def _line(self):
        """One reply line; a timeout keeps what was read, so the next call goes on."""
        while b"\n" not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                return None
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return line

    def cmd_wait(self, wait, *args):
        """One command with a longer socket timeout: the VO init holds its reply."""
        old = self.timeout
        if self.sock is not None:
            try:
                self.sock.settimeout(wait)
            except OSError:
                pass
        try:
            return self.cmd(*args)
        finally:
            if self.sock is not None:
                try:
                    self.sock.settimeout(old)
                except OSError:
                    pass

    def send(self, *args):
        """One command, no wait: its reply is skipped by id by a later cmd()."""
        if self.sock is None:
            return
        self.n += 1
        try:
            self.sock.sendall((json.dumps({"command": list(args), "request_id": self.n})
                               + "\n").encode())
        except OSError:
            pass

    def cmd(self, *args):
        """One command; its reply as a dict, or None when it could not be read in time."""
        if self.sock is None:
            return None
        self.n += 1
        n = self.n
        try:
            self.sock.sendall((json.dumps({"command": list(args), "request_id": n}) + "\n").encode())
            for _ in range(500):
                line = self._line()
                if not line:
                    return None
                j = json.loads(line)
                if j.get("request_id") == n:
                    return j
        except OSError:
            return None
        return None

    def get(self, name, wait=None):
        """A property; wait: a longer socket timeout for a slow moment (the GPU init)."""
        old = self.timeout
        if wait and self.sock is not None:
            try:
                self.sock.settimeout(wait)
            except OSError:
                pass
        try:
            r = self.cmd("get_property", name)
        finally:
            if wait and self.sock is not None:
                try:
                    self.sock.settimeout(old)
                except OSError:
                    pass
        return r.get("data") if r else None

    def close(self):
        try:
            if self.sock is not None:
                self.sock.close()
        except OSError:
            pass
        self.sock = None


# A video that fades in from black opens on seconds of a black screen. While a preloaded
# player waits paused (the post is being read), a thread with its own socket plays it,
# muted and at 4x, past an all-black opening, so V starts on the first picture.
# ffmpeg's signalstats gives each frame's mean luma (YAVG; 16 = black in video range).
# (blackframe was tried: its tag sticks to later frames in mpv's vf-metadata.)
# The filter is removed again before play starts.
SKIP_VF = "@czbk:lavfi=[signalstats]"
SKIP_LUMA = 18.0              # mean luma above this is a picture
SKIP_MAX = 3.0                # never skip more than this: longer black is meant to be seen
SKIP_SPEED = 4.0
SKIP_ONE = __import__("threading").Lock()   # one fast-play at a time: with a TV both players
                                            # preload the post, and two 4x decodes starve each other


class _BlackSkip:
    def __init__(self, sock, path):
        import threading
        self.sock, self.path = sock, path
        self.stop_ev = threading.Event()
        self.skipped = None
        self.playing = False                  # fast-playing through black right now
        self.late = False                     # stop() gave up waiting: touch nothing more
        self.lost = False                     # never reached the player: its filter is still on
        self.played_mute = None               # the mute it found, while it holds it muted
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def stop(self, wait=1.0, finish=0.0):
        """Stop and wait: the player is paused, at speed 1, filter-free afterwards.
        finish: if it is still at work (V pressed early), first give it this long to reach
        the picture (at 4x the 3 s cap takes 0.75 s; the first frame is needed anyway)."""
        if finish and self.th.is_alive():
            t = time.time()
            while self.th.is_alive() and time.time() - t < finish:
                if not self.playing and time.time() - t > .5:
                    break                     # not even playing yet: not worth more waiting
                self.th.join(.05)
            _vlog("black skip: V waited %.2fs" % (time.time() - t))
        self.stop_ev.set()
        self.th.join(wait)
        if self.th.is_alive():                # stuck on a slow socket: the caller resets
            self.late = True                  # pause/speed/filter itself

    def _luma(self, ipc):
        md = ipc.get("vf-metadata/czbk")
        try:
            return float(md["lavfi.signalstats.YAVG"])
        except (TypeError, KeyError, ValueError):
            return None

    def _run(self):
        ipc = MpvIPC(self.sock, timeout=1.0)
        try:
            ok = ipc.connect(wait=3.0)
        except Exception:
            ok = False
        if not ok:                            # _skip_stop removes the filter through its ipc
            self.lost = True
            try:
                ipc.close()
            except Exception:
                pass
            return
        mute, played, held = None, False, False
        t0 = time.time()
        try:
            end = time.time() + 60                    # a busy board can take long to open it
            while not self.stop_ev.is_set():          # the file is open and decoding
                path_ok = ipc.get("path") == self.path
                w = ipc.get("video-params/w") if path_ok else None
                if path_ok and w:
                    break
                if time.time() > end:
                    _vlog("black skip: gave up waiting (path %r w %r)" % (path_ok, w))
                    return
                time.sleep(.25)
            if self.stop_ev.is_set():
                return
            pos, t = None, time.time()                # can lag video-params on a busy board
            while pos is None and time.time() - t < 5.0 and not self.stop_ev.is_set():
                pos = ipc.get("time-pos")
                if pos is None:
                    time.sleep(.1)
            if not isinstance(pos, (int, float)) or pos > .5:
                _vlog("black skip: not at the start (%r)" % (pos,))
                return                                # not at the start: leave it
            y, t = None, time.time()
            while y is None and time.time() - t < 5.0 and not self.stop_ev.is_set():
                y = self._luma(ipc)                   # the first frame through the filter
                if y is None:
                    time.sleep(.03)
            _vlog("black skip: first frame luma %r" % y)
            if y is None or y > SKIP_LUMA or self.stop_ev.is_set():
                return
            while not self.stop_ev.is_set():          # the other player's skip goes first
                if SKIP_ONE.acquire(timeout=.1):
                    held = True
                    break
            if self.stop_ev.is_set():
                return
            mute = self.played_mute = ipc.get("mute")
            ipc.cmd("set_property", "mute", True)
            ipc.cmd("set_property", "speed", SKIP_SPEED)
            ipc.cmd("set_property", "pause", False)
            played = self.playing = True
            while not self.stop_ev.is_set():
                y = self._luma(ipc)
                pos = ipc.get("time-pos")
                if y is not None and y > SKIP_LUMA:
                    break                             # a picture: start here
                if not isinstance(pos, (int, float)) or pos >= SKIP_MAX:
                    ipc.cmd("set_property", "pause", True)
                    ipc.cmd("seek", 0, "absolute+exact")   # black for long: it is meant
                    break
                time.sleep(.02)
            ipc.cmd("set_property", "pause", True)
            self.playing = False
            pos = ipc.get("time-pos")
            self.skipped = pos if isinstance(pos, (int, float)) else None
        except Exception as e:
            _vlog("black skip failed: %r" % e)
        finally:
            try:
                if self.late:                 # the video is the caller's now
                    raise RuntimeError("late")
                if played:
                    ipc.cmd("set_property", "pause", True)
                    ipc.cmd("set_property", "speed", 1.0)
                ipc.cmd("vf", "remove", "@czbk")
                if mute is not None:
                    ipc.cmd("set_property", "mute", mute)
            except Exception:
                pass
            if held:
                SKIP_ONE.release()
            ipc.close()
            if self.skipped is not None:
                _vlog("black opening skipped: %.2fs in %.2fs" % (self.skipped, time.time() - t0))


def _skip_start(holder, ipc, sock, vurl):
    """Before a preload's loadfile: the filter in, a fresh skipper after it."""
    _skip_stop(holder)
    if cs.PREF.get("videoSkipBlack", "on") != "on":
        return False
    ipc.cmd("vf", "add", SKIP_VF)
    return True


def _skip_go(holder, sock, vurl):
    holder["skip"] = _BlackSkip(sock, vurl)


def _skip_stop(holder, finish=0.0, ipc=None):
    """Stop the skipper; with ipc, also undo its speed and filter in case it hung."""
    sk = holder.get("skip")
    holder["skip"] = None
    if sk is not None:
        sk.stop(finish=finish)
        if ipc is not None and (sk.late or sk.lost):
            ipc.send("set_property", "speed", 1.0)
            ipc.send("vf", "remove", "@czbk")
            if sk.played_mute is not None:
                ipc.send("set_property", "mute", sk.played_mute)
            _vlog("black skip: %s, reset by the player" % ("late" if sk.late else "no socket"))


def _video_status(scr, title, line, frac):
    """A small status page on the screen the video is not using, in that screen's size."""
    if scr is None:
        return
    try:
        setup(scr.w, scr.h, reload=False)
        w, h = scr.w, scr.h
        im = Image.new("RGB", (w, h), cs.BG)
        d = Draw(im)
        x = w // 16
        d.text((x, h // 8), fit(title or "Video", cs.FB, w - 2 * x), font=cs.FB, fill=cs.CODE)
        d.text((x, h // 8 + 2 * cs.LH), line, font=cs.F, fill=cs.FG)
        y0, y1 = h // 2, h // 2 + max(8, cs.LH // 2)
        d.rectangle((x, y0, w - x - 1, y1), outline=cs.LINE)
        n = int((w - 2 * x - 2) * max(0.0, min(1.0, frac)))
        if n > 0:
            d.rectangle((x + 1, y0 + 1, x + n, y1 - 1), fill=cs.FG)
        d.text((x, y1 + cs.LH), "M pause  J stop  Esc keep reading", font=cs.F, fill=cs.DIM)
        scr.show(im, [])
    except Exception:
        pass          # a status page must never break the video


def _video_status_load(screens, name, title, line, frac):
    """The loading page on the screen the video will take; the other keeps the app."""
    _video_status(screens.big if name == "hdmi" else screens.panel, title, line, frac)


def video_screen(screens, pref=None):
    """Which screen a video takes: the Display choice, else HDMI when it is there."""
    want = (cs.PREF.get("videoScreen") or None) if pref is None else pref
    if want == "panel" and screens.panel is not None:
        return "panel"
    if want == "hdmi" and (screens.big is not None or _hd_alive()):
        return "hdmi"                 # an explicit choice: the persistent player may hold it
    if screens.big is None and want is None and _hd_alive():
        return "hdmi"                 # the player holds the TV, so HDMI is still the screen
    return "hdmi" if screens.big is not None else "panel"


def _vlog(msg):
    """One line in /tmp/cz-vkeys.log: the only way to see why a key during a load did nothing."""
    try:
        with open("/tmp/cz-vkeys.log", "a") as f:
            f.write("%.2f %s\n" % (time.time(), msg))
    except OSError:
        pass


_VPHASE_T0 = [0.0]


def _vphase(tag, **kv):
    """Monotonic deltas since play_video entry, one line per phase, never raises."""
    try:
        dt = time.time() - (_VPHASE_T0[0] or time.time())
        parts = ["%.2f vphase %s +%.3f" % (time.time(), tag, dt)]
        for k, v in kv.items():
            parts.append("%s=%s" % (k, v))
        with open("/tmp/cz-vkeys.log", "a") as f:
            f.write(" ".join(parts) + "\n")
    except OSError:
        pass


def _read_layout(app, screens):
    """Sets the sizes of the screen that interprets keys (what ui.run does after drawing both)."""
    try:
        p = screens.primary()
        if p is not None:
            setup(p.w, p.h, reload=False)
            app.resize(p.w, p.h)
    except Exception:
        pass


def _load_key(app, screens, other, k):
    """A key while a video loads: the app handles it and the free screen is redrawn.

    Never raises (a page's error must not leak the resolver) and never starts a second
    video: a V pressed meanwhile is dropped."""
    _read_layout(app, screens)               # keys are read on the primary screen's layout
    if k in ("v", "esc"):                    # a video is loading: V must not open its menu and
        return                               # Esc must not arm the quit (the load is slow)
    try:
        ok = app.key(k, False)
    except Exception as e:
        _vlog("key %r raised %r" % (k, e))
        ok = False
    app.want_video = None
    pg = app.page()
    _vlog("key %r ok=%r page=%s mark=%r ys=%r rows=%r stack=%d side_focus=%r side_on=%r" % (
        k, ok, type(pg).__name__, getattr(pg, "mark", None), getattr(pg, "ys", None),
        len(getattr(pg, "starts", []) or []), len(app.stack), getattr(app, "side_focus", None),
        cs.side_on()))
    if ok and other is not None:
        raw = getattr(other, "show", None)
        def spy(im, solid=(), box=None, *a, **kw):
            r = raw(im, solid, box, *a, **kw)
            _vlog("  scr.show size=%s box=%r sent=%r old=%s" % (im.size, box, r, other.old is not None))
            return r
        if raw is not None:
            other.show = spy
        try:
            show(app, screens, other)
        except Exception as e:
            _vlog("show raised %r" % (e,))
        finally:
            if raw is not None:
                other.show = raw
            _read_layout(app, screens)       # drawing the other screen left its sizes set


def _bar_frac(bar, lo, hi, part):
    """One progress bar across the stages: each fills its own share and it never goes back."""
    bar[0] = max(bar[0], lo + (hi - lo) * max(0.0, min(1.0, part)))
    return bar[0]


# The video prefetch: the post on top resolves in the background, so V finds it ready.
PF = {"url": None, "fmt": None, "rep": None, "at": 0.0, "live": False,
      "dwell": None, "since": 0.0, "chk": 0.0, "load_at": 0.0,
      "fail_url": None, "fail_at": 0.0}
BUSY = [False]              # a video is starting or playing: a stop signal must not kill us
FMT_PANEL = "bv[vcodec^=avc1][height<=480]+ba/b[height<=480]/b"
FMT_HD = FMT_PANEL          # the vc4 / Pi Zero 2 W does not decode 720p in real time
try:                                     # seconds of cache before the first frame
    READY = float(os.environ.get("CZ_VIDEO_READY") or 0.3)
except ValueError:
    READY = 0.3


def _item_yt(item):
    """The first YouTube link of a row: a post, or a wrapper (a bookmark) holding one."""
    if not isinstance(item, dict):
        return None
    try:
        import types
        for e in (item, item.get("post"), item.get("reply")):
            if not isinstance(e, dict):
                continue
            for kind, src, _ in cs.Entry.audio_tracks(types.SimpleNamespace(e=e)):
                if kind == "yt" and src:
                    return src
    except Exception:
        pass
    return None


def _row_yt(page, item):
    """The YouTube link of one list row: the row itself, or the post a wrapper points at."""
    url = _item_yt(item)
    if url is None:
        post_of = getattr(page, "post_of", None)
        if post_of is not None:
            try:
                return _item_yt(post_of(item))
            except Exception:
                return None
    return url


def _prefetch_fmt(screens):
    return FMT_HD if video_screen(screens) == "hdmi" else FMT_PANEL


def _warm_stream(rep):
    """Open the stream once, ahead of time.

    The first bytes cost seconds on this board (DNS, TLS and the CDN edge), and that is the
    part a prefetched URL does not remove. One small range request while the post is open
    leaves the path hot, so V gets straight to the picture."""
    urls = [u for u in (rep.get("v"), rep.get("a")) if u]

    def work():
        import urllib.request
        for u in urls:
            try:
                req = urllib.request.Request(u, headers={"Range": "bytes=0-16383",
                                                        "User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=10) as r:
                    r.read(1024)
                _vlog("stream warmed")
            except Exception as e:
                _vlog("stream warm skipped: %r" % (e,))
    import threading
    threading.Thread(target=work, daemon=True).start()


def _prefetch_tick(app, now, screens):
    """Resolves the video of the post on top ahead of time, so V finds it ready.

    An open post starts at once (a deliberate choice); a feed row waits a moment,
    so scrolling past posts does not resolve them all. The idle player preloads the
    stream too, so V skips both the resolve and the buffering. One request at a
    time, on the ui loop only (the resolver is single-threaded)."""
    res = getattr(app, "resolver", None)
    if res is None or getattr(app, "video", None) \
            or cs.PREF.get("videoPrefetch", "on") != "on":
        return
    if PF["live"]:
        r = res.poll()
        if r is None:
            return
        PF["live"] = False
        PF["rep"] = r if r.get("v") else None
        PF["at"] = now
        if PF["rep"] is not None:            # start buffering it in the idle player too
            _warm_stream(PF["rep"])
            _preload(PF["url"], PF["rep"])
            _hd_preload(screens, PF["url"], PF["rep"])
        else:                                # a failed resolve: allow a retry later, not a flood
            _vlog("prefetch resolve failed: %s" % (str(r.get("err"))[:90],))
            PF["fail_url"], PF["fail_at"] = PF["url"], now
            PF["url"] = None
        return
    if PF["rep"] is not None and WARM.get("proc") is not None \
            and WARM["file"] != PF["url"] and now - PF["load_at"] > 2.0:
        PF["load_at"] = now
        _preload(PF["url"], PF["rep"], wait=.15)   # the idle player was not up when it resolved
    if PF["rep"] is not None and HD.get("ipc") is not None and HD.get("pre") != PF["url"] \
            and now - PF.get("hd_at", 0.0) > 2.0:
        PF["hd_at"] = now
        _hd_preload(screens, PF["url"], PF["rep"])   # adopted, warmed up or played since
    elif HD.get("pre") is not None and HD.get("pre") == PF["url"] \
            and now - PF.get("hd_chk", 0.0) > 5.0:
        PF["hd_chk"] = now
        ipc = HD.get("ipc")
        if ipc is not None and ipc.get("idle-active", .2) is True:   # the preload failed
            _vlog("hd preload failed: resolving again in a minute")
            _stream_failed(app, PF["url"])
    _rows_tick(app, res, now, screens)              # the rows below, resolved too
    p = app.page()
    is_entry = isinstance(p, cs.Entry)
    if now - PF["chk"] < (.05 if is_entry else .1):       # the page lookup is not free
        return
    PF["chk"] = now
    url = None
    if is_entry:
        yt = [x for x in p.audio_tracks() if x[0] == "yt"]
        url = yt[0][1] if yt else None
    else:
        items, sel = getattr(p, "items", None), getattr(p, "sel", 0)
        if isinstance(items, list) and 0 <= sel < len(items):
            url = _row_yt(p, items[sel])
    fmt = _prefetch_fmt(screens)
    if url != PF["dwell"]:
        PF["dwell"], PF["since"] = url, now
        return
    dwell = .05 if is_entry else .2
    if not url or url == PF["url"] or now - PF["since"] < dwell:
        return
    if url == PF.get("fail_url") and now - PF.get("fail_at", 0.0) < 60:
        return                            # that resolve failed: wait a minute, not a flood
    if res.ask(url, fmt):
        PF.update(url=url, fmt=fmt, rep=None, at=0.0)
        PF["live"] = True


# The rows below the highlighted one: their videos are resolved in the background too, so
# opening one you just scrolled to costs no resolve. One request at a time, only while the
# highlighted row has nothing going (the resolver is single-threaded and V must never queue
# behind a row that is merely on screen). Nothing is preloaded here: the one idle player
# belongs to the highlighted row; these replies land in the resolver's own cache.
ROWS = {"page": None, "sel": None, "since": 0.0, "next": 0.0, "url": None, "fail": {}}
ROWS_LOOK = 4                 # how far below the highlighted row to look
ROWS_GAP = 1.5                # seconds between two background resolves
ROWS_SETTLE = 1.0             # the list must have been still this long


def _rows_tick(app, res, now, screens):
    """Ask the resolver for the next few rows below the highlighted one (see ROWS)."""
    def busy():
        fn = getattr(res, "busy", None)
        return bool(fn()) if fn is not None else False

    if PF["live"]:
        return                                 # the highlighted row owns the resolver now
    if ROWS["url"] is not None:                # ours: collect the reply (it is cached)
        rep = None
        if busy():
            rep = res.poll()
            if busy():
                return
        if isinstance(rep, dict) and rep.get("err") and len(ROWS["fail"]) < 64:
            ROWS["fail"][ROWS["url"]] = now + 90   # a bad link: not again for a while
        ROWS.update(url=None, next=now + 0.5)  # answered, or read elsewhere: move on
    if busy():
        return
    p = app.page()
    items, sel = getattr(p, "items", None), getattr(p, "sel", 0)
    if not isinstance(items, list) or not (0 <= sel < len(items)):
        ROWS.update(page=None, sel=None, url=None)
        return
    if p is not ROWS["page"] or sel != ROWS["sel"]:
        ROWS.update(page=p, sel=sel, since=now, next=0.0, url=None)
        return                                 # a new row: the list must be still a moment
    if now - ROWS["since"] < ROWS_SETTLE or now < ROWS["next"]:
        return
    fmt = _prefetch_fmt(screens)
    hi = _row_yt(p, items[sel])
    if hi is not None and PF["url"] != hi:
        ROWS["next"] = now + 0.5               # the highlighted row goes first
        return
    for i in range(sel + 1, min(len(items), sel + 1 + ROWS_LOOK)):
        url = _row_yt(p, items[i])
        if not url or url == hi or url == PF["url"] or url == PF.get("fail_url"):
            continue
        if now < ROWS["fail"].get(url, 0.0):
            continue                           # its resolve failed recently: skip it
        cached = getattr(res, "cached", None)
        if cached is not None and cached(url, fmt):
            continue
        ROWS.update(url=url, next=now + ROWS_GAP)
        res.ask(url, fmt)                      # its reply is kept, never shown
        return
    ROWS["next"] = now + 2.0                   # nothing left below: look again later


def _prefetch_rep(url, fmt):
    """A finished prefetch for this request, if still fresh (30 min).

    A 720p resolve serves the small screen too, so choosing a screen at V does not
    waste the request (the panel alone only prefetches 480p)."""
    if PF["url"] != url or PF["rep"] is None or time.time() - PF["at"] >= 1800:
        return None
    if PF["fmt"] == fmt or (fmt == FMT_PANEL and PF["fmt"] == FMT_HD):
        return PF["rep"]
    return None


# One idle mpv kept ready: its 12-20 s cold start then happens while reading, not at V.
# file: the url already loaded into it (buffering in the background, paused and vo=null);
# rep: its (video, audio) urls, so a preloaded file needs no resolve at all.
WARM = {"proc": None, "ipc": None, "file": None, "rep": None}


def _video_sock():
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp",
                        "cz-video-%d.sock" % os.getpid())


def _warm_start():
    """Starts one idle mpv if none is ready. It has no file, so it touches no screen."""
    import subprocess
    p = WARM["proc"]
    if p is not None and p.poll() is None:
        return
    _warm_drop()
    if cs.PREF.get("videoWarm", "on") != "on":
        return
    sock = _video_sock()
    try:
        os.unlink(sock)
    except OSError:
        pass
    try:
        argv = ["mpv", "--no-config", "--no-terminal", "--input-ipc-server=" + sock,
                "--idle=yes", "--vo=null", "--pause=yes",
                # no --gpu-context/--gpu-api here: with vo=null they only build a vc4 GL
                # context, which holds ~30 MB of CMA for the whole session and starves
                # every HDMI video (mpv picks the DRM context itself when vo=gpu is set)
                "--osd-level=0", "--osc=no", "--osd-bar=no",
                "--input-default-bindings=no", "--input-terminal=no", "--ytdl=no",
                # ready for a TV later: if this player is taken for an HDMI video, the mode
                # and draw surface are already the ones that fit CMA (inert while vo=null)
                "--drm-mode=" + display.HD_MODE, "--drm-draw-surface-size=" + display.hd_surface(),
                "--profile=fast", "--fbo-format=rgb8",
                # vo=drm (the panel) scales in software: zimg's set-up costs ~0.6 s, swscale's
                # none; and it has no direct rendering, so trying it costs a second decoder start
                "--sws-allow-zimg=no", "--vd-lavc-dr=no",
                "--audio-buffer=1",                            # a sleeping BT sink wakes in half the time
                "--cache=auto", "--cache-secs=20",              # a paused preload stays bounded
                "--demuxer-max-bytes=24MiB", "--demuxer-max-back-bytes=2MiB"]
        ad = cs.audio_device()
        if ad:
            argv.append("--audio-device=" + ad)
        WARM["proc"] = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True,
            preexec_fn=_die_with_app)   # no orphan holding DRM
    except OSError:
        WARM["proc"] = None


def _warm_drop():
    '''Forget the idle player, closing its socket first (no fd leak).'''
    ipc = WARM.get("ipc")
    if ipc is not None:
        try:
            ipc.close()
        except Exception:
            pass
    WARM.update(proc=None, ipc=None, file=None, rep=None)


def _warm_ipc(wait=.5):
    """The idle player's IPC, connected (a short wait: it is only used to preload)."""
    p = WARM["proc"]
    if p is None or p.poll() is not None:
        _warm_drop()
        return None
    if WARM["ipc"] is not None:
        return WARM["ipc"]
    ipc = MpvIPC(_video_sock())
    if not ipc.connect(wait=wait, alive=lambda: p.poll() is None):
        return None
    WARM["ipc"] = ipc
    return ipc


def _preload(url, rep, wait=.5):
    """Loads a resolved video into the idle mpv: it buffers while the post is read, paused."""
    ipc = _warm_ipc(wait)
    if ipc is None or WARM["file"] == url:
        return
    ipc.cmd("set_property", "pause", True)     # a finished video left the option false
    ipc.cmd("set_property", "audio-files", [rep["a"]] if rep.get("a") else [])
    skip = _skip_start(WARM, ipc, _video_sock(), rep["v"])
    r = ipc.cmd("loadfile", rep["v"], "replace")
    _vlog("preload %r" % (r,))
    if r is not None and r.get("error") in (None, "success"):
        WARM["file"], WARM["rep"] = url, (rep["v"], rep.get("a") or "")
        if skip:
            _skip_go(WARM, _video_sock(), rep["v"])
    elif skip:
        ipc.cmd("vf", "remove", "@czbk")


def _warm_take(keys, app, screens, other, stop=None, url=None):
    """(proc, ipc, url already loaded) from the idle player, or None (cancelled -> stop filled)."""
    if stop is None:
        stop = []
    p = WARM["proc"]
    if p is None or p.poll() is not None or cs.PREF.get("videoWarm", "on") != "on":
        _warm_drop()
        return None
    ipc = WARM["ipc"]
    if ipc is None:
        ipc = MpvIPC(_video_sock())
        def tick():
            for k in keys.poll(0):
                if k in ("j", "q"):
                    stop.append(k)
                    return False
                _load_key(app, screens, other, k)
            return True
        if not ipc.connect(alive=lambda: p.poll() is None, tick=tick):
            return None if not stop else None
    _skip_stop(WARM, 1.5 if url and WARM["file"] == url else 0.0, ipc)   # paused, no filter
    f, rep = WARM["file"], WARM["rep"]
    WARM.update(proc=None, ipc=None, file=None, rep=None)   # the caller owns p and ipc now
    return p, ipc, f, rep


def _prefetch_waiting(url, fmt):
    """The same request is already resolving: wait for it instead of asking again."""
    return bool(PF["live"] and PF["url"] == url)


def _direct_media(url):
    """A URL that already points at playable media, so the resolver is pure overhead."""
    u = (url or "").lower().split("?")[0].split("#")[0]
    return u.startswith("file://") or u.endswith(
        (".mp4", ".m4v", ".webm", ".mkv", ".mov", ".ogv", ".m3u8", ".mpd",
         ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wav"))


def _start_player(app, screens, keys, other, url, fmt, name, title, sock, dev, bar):
    """Starts mpv idle (its cold start overlaps the resolve), resolves url and loads it.

    Returns ((proc, ipc), vurl, aurl) ready for the first screen, or None when it was
    cancelled or failed; the player is cleaned up here in that case."""
    import subprocess
    log = "/tmp/cz-video.log"
    proc = ipc = None
    ok = False
    loaded = lrep = None
    try:
        stop = []
        got = _warm_take(keys, app, screens, other, stop, url)   # any screen: the idle player is cheap
        if got is not None:                  # an idle mpv from earlier: no cold start now
            proc, ipc, loaded, lrep = got
        elif stop:                            # cancelled while connecting: do not restart
            return None
        else:
            w = WARM["proc"]
            if w is not None and w.poll() is None:
                w.terminate()                # its socket is about to be replaced
                try:
                    w.wait(2)
                except Exception:
                    try:
                        w.kill()
                    except OSError:
                        pass
            _warm_drop()
            try:
                os.unlink(sock)
            except OSError:
                pass
            errf = open(log, "wb")
            try:
                argv = ["mpv", "--no-config", "--no-terminal", "--input-ipc-server=" + sock,
                        "--idle=yes", "--vo=null", "--pause=yes", "--gpu-context=drm", "--gpu-api=opengl",
                        # vo=drm (the panel) scales in software: zimg's set-up costs ~0.6 s, swscale's
                        # none; and it has no direct rendering, so trying it costs a second decoder start
                        "--sws-allow-zimg=no", "--vd-lavc-dr=no",
                        "--osd-level=0", "--osc=no", "--osd-bar=no",
                        "--input-default-bindings=no", "--input-terminal=no", "--ytdl=no",
                        # the same cache the idle player has: a paused vo=null player only
                        # demuxes (and only has video-params) when it is told to cache ahead
                        "--cache=auto", "--cache-secs=20",
                        "--demuxer-max-bytes=24MiB", "--demuxer-max-back-bytes=2MiB"]
                if name == "hdmi":
                    # the mode the app already set (no modeset mid-app); the small draw surface
                    # keeps the GL buffers inside 64 MB CMA (display.hd_size).
                    argv += ["--profile=fast", "--fbo-format=rgb8", "--drm-mode=" + display.HD_MODE,
                             "--drm-draw-surface-size=" + display.hd_surface()]
                ad = cs.audio_device()
                if ad:
                    argv.append("--audio-device=" + ad)
                proc = subprocess.Popen(
                    argv,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=errf, start_new_session=True,
                    preexec_fn=_die_with_app)   # no orphan holding DRM
            finally:
                errf.close()
        res = getattr(app, "resolver", None)      # one yt-dlp import for the app's life
        vurl = aurl = ""
        t0, last = time.time(), 0.0
        _vphase("resolve_start")
        have = loaded == url and bool(lrep)       # the idle player may already hold it
        skip = have and bool(ipc.get("path"))     # ...and confirmed loaded
        if not have and _direct_media(url):
            have, lrep = True, (url, "")           # a plain file or stream: yt-dlp adds nothing
            _vlog("direct media")
        if have:
            _vlog("preloaded" if skip else "preloaded, reload")
            vurl, aurl = lrep
        rep = None if have else _prefetch_rep(url, fmt)   # resolved while the post was open
        wait = (not have) and rep is None and _prefetch_waiting(url, fmt)
        if have:
            pass
        elif rep is not None:
            _vlog("prefetch hit")
            PF["rep"] = None                     # used once
            vurl, aurl = rep["v"], rep.get("a") or ""
        elif res is not None and (wait or res.ask(url, fmt)):
            if wait:
                _vlog("prefetch wait")
            else:
                PF.update(live=False, url=None, rep=None)   # this ask supersedes a prefetch
            rep = None
            while rep is None:
                rep = res.poll()
                if rep is not None:
                    break
                if time.time() - last >= 1.0:
                    last = time.time()
                    _video_status_load(screens, name, title, "Loading",
                                       _bar_frac(bar, .05, .35, (time.time() - t0) / 20.0))
                for k in keys.poll(.02):
                    if k in ("j", "q"):          # Esc is not a stop: it goes to the app
                        return                  # the child finishes; its reply is dropped by id
                    _load_key(app, screens, other, k)
            PF.update(live=False, url=None, rep=None)
            if rep.get("err") or not rep.get("v"):
                _vlog("resolver failed (%r): retrying with yt-dlp" % (rep.get("err"),))
                try:
                    p = subprocess.Popen(
                        ["yt-dlp", "-S", "vcodec:h264", "-f", fmt, "-g", "--no-playlist", url],
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                    got = (p.stdout.read() or "").split()
                except OSError:
                    got = []
                if not got:
                    app.say(rep.get("err") or "No video found")
                    return None
                vurl, aurl = got[0], (got[1] if len(got) > 1 else "")
            else:
                vurl, aurl = rep["v"], rep.get("a") or ""
        else:
            try:
                ytdl = subprocess.Popen(["yt-dlp", "-S", "vcodec:h264", "-f", fmt, "-g", "--no-playlist", url],
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            except OSError:
                app.say("yt-dlp is missing")
                return None
            while ytdl.poll() is None:
                if time.time() - last >= 1.0:
                    last = time.time()
                    _video_status_load(screens, name, title, "Loading",
                                       _bar_frac(bar, .05, .35, (time.time() - t0) / 20.0))
                for k in keys.poll(.02):
                    if k in ("j", "q"):          # Esc is not a stop: it goes to the app
                        ytdl.kill()
                        try:
                            ytdl.wait(2)
                        except Exception:
                            pass
                        return
                    _load_key(app, screens, other, k)
            got = (ytdl.stdout.read() or "").split()
            if not got:
                app.say("No video found")
                return None
            vurl, aurl = got[0], (got[1] if len(got) > 1 else "")
        _vlog("resolved in %.1fs" % (time.time() - t0))
        _vphase("resolve_done", err=rep.get("err") if rep else None)
        if not vurl:
            return None
        if ipc is None:          # the warm player is connected already
            stop = []            # a key asked to stop while the socket came up
            def tick():
                for k in keys.poll(0):
                    if k in ("j", "q"):
                        stop.append(k)
                        return False
                    _load_key(app, screens, other, k)
                return True
            ipc = MpvIPC(sock)
            if not ipc.connect(alive=lambda: proc.poll() is None, tick=tick):
                if not stop:
                    app.say("The video player did not start")
                return None
        _vlog("ipc ready")
        if skip:                             # already loaded and buffered by the idle player
            pass
        else:
            ipc.cmd_wait(10.0, "set_property", "pause", True)   # a finished video left the option false
            r = ipc.cmd_wait(10.0, "set_property", "audio-files", [aurl] if aurl else [])
            _vlog("audio-files r=%r" % (r,))
            r = ipc.cmd_wait(10.0, "loadfile", vurl, "replace")
            _vlog("loadfile r=%r" % (r,))
            if r is not None and r.get("error") not in (None, "success"):
                app.say("The video did not start")
                return None
        ok = True
        return (proc, ipc), vurl, aurl
    finally:
        if not ok:
            if ipc is not None:
                ipc.close()
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(2)
                except Exception:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    try:
                        proc.wait(1)
                    except Exception:
                        pass
            try:
                os.unlink(sock)
            except OSError:
                pass


HD = {"proc": None, "ipc": None, "at": 0.0}
HD_IDLE = 1800.0                   # seconds of quiet before the persistent player goes away
RELAY = {"at": 0.0, "shown": False, "want": False}   # snapshot relay on the idle HDMI player


def _hd_sock():
    """The HDMI player's own socket: the warm panel player owns cz-video-<pid>.sock."""
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp",
                        "cz-hd-%d.sock" % os.getpid())


def _hd_alive():
    p = HD.get("proc")
    return p is not None and p.poll() is None


# Children (mpv, the resolver) are threaded: glibc's default of 8 arenas a core keeps
# tens of MB of freed memory in each player, and this board has ~350 MB and zram swap.
os.environ.setdefault("MALLOC_ARENA_MAX", "2")


try:                                           # loaded once here: the forked child must not dlopen
    import ctypes                               # (other threads may hold the loader/malloc locks)
    _PRCTL = ctypes.CDLL(None).prctl
except Exception:
    _PRCTL = None


def _die_with_app():
    """preexec for the players: they go when the app does, even on kill -9.
    An orphan would keep DRM master: a frozen TV the launcher can never draw on again.
    Runs in the forked child, so it only calls the prctl loaded at import."""
    if _PRCTL is not None:
        _PRCTL(1, 15)                           # PR_SET_PDEATHSIG, SIGTERM


def _hd_argv(sock, dev="/dev/dri/card0", first=None):
    """first: a picture of the app's HDMI page. The player opens with it, so its first
    commit shows the page the TV already has; with no file it would show its empty window."""
    return ["mpv", "--no-config", "--quiet", "--msg-level=all=error", "--term-osd=no",
            "--input-ipc-server=" + sock,
            "--idle=yes", "--keep-open=yes", "--force-window=" + ("yes" if first else "immediate"),
            "--image-display-duration=inf",
            "--vo=gpu", "--gpu-context=drm", "--gpu-api=opengl",
            "--drm-device=" + dev,
            # the same mode and draw surface the working HDMI path pins: a 1080p TV mode
            # does not fit the 64 MB CMA and then nothing is ever drawn
            "--drm-mode=" + display.HD_MODE, "--drm-draw-surface-size=" + display.hd_surface(),
            "--profile=fast", "--fbo-format=rgb8",
            "--background-color=#%02x%02x%02x" % tuple(cs.BG),
            "--pause=yes",
            "--osd-level=0", "--osc=no", "--osd-bar=no",
            "--input-default-bindings=no", "--input-terminal=no", "--ytdl=no",
            "--audio-buffer=1", "--audio-stream-silence=yes",
            "--cache=auto", "--cache-secs=20",
            "--demuxer-max-bytes=24MiB", "--demuxer-max-back-bytes=2MiB"] + ([first] if first else [])


def _hd_popen(dev="/dev/dri/card0", first=None):
    """Starts the persistent player. UI thread only: PR_SET_PDEATHSIG fires when the
    *thread* that forked the child ends, so a worker thread's player died with it."""
    import subprocess
    sock = _hd_sock()
    try:
        os.unlink(sock)
    except OSError:
        pass
    log = open("/tmp/cz-hd.log", "wb")
    try:
        return subprocess.Popen(_hd_argv(sock, dev, first), stdin=subprocess.DEVNULL,
                                stdout=log, stderr=log,     # mpv's messages go to stdout
                                start_new_session=True, preexec_fn=_die_with_app)
    finally:
        log.close()


def _hd_spawn(p):
    """Waits for the started player's window. Runs in a thread: it touches no screen and
    no key. (proc, ipc) once vo=gpu is up, else None (the player is killed)."""
    sock = _hd_sock()
    ipc = MpvIPC(sock)
    t0 = time.time()
    ok = False
    try:
        ok = ipc.connect(wait=20.0, alive=lambda: p.poll() is None)
        t1 = time.time()
        while ok and p.poll() is None and time.time() - t0 < 25:
            if ipc.get("vo-configured", 2.0) is True:       # the window is up: GL is built
                _vlog("hd spawn: socket %.2fs, window %.2fs" % (t1 - t0, time.time() - t0))
                return p, ipc
            time.sleep(.05)
    except Exception as e:                 # a player left running would hold DRM master
        _vlog("hd spawn error %r" % (e,))
    _vlog("hd spawn failed (socket=%r exit=%r)" % (ok, p.poll()))
    try:
        ipc.close()
    except Exception:
        pass
    if p.poll() is None:
        p.kill()
        try:
            p.wait(2)
        except Exception:
            pass
    return None


def _hd_start(screens, keys=None, app=None, other=None):
    """The persistent player's ipc when it is up (it is started by _hd_start_async)."""
    return HD.get("ipc") if _hd_alive() else None


def _hd_idle(screens, now, app=None):
    """Stops the persistent HDMI player after a quiet spell: its GL context holds CMA."""
    if HD.get("proc") is None or not _hd_alive():
        return False
    if now - HD.get("at", 0.0) < HD_IDLE:
        return False
    _vlog("hd idle stop %.0fs" % (now - HD.get("at", 0.0),))
    HD["idle_at"] = now
    _hd_stop(screens)
    if app is not None:
        app.dirty = True
        for scr in screens.all():
            scr.old = None
    return True


def _hd_is_page(scr):
    return scr is not None and getattr(getattr(scr, "out", None), "mpv", False)


def _hd_first(im):
    """The HDMI page as a picture file for the player's first frame (None: none drawn yet)."""
    path = "/dev/shm/cz-hd-first-%d.png" % os.getpid()
    try:
        os.unlink(path)
    except OSError:
        pass
    if im is None:
        return None
    try:
        im.save(path, compress_level=1)
        return path
    except Exception as e:
        _vlog("hd first page: %r" % (e,))
        return None


def _hd_start_async(screens, keys=None, app=None, other=None):
    """Builds the persistent player without freezing the keys.

    The app's HDMI page is detached (DRM master dropped, the mapping kept), so the TV keeps
    showing the app while mpv spends its 5-7 s on GL; a thread spawns and waits for it, and
    the UI loop adopts it (_hd_adopt): from then on the app draws on the player's overlay."""
    if _hd_alive() or HD.get("starting") or HD.get("ready") is not None:
        return False
    if screens.big is None or _hd_is_page(screens.big) or screens.panel is None:
        return False
    dev = getattr(getattr(screens.big, "out", None), "path", None)
    if not dev:                               # an fbdev HDMI: no DRM card to hand over
        return False
    try:
        if not screens.detach("hdmi"):
            return False
    except Exception as e:
        _vlog("hd async detach: %r" % (e,))
        return False
    HD.update(starting=True, ready=None, t=time.time())
    try:
        p = _hd_popen(dev)
    except OSError as e:
        _vlog("hd popen: %r" % (e,))
        HD.update(starting=False, ready=False)
        return False

    def work():
        r = None
        try:
            r = _hd_spawn(p)
        except Exception as e:
            _vlog("hd async start: %r" % (e,))
        finally:
            HD["ready"] = r or False
            HD["starting"] = False

    import threading
    threading.Thread(target=work, daemon=True).start()
    return True


def _hd_adopt(screens, app=None):
    """UI thread: a finished start becomes the HDMI screen (or the page comes back)."""
    r = HD.get("ready")
    if r is None or HD.get("starting"):
        return False
    HD["ready"] = None
    if r is False:
        _vlog("hd start failed: HDMI back to the app")
        HD["retry"] = time.time() + 300.0
        try:
            screens.reclaim_screen("hdmi", time.time())
        except Exception:
            pass
        if app is not None:
            app.dirty = True
        return False
    p, ipc = r
    page = getattr(screens.big, "old", None)    # what the TV shows now: the overlay starts with it
    screens.hand_over()                   # the old page is given up: mpv owns the CRTC now
    try:
        def closed():
            import traceback
            _vlog("hd overlay closed: %s" % " < ".join(
                "%s:%d" % (f.name, f.lineno) for f in reversed(traceback.extract_stack()[-7:-1])))
            _hd_stop(None)
        out = display.MpvOut(ipc, *display.hd_size(), on_close=closed)
    except OSError as e:
        _vlog("hd page: %r" % (e,))
        HD.update(proc=p, ipc=ipc)
        _hd_stop(screens)
        return False
    screens.big = display.Screen(out)
    screens.yielded = None
    if page is not None:                  # on before the warm-up clip replaces the first picture
        try:
            out.put(0, 0, page.resize((out.w, out.h), Image.BILINEAR) if page.size != (out.w, out.h) else page)
            out.present()
        except Exception as e:
            _vlog("hd first overlay: %r" % (e,))
    _hd_first(None)                       # the player has read its first picture
    HD.update(proc=p, ipc=ipc, at=time.time(), pre=None)
    _vlog("hd adopted %.2fs after the start" % (time.time() - HD.get("t", time.time()),))
    # the first file a player opens costs ~0.9 s more than the next (decoder and demuxer
    # set-up, page-ins): a 1 s black clip, muted, under the app's page pays it now
    warm = os.path.join(os.path.dirname(os.path.abspath(__file__)), "warm.mp4")
    if os.path.exists(warm):
        ipc.send("set_property", "mute", True)
        ipc.send("loadfile", warm, "replace")
        ipc.send("set_property", "pause", False)
        HD["warming"] = time.time() + 4.0     # _hd_flush stops it at eof or after 4 s
    if app is not None:
        app.dirty = True
    screens.big.old = None
    return True


def _hd_warm_end(ipc):
    """The warm-up clip is done (or a video replaces it): the player idles, unmuted."""
    HD["warming"] = 0.0
    HD["pre"] = None
    ipc.send("stop")
    ipc.send("set_property", "pause", True)
    ipc.send("set_property", "mute", False)


def _hd_flush(screens, force=False):
    """Sends a coalesced overlay update to the player (the UI loop calls this every pass)."""
    w, ipc = HD.get("warming"), HD.get("ipc")
    if w and ipc is not None and time.time() >= w - 2.5:   # the clip is 1 s long
        if time.time() >= w or ipc.get("eof-reached", .2):
            _vlog("hd warm-up done")
            _hd_warm_end(ipc)
    if _hd_is_page(screens.big):
        try:
            screens.big.out.flush(force)
        except Exception:
            pass


def _hd_cover(screens, app=None):
    """A video on the persistent player is over: the app's page goes back on the TV."""
    if _hd_is_page(screens.big):
        screens.big.out.show()
        screens.big.old = None
    if app is not None:
        app.dirty = True


def _hd_stop(screens=None):
    """Stop the persistent player and, when asked, take the HDMI back for the app."""
    if HD.get("stopping"):
        return
    HD["stopping"] = True
    try:
        if screens is not None and _hd_is_page(screens.big):
            s, screens.big = screens.big, None
            s.out.on_close = None
            try:
                s.close()
            except Exception:
                pass
        ipc, p = HD.get("ipc"), HD.get("proc")
        HD.update(proc=None, ipc=None, pre=None)
        if ipc is not None:
            try:
                ipc.cmd("quit")
            except Exception:
                pass
            try:
                ipc.close()
            except Exception:
                pass
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(2)
            except Exception:
                try:
                    p.kill()
                    p.wait(1)
                except Exception:
                    pass
        try:
            os.unlink(_hd_sock())
        except OSError:
            pass
        if screens is not None:
            try:
                screens.reclaim_screen("hdmi", time.time())
            except Exception:
                pass
    finally:
        HD["stopping"] = False


def _hd_show(app, screens):
    """Snapshot relay: draw the app at HDMI size and show it in the idle persistent player."""
    ipc = HD.get("ipc")
    panel = screens.panel
    if ipc is None or panel is None or not _hd_alive():
        return
    try:
        sw, sh = display.hd_size()
        setup(sw, sh)
        app.resize(sw, sh)
        app.draw().save("/tmp/cz-relay.bmp")
    except Exception:
        return
    finally:
        try:
            setup(panel.w, panel.h)
            app.resize(panel.w, panel.h)
        except Exception:
            pass
    ipc.send("set_property", "pause", True)
    ipc.send("loadfile", "/tmp/cz-relay.bmp", "replace")
    ipc.send("set_property", "pause", False)
    RELAY["shown"] = True
    HD["pre"] = None


def _stream_failed(app, url):
    """A stream url was refused (YouTube can revoke one before it expires): forget it
    everywhere, so the next V resolves afresh, and the prefetch retries only after a
    minute (each retry is a request to YouTube)."""
    res = getattr(app, "resolver", None)
    if res is not None and url:
        try:
            res.forget(url)
        except Exception:
            pass
    PF.update(live=False, url=None, rep=None, fail_url=url, fail_at=time.time())
    HD["pre"] = None


def _hd_load_failed(app, ipc, url):
    """The stream did not open: say so, and resolve it afresh next time."""
    app.say("The video did not play")
    ipc.cmd("stop")
    _stream_failed(app, url)


def _hd_preload(screens, url, rep):
    """Loads the post's video into the HDMI player under the app's page, paused and
    muted: V then only lifts the page and unpauses (the first frame is already there)."""
    ipc = HD.get("ipc")
    if ipc is None or HD.get("warming") or HD.get("pre") == url \
            or cs.PREF.get("videoHd") != "on" or RELAY.get("shown") \
            or not _hd_is_page(getattr(screens, "big", None)) or not _hd_alive():
        return
    ipc.send("set_property", "pause", True)
    ipc.send("set_property", "mute", True)
    ipc.send("set_property", "audio-files", [rep["a"]] if rep.get("a") else [])
    skip = _skip_start(HD, ipc, _hd_sock(), rep["v"])
    ipc.send("loadfile", rep["v"], "replace")
    HD["pre"], HD["pre_v"] = url, rep["v"]
    if skip:
        _skip_go(HD, _hd_sock(), rep["v"])
    _vlog("hd preload")


def _play_hd(screens, keys, app, url, title):
    """Try the persistent HDMI player; True once it has a picture, False to fall back."""
    try:
        _play_hd_run(screens, keys, app, url, title)
    finally:
        if not getattr(app, "video", None):   # not kept playing: the app's page goes back on
            _hd_cover(screens, app)
    ok = bool(HD.pop("shown", False))
    _vlog("hd done shown=%r" % (ok,))
    return ok


def _play_hd_run(screens, keys, app, url, title):
    """The HDMI video path: load into the persistent player (no per-video GL init).

    HD["shown"]: True once played, "cancel" for a stop or a stream that would not load
    (no fallback: the cold player could not do better), False when the player itself
    failed (the caller falls back to the cold player)."""
    HD["shown"] = "cancel"
    other = screens.panel
    _vlog("hd run enter url=%r" % (url[:40],))
    if other is not None:                     # the free screen keeps the app while it loads
        try:
            show(app, screens, other)
        except Exception:
            pass
    try:                                      # the TV says Loading until the first frame
        _video_status_load(screens, "hdmi", title, "Loading", .05)
        _hd_flush(screens, True)
    except Exception:
        pass
    fmt = FMT_HD
    res = getattr(app, "resolver", None)
    rep = _prefetch_rep(url, fmt)
    wait = rep is None and _prefetch_waiting(url, fmt)
    _vlog("hd run rep=%r wait=%r res=%r" % (bool(rep), wait, res is not None))
    if _direct_media(url):                    # a plain file or stream: the resolver is overhead
        rep, wait = {"v": url, "a": ""}, False
    t0, last = time.time(), 0.0
    vurl = aurl = ""
    if rep is not None:                       # kept: after J the HDMI player preloads it
        _vlog("prefetch hit")                 # again, so a second V is instant too
        vurl, aurl = rep["v"], rep.get("a") or ""
    elif res is not None and (wait or res.ask(url, fmt)):
        if not wait:
            PF.update(live=False, url=None, rep=None)
        rep = None
        while rep is None:
            rep = res.poll()
            if rep is not None:
                break
            if time.time() - t0 > 45:              # a stuck/bot-checked resolve: fall back
                break
            if time.time() - last >= 1.0:
                last = time.time()
                _video_status_load(screens, "hdmi", title, "Loading",
                                   _bar_frac([0.0], .05, .35, (time.time() - t0) / 20.0))
                _hd_flush(screens, True)
            for k in keys.poll(.02):
                if k in ("j", "q"):
                    return
                if k == "v":
                    continue
                _load_key(app, screens, other, k)
        PF.update(live=False, url=None, rep=None)
        if rep is not None and rep.get("v"):
            vurl, aurl = rep["v"], rep.get("a") or ""
        elif rep is not None and rep.get("err"):
            _vlog("resolver err %r" % (rep.get("err"),))
    if not vurl:                                    # yt-dlp CLI: works even after a bot-check
        import subprocess
        try:
            ytdl = subprocess.Popen(["yt-dlp", "-S", "vcodec:h264", "-f", fmt, "-g",
                                     "--no-playlist", url],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError:
            app.say("yt-dlp is missing")
            return
        while ytdl.poll() is None:
            for k in keys.poll(.02):
                if k in ("j", "q"):
                    ytdl.kill()
                    try:
                        ytdl.wait(2)                 # no zombie left behind
                    except Exception:
                        pass
                    return
                if k == "v":
                    continue
                _load_key(app, screens, other, k)
        got = (ytdl.stdout.read() or "").split()
        if got:
            vurl, aurl = got[0], (got[1] if len(got) > 1 else "")
    if not vurl:
        app.say("No video found")
        return
    _vlog("hd resolved")
    ipc = _hd_start(screens, keys, app, other)
    _vlog("hd start ipc=%r" % (ipc is not None,))
    if ipc is None:                           # the player itself failed: the cold one tries
        HD["shown"] = False
        return
    RELAY["shown"] = False
    if HD.get("warming"):
        HD["warming"] = 0.0
    pre = HD.get("pre") == url and HD.get("pre_v") == vurl
    if pre:                                   # a swapping board can take >0.5 s to answer:
        # No answer (None) is a player still opening the stream, not a lost preload:
        # loading it again only starts the wait over (8 s seen on a swapping board). If the
        # stream did fail, the play loop below sees mpv go idle and says so.
        path = ipc.get("path", 1.0)
        idle = ipc.get("idle-active", 1.0) if path is not None else None
        pre = path in (vurl, None) and idle is not True
        if not pre:
            _vlog("hd preload unused: path %r idle %r" % (path == vurl, idle))
    elif HD.get("pre"):
        _vlog("hd preload unused: url %r v %r" % (HD.get("pre") == url, HD.get("pre_v") == vurl))
    HD["pre"] = None                         # whatever happens next, the file is this play's
    _skip_stop(HD, 1.5 if pre else 0.0, ipc)  # paused and filter-free before it plays
    if not pre:
        ipc.send("vf", "remove", "@czbk")    # a preload that was replaced
    ipc.send("set_property", "mute", False)
    if pre:
        _vlog("hd preloaded: no load")
    else:
        ipc.cmd_wait(10.0, "set_property", "pause", True)
        ipc.cmd_wait(10.0, "set_property", "audio-files", [aurl] if aurl else [])
        r = ipc.cmd_wait(10.0, "loadfile", vurl, "replace")
        _vlog("hd loadfile r=%r err=%r" % (r, r.get("error") if isinstance(r, dict) else r))
        if r is not None and r.get("error") not in (None, "success"):
            app.say("The video did not start")
            _vlog("hd loadfile refused: %r" % (r,))
            return
    HD["at"] = time.time()
    _vlog("hd after load: alive=%r ipc=%r" % (_hd_alive(), ipc is not None))
    # A paused vo=gpu player does not demux, so waiting for a buffer here waits forever
    # (that was "hd never played"). Unpause at once: the window is already up, so the first
    # frame lands as soon as it decodes.
    ipc.send("set_property", "pause", False)
    t0, last = time.time(), 0.0
    playing = shown = keep = new = False
    while _hd_alive():
        now = time.time()
        if not new:                              # until mpv switches files, time-pos, the
            new = ipc.get("path", .5) == vurl    # picture and eof are the old file's
            if not new and (now - t0 > 30 or (now - t0 > 3 and ipc.get("idle-active", .5))):
                _vlog("hd never switched file (%.0fs)" % (now - t0,))
                _hd_load_failed(app, ipc, url)
                return
        elif not shown:                          # the overlay hides the video: catch the
            if ipc.get("idle-active", .5):       # the stream would not open (mpv went idle)
                _vlog("hd load failed (%.1fs)" % (now - t0,))
                _hd_load_failed(app, ipc, url)
                return
            pos = ipc.get("time-pos", .5)        # first frame at once, not a second late
            vw = ipc.get("video-out-params/w", .5) if isinstance(pos, (int, float)) else None
            if isinstance(vw, int) and vw > 0:   # a picture: audio alone keeps the page up
                shown = playing = True
                HD["shown"] = True
                if _hd_is_page(screens.big):
                    screens.big.out.hide()
                _vlog("hd first time-pos %.1f" % pos)
                _vphase("hd_first_time_pos", pos=round(pos, 2))
            elif isinstance(pos, (int, float)) and pos >= 3.0:
                shown = playing = True           # sound and no picture: the page stays up
                HD["shown"] = True
                _vlog("hd plays with no picture")
            elif now - t0 > 30:
                c = ipc.get("demuxer-cache-duration", .5)
                _vlog("hd never played (%.0fs, cache %r)" % (now - t0, c))
                if isinstance(c, (int, float)) and c > 1.0:
                    HD["shown"] = False          # data but no frames: the player is stuck
                    app.say("The video did not play")
                    ipc.cmd("stop")
                else:
                    _hd_load_failed(app, ipc, url)
                return
        if shown and now - last >= 1.0:
            last = now
            pos = ipc.get("time-pos", .5)
            playing = isinstance(pos, (int, float)) and not ipc.get("pause", .5)
            if playing and now - HD.get("pos_t", 0.0) >= 4.0:
                HD["pos_t"] = now
                _vlog("hd pos %.1f" % pos)
            if shown and ipc.get("eof-reached", .5):   # only after a frame: the relay image
                break                                    # can leave eof set on entry
            if playing and other is not None \
                    and cs.PREF.get("videoKeep", "on") == "on":
                keep = True
                break
        for k in keys.poll(.05 if shown else .02):
            if k in ("j", "q"):
                ipc.cmd("stop")
                return
            if k == "esc" and other is not None:
                continue                             # Esc while starting is not a stop
            if k == "v" and other is not None:
                continue
            _load_key(app, screens, other, k)
        if keep:
            break
    if keep:
        HD["at"] = time.time()
        HD["shown"] = True                       # kept is playing: do not fall back
        app.video = {"proc": HD["proc"], "ipc": ipc, "name": "hdmi", "title": title,
                     "persistent": True, "done": lambda: _hd_cover(screens, app)}
        return
    if not shown:
        HD["shown"] = False                      # the player died while loading
    _p = HD.get("proc")
    _vlog("hd loop ended alive=%r exit=%r" % (
        _hd_alive(), getattr(_p, "poll", lambda: None)() if _p is not None else None))
    ipc.cmd("stop")


def play_video(screens, keys, app, url, title="", screen=None):
    """Starts a video; see _play_video. A stop signal is ignored until it returns.

    The launcher shares the keyboard with the app and answers some keys itself (T) by
    terminating the child; without this a keypress during the load dropped the app back to
    the launcher and the video never appeared."""
    BUSY[0] = True
    try:
        return _play_video(screens, keys, app, url, title, screen)
    finally:
        BUSY[0] = False


def _play_video(screens, keys, app, url, title="", screen=None):
    """Hands one screen to mpv and plays url until it ends; the app keeps the other.

    HDMI first; when it is the only screen the panel is handed over. The free screen
    shows the title, the state and a progress bar (the buffering percentage while it
    loads, the position while it plays). Keys go over mpv's IPC socket: M/space pause,
    left/right 5 s, ,/. 10 s, up/down volume, T (or V) moves the video to the other
    screen at the same place, J/Q/Esc stop. The yielded screen is always reclaimed
    before this returns (and the next one handed over on a switch)."""
    import json
    import socket
    import subprocess
    if not url:
        return
    _VPHASE_T0[0] = time.time()
    _vphase("enter", url=url[:40])
    if screen != "panel" and not _hd_alive() and not HD.get("starting"):
        _prewarm_gl()                # hidden by the resolve; the HDMI GL init needs it cached
    # never run two players: stop a video left playing first (P5)
    if getattr(app, "video", None):
        app.video_stop()
        deadline = time.time() + 5.0
        while getattr(app, "video", None) and time.time() < deadline:
            try:
                app.video_tick(time.time())
            except Exception:
                pass
            time.sleep(0.1)
        if getattr(app, "video", None):
            app.video = None
    scr = getattr(app, "screens", None)
    if scr is not None and scr.big is None:
        try:
            scr.yielded = None           # the player is gone: let sync take the screen back
            scr.sync(time.time())
        except Exception:
            pass
    name = video_screen(screens, screen)
    if name == "hdmi" and HD.get("starting"):
        # the persistent player is still building its GL context: wait for it rather than
        # start a second player that could never take the screen
        _vlog("hd: V while the player starts")
        try:
            _video_status_load(screens, "hdmi", title, "Loading", .03)
        except Exception:
            pass
        while HD.get("starting"):
            for k in keys.poll(.05):
                if k in ("j", "q"):
                    return
                if k == "v":
                    continue
                _load_key(app, screens, screens.panel, k)
        _hd_adopt(screens, app)
        name = video_screen(screens, screen)
    if name == "hdmi" and _hd_alive() and getattr(app, "audio", None):
        app.audio_stop()
    if name == "hdmi":
        _vlog("hdmi path: videoHd=%r ipc=%r" % (cs.PREF.get("videoHd"),
                                               HD.get("ipc") is not None))
    if name == "hdmi" and cs.PREF.get("videoHd") == "on" and HD.get("ipc") is not None:
        _vlog("hdmi -> persistent player")
        if _play_hd(screens, keys, app, url, title):
            return
        _vlog("hd fallback to the cold player")   # the persistent player had no picture
        _hd_stop(screens)
        try:
            screens.sync(time.time())
        except Exception:
            pass
    dev = "/dev/dri/card0" if name == "hdmi" else "/dev/dri/card1"
    try:
        # Paint the loading page first: taking the warm player and resolving can both take
        # seconds, and until this runs the screen still shows whatever was there before.
        _video_status_load(screens, name, title, "Loading", .05)
    except Exception:
        pass
    sock = _video_sock()
    if getattr(app, "audio", None):
        app.audio_stop()
    app.agen += 1                            # a track still downloading must not start later
    other = screens.panel if name == "hdmi" else screens.big
    # Resolve here first: YouTube's extraction inside mpv is slow and blocks its command
    # socket, so cyberspace keeps both screens while yt-dlp runs.
    fmt = FMT_HD if name == "hdmi" else FMT_PANEL
    t0, last = time.time(), 0.0
    _vlog("play_video on %s, other=%s" % (name, other is not None))
    if other is not None:                     # the menu is gone: show the post while it loads
        try:
            show(app, screens, other)
        except Exception:
            pass
    bar = [0.0]                  # one bar for the whole start: resolve, buffer, player
    got = _start_player(app, screens, keys, other, url, fmt, name, title, sock, dev, bar)
    if got is None:
        return
    warm, vurl, aurl = got
    while True:
        dev = "/dev/dri/card0" if name == "hdmi" else "/dev/dri/card1"
        other = screens.panel if name == "hdmi" else screens.big
        keep = False
        proc = ipc = None
        gave = False
        unpaused_early = False
        log = "/tmp/cz-video.log"                 # mpv's own words: the only clue when it stops
        def _tick():
            for k in keys.poll(0):
                if k in ("j", "q"):
                    return False
                _load_key(app, screens, other, k)
            return True
        try:
            if warm is not None:             # the idle mpv from the resolve: already loaded
                proc, ipc = warm
                warm = None
            else:
                try:
                    os.unlink(sock)
                except OSError:
                    pass
                # Load with no output at all (mpv switches it at runtime): cyberspace keeps the
                # screen until the stream is buffered and the picture is ready.
                argv = ["mpv", "--no-config", "--no-terminal", "--input-ipc-server=" + sock,
                        "--vo=null", "--pause=yes", "--gpu-context=drm", "--gpu-api=opengl",
                        "--sws-allow-zimg=no", "--vd-lavc-dr=no",   # as the warm player
                        "--osd-level=0", "--osc=no", "--osd-bar=no",
                        "--input-default-bindings=no", "--input-terminal=no", "--ytdl=no",
                        "--msg-level=all=warn",                # the log needs mpv's own reasons
                        "--audio-buffer=1",                    # a sleeping BT sink wakes in half the time
                        "--cache=auto", "--cache-secs=20",
                        "--demuxer-max-bytes=24MiB", "--demuxer-max-back-bytes=2MiB"]
                if name == "hdmi":
                    argv += ["--profile=fast", "--fbo-format=rgb8", "--drm-mode=" + display.HD_MODE,
                             "--drm-draw-surface-size=" + display.hd_surface(),
                             # the clear mpv paints when it takes the screen matches the
                             # page we were painting, so the hand-off does not flash black
                             "--background-color=#%02x%02x%02x" % tuple(cs.BG)]
                argv.append(vurl)
                if aurl:
                    argv += ["--audio-file=" + aurl]
                ad = cs.audio_device()
                if ad:
                    argv.append("--audio-device=" + ad)
                errf = open(log, "wb")
                try:
                    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=errf, start_new_session=True,
                                            preexec_fn=_die_with_app)   # no orphan holding DRM
                finally:
                    errf.close()
                ipc = MpvIPC(sock)
                stop = []            # a key asked to stop while the player was starting
                def tick():
                    for k in keys.poll(0):
                        if k in ("j", "q"):
                            stop.append(k)
                            return False
                        _load_key(app, screens, other, k)
                    return True
                if not ipc.connect(alive=lambda: proc.poll() is None, tick=tick):
                    if not stop:
                        _vlog("player did not come up")
                        app.say("The video player did not start")
                    return
            t0, last, chk = time.time(), 0.0, 0.0
            _vlog("mpv loading")
            early = False                # buffer with vo=null first, then take the screen
            while proc.poll() is None and time.time() - t0 < 40:
                for k in keys.poll(.02):
                    if k in ("j", "q"):      # Esc is not a stop: it goes to the app
                        return
                    _load_key(app, screens, other, k)
                if time.time() - chk >= .15:      # readiness: one cheap property, no redraw
                    chk = time.time()
                    cache = ipc.get("demuxer-cache-time", .3) or 0
                    if ipc.get("video-params/w", .3) and cache > READY:
                        _vlog("buffer ready cache=%.2f" % cache)
                        _vphase("buffer_ready", cache=round(cache, 2))
                        break                    # a frame is decoded: take the screen now
                if time.time() - last < 1.0:
                    continue
                last = time.time()
                if last - t0 > 1.5 and ipc.get("idle-active", .3) is True:
                    _vlog("load failed: the stream did not open")   # refused or expired:
                    _stream_failed(app, url)                        # resolve afresh next time
                    app.say("The video did not play")
                    app.dirty = True
                    return
                b = ipc.get("cache-buffering-state", .3)
                _video_status(other if early else (screens.big if name == "hdmi" else screens.panel),
                              title, "Loading",
                              _bar_frac(bar, .35, .6, (b / 100.0) if isinstance(b, (int, float))
                                        else (time.time() - t0) / 30.0))
            if proc.poll() is not None:
                _vlog("player died before the buffer (exit=%r)" % (proc.poll(),))
                return
            if not ipc.get("video-params/w", .3):  # the cap ran out with nothing loaded
                app.say("The video did not load")
                app.dirty = True
                return
            ipc.cmd("frame-step")                # decode one frame first: no black after the hand-off
            if not gave:
                _vlog("taking screen %s" % (name,))
                if name == "hdmi" and hasattr(screens, "detach"):
                    ok = screens.detach("hdmi")   # keep the page: the app paints the wait
                else:
                    ok = screens.suspend(name)
                _vlog("took screen %s ok=%r" % (name, ok))
                _vphase("screen_taken")
                if not ok:
                    back = "panel" if name == "hdmi" else "hdmi"
                    if screens.suspend(back):
                        name = back
                        app.say("The other screen is busy")
                    else:
                        app.say("No screen for video")
                        return
                other = screens.panel if name == "hdmi" else screens.big
                gave = True
                dev = "/dev/dri/card0" if name == "hdmi" else "/dev/dri/card1"   # screen may have changed above
                # The panel's tiny output makes the plain DRM vo (software scaling) cheap and
                # it skips the ~10 s GL init; the HDMI needs the GPU vo to keep 720p up.
                ipc.cmd("set_property", "drm-device", dev)    # a warm player has none yet
                # The warm player starts with the HDMI's 1280x720: the panel has only its own
                # 320x170 mode, and with the HDMI one its VO fails and only the sound plays.
                ipc.cmd("set_property", "drm-mode", display.HD_MODE if name == "hdmi" else "preferred")
                _vlog("drm-device %s" % (dev,))
                vo = cs.PREF.get("videoVo") or ("drm" if name == "panel" else "gpu")
                if vo == "gpu":
                    _prewarm_gl()                            # kernel readahead, not a blocking read
                    ipc.send("set_property", "vo", "gpu")     # do not block the keys on the GL init
                    # Unpause now, not when vo-configured arrives: mpv then draws the moment its
                    # commit lands instead of showing its clear colour until the next poll.
                    ipc.send("set_property", "pause", False)
                    unpaused_early = True
                else:
                    r = ipc.cmd_wait(8.0, "set_property", "vo", vo)   # the panel VO is quick
                    if r is not None and r.get("error") not in (None, "success"):
                        ipc.send("set_property", "vo", "gpu")
                    elif not ipc.get("current-vo", .5):  # mpv says success even when the VO
                        _vlog("vo %s did not open" % (vo,))   # failed: the video is sound only
                _vlog("vo %s" % (vo,))
                _vphase("vo_set", vo=vo)
            unpaused = (name == "panel") or unpaused_early   # HDMI waits for its GPU otherwise
            if unpaused:
                ipc.send("set_property", "pause", False)
            t0, last, paint = time.time(), 0.0, 0.0
            playing = keyed = shown_pos = False
            while proc.poll() is None:
                now = time.time()
                if name == "hdmi" and getattr(screens, "soft", None) and not unpaused \
                        and now - paint >= 1.0:
                    paint = now                # keep the loading page alive through the GL init
                    _video_status_load(screens, name, title, "Starting",
                                       _bar_frac(bar, .5, .95, (now - t0) / 8.0))
                if now - last >= (1.0 if shown_pos else .1):   # is it playing yet? fast until it is
                    last = now
                    if not unpaused and ipc.get("vo-configured", .5):
                        ipc.send("set_property", "pause", False)   # audio starts with the picture
                        unpaused = True
                        if name == "hdmi" and hasattr(screens, "hand_over"):
                            screens.hand_over()   # the guest has the page now
                            _vphase("hand_over", s=round(now - t0, 2))
                    pos = ipc.get("time-pos", .5)
                    if name == "hdmi" and getattr(screens, "soft", None) \
                            and isinstance(pos, (int, float)) and hasattr(screens, "hand_over"):
                        screens.hand_over()      # frames are on screen: stop painting ours
                        _vphase("hand_over", s=round(now - t0, 2))
                    playing = unpaused and isinstance(pos, (int, float))
                    if not playing and now - t0 > 30:
                        app.say("The video did not load")
                        app.dirty = True
                        return
                    if playing and not shown_pos:
                        shown_pos = True
                        _vlog("first time-pos %.1f" % pos)
                        _vphase("first_time_pos", pos=round(pos, 2))
                    if not playing:
                        _vlog("vo pending %.0fs soft=%r unpaused=%r" % (
                            now - t0, getattr(screens, "soft", None), unpaused))
                    if playing and other is not None \
                            and cs.PREF.get("videoKeep", "on") == "on":
                        keep = True          # it is playing: back to reading on its own
                        break
                for k in keys.poll(.05):
                    if k == "esc":           # Esc never stops the video: leave it playing
                        if other is not None:
                            keep = True
                            break
                        continue             # the only screen is the video's: J stops it
                    if k in ("j", "q"):
                        return
                    if not playing:          # still starting: the app keeps the free screen usable
                        _load_key(app, screens, other, k)
                        keyed = True
                        continue
                    act = {"m": ("cycle", "pause"), "space": ("cycle", "pause"),
                           "left": ("seek", -5, "relative"), "right": ("seek", 5, "relative"),
                           ",": ("seek", -10, "relative"), ".": ("seek", 10, "relative"),
                           "up": ("add", "volume", 5), "down": ("add", "volume", -5)}.get(k)
                    if act:
                        ipc.cmd(*act)
                    else:                    # every other key stays with the page (T = top)
                        _load_key(app, screens, other, k)
                        keyed = True
                if keep:
                    break
        finally:
            if keep:
                # the post is left but the player stays: the app keeps the ipc and the screen
                app.video = {"proc": proc, "ipc": ipc, "name": name, "title": title, "url": url}
            else:
                if ipc is not None:
                    ipc.close()
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(2)
                    except Exception:
                        try:
                            proc.kill()
                        except OSError:
                            pass
                        try:
                            proc.wait(1)
                        except Exception:
                            pass
                if proc is not None:
                    try:
                        with open(log, "a") as f:
                            f.write("\n[app] mpv exit=%r\n" % (proc.poll(),))
                    except OSError:
                        pass
                try:
                    os.unlink(sock)
                except OSError:
                    pass
                if gave:
                    screens.reclaim_screen(name, time.time())
        return


def get_keys():
    """cz.py's keyboard, without loading numpy for its screen code, which is not used here."""
    fake = "numpy" not in sys.modules
    if fake:
        sys.modules["numpy"] = types.ModuleType("numpy")
    try:
        try:
            import cz
        except ImportError:              # an install that keeps the helper elsewhere
            here = os.path.dirname(os.path.abspath(__file__))
            for d in (here, os.path.expanduser("~/czapps"), "/usr/lib/cz-dj"):
                if os.path.exists(os.path.join(d, "cz.py")):
                    sys.path.insert(0, d)
                    import cz
                    break
            else:
                raise
    finally:
        if fake:
            del sys.modules["numpy"]
    import evdev
    sh = {evdev.ecodes.KEY_LEFTSHIFT, evdev.ecodes.KEY_RIGHTSHIFT}
    keys = cz.Keys()
    keys.no_repeat = {"up", "down", "left", "right"}   # arrows repeat here, at the app's rate
    return keys, lambda: bool(sh & set(keys.dev.active_keys()))


class Screens:
    """The panel and HDMI; one of them can be yielded to another app."""
    def __init__(self, panel, panel_factory=None):
        self.panel = display.Screen(panel)
        self.panel_factory = panel_factory or display.panel
        self.big, self.next, self.why, self.said = None, 0, "", ""
        self.big_old = None                  # the launcher's CRTC/fb, kept across a video
        self.big_mirror = None               # whether the HDMI mirror was on before a video
        self.yielded = None                  # "panel"/"hdmi" while a guest owns it
        self.soft = None                     # "hdmi" while a guest is starting: the page is ours
        self.held = {}                       # name -> Screen kept open (holder fd) for the guest

    def sync(self, now):
        """Opens or drops HDMI. True when the set of screens changed."""
        if self.soft:                        # a guest is starting; the page is ours until it commits
            return False
        if self.yielded == "hdmi":           # the guest owns it; do not take it back
            return False
        if not (now >= self.next or now < self.next - 120):
            return False
        self.next = now + 3
        want = cs.PREF["hdmi"] == "on" and display.plugged()
        if want and not self.big:
            try:
                self.big = display.Screen(*display.hdmi())
                if self.big_old is not None:     # a reclaim after a video: keep the launcher's frame
                    self.big.old = self.big_old
                else:
                    self.big_old = self.big.old
                if self.big_mirror is not None:   # a reclaim after a video: keep the mirror state
                    self.big.mirror = self.big_mirror
                else:
                    self.big_mirror = self.big.mirror
                self.why = ""
                return True
            except display.NoScreen as e:
                self.why, self.next = str(e), now + 15
            except OSError as e:
                self.why, self.next = str(e), now + 15
        elif not want and self.big:
            self.why = ""
            self.drop()
            return True
        return False

    def all(self):
        return [s for s in (self.big, self.panel) if s]

    def primary(self):
        """The screen whose layout interprets keys: the smallest page, so both screens can
        reach their own bottom (the HDMI view clamps for display only)."""
        return self.panel or self.big

    def yield_screen(self, name):
        """Hands the panel or HDMI to another app; never yields the only screen."""
        if name == "panel":
            if self.panel is None or self.big is None:
                return False
            s, self.panel = self.panel, None
            try:
                if getattr(s.out, "mirror", False):
                    s.out.mirror = False     # a guest owns it now: do not restart the mirror
            except Exception:
                pass
            try:
                s.close()                    # restore the launcher behind the guest
            except (OSError, ValueError):
                pass
            self.yielded = "panel"
            return True
        if name == "hdmi":
            if self.big is None or self.panel is None:
                return False
            s, self.big = self.big, None
            try:
                s.close(restore=False)
            except (OSError, ValueError):
                pass
            try:
                s.release()                  # close card0: mpv must be able to take DRM master
            except (OSError, ValueError):
                pass
            self.held.pop(name, None)
            self.yielded = "hdmi"
            return True
        return False

    def detach(self, name):
        """Hands the HDMI's *page* over without giving up the picture yet.

        The guest needs DRM master before it can commit, but it spends seconds building its
        GL context first. Closing the card while keeping the mapping lets the app keep
        painting the loading page: the TV shows that until the guest's own commit replaces
        it, so there is no launcher and no black in between."""
        if name != "hdmi" or self.big is None:
            return False
        out = getattr(self.big, "out", None)
        if not getattr(out, "detachable", False):
            return self.suspend(name)                # an fbdev page cannot survive a modeset
        try:
            if getattr(out, "mirror", False):
                out.mirror = False
            if not out.detach():
                return self.suspend(name)
        except (OSError, ValueError):
            return self.suspend(name)
        self.soft = "hdmi"
        return True

    def hand_over(self):
        """The guest has committed: stop painting the page and let it go."""
        d, self.soft = self.soft, None
        if not d:
            return
        s, self.big = self.big, None
        if s is not None:
            try:
                s.out.drop_page()
            except Exception:
                pass
        self.held.pop(d, None)
        self.yielded = d

    def suspend(self, name):
        """Hands a screen to a guest even when it is the only one (video owns it).

        The panel's launcher state is saved again before it closes, so a crash while
        the guest owns it can still be undone by the wrapper."""
        if name != "panel" or self.panel is None:
            return self.yield_screen(name)
        s, self.panel = self.panel, None
        try:
            if getattr(s.out, "mirror", False):
                s.out.mirror = False
        except Exception:
            pass
        try:
            if hasattr(s.out, "save"):
                s.out.save()
        except Exception:
            pass
        try:
            s.close(restore=False)           # the loading page stays until mpv takes the screen
        except (OSError, ValueError):
            pass
        self.held["panel"] = s               # its fd stays open: no fbdev restore meanwhile
        self.yielded = "panel"
        return True

    def _release(self, name):
        """Drops the holder fd once a new screen owns the device: no fbdev restore then."""
        h = self.held.pop(name, None)
        if h is not None:
            try:
                h.release()
            except Exception:
                pass

    def reclaim_screen(self, name, now=None):
        """Takes a yielded screen back after the guest exits."""
        if name == "panel":
            if self.panel is not None:
                return True
            try:
                self.panel = display.Screen(self.panel_factory())
            except Exception:
                return False
            self.panel.old = None
            self._release(name)
            if self.yielded == "panel":
                self.yielded = None
            return True
        if name == "hdmi":
            if self.soft == "hdmi":              # the guest never got a picture: take the page back
                s, self.big = self.big, None
                self.soft = None
                if s is not None:
                    try:
                        s.out.drop_page()
                    except Exception:
                        pass
            if self.big is not None:
                return True
            if self.yielded == "hdmi":
                self.yielded = None
            self.next = 0
            ok = self.sync(time.time() if now is None else now)
            if ok:
                self._release(name)
            return ok
        return False

    def swap_yielded(self, now=None):
        """Alt+Delete: swap screens with the guest. We take back `cur`, release `other`,
        then remember the guest now owns `other`."""
        cur = self.yielded
        if cur not in ("panel", "hdmi"):
            return False
        other = "hdmi" if cur == "panel" else "panel"
        now = time.time() if now is None else now
        # release our screen on `other` first so the guest can open it
        if other == "panel":
            if self.panel is not None:
                try:
                    self.panel.close(restore=True)
                except (OSError, ValueError):
                    pass
                self.panel = None
        else:
            self.drop(restore=False)
        # take back `cur`, which the guest is leaving; clear `yielded` so sync can open it
        self.yielded = None
        if cur == "panel":
            try:
                self.panel = display.Screen(self.panel_factory())
                self.panel.old = None
            except Exception:
                self.panel = None
                self.yielded = cur
                return False
        else:
            self.next = 0
            if not self.sync(now):
                self.yielded = cur
                return False
        self.yielded = other
        return True

    def drop(self, restore=True):
        s, self.big = self.big, None
        if s:
            try:
                s.close(restore=restore)
            except (OSError, ValueError):
                pass

    def close(self):
        self.drop()
        if self.panel is not None:
            self.panel.close()
            self.panel = None
        for name in list(self.held):
            self._release(name)
        if self.big_mirror:                  # the app stopped the HDMI mirror for a video
            try:
                display.unmirror(True)       # start it again on the way out
            except Exception:
                pass


def show(app, screens, scr):
    """Draws the app at this screen's size and sends the parts that changed there."""
    setup(scr.w, scr.h, reload=False)
    app.resize(scr.w, scr.h)
    im = app.draw()
    box = app.damage()
    dy = app.st.pop("shift", None)
    if dy is not None and scr is screens.big:
        x0, y0 = getattr(app, "body_off", (0, 0))
        if not scr.scroll(x0, y0, cs.W, cs.H, dy):
            im.paste(app.img, (x0, y0))    # no native shift: send the whole body
            box = (x0, y0, x0 + cs.W, y0 + cs.H)
    off = getattr(app, "mask_off", False)
    scr.show(im, app.solid, box, None if off else app.mask, rain_ok=not off)


class MultiKeys:
    """The keyboard through the czmulti broker: same poll/held/close surface as cz.Keys."""
    def __init__(self, client):
        self.c, self.no_repeat, self.dead = client, set(), False

    def poll(self, timeout=0):
        if self.c.error:
            self.dead = True
            return []
        return self.c.poll()

    def wait(self, timeout):
        """Block until the broker's line reaches our socket, or timeout seconds pass.
        poll(0) after a wait returns the keys; this keeps the loop idle-free awake
        instead of paying a blind sleep before it notices a routed key."""
        if timeout <= 0 or self.dead or self.c.error:
            return False
        try:
            return bool(select.select([self.c.sock], [], [], timeout)[0])
        except (OSError, ValueError):        # the socket is gone: poll reports it dead
            return False

    def held(self):
        return set()                     # the broker forwards the kernel's repeats

    def close(self):
        try:
            self.c.close()
        except Exception:
            pass


def run(screens, keys, shift, client=None):
    import rain
    app, active = None, None
    step = minute = 0
    hold, arrows = [None, 0.0], {"up", "down", "left", "right"}
    delay, rate = .32, .075      # first repeat, then one step every 75 ms
    try:
        while True:
            t0 = time.monotonic()
            now = time.time()
            changed = screens.sync(now)
            s = screens.primary()
            if s is None:
                time.sleep(.02)
                continue
            if active != (s.w, s.h):
                active = (s.w, s.h)
                setup(*active, reload=False)
                if app is None:
                    app = App(*active)
                    app.multi = client
                    app.screens = screens
                    app.resolver = resolver.Resolver()
                    app.resolver.start()         # yt-dlp's 5-7 s import happens while reading
                    _warm_start()                # and mpv's cold start too
                    app.draw()                   # starts loading behind the intro
                    opening(screens, keys, app=app)       # both screens at once, one span
                    if screens.big is not None and cs.PREF.get("videoHd") == "on":
                        # the GL/GBM bring-up blocks the player's own command socket, so it is
                        # built now, while nothing needs it: the first HDMI video then costs
                        # the buffer, not the startup
                        _hd_start_async(screens)
                    for scr in screens.all():
                        scr.old = None           # one full frame over any launcher leftovers
                    app.dirty = True
                else:
                    app.resize(*active)
                    app.say("HDMI screen" if screens.big else "HDMI gone: on the small screen")
            elif changed:
                app.dirty = True
            if screens.why != screens.said:
                screens.said = screens.why
                if screens.why:
                    app.say(screens.why)
            app.pump()
            app.tick(now)
            app.video_tick(now)              # a video left playing: its screen comes back when mpv ends
            if app.toast[1] and now > app.toast[1]:
                app.toast, app.dirty = ("", 0), True
            if screens.big and int(now) // 60 != minute:
                minute, app.dirty = int(now) // 60, True
            on = False                   # the rain is gone: it fought the text for legibility
            for scr in screens.all():
                if scr.rain is not None:
                    scr.set_rain(False)
                    app.dirty = True
                    app.restyle()
            paused = now - app.last < cs.RAIN_GAP
            if on and not paused and getattr(app, "mask_off", False):
                app.restyle()                    # the burst is over: rebuild masks with rain
                app.dirty = True
                for scr in screens.all():
                    scr.old = None
            falls = on and cs.RAIN_GAP < now - app.last < rain.REST
            setup(*active, reload=False)         # the keys use the screen being read
            if not app.dirty and not falls and now - app.last > .05 \
                    and not getattr(app, "video", None):     # a video needs the memory more
                p = app.page()
                pref = getattr(p, "prefetch", None)
                if pref is not None:                     # next row of the page, both screens
                    for scr in screens.all():
                        setup(scr.w, scr.h, reload=False)
                        app.resize(scr.w, scr.h)
                        pref()
                    setup(*active, reload=False)
                    app.resize(*active)
            if not getattr(app, "video", None):
                _warm_start()                        # the next video finds a player ready
                _prefetch_tick(app, now, screens)    # the post on top resolves ahead
                _hd_idle(screens, now, app)          # ...and the HDMI player goes after a quiet spell
                if screens.big is not None and cs.PREF.get("videoHd") == "on" \
                        and not _hd_alive() and not HD.get("starting") \
                        and now >= HD.get("retry", 0.0) \
                        and app.last > HD.get("idle_at", 0.0):   # after an idle stop: a key first
                    HD["retry"] = now + 60.0         # at most one start a minute
                    _hd_start_async(screens)
            if _hd_adopt(screens, app):              # the player is up: the TV is its overlay now
                app.resize(*active)
            elif _hd_is_page(screens.big) and not _hd_alive():
                _vlog("hd player died: HDMI back to the app")
                v = getattr(app, "video", None)
                if v and v.get("persistent"):
                    app.video = None
                _hd_stop(screens)
                HD["retry"] = now + 60.0
                app.dirty = True
                app.resize(*active)
            page = app.key_page() if app else None
            typing = bool(page and getattr(page, "typing", False))
            raw = bool(page and getattr(page, "rawkeys", False))
            plain = set(cs.keymap())                 # the four keys chosen in Display > Arrow keys
            keys.no_repeat = (arrows | plain) if (not typing or raw) else set(arrows)
            idle = 0 if app.dirty else max(.005, min(.02, step - now)) if falls else .02
            if hasattr(keys, "wait"):       # two-app mode: the broker's keys wake us, no blind sleep
                keys.wait(idle)
                evs = list(keys.poll(0))
            else:
                evs = list(keys.poll(idle))  # the local keyboard blocks inside poll, exactly as before
            if getattr(keys, "dead", False):     # the broker went away: take the keyboard back
                try:
                    keys.close()
                except Exception:
                    pass
                for _ in range(20):
                    try:
                        keys, shift = get_keys()
                        break
                    except Exception:
                        time.sleep(.05)
                app.multi = client = None
                app.dirty = True
                app.say("Multi-app stopped; keyboard is local again")
            if client is not None:
                sw = int(getattr(client, "swapped", 0) or 0)
                if sw != getattr(app, "_multi_swapped", 0):
                    app._multi_swapped = sw
                    app._pending_swap = True
                    app._swap_retry_at = now
                if getattr(app, "_pending_swap", False) and now >= getattr(app, "_swap_retry_at", 0):
                    if screens.swap_yielded(now):
                        app._pending_swap = False
                    else:
                        app._swap_retry_at = now + 0.5
                    app.dirty = True
            if client is not None and bool(client.focused) != getattr(app, "_multi_focus", None):
                app._multi_focus = bool(client.focused)
                app.dirty = True
            if client is not None and getattr(client, "guest", None):
                g, client.guest = client.guest, None
                if g.get("exit"):
                    app.pending_guest = g.get("screen")
                    app.retry_at = now
            if getattr(app, "pending_guest", None) and now >= getattr(app, "retry_at", 0):
                sc = app.pending_guest
                if screens.reclaim_screen(sc, now):
                    app.pending_guest = None
                    app.guest_running = None
                    app.say(sc.title() + " is back")
                    app.dirty = True
                else:
                    app.retry_at = now + 1.0
            mono = time.monotonic()
            held = set() if raw else getattr(keys, "held", lambda: set)().intersection(
                arrows if typing else (arrows | plain))
            if held:
                pressed = next((k for k in reversed(evs) if k in held), None)
                if pressed is not None:          # a fresh arrow: wait before repeating
                    hold[0], hold[1] = pressed, mono + delay
                elif hold[0] not in held:        # a different arrow is the one held now
                    hold[0], hold[1] = next(iter(held)), mono + delay
                elif mono >= hold[1]:
                    evs.append(hold[0])          # held arrow: one more step
                    hold[1] = mono + rate
            elif hold[0] is not None:
                hold[0] = None
            if os.path.exists("/tmp/czkeys.on"):     # a debug switch on the device, no redeploy
                try:
                    with open("/tmp/czkeys.log", "a") as fl:
                        fl.write("%.2f evs=%s held=%s hold=%s page=%s sel=%s top=%s items=%d cursor=%s busy=%s err=%r\n" % (
                            mono, list(evs), sorted(held), hold[0], type(page).__name__,
                            getattr(page, "sel", ""), getattr(page, "top", ""),
                            len(getattr(page, "items", []) or []), bool(getattr(page, "cursor", None)),
                            getattr(page, "busy", ""), getattr(page, "err", "")))
                except OSError:
                    pass
            for k in evs:
                if not app.key(k, shift()):
                    return
            want = getattr(app, "want_video", None)
            if want:                         # the entry asked for a video: hand a screen over
                app.want_video = None
                play_video(screens, keys, app, *want)
                app.dirty = True
                for scr in screens.all():
                    scr.old = None           # one full frame over what the player left
            drew = app.dirty
            if app.dirty:
                app.dirty = False
                for scr in screens.all():
                    try:
                        show(app, screens, scr)
                    except OSError:
                        if scr is screens.panel:
                            raise
                        screens.next = time.time() + 3
                        screens.drop()
            elif falls and time.time() >= step:
                for scr in screens.all():
                    scr.step()
                # a video is playing in software decode: do not spend a second core on rain
                step = time.time() + 1 / (4 if getattr(app, "video", None) else rain.FPS)
            if drew and _hd_alive() and not getattr(app, "video", None):
                RELAY["want"] = True             # the app changed: update the HDMI when it pauses
            if _hd_alive() and not getattr(app, "video", None) \
                    and cs.PREF.get("hdRelay") == "on" \
                    and (RELAY["want"] or not RELAY["shown"]) \
                    and now - app.last > .5 and now - RELAY["at"] >= 1.0:
                RELAY["at"] = now
                RELAY["want"] = False
                _hd_show(app, screens)
            _hd_flush(screens)                       # a coalesced overlay update, if one waits
            setup(*active, reload=False)
            app.resize(*active)
            rest = .02 - (time.monotonic() - t0)     # never spin on non-key input events
            if rest > 0:
                if hasattr(keys, "wait"):
                    keys.wait(rest)                  # same cap, but a routed key ends it early
                else:
                    time.sleep(rest)
    finally:
        if app:
            r = getattr(app, "resolver", None)
            if r is not None:
                r.close()                        # the yt-dlp child goes too
            p = WARM["proc"]
            if p is not None and p.poll() is None:
                p.terminate()                    # the idle player goes with the app
                try:
                    p.wait(2)
                except Exception:
                    try:
                        p.kill()
                        p.wait(1)
                    except Exception:
                        pass
            if WARM["ipc"] is not None:
                try:
                    WARM["ipc"].close()
                except Exception:
                    pass
            _warm_drop()
            if getattr(app, "video", None):
                app.video_stop()                 # never leave a video with no app
            if getattr(app, "audio", None):
                app.audio_kill()                 # never leave the music playing after the app
            app.remember()                       # the five views reopen where they were
            app.clear()
            time.sleep(.3)                       # lets "left the room" go out


_GL_LIBS = [None]


def _gl_libs():
    """The libraries a `vo=gpu` start has to page in (62-90 MB of SD reads if cold)."""
    if _GL_LIBS[0] is None:
        import glob
        out = []
        out += glob.glob("/usr/lib/aarch64-linux-gnu/libgallium-*.so*")
        out += glob.glob("/usr/lib/aarch64-linux-gnu/gbm/dri_gbm.so")
        out += glob.glob("/usr/lib/aarch64-linux-gnu/libEGL_mesa.so.0*")
        out += glob.glob("/usr/lib/aarch64-linux-gnu/libLLVM.so.*")
        out += glob.glob("/usr/lib/aarch64-linux-gnu/libz3.so.*")
        out += glob.glob("/usr/lib/aarch64-linux-gnu/libdrm_*.so.*")
        _GL_LIBS[0] = [p for p in out if os.path.exists(p)]
    return _GL_LIBS[0]


def _prewarm_gl():
    """Start the kernel reading those files while the stream resolves.

    The start of an HDMI video is dominated by demand-paging Mesa and LLVM: ~70 MB at
    4 KB a fault, 8-12 s. Asking for them up front reads sequentially (~20 MB/s) and the
    resolve hides it.
    """
    import threading

    def work():
        for p in _gl_libs():
            try:
                fd = os.open(p, os.O_RDONLY)
                try:
                    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_WILLNEED)
                finally:
                    os.close(fd)
            except OSError:
                pass
        _vlog("gl prewarm asked")
    threading.Thread(target=work, daemon=True).start()


def main():
    def stop(*_):
        if BUSY[0]:                      # the launcher's T reaches us as SIGTERM: a video
            _vlog("stop signal ignored (a video is busy)")   # starting must survive it
            return
        raise SystemExit(0)
    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(s, stop)
    keys, shift = None, None
    client = None
    try:
        import czmulti
        client = czmulti.connect("Cyberspace")
    except Exception:
        client = None
    if client is not None:
        print("czmulti: connected", flush=True)
        keys, shift = MultiKeys(client), client.shift
    else:
        keys, shift = get_keys()
    screens = None
    try:
        screens = Screens(display.panel())
        _prewarm_gl()                    # the intro hides this: a cold GL init costs 8-12 s
        run(screens, keys, shift, client)
    finally:
        keys.close()
        if screens:
            _hd_stop(screens)                # stop the persistent HDMI player, take HDMI back
            screens.close()
