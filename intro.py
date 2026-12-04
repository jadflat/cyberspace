"""The opening: falling characters in the theme's colours that settle into the name. Drawn live; any key skips it.
With modem.wav next to the app (intro.sound() finds a player) it runs the dial-up handshake instead:
the rain keeps falling and terminal status lines follow the phases of the sound."""
import os, random, subprocess, time
from PIL import Image, ImageDraw
import cs

CW, CH, NX, NY, SHADES = 8, 12, 40, 15, 7
GLYPHS = "0123456789ABCDEFGHKLMNPRSTXYZ<>=+*:/|#$%&@ΣΩΨΛΔЖЯЭ≠∞§"
NAME, END = "CYBERSPACE", 4.2
WAV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modem.wav")
# Phase times in step with modem.wav (the real V.8 handshake, trimmed): (start s, line).
# Structure of that recording: tones 2-7 s, negotiation bursts 10-18 s, blizzard 20-27 s.
PHASES = ((0.0, "cyberspace.online"), (1.5, "Dialing 0852 79 31 12 ..."), (6.0, "Ring ..."),
          (10.0, "Handshake 33.6k ..."), (26.0, "Connected 56k"))
SPAN = 13.5
_proc = None


def sound():
    """Starts modem.wav once in the background (pw-cat, then aplay); True when it plays, never raises."""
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


def span():
    """Intro length with the sound: the WAV's own length plus a breath, else 0 (today's short intro)."""
    if not sound():
        return 0
    try:
        import wave
        with wave.open(WAV) as w:
            return w.getnframes() / w.getframerate() + .5
    except Exception:
        return SPAN


def status(t):
    """(lines, blink) to show at t, or None when there is no sound (the short intro)."""
    if _proc is None or _proc is False:
        return None
    return [s for ts, s in PHASES if ts <= t], (t % 1.0) < .5


def draw_status(im, lines, blink):
    """The panel's status band: the last three lines in terminal style, cursor blinking on the last one."""
    d = ImageDraw.Draw(im)
    d.rectangle((0, 122, cs.W, cs.H), fill=cs.BG)          # a quiet band for the status lines
    f = cs.mono(False, 11)
    y = 126
    for k, s in enumerate(lines[-3:]):
        d.text((8, y), s, font=f, fill=cs.CODE if k == 0 else cs.FG)
        y += 13
    if blink:
        d.text((8 + f.getlength(lines[-1]), y - 13), cs.CUR, font=f, fill=cs.CODE)


class Intro:
    def __init__(self, seed=None, end=END):
        self.r = random.Random(seed)
        self.end = end                     # the rain resets only while the intro is still young
        f = cs.mono(True, 11)
        cols = [cs.mix(cs.BG, cs.CODE, ((k + 1) / SHADES) ** 1.4) for k in range(SHADES - 1)]
        cols.append(cs.mix(cs.FG, (255, 255, 255), .6) if sum(cs.BG) < 380 else cs.FG)
        self.tiles = []
        for c in cols:
            row = []
            for g in GLYPHS:
                t = Image.new("RGB", (CW, CH), cs.BG)
                ImageDraw.Draw(t).text((0, -1), g, font=f, fill=c)
                row.append(t)
            self.tiles.append(row)
        self.big = cs.mono(True, 30)
        self.grid = [[self.r.randrange(len(GLYPHS)) for _ in range(NY)] for _ in range(NX)]
        self.drops = [[self.r.uniform(-18, 0), self.r.uniform(9, 21), self.r.randint(5, 12)] for _ in range(NX)]
        self.t = 0
        self.lock = [1.3 + .13 * k for k in range(len(NAME))]
        self.r.shuffle(self.lock)
        self.w = self.big.getlength("M") + 4

    def frame(self, t):
        dt, self.t = t - self.t, t
        im = Image.new("RGB", (cs.W, cs.H), cs.BG)
        for x, d in enumerate(self.drops):
            d[0] += d[1] * dt
            if d[0] - d[2] > NY and t < self.end - 2:
                d[:] = [self.r.uniform(-6, 0), self.r.uniform(9, 21), self.r.randint(5, 12)]
            h = int(d[0])
            for k in range(d[2]):
                y = h - k
                if 0 <= y < NY:
                    if k == 0 or self.r.random() < .06:
                        self.grid[x][y] = self.r.randrange(len(GLYPHS))
                    s = SHADES - 1 if k == 0 else max(0, SHADES - 2 - k * (SHADES - 1) // d[2])
                    im.paste(self.tiles[s][self.grid[x][y]], (x * CW, y * CH))
        d = ImageDraw.Draw(im)
        x0 = (cs.W - self.w * len(NAME)) / 2
        for k, c in enumerate(NAME):
            on = t - self.lock[k]
            if on < -.5:
                continue
            x = x0 + k * self.w
            d.rectangle((x - 3, 64, x + self.w + 1, 104), fill=cs.BG)
            if on < 0:
                d.text((x, 67), self.r.choice(GLYPHS), font=self.big, fill=cs.DIM)
            else:
                hot = max(0, 1 - on / .4)
                d.text((x, 67), c, font=self.big, fill=cs.mix(cs.FG, self.hot(), hot))
        f, s = cs.mono(False, 11), "v" + cs.VERSION
        d.text(((cs.W - f.getlength(s)) / 2, 112), s, font=f, fill=cs.DIM)
        return im

    def hot(self):
        return (255, 255, 255) if sum(cs.BG) < 380 else cs.CODE


def play(scr, keys):
    sp = span()
    i, t0 = Intro(end=SPAN if sp else END), time.monotonic()
    while True:
        t = time.monotonic() - t0
        if t > (sp or END):
            return
        im = i.frame(t)
        st = status(t)
        if st:
            draw_status(im, *st)
        scr.show(im)
        if any(True for _ in keys.poll(max(.001, .033 - (time.monotonic() - t0 - t)))):
            return
