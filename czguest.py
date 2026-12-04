"""czguest — a tiny czmulti-aware app for trying two-app mode.

Started by the broker (or by hand with CZ_SCREEN=panel|hdmi), it draws on one screen and
takes its keys from the broker.  It is a test guest for the Apps launcher; ZeroJ will
follow the same pattern.  Esc twice (or q) quits.  Without a broker it says so and waits.

The screen is drawn once; a key or focus event patches one line and presents only that
box (a full present costs ~25 ms on the 320x170 panel).  Importing this module opens no
screen: everything runs from main(), under the usual __main__ guard.
"""
import os, signal, sys, time

APP = "/home/pi/czapps/cyberspace"
sys.path.insert(0, APP)
import display as D
import czmulti as M
from PIL import Image, ImageDraw, ImageFont

BG = (12, 6, 0)
FOCUS, DIM = (77, 255, 136), (140, 100, 50)
GOLD = (255, 176, 0)
KEY_FG = (200, 160, 90)
WARN = (200, 80, 70)
FOOT = (120, 90, 50)


def font(px, bold=False):
    n = "DejaVuSansMono-Bold.ttf" if bold else "DejaVuSansMono.ttf"
    for p in ("/usr/share/fonts/truetype/dejavu/" + n, n):
        try:
            return ImageFont.truetype(p, px)
        except OSError:
            pass
    return ImageFont.load_default()


class Swap(Exception):
    """Raised inside run() when the broker swaps screens; main() reopens on `args[0]`."""

def other(screen):
    return "hdmi" if screen == "panel" else "panel"

def _open(screen, tries=20, delay=.25):
    """Open a screen, retrying while the other app is still letting go."""
    for _ in range(tries):
        try:
            return D.hdmi()[0] if screen == "hdmi" else D.panel()
        except (D.NoScreen, OSError):
            time.sleep(delay)
    raise SystemExit("cannot open " + screen)

def _close(out, restore=False):
    try:
        out.close(restore=restore)
    except TypeError:
        try:
            out.close()
        except Exception:
            pass
    except Exception:
        pass

def _bbox(d, xy, text, f):
    """Pixel box of `text` at `xy` (textbbox on new Pillow, textsize on old)."""
    if hasattr(d, "textbbox"):
        return d.textbbox(xy, text, font=f)
    w, h = d.textsize(text, font=f)
    return (xy[0], xy[1], xy[0] + w, xy[1] + h)


class Guest:
    """One screen, drawn once and then patched where the pixels actually changed.

    draw_all() is the old full repaint (first frame, and the benchmark reference);
    set_key()/set_focus() clear one line, redraw it and put/present just its box.
    """

    def __init__(self, out, name="Guest", screen="panel", client=None):
        self.out, self.name, self.screen, self.client = out, name, screen, client
        self.w, self.h = out.w, out.h
        self.bp = min(30, max(14, self.h // 6))
        self.sp = min(20, max(11, self.h // 12))
        self.big, self.small = font(self.bp, True), font(self.sp)
        self.y = 8 + self.bp + 8
        self.key_y = self.y + self.sp + 6
        self.msg_y = self.y + 2 * (self.sp + 6)
        self.footer_y = self.h - self.sp - 10
        self.last = "-"
        self.focus = bool(client and client.focused)
        self.im = Image.new("RGB", (self.w, self.h), BG)
        self.d = ImageDraw.Draw(self.im)
        self._measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        # The badge is the same width focused or not, so one box covers both.
        self.header_box = self._box(8, (self.badge(True), self.badge(False)), self.big)
        self.last_box = self._box(self.key_y, (self.key_text(),), self.small)

    # -- small pieces, all drawn into self.im
    def badge(self, focus):
        return M.badge(self.name, focus)

    def key_text(self, key=None):
        return "Last key: " + (self.last if key is None else key)

    def _box(self, y, texts, f, pad=2):
        """Tight box covering every string in `texts` drawn at (12, y), clipped."""
        bs = [_bbox(self._measure, (12, y), t, f) for t in texts]
        box = (min(b[0] for b in bs) - pad, min(b[1] for b in bs) - pad,
               max(b[2] for b in bs) + pad, max(b[3] for b in bs) + pad)
        return (max(0, box[0]), max(0, box[1]),
                min(self.w, box[2]), min(self.h, box[3]))

    def _draw_header(self, focus):
        self.d.text((12, 8), self.badge(focus), font=self.big,
                    fill=FOCUS if focus else DIM)
        self.focus = focus

    def _draw_key(self, key):
        self.d.text((12, self.key_y), self.key_text(key), font=self.small, fill=KEY_FG)
        self.last = key

    def _patch(self, box, paint):
        """Clear a box, repaint it, and ship exactly that box."""
        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            return
        self.d.rectangle((x0, y0, x1 - 1, y1 - 1), fill=BG)
        paint()
        self.out.put(x0, y0, self.im.crop(box))
        if hasattr(self.out, "present"):
            self.out.present(box)

    # -- the two update paths
    def draw_all(self, key=None, focus=None):
        """Full repaint: the first frame and the full-redraw benchmark baseline."""
        f = self.focus if focus is None else bool(focus)
        k = self.last if key is None else key
        self.d.rectangle((0, 0, self.w - 1, self.h - 1), fill=BG)
        self._draw_header(f)
        self.d.text((12, self.y), "Screen: " + self.screen, font=self.small, fill=GOLD)
        if self.client is None:
            self.d.text((12, self.msg_y), "Start czmultid to use this app",
                        font=self.small, fill=WARN)
        self.d.text((12, self.footer_y), "Esc twice or q to quit", font=self.small, fill=FOOT)
        self._draw_key(k)
        box = (0, 0, self.w, self.h)
        self.out.put(0, 0, self.im)
        if hasattr(self.out, "present"):
            self.out.present(box)
        self.header_box = self._box(8, (self.badge(True), self.badge(False)), self.big)
        self.last_box = self._box(self.key_y, (self.key_text(k),), self.small)
        return box

    def set_key(self, key):
        """Redraw only the last-key line (old and new text); present only its box."""
        box = self._box(self.key_y, (self.key_text(), self.key_text(key)), self.small)
        self._patch(box, lambda: self._draw_key(key))
        self.last_box = box
        return box

    def set_focus(self, focused):
        """Redraw only the header; present only its box."""
        self._patch(self.header_box, lambda: self._draw_header(bool(focused)))
        return self.header_box

    def close(self):
        self.out.close()
        if self.client is not None:
            self.client.close()


def run(out, name="Guest", screen="panel", client=None,
        sleep=time.sleep, clock=time.time, interval=.03):
    """Event loop; returns the Guest on quit.  main() owns closing the screen/client."""
    g = Guest(out, name, screen, client)
    g.draw_all()
    esc = float("-inf")                     # the first Esc always arms the double-Esc quit
    start_swapped = int(getattr(client, "swapped", 0) or 0) if client is not None else 0
    while True:
        if client is not None and int(getattr(client, "swapped", 0) or 0) != start_swapped:
            raise Swap(other(screen))       # Alt+Delete: reopen on the other screen
        if client is not None:
            for k in client.poll():
                now = clock()
                if k in ("esc", "q"):
                    if k == "esc" and now - esc > 1.2:
                        esc = now
                    else:
                        return g             # q, or a second Esc within 1.2 s
                else:
                    esc = float("-inf")
                g.set_key(k)
            f = bool(client.focused)
            if g.focus != f:
                g.set_focus(f)
        sleep(interval)


def main():
    screen = os.environ.get("CZ_SCREEN", "panel")
    name = os.environ.get("CZ_GUEST_NAME", "Guest")
    client = M.connect(name, want=screen if screen in M.SCREENS else None)
    try:
        while True:
            out = _open(screen)
            try:
                try:
                    run(out, name, screen, client)
                finally:
                    _close(out, restore=False)
                break
            except Swap as sw:
                screen = sw.args[0] or other(screen)
                time.sleep(.3)
                continue
    finally:
        if client is not None:
            client.close()


if __name__ == "__main__":
    main()
