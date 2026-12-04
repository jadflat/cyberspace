"""Damage-only czguest, measured on fake screens (no broker, no board).

A full present on the 320x170 panel costs ~25 ms; FakeOut.present() sleeps that for the
whole frame and proportionally for a damage box.  The same app code is exercised at
320x170 and 1280x720.  Run: python perf/multi/test_guest.py
"""
import os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import czguest as G
import czmulti as CM
from PIL import Image, ImageDraw

FULL_MS = 25.0                          # panel full-body present, ms (PLAN.md item 5)
KEYS = ["a", "esc", "tab", "leftctrl", "space", "1", "q", "f12", "hello", "z"]


class FakeOut:
    """put() pastes into a PIL framebuffer; present(box) sleeps area * FULL_MS / screen."""
    def __init__(self, w, h, full_ms=FULL_MS):
        self.w, self.h, self.full_ms = w, h, full_ms
        self.frame = Image.new("RGB", (w, h), (0, 0, 0))
        self.boxes, self.puts = [], []
        self.sleep_s = 0.0
        self.closed = False

    def put(self, x, y, im):
        self.puts.append((x, y, im.size))
        self.frame.paste(im, (x, y))

    def present(self, box):
        x0, y0, x1, y1 = box
        area = max(0, x1 - x0) * max(0, y1 - y0)
        wait = self.full_ms * area / (self.w * self.h) / 1000.0
        if wait:
            time.sleep(wait)
        self.sleep_s += wait
        self.boxes.append((x0, y0, x1, y1))

    def close(self):
        self.closed = True


class FakeClient:
    def __init__(self, keys=(), focused=False):
        self.focused, self.keys = focused, list(keys)
        self.closed = False

    def poll(self):
        out, self.keys = self.keys, []
        return out

    def close(self):
        self.closed = True


class Stop(Exception):
    """Fake sleep that stops the no-broker loop after one wait."""


def inside(box, w, h):
    x0, y0, x1, y1 = box
    return 0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h


def blank(g):
    return Image.new("RGB", (g.w, g.h), G.BG)


def check_keys(w, h, label):
    """Damage-only pixels == full repaint; box holds the new key; nothing else moves."""
    out, ref = FakeOut(w, h, full_ms=0), FakeOut(w, h, full_ms=0)
    g = G.Guest(out, "Guest", label, None)
    r = G.Guest(ref, "Guest", label, None)
    g.draw_all()
    r.draw_all()
    for k in KEYS:
        before = out.frame.copy()
        box = g.set_key(k)
        r.draw_all(key=k)
        assert inside(box, w, h), (label, k, box)
        assert (box[2] - box[0]) * (box[3] - box[1]) < w * h, (label, k, box)
        assert out.frame.tobytes() == ref.frame.tobytes(), (label, k, "frame != full redraw")
        assert g.last == k, (label, k, g.last)
        expected = blank(g)
        ImageDraw.Draw(expected).text((12, g.key_y), "Last key: " + k,
                                      font=g.small, fill=G.KEY_FG)
        assert out.frame.crop(box).tobytes() == expected.crop(box).tobytes(), \
            (label, k, "last-key box does not show the key")
        rect = (box[0], box[1], box[2] - 1, box[3] - 1)
        a, b = before.copy(), out.frame.copy()
        for im in (a, b):
            ImageDraw.Draw(im).rectangle(rect, fill=(0, 0, 0))
        assert a.tobytes() == b.tobytes(), (label, k, "pixels changed outside the box")
    print(f"PASS key line, 320x170-style correctness ({label})" if w == 320
          else f"PASS key line, HDMI-size correctness ({label})")


def check_focus(w, h, label):
    out, ref = FakeOut(w, h, full_ms=0), FakeOut(w, h, full_ms=0)
    c, rc = FakeClient(focused=False), FakeClient(focused=True)
    g = G.Guest(out, "Guest", label, c)
    G.Guest(ref, "Guest", label, rc).draw_all()
    g.draw_all()
    out.boxes.clear()
    box = g.set_focus(True)
    assert inside(box, w, h), (label, box)
    assert (box[2] - box[0]) * (box[3] - box[1]) < w * h, (label, box)
    assert out.frame.tobytes() == ref.frame.tobytes(), (label, "focus frame != full redraw")
    expected = blank(g)
    ImageDraw.Draw(expected).text((12, 8), g.badge(True),
                                  font=G.font(g.bp, True), fill=G.FOCUS)
    assert out.frame.crop(box).tobytes() == expected.crop(box).tobytes(), \
        (label, "header box does not show the focus badge")
    assert len(out.boxes) == 1 and out.boxes[0] == box, (label, out.boxes)
    print(f"PASS focus header ({label})")


def bench(w, h, label):
    """Wall-clock ms per key: the old full repaint vs the damage-only patch."""
    count = len(KEYS) * 2
    full_out = FakeOut(w, h)
    fg = G.Guest(full_out, "Guest", label, None)
    fg.draw_all()
    t0 = time.perf_counter()
    for k in KEYS * 2:
        fg.draw_all(key=k)
    full = (time.perf_counter() - t0) * 1000.0 / count

    dmg_out = FakeOut(w, h)
    dg = G.Guest(dmg_out, "Guest", label, None)
    dg.draw_all()
    dmg_out.boxes.clear()
    t0 = time.perf_counter()
    for k in KEYS * 2:
        box = dg.set_key(k)
        assert inside(box, w, h), (label, k, box)
    dmg = (time.perf_counter() - t0) * 1000.0 / count
    areas = [(b[2] - b[0]) * (b[3] - b[1]) for b in dmg_out.boxes]
    print(f"{label} {w}x{h}: full {full:.2f} ms/key, damage-only {dmg:.2f} ms/key "
          f"({full / dmg:.1f}x), avg box {sum(areas) // len(areas)} px / {w * h} px")
    return full, dmg


def check_run():
    """Esc twice or q quits; a missing broker draws the message and keeps waiting."""
    # First Esc arms, second within 1.2 s quits; the "b" after it is never delivered.
    out = FakeOut(320, 170, full_ms=0)
    c = FakeClient(keys=["a", "esc", "esc", "b"])
    clock = iter([10.0, 11.0, 11.1, 12.0])
    slept = []
    g = G.run(out, "Guest", "panel", c, sleep=slept.append,
              clock=lambda: next(clock))
    assert g.last == "esc", g.last            # the 'b' after the second Esc is not drawn
    assert len(slept) == 0, "quit must not sleep again"  # no poll after the second Esc
    ref = FakeOut(320, 170, full_ms=0)
    r = G.Guest(ref, "Guest", "panel", FakeClient(focused=False))
    r.draw_all(key="esc")
    # 'a', then first Esc is drawn; second Esc quits without a redraw.
    assert out.frame.tobytes() == ref.frame.tobytes(), "quit frame differs"

    out2 = FakeOut(320, 170, full_ms=0)
    try:
        G.run(out2, "Guest", "panel", None, sleep=lambda _: (_ for _ in ()).throw(Stop()))
    except Stop:
        pass
    else:
        raise AssertionError("with no broker the app must keep waiting")
    ref2 = FakeOut(320, 170, full_ms=0)
    G.Guest(ref2, "Guest", "panel", None).draw_all()
    assert out2.frame.tobytes() == ref2.frame.tobytes(), "no-broker message missing"
    print("PASS standalone loop: double-Esc quit and no-broker wait")


def check_main():
    """main() reads CZ_SCREEN/CZ_GUEST_NAME, connects and closes on exit."""
    old_env = (os.environ.get("CZ_SCREEN"), os.environ.get("CZ_GUEST_NAME"))
    old_d, old_m, old_run = G.D, G.M, G.run
    try:
        for screen, wh, keys in (("panel", (320, 170), ["a", "esc", "esc"]),
                                 ("hdmi", (1280, 720), ["q"])):
            out, client = FakeOut(*wh, full_ms=0), FakeClient(keys=keys)

            class D:
                @staticmethod
                def panel():
                    return out

                @staticmethod
                def hdmi():
                    return (out, False)

            class M:
                SCREENS = ("panel", "hdmi")
                badge = staticmethod(CM.badge)

                @staticmethod
                def connect(name, **kw):
                    seen["connect"] = (name, kw)
                    return client

            seen = {}
            G.D, G.M = D, M
            os.environ["CZ_SCREEN"], os.environ["CZ_GUEST_NAME"] = screen, "Tester"
            G.main()
            assert seen["connect"] == ("Tester", {"want": screen}), seen
            assert out.closed and client.closed, (screen, "not closed on quit")
    finally:
        G.D, G.M, G.run = old_d, old_m, old_run
        for k, v in zip(("CZ_SCREEN", "CZ_GUEST_NAME"), old_env):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    print("PASS main(): env, broker connect, screen/client close")


def main():
    assert not hasattr(G, "out"), "import must not open a screen"
    check_keys(320, 170, "panel")
    check_focus(320, 170, "panel")
    check_keys(1280, 720, "hdmi")
    check_focus(1280, 720, "hdmi")
    check_run()
    check_main()
    print("--- measured ms/key (fake present: 25 ms full body, proportional per box) ---")
    panel = bench(320, 170, "panel")
    hdmi = bench(1280, 720, "hdmi")
    assert panel[1] < panel[0] / 5 and hdmi[1] < hdmi[0] / 5, "damage-only must be much faster"
    print("ALL PASS")


if __name__ == "__main__":
    main()
