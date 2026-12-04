"""A full-screen picture viewer over pictures the caller already has: no file is opened
here and nothing is fetched.  The Entry's "I pictures" passes its loaded PIL images;
open_viewer() just pushes the page."""
import cs
from PIL import Image

MG = 4                      # margin around the picture, inside cs.TOP..cs.BOT


class Viewer:
    """One page over a list of pictures.  zoom: 0 = fit (the default), 1..4 = that many
    times the picture's own size (1 is "actual"); the zoom follows across pictures."""
    zoomkeys = True         # a page that wants +/- itself (ui.App may let them through)

    def __init__(self, app, images, start=0):
        self.app, self.images = app, list(images)
        self.zoom = 0
        self.i = max(0, min(len(self.images) - 1, int(start))) if self.images else 0
        self._sc = None                       # (key, picture): the scaled copy, kept

    @property
    def title(self):
        n = len(self.images)
        return f"Picture {min(self.i + 1, n)}/{n}"

    def hint(self):
        return "Arrows next  +/- zoom  Esc back"

    def _fit(self, img):
        """How big the whole picture is drawn when fitted into the body."""
        return min((cs.W - 2 * MG) / max(1, img.width), (cs.BOT - cs.TOP - 2 * MG) / max(1, img.height))

    def _scaled(self, img, s, bw, bh):
        """The picture resized once per (picture, zoom, body): a redraw blits that copy."""
        key = (id(img), self.zoom, bw, bh)
        if self._sc is not None and self._sc[0] == key:
            return self._sc[1]
        if img.mode != "RGB":                 # the Entry hands over RGB; another mode must not crash
            img = img.convert("RGB")
        tw, th = max(1, round(img.width * s)), max(1, round(img.height * s))
        # a whole-size zoom (or a small picture blown up) stays crisp; nearer the fitted size is smoothed
        big = img if (tw, th) == img.size else img.resize((tw, th), Image.NEAREST if s >= 2 else Image.LANCZOS)
        self._sc = (key, big)
        return big

    def draw(self, d):
        x0, y0, x1, y1 = MG, cs.TOP + MG, cs.W - MG, cs.BOT - MG
        bw, bh = x1 - x0, y1 - y0
        clip, off = d.clip, d.off
        d.clip = (off[0], off[1] + cs.TOP, off[0] + cs.W, off[1] + cs.BOT)   # the mask never reaches the bars
        try:
            d.rectangle((0, cs.TOP, cs.W - 1, cs.BOT - 1), fill=cs.BG)
            if not self.images:
                self.app.center(d, "no pictures", cs.DIM)
                return
            img = self.images[self.i]
            big = self._scaled(img, self._fit(img) if not self.zoom else float(self.zoom), bw, bh)
            x, y = x0 + (bw - big.width) // 2, y0 + (bh - big.height) // 2
            # the visible part only: a zoomed picture never reaches past the footer
            vx0, vy0 = max(x0, x), max(y0, y)
            vx1, vy1 = min(x1, x + big.width), min(y1, y + big.height)
            if vx1 > vx0 and vy1 > vy0:
                d._image.paste(big.crop((vx0 - x, vy0 - y, vx1 - x, vy1 - y)), (vx0, vy0))
                d.touch((vx0, vy0, vx1, vy1), ("v", id(big), self.i, self.zoom))
            asc, desc = cs.F.getmetrics()
            for t, fill, right in ((f"{self.i + 1}/{len(self.images)}", cs.CODE, False),
                                   ("fit" if not self.zoom else f"{self.zoom}x", cs.DIM, True)):
                w = d.textlength(t, font=cs.F)
                tx = x1 - w - 4 if right else x0 + 2
                d.rectangle((tx - 2, y0 - 1, tx + w + 2, y0 + asc + desc + 1), fill=cs.BG)
                d.text((tx, y0), t, font=cs.F, fill=fill)
        finally:
            d.clip = clip

    def key(self, k):
        step = {"left": -1, "up": -1, "right": 1, "down": 1}.get(k)
        if step:
            if self.images:
                self.i = max(0, min(len(self.images) - 1, self.i + step))
            return True
        if k in ("equal", "kpplus"):
            if self.zoom:
                self.zoom = min(4, self.zoom + 1)
            elif self.images:
                s = self._fit(self.images[self.i])
                if s < 4:                     # already shown 4x as big as fitted: nowhere to step to
                    self.zoom = max(1, int(s) + 1)
            return True
        if k in ("minus", "kpminus"):
            if self.zoom:                     # 1 -> 0 is the fitted view again
                self.zoom -= 1
            return True
        if k in ("enter", "tap"):
            self.zoom = 1 if not self.zoom else 0      # fit <-> actual
            return True
        return False


def open_viewer(app, images, start=0):
    """Pushes the viewer over pictures the caller already holds (nothing is loaded here)."""
    v = Viewer(app, images, start)
    app.push(v)
    return v
