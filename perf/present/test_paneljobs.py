"""PC test for display.PanelJobs: snapshot copies, worker, fallback, close."""
import os, random, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import display

W, H, STRIDE = 320, 170, 640
main = bytearray(STRIDE * H)
for y in range(H):
    for x in range(W):
        main[y * STRIDE + x * 2:y * STRIDE + x * 2 + 2] = ((y * 7 + x) & 0xff).to_bytes(2, "little")

snaps = [{"mm": bytearray(STRIDE * H), "fb": 10 + i, "busy": threading.Event()} for i in range(2)]
got, lock, fail = [], threading.Lock(), [False]


def dirty(fb, box):
    if fb == 99:                                  # synchronous fallback on the main framebuffer
        with lock:
            got.append((fb, box, b""))
        return
    i = fb - 10
    s = snaps[i]
    assert s["busy"].is_set(), "worker got a snapshot nobody marked busy"
    x0, y0, x1, y1 = box
    time.sleep(.02)
    with lock:
        got.append((fb, box, bytes(s["mm"])))
    if fail[0]:
        raise OSError("boom")


j = display.PanelJobs(dirty, main, 99, snaps, STRIDE, W, H)
rng = random.Random(7)
boxes = []
for _ in range(30):
    x0, y0 = rng.randrange(0, W - 10), rng.randrange(0, H - 10)
    boxes.append((x0, y0, min(W, x0 + rng.randrange(5, 120)), min(H, y0 + rng.randrange(5, 80))))
t0 = time.time()
j.present(boxes[0]); j.present(boxes[1])          # two snapshots take these at once
dt = time.time() - t0
assert dt < .01, dt                                # the main thread did not wait for the 20 ms ioctl
for b in boxes[2:]:
    j.present(b)
j.flush()
assert len(got) == len(boxes), (len(got), len(boxes))
for fb, b, snap in got:
    x0, y0, x1, y1 = b
    for y in range(y0, y1):
        o = y * STRIDE + x0 * 2
        assert snap[o:o + (x1 - x0) * 2] == main[o:o + (x1 - x0) * 2], ("copy", b, y)
print("PASS snapshot copies, worker, ordering (two presents in %.1f ms)" % (dt * 1000))

# one dirty error: present falls back to the main framebuffer, flush still returns
fail[0] = True
j.present((0, 0, 10, 10))
j.flush()
assert j.error is not None
fail[0] = False
n = len(got)
j.present((5, 5, 25, 25))
assert len(got) == n + 1 and got[-1][0] == 99 and j.error is not None
print("PASS error fallback")

j.close()
assert not j.th.is_alive()
print("ALL PASS")
