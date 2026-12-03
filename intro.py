"""The opening: falling characters in the theme's colours that settle into the name. Drawn live; any key skips it."""
import random, time
from PIL import Image, ImageDraw
import cs

CW, CH, NX, NY, SHADES = 8, 12, 40, 15, 7
GLYPHS = "0123456789ABCDEFGHKLMNPRSTXYZ<>=+*:/|#$%&@ΣΩΨΛΔЖЯЭ≠∞§"
NAME, END = "CYBERSPACE", 4.2


class Intro:
    def __init__(self, seed=None):
        self.r = random.Random(seed)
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
            if d[0] - d[2] > NY and t < END - 2:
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
    i, t0 = Intro(), time.monotonic()
    while True:
        t = time.monotonic() - t0
        if t > END:
            return
        scr.show(i.frame(t))
        if any(True for _ in keys.poll(max(.001, .033 - (time.monotonic() - t0 - t)))):
            return
