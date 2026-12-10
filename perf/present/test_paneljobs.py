"""PC test for display.PanelJobs: worker sends, box merging, fallback, flush, close."""
import os, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import display

got, lock, fail, gate = [], threading.Lock(), [False], threading.Event()


def dirty(fb, box):
    gate.wait(2)
    time.sleep(.01)
    with lock:
        got.append((fb, box))
    if fail[0]:
        raise OSError("dirty failed")


j = display.PanelJobs(dirty, 7)
t = time.perf_counter()
j.present((0, 0, 10, 10))
j.present((5, 5, 20, 30))                        # merges with the box still waiting
j.present((3, 3, 3, 9))                          # empty: ignored
assert time.perf_counter() - t < .05, "present blocked"
gate.set()
j.flush()
assert got and all(fb == 7 for fb, _ in got), got
assert got[-1][1][2:] == (20, 30) or (0, 0, 20, 30) in [b for _, b in got], got
print("PASS merge", got)

got.clear()
for i in range(20):
    j.present((0, i, 320, i + 2))
j.flush()
assert len(got) < 20 and got[-1][1][3] == 21, got
print("PASS coalesce", len(got))

fail[0] = True
j.present((0, 0, 1, 1)); j.flush()
assert j.error is not None
fail[0] = False
got.clear()
j.present((0, 0, 2, 2))                          # synchronous after an error
assert got == [(7, (0, 0, 2, 2))], got
print("PASS fallback")

j2 = display.PanelJobs(dirty, 8)
j2.present((0, 0, 4, 4))
j2.close()
assert (8, (0, 0, 4, 4)) in got and not j2.th.is_alive()
j2.present((0, 0, 1, 1))                         # after close: synchronous, no hang
print("PASS close")
