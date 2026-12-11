"""The opening: falling characters that settle into the name.
With modem.wav next to the app it runs the dial-up handshake:
the rain keeps falling and terminal status lines follow the phases of the sound.

Size-aware: the same PHASES timeline and letter logic runs at 320x170 (panel)
and at 1920x1080 (HDMI).  ui.py's opening() calls into this module.
"""

import os, random, time, subprocess
from PIL import Image, ImageDraw
import cs

# Module-level sound process handle (None = not started yet)
_proc = None
WAV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modem.wav")

# modem.wav is a dial-up recording cut to ~19.7 s: the dial and one ring (0-7.5 s), the first handshake (7.5-11.6 s), the last
# negotiation (11.6-19.4 s), then quiet: connected.  WARP maps the sound's seconds onto the
# 26 s timeline that PHASES and the letter locks use.
SCALE = 0.5        # no sound: the short intro runs the timeline twice as fast, as before
SHORT = 4.5        # the short intro's length (ui.opening's fallback): the name must be whole by then
WARP = ((0.0, 0.0), (1.0, 1.5), (5.9, 6.0), (7.5, 10.0), (11.6, 18.0), (19.4, 26.0))
LENGTH = 20.2      # "Connected 56k" at 19.4 s; the players hold 0.8 s more, so ~21 s in all

# ---------------------------------------------------------------------------
# Phase schedule tied to modem.wav
# ---------------------------------------------------------------------------
PHASES = ((0.0, "cyberspace.online"), (1.5, "Dialing 0852 79 31 12 ..."),
          (6.0, "Ring ..."), (10.0, "Handshake 33.6k ..."),
          (18.0, "Negotiation ..."), (26.0, "Connected 56k"))

NAME = "cyberspace.online"
GLYPHS = "0123456789ABCDEFGHKLMNPRSTXYZ<>=+*:/|#$%&@ΣΩΨΛΔЖЯЭ≠∞§"
TRAIL = 0.5     # how far the rain's trail shades move from the background toward CODE

# ---------------------------------------------------------------------------
# Pre-computed progressive lock times for each character position.
# Letters lock progressively across the full sound:
#   first 4 lock during dialing/ring   (1.5 - 6.0 s)
#   next 5 lock during ring/handshake start  (6.0 - 10.0 s, slower change rate)
#   next 5 lock during handshake bursts  (10.0 - 18.0 s, faster change rate)
#   last 3 lock at "Connected 56k"       (18.0 - 26.0 s)
# ---------------------------------------------------------------------------
LOCK = None  # filled on import


def _compute_locks(name=NAME, seed=0):
    """Return a list lock[k] = time (s) when name[k] stops scrambling and locks.

    Progressive distribution across 17 characters in 4 groups:
      Group 1 (k=0..3):   1.5 - 6.0 s   (dialing/ring)
      Group 2 (k=4..8):   6.0 - 10.0 s  (ring end / handshake start, slower change)
      Group 3 (k=9..13):  10.0 - 18.0 s (handshake/negotiation, faster change)
      Group 4 (k=14..16): 18.0 - 26.0 s (Connected 56k)
    """
    r = random.Random(seed)
    n = len(name)  # 17

    lock = [0.0] * n

    # Group 1: k=0..3, range 1.5 - 6.0 (4 letters, 4.5s width)
    for ki in range(4):
        # Evenly space: 1.5 + 4.5 * (ki+1) / (4+1)
        lock[ki] = 1.5 + 4.5 * (ki + 1) / 5.0

    # Group 2: k=4..8, range 6.0 - 10.0 (5 letters, 4.0s width, slower change prob)
    for ki in range(5):
        lock[4 + ki] = 6.0 + 4.0 * (ki + 1) / 6.0

    # Group 3: k=9..13, range 10.0 - 18.0 (5 letters, 8.0s width, faster change prob)
    for ki in range(5):
        lock[9 + ki] = 10.0 + 8.0 * (ki + 1) / 6.0

    # Group 4: k=14..16, range 18.0 - 26.0 (3 letters, 8.0s width)
    for ki in range(3):
        lock[14 + ki] = 18.0 + 8.0 * (ki + 1) / 4.0

    # Monotonic non-decreasing clamp (should already be, but safety clamp)
    for i in range(1, n):
        if lock[i] < lock[i - 1]:
            lock[i] = lock[i - 1]

    # Tiny random jitter so identical lock times are unlikely
    for i in range(n):
        lock[i] += r.uniform(-0.03, 0.03)
    return sorted(lock)


LOCK = _compute_locks()


# ---------------------------------------------------------------------------
# Glyph-change probability modulated by phase
# Faster during handshake (10-18 s), slower during ring (6-10 s)
# ---------------------------------------------------------------------------
def timeline(t):
    """The opening's seconds -> the timeline's: WARP with the sound, else twice as fast."""
    if not _proc:                       # the short intro (no sound): every letter locks by 4.5 s
        return t * max(1 / SCALE, (LOCK[-1] + .4) / SHORT)
    for (a, ta), (b, tb) in zip(WARP, WARP[1:]):
        if t < b:
            return ta + (t - a) * (tb - ta) / (b - a)
    return WARP[-1][1] + t - WARP[-1][0]


def change_prob(t):
    """Probability per frame that an unlocked letter changes its glyph.

    - Slower during ring   (6-10 s): 0.02
    - Faster during handshake (10-18 s): 0.10
    - Medium otherwise: 0.05
    """
    t = timeline(t)                    # the bounds below are the timeline's, not the opening's
    if 6.0 <= t < 10.0:
        return 0.02
    if 10.0 <= t < 18.0:
        return 0.10
    return 0.05


# ---------------------------------------------------------------------------
# Sound & timing helpers
# ---------------------------------------------------------------------------
def sound():
    """Starts modem.wav once in the background; True when it plays, never raises."""
    global _proc
    if _proc is not None:
        return _proc is not False
    _proc = False
    if not os.path.exists(WAV):
        return False
    for argv in (("pw-cat", "--playback", WAV), ("aplay", "-q", WAV)):
        try:
            _proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            pass
    return False


def stop():
    """Stops modem.wav (if it plays); the opening must not leak into the app."""
    global _proc
    p, _proc = _proc, False
    if not p:
        return
    try:
        p.terminate()
        p.wait(timeout=1)
    except (OSError, subprocess.TimeoutExpired):
        try:
            p.kill()
        except OSError:
            pass


def span():
    """The opening's length: ~20 s with the sound, else 0 (short intro)."""
    if not sound():
        return 0
    return LENGTH


def status(t):
    """([lines, blink], ...) to show at t, or None when there is no sound (the short intro)."""
    global _proc
    if _proc is None or _proc is False:
        return None
    lines = [s for ts, s in PHASES if ts <= timeline(t)]
    blink = (t % 1.0) < 0.5
    return [lines, blink] if lines else None


def draw_status_band(im, lines, blink, mode="panel", w=None, h=None):
    """Draw the status lines on im, over the rain: no band, so the rain shows through.

    mode="panel": lines at the very bottom, for 320x170 screens.
    mode="hdmi": lines below the name area, for 1920x1080 screens.
    """
    d = ImageDraw.Draw(im)
    if mode == "panel":
        band_h = 44                     # three 13 px lines fit (24 px clipped the third)
        f = cs.mono(False, 11)
        y = h - band_h + 4
        for k, s in enumerate(lines[-3:]):
            d.text((8, y), s, font=f, fill=cs.CODE if k == 0 else cs.FG)
            y += 13
        if blink:
            d.text((8 + f.getlength(lines[-1]), y - 13), cs.CUR, font=f, fill=cs.CODE)
    else:  # hdmi
        # Status block below the name area, sized for the big screen (the panel keeps 11 px)
        status_y = int(h * 0.6)
        fs = max(23, int(h * 0.045))          # 48 px at 1080, 32 at 720 (the panel keeps 11)
        lh = int(fs * 1.35)
        f = cs.mono(False, fs)
        y = status_y + 8
        for k, s in enumerate(lines[-3:]):
            d.text((8, y), s, font=f, fill=cs.CODE if k == 0 else cs.FG)
            y += lh
        if blink:
            d.text((8 + f.getlength(lines[-1]), y - lh), cs.CUR, font=f, fill=cs.CODE)


class Intro:
    """Opening intro rendered for a given screen width/height.

    The same PHASES timeline and letter-unlock logic runs whether the screen is
    320x170 (panel) or 1920x1080 (HDMI).  Font sizes and positions scale automatically.

    layout: "panel" or "hdmi" - determines name positioning and status band style.
    """

    def __init__(self, w, h, seed=None, end=None, layout="panel"):
        """w, h: screen pixel dimensions.
        seed: random seed for reproducibility.
        end: intro end time (s).  If None, defaults to LENGTH.
        layout: "panel" or "hdmi" - positioning for each screen type."""
        self.r = random.Random(seed)
        self.w = w
        self.h = h
        self.end = end or LENGTH
        self.layout = layout

        # Derive cell size from width: we want the 17-char name to fit with margin.
        # Base cell 8x12 scales proportionally with width.
        self.cw = max(10, int(w / (len(NAME) * 1.5)))  # per-char width, min 10
        self.ch = max(12, int(self.cw * 12 / 8))  # maintain aspect ratio
        self.NX = max(10, w // self.cw)       # number of rain columns
        self.NY = max(10, h // self.ch)       # number of rain rows

        # Pre-render rain tiles: tiles[shade][glyph] = PIL Image
        # SHADES = 7, indices 0-6.  glyph indices 0..len(GLYPHS)-1.
        f = cs.mono(True, int(self.ch))
        self.tiles_rain = []
        SHADES = 7
        for s in range(SHADES):
            if s < SHADES - 1:
                # A faint trail behind the text: only part of the way to CODE.
                col_val = cs.mix(cs.BG, cs.CODE, TRAIL * ((s + 1) / SHADES) ** 1.4)
            else:
                # The head stays the brightest glyph, so the rain is still readable.
                col_val = cs.mix(cs.FG, (255, 255, 255), .6) if sum(cs.BG) < 380 else cs.FG
            shade_row = []
            for g in GLYPHS:
                t = Image.new("RGB", (self.cw, self.ch), cs.BG)
                ImageDraw.Draw(t).text((0, -1), g, font=f, fill=col_val)
                shade_row.append(t)
            self.tiles_rain.append(shade_row)

        # Grid of glyph indices for rain
        self.grid = [[self.r.randrange(len(GLYPHS)) for _ in range(self.NY)] for _ in range(self.NX)]
        # Drops: [x, dy (velocity), step]
        self.drops = [[self.r.uniform(-18, 0), self.r.uniform(9, 21), self.r.randint(5, 12)]
                      for _ in range(self.NX)]
        self.t = 0.0
        # The glyph each name position shows while it is still scrambling (changed at change_prob)
        self.glyphs = [self.r.choice(GLYPHS) for _ in NAME]
        # Lock times: progressive across the sound timeline (shared via LOCK)
        self.lock = list(LOCK)  # copy
        if len(self.lock) < len(NAME):
            extra = _compute_locks(NAME, seed=self.r.randint(1_000_000))[len(self.lock):]
            self.lock.extend(extra)

        # Layout-specific geometry. The name sits a little higher and its band is at
        # least the glyph height, so the version and the status lines get real space
        # between them instead of being packed against the title.
        if layout == "hdmi":
            # HDMI: name in the upper-middle, status block below
            self.name_y_ratio = 0.45
            self.name_h_ratio = 0.12  # name band height ratio ~140px on 1080p
        else:
            # Panel: name in the middle, version under it, status at the very bottom
            self.name_y_ratio = 0.50
            self.name_h_ratio = 0.08  # at least the glyph height, see frame()

    def frame(self, t):
        """Draw one frame at time t seconds.  Returns PIL Image (self.w x self.h)."""
        dt = t - self.t
        self.t = t
        im = Image.new("RGB", (self.w, self.h), cs.BG)
        d = ImageDraw.Draw(im)

        # --- Rain background ---
        for x, dd in enumerate(self.drops):
            dd[0] += dd[1] * dt  # accumulate x position
            if dd[0] - dd[2] > self.NY and t < self.end - 2:
                # respawn drop at top
                dd[:] = [self.r.uniform(-6, 0), self.r.uniform(9, 21), self.r.randint(5, 12)]
            hg = int(dd[0])
            for k in range(dd[2]):  # k = row index from bottom
                y = hg - k
                if 0 <= y < self.NY:
                    # Change glyph with phase-dependent probability
                    if self.r.random() < change_prob(t):
                        self.grid[x][y] = self.r.randrange(len(GLYPHS))
                    # Shade: deeper rows are darker
                    s = 6 if k == 0 else max(0, 6 - k * 6 // dd[2])
                    tile = self.tiles_rain[s][self.grid[x][y]]
                    im.paste(tile, (x * self.cw, y * self.ch))

        # --- Name ---
        # Compute per-char width so the name fits centred with margin
        big_f = cs.mono(True, int(self.ch))
        cw_name = int(big_f.getlength("M")) + 4
        while cw_name * len(NAME) > self.w - 8 and cw_name > 10:
            cw_name -= 2

        x0 = (self.w - cw_name * len(NAME)) / 2
        name_y = int(self.h * self.name_y_ratio)
        # the band has to cover the glyphs (they are drawn 3 px lower and are self.ch tall)
        name_h = max(int(self.h * self.name_h_ratio), self.ch + 4)

        for k, c in enumerate(NAME):
            on = timeline(t) - self.lock[k]
            if on < -.5:
                # Letter not yet started; skip
                continue
            x = x0 + k * cw_name
            # Background rect under the letter
            d.rectangle((x - 3, name_y, x + cw_name + 1, name_y + name_h),
                        fill=cs.BG)
            if on < 0:
                # Unlocked: the glyph changes at the phase's rate, not every frame
                if self.r.random() < change_prob(t):
                    self.glyphs[k] = self.r.choice(GLYPHS)
                d.text((x + 1, name_y + 3), self.glyphs[k], font=big_f, fill=cs.DIM)
            else:
                # Locked: show correct character with white/CODE flash
                hot = max(0, 1 - on / 0.4)
                d.text((x + 1, name_y + 3),
                       c, font=big_f, fill=cs.mix(cs.FG, self.hot(), hot))

        # --- Status band ---
        st = status(t)
        if st:
            lines, blink = st
            if self.layout == "hdmi":
                # HDMI mode: status block below the name area
                draw_status_band(im, lines, blink, mode="hdmi", w=self.w, h=self.h)
            else:
                # Panel mode: status band at the very bottom
                draw_status_band(im, lines, blink, mode="panel", w=self.w, h=self.h)

        # --- Version: under the name on both screens (clear of the status band) ---
        f_ver = cs.mono(False, 11 if self.layout != "hdmi" else max(18, int(self.h * .03)))
        s = "v" + cs.VERSION
        vx = (self.w - f_ver.getlength(s)) / 2
        vy = name_y + name_h + 4      # a gap under the title
        d.rectangle((vx - 2, vy - 1, vx + f_ver.getlength(s) + 2, vy + f_ver.size + 2), fill=cs.BG)
        d.text((vx, vy), s, font=f_ver, fill=cs.DIM)

        return im

    @staticmethod
    def hot():
        return (255, 255, 255) if sum(cs.BG) < 380 else cs.CODE


# ---------------------------------------------------------------------------
# High-level player: called by ui.py opening() and by the main run loop
# ---------------------------------------------------------------------------
def play(scr, keys, end_hold=0.8):
    """Run the opening intro on *scr.

    If modem.wav is available, the intro runs the ~20 s timeline + end_hold.
    If no sound, falls back to a ~4.5 s version with the same look and no status lines.
    The sound is stopped on the way out, whether the timeline ended or a key skipped it.

    *scr* must have .show(im) and .poll(timeout) methods.
    """
    sp = span()
    try:
        if sp:
            # Full sound-driven intro
            i = Intro(scr.w, scr.h, end=sp)
            t0 = time.monotonic()
            while True:
                t = time.monotonic() - t0
                if t > sp + end_hold:
                    return
                im = i.frame(t)
                scr.show(im)
                # Key polling with time-aware timeout
                timeout = max(0.001, 0.033 - (time.monotonic() - t0 - t))
                if any(True for _ in keys.poll(timeout)):
                    return
        else:
            # Short ~4.5 s fallback: same look, no status lines
            # Reset global proc so status() returns None
            global _proc
            _proc = False
            i = Intro(scr.w, scr.h, end=4.5, layout="panel")
            t0 = time.monotonic()
            while True:
                t = time.monotonic() - t0
                if t > 4.5:
                    return
                im = i.frame(t)
                scr.show(im)
                timeout = max(0.001, 0.033 - (time.monotonic() - t0 - t))
                if any(True for _ in keys.poll(timeout)):
                    return
    finally:
        stop()