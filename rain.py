"""The matrix background: a few dim columns of falling characters (those of the opening) behind the text. It is kept
as one grey picture of intensities; a step redraws only the columns that moved."""
import random
from PIL import Image, ImageDraw
import cs
from intro import GLYPHS

FPS, REST, STRENGTH = 5, 30, .24                 # steps a second; seconds without a key until it stops; brightest glyph
SHADES = (255, 150, 105, 70, 40)


class Rain:
    def __init__(self, w, h, seed=None):
        self.r, self.w, self.h = random.Random(seed), w, h
        big = w >= 640
        self.cw, self.ch = (w // 46, h // 22) if big else (10, 14)
        self.nx, self.ny = w // self.cw, h // self.ch + 1
        self.im = Image.new("L", (w, h))
        f = cs.mono(False, self.ch * 4 // 5)
        self.masks = []
        for g in GLYPHS:
            t = Image.new("L", (self.cw, self.ch))
            ImageDraw.Draw(t).text((self.cw // 6, 0), g, font=f, fill=255)
            self.masks.append([t.point([v * s // 255 for v in range(256)]) for s in SHADES])
        self.grid = [[self.r.randrange(len(GLYPHS)) for _ in range(self.ny)] for _ in range(self.nx)]
        n = self.nx // 3
        self.drops = [self.drop(x, True) for x in self.r.sample(range(self.nx), n)]
        for d in self.drops:
            self.column(d)

    def drop(self, x, first=False):
        n = self.r.randint(5, 11)                # column, head row, length, steps per row, count
        return [x, self.r.randrange(self.ny + n) if first else self.r.randint(-6, 0), n, self.r.randint(1, 3), 0]

    def column(self, d):
        x, head, n = d[:3]
        a, b = max(0, head - n), min(self.ny, head + 1)
        for y in range(a, b):
            k = head - y
            if k >= n:
                self.im.paste(0, (x * self.cw, y * self.ch, (x + 1) * self.cw, (y + 1) * self.ch))
            else:
                s = 0 if k == 0 else 1 + (k - 1) * (len(SHADES) - 1) // n
                self.im.paste(self.masks[self.grid[x][y]][s], (x * self.cw, y * self.ch))
        return (x * self.cw, a * self.ch, (x + 1) * self.cw, min(self.h, b * self.ch))

    def step(self):
        """The boxes that changed."""
        out = []
        for k, d in enumerate(self.drops):
            d[4] += 1
            if d[4] % d[3]:
                continue
            d[1] += 1
            if 0 <= d[1] < self.ny:
                self.grid[d[0]][d[1]] = self.r.randrange(len(GLYPHS))
            box = self.column(d)
            if box[3] > box[1]:
                out.append(box)
            if d[1] - d[2] >= self.ny:
                free = set(range(self.nx)) - {q[0] for q in self.drops}
                self.drops[k] = self.drop(self.r.choice(sorted(free)))
        return out
