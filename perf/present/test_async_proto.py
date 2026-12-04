"""Tests for the double-buffered present prototype (perf/present/async_proto.py).

Run:  python perf/present/test_async_proto.py     (from the cyberspace folder)

Plain asserts, a PASS line per test, exit 1 on the first failure.  No device, no
network, no PIL: FakePanel models the panel's DIRTYFB timing and flags any write
to the buffer it is presenting.

  1. inline and async produce identical final 320x170 bytes (60 random boxes
     over 30 frames) -- and both match an independently-expected image;
  2. FakePanel never sees a write to the buffer it is presenting (the guard is
     instrumented, and a deliberate write proves the detector fires);
  3. full-body boxes: async wall time is materially lower than inline (>= 1.6x);
  4. flush() waits, close() joins, pending returns to 0 (and never exceeds 2);
  5. a raising present is re-raised by flush(), close() still exits;
  6. 200 small boxes keep the same final image as inline.
"""
import os
import random
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from async_proto import (W, H, BPP, STRIDE, SIZE, AsyncDoubleBuffer, FakePanel)


def fill(mm, stride, box, val):
    """Write a solid val into box through mm, the way Screen packs rows."""
    x0, y0, x1, y1 = box
    row = bytes([val]) * ((x1 - x0) * BPP)
    for y in range(y0, y1):
        o = y * stride + x0 * BPP
        mm[o:o + len(row)] = row


def run_script(boxes, inline):
    """Draw each box into the back buffer and queue its present.

    Returns (final displayed image, independently expected image, panel).
    The final displayed image is the buffer of the last completed present.
    """
    panel = FakePanel()
    db = AsyncDoubleBuffer(panel, inline=inline)
    exp = [bytearray(SIZE), bytearray(SIZE)]     # the same script, off to the side
    try:
        for box, val in boxes:
            i = db.back
            fill(db.mm, db.stride, box, val)
            fill(exp[i], STRIDE, box, val)
            db.queue_present(box)
        db.flush()
        last = panel.presents[-1][0]              # what is on the panel now
        return bytes(panel.buf[last]), bytes(exp[last]), panel
    finally:
        try:
            db.close()
        except BaseException:
            pass                                  # flush() already reported it


def random_boxes(n, seed, maxw=64, maxh=64):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        w, h = rng.randint(4, maxw), rng.randint(4, maxh)
        x, y = rng.randint(0, W - w), rng.randint(0, H - h)
        out.append(((x, y, x + w, y + h), rng.randrange(256)))
    return out


def test_identical_final_image():
    boxes = random_boxes(60, 20261204)                 # 60 boxes over 30 frames
    a_img, a_exp, a_panel = run_script(boxes, inline=True)
    b_img, b_exp, b_panel = run_script(boxes, inline=False)
    assert len(a_img) == W * H * BPP == len(b_img), "final image is not 320x170 bytes"
    assert a_img == b_img, "inline and async final images differ"
    assert a_img == a_exp, "inline final image differs from the expected one"
    assert b_img == b_exp, "async final image differs from the expected one"
    assert len(a_panel.presents) == len(b_panel.presents) == len(boxes)
    assert not a_panel.violations, "inline wrote a presenting buffer: %r" % a_panel.violations
    assert not b_panel.violations, "async wrote a presenting buffer: %r" % b_panel.violations
    print("PASS 1: identical final 320x170 bytes for 60 boxes over 30 frames "
          "(inline == async == expected, %d presents each)" % len(boxes))


def test_guard_never_writes_presenting_buffer():
    # positive control: a deliberate write to the presenting buffer is caught
    panel = FakePanel()
    db = AsyncDoubleBuffer(panel)
    db.queue_present()                                # full body: 25 ms of window
    t0 = time.perf_counter()
    while panel.busy is None and time.perf_counter() - t0 < 2.0:
        time.sleep(0.0002)
    assert panel.busy == 0, "present never started (busy=%r)" % (panel.busy,)
    panel.buf[0][0:4] = b"\xde\xad\xbe\xef"           # the deliberate violation
    raised = False
    try:
        db.flush()
    except AssertionError as exc:
        raised = True
        assert "written while it was presented" in str(exc), "wrong error: %s" % exc
    assert raised, "present() must assert the write made to the busy buffer"
    try:
        db.close()
    except AssertionError:
        pass                                          # the same stored error, again
    assert len(panel.violations) == 1, "detector missed/multi-counted: %r" % panel.violations
    assert panel.violations[0][0] == 0, "violation blames the wrong buffer"

    # the real case: overlapping writes and presents must never trip the guard
    panel = FakePanel()
    db = AsyncDoubleBuffer(panel)
    for k in range(8):
        i = db.back
        assert panel.busy != i, "back buffer %d is being presented" % i
        box = (0, 0, W, H) if k % 2 else (8, 8, 40, 40)
        fill(db.mm, db.stride, box, k + 1)            # writes buffer i while it is free
        db.queue_present(box)                        # and flips to the other one
    db.flush()
    db.close()
    assert panel.violations == [], "wrote the presenting buffer: %r" % panel.violations
    assert len(panel.presents) == 8, "not all presents completed"
    print("PASS 2: no write to the presenting buffer in 8 overlapping frames "
          "(deliberate write detected: buffer 0)")


def test_speed_full_body():
    DRAW = 0.024          # the next frame's draw work (what must overlap present)
    N = 12                # full-body presents per mode
    full = (0, 0, W, H)

    # what one full-body present actually costs here: 54400 px * 0.00046 ms
    cal = FakePanel()
    t0 = time.perf_counter()
    cal.present(0, full)
    per = time.perf_counter() - t0

    def bench(inline):
        panel = FakePanel()
        db = AsyncDoubleBuffer(panel, inline=inline)
        t0 = time.perf_counter()
        for _ in range(N):
            time.sleep(DRAW)                 # draw the next frame...
            db.queue_present(full)           # ...overlapped by the previous present
        db.flush()
        el = time.perf_counter() - t0
        db.close()
        assert len(panel.presents) == N, "missing presents"
        return el

    t_inline = bench(True)
    t_async = bench(False)
    ratio = t_inline / t_async
    print("  full-body present %.2f ms/box; draw %.0f ms/frame x %d frames" %
          (per * 1000, DRAW * 1000, N))
    print("  inline %.1f ms, async %.1f ms -> %.2fx" %
          (t_inline * 1000, t_async * 1000, ratio))
    assert ratio >= 1.6, "async only %.2fx faster, wanted >= 1.6x" % ratio
    print("PASS 3: async full-body wall time is %.2fx inline (>= 1.6x)" % ratio)


def test_lifecycle():
    panel = FakePanel()
    db = AsyncDoubleBuffer(panel)
    pendings, backs = [], [db.back]
    for _ in range(3):
        db.swap()                                   # full-frame present, 25 ms each
        pendings.append(db.pending)
        backs.append(db.back)
    assert backs == [0, 1, 0, 1], "swap() must flip the buffer each time: %r" % backs
    assert max(pendings) <= 2, "more than two presents in flight: %r" % pendings
    assert pendings[1:] == [1, 1], ("queue must have blocked on the oldest job, "
                                    "pending after each swap: %r") % pendings
    assert db.pending >= 1, "a present should still be outstanding"
    assert db.thread.is_alive(), "the worker should still be waiting"
    db.flush()
    assert db.pending == 0, "flush() must drain: pending=%d" % db.pending
    assert len(panel.presents) == 3, "flush() returned before all presents completed"
    db.close()
    assert db.pending == 0, "pending after close: %d" % db.pending
    assert not db.thread.is_alive(), "close() must join the worker"
    db.close()                                      # idempotent

    panel = FakePanel()
    db = AsyncDoubleBuffer(panel, inline=True)
    db.queue_present((0, 0, 8, 8))
    assert db.pending == 0, "inline mode must have no queued jobs"
    db.flush()
    assert db.pending == 0 and len(panel.presents) == 1
    db.close()
    assert db.thread is None, "inline mode must not start a thread"
    try:
        db.queue_present((0, 0, 8, 8))
    except ValueError:
        pass
    else:
        raise AssertionError("queue_present() after close() must raise")
    print("PASS 4: flush waits, close joins, pending returns to 0 "
          "(swaps pending=%r, inline pending=0, no thread)" % pendings)


def test_error_reraised():
    panel = FakePanel(fail_at=2)                     # the worker's 2nd present raises
    db = AsyncDoubleBuffer(panel)
    db.queue_present((0, 0, 32, 16))                # fine
    db.queue_present((0, 32, 32, 48))               # presented by the worker -> stored
    raised = False
    try:
        db.flush()
    except RuntimeError as exc:
        raised = True
        assert "injected present failure" in str(exc), "wrong error: %s" % exc
    assert raised, "flush() must re-raise the worker's error"
    assert db.pending == 0, "flush() must drain even when a present failed"
    t0 = time.perf_counter()
    close_raised = False
    try:
        db.close()
    except RuntimeError:
        close_raised = True                          # also re-raises; must still exit
    took = time.perf_counter() - t0
    assert took < 2.0, "close() hung for %.1f s after an error" % took
    assert not db.thread.is_alive(), "close() must join the worker after an error"

    # inline surfaces the failure at the call, stores it, and still closes
    panel = FakePanel(fail_at=1)
    db = AsyncDoubleBuffer(panel, inline=True)
    direct = False
    try:
        db.queue_present((0, 0, 8, 8))
    except RuntimeError:
        direct = True
    assert direct, "inline present() must raise at the call"
    try:
        db.close()
    except RuntimeError:
        pass                                          # the stored error, re-raised
    assert panel.violations == [], "the failing present tripped the guard: %r" % panel.violations
    print("PASS 5: raising present re-raised by flush() (close raised=%s, %.1f ms, "
          "worker joined; inline raises at the call)" % (close_raised, took * 1000))


def test_many_small_boxes():
    boxes = random_boxes(200, 99, maxw=12, maxh=12)  # 200 small boxes
    a_img, a_exp, a_panel = run_script(boxes, inline=True)
    b_img, b_exp, b_panel = run_script(boxes, inline=False)
    assert a_img == b_img, "200 small boxes: inline and async final images differ"
    assert a_img == a_exp and b_img == b_exp, "200 small boxes: image != expected"
    assert not a_panel.violations and not b_panel.violations
    assert len(b_panel.presents) == 200
    print("PASS 6: 200 small boxes keep the same final image as inline "
          "(200 presents, no violations)")


def main():
    test_identical_final_image()
    test_guard_never_writes_presenting_buffer()
    test_speed_full_body()
    test_lifecycle()
    test_error_reraised()
    test_many_small_boxes()
    print("ALL 6 TESTS PASSED")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        print("FAIL: see traceback above")
        sys.exit(1)
