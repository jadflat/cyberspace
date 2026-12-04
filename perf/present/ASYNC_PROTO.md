# Async double-buffer present — standalone prototype

**Question:** can `DRM_IOCTL_MODE_DIRTYFB` be overlapped with drawing the next frame, so
`Screen.show()` no longer blocks on the panel?

**Answer (prototype, no app edits): yes — 1.81x on full-body frames** with a model panel
(25.2 ms per full-body present, 24 ms per frame of draw work), byte-for-byte identical output
to the synchronous path, and a guard proving a buffer is never written while it is being
presented.

## What is here

| file | what |
|---|---|
| `async_proto.py` | `FakePanel` (models the panel's DIRTYFB timing + write guard) and `AsyncDoubleBuffer` (the wrapper) |
| `test_async_proto.py` | 6 plain-assert tests, PASS lines, exit 1 on failure. `python perf/present/test_async_proto.py` |
| `ASYNC_PROTO.md` | this file |

Nothing outside `perf/present/` is touched; `display.py` and the app are untouched, nothing
was committed, no device was used.

## API

```python
panel = FakePanel()                      # or a real PanelDrm implementing the interface
db = AsyncDoubleBuffer(panel)            # inline=True: no thread, present() in the caller

db.mm, db.base, db.stride, db.bpp         # always the CURRENT BACK buffer (for Screen/packers)
db.back                                  # index drawn into next (0/1)
db.queue_present(box)                    # hand (back, box) to the worker, flip buffers
db.swap(box=None)                        # same, box defaulting to the whole frame
db.present(box)                          # Screen-facing alias: out.present(box) now queues
db.pending                               # presents queued but not finished (0..2, 0 inline)
db.flush()                               # wait for every queued present
db.close()                               # drain -> stop -> join the worker (idempotent)
```

Rules the wrapper keeps:

* **at most 2 presents in flight**, one per buffer. `queue_present()` flips first and then
  blocks while the new back buffer has an unfinished job — that job is then the *oldest* one,
  so waiting for it is both necessary and sufficient; never more than two jobs exist.
* **FIFO on one worker** — the panel sees boxes in submission order.
* **errors**: an inline `present()` raises at the call; a worker exception is stored (first
  wins) and re-raised by `flush()` and `close()`, both of which drain first and `close()`
  joins the worker — no path hangs. Stored errors are sticky: `flush()` and `close()` both
  re-raise the same instance.
* `queue_present()` after `close()` raises `ValueError`.

The guard: `FakePanel.buf` are `Guarded(bytearray)` subclasses whose `__setitem__` reports
every write to `note_write()`; `present(i, box)` sets `busy = i` for the whole sleep and
asserts at the end that buffer `i` was written while busy (also recorded in `.violations`).
A write through the Python `mm` slice is caught; `FakePanel.presents` records `(i, box)` for
every completed present.

## Target interface (what a `display.PanelDrm` would implement later)

Documented in the module docstring, repeated here:

```python
target.w, target.h        # 320, 170
target.buffers            # exactly two views, index 0 and 1; each view has
                           #   .mm     writable buffer, len == stride*h (bytearray/mmap)
                           #   .base   int address of .mm (for cz_pack* / cz_shift_buf)
                           #   .stride bytes per row, .bpp bytes per pixel
target.present(i, box)     # send buffer i's box, blocking until the transfer completes;
                           #   may raise — the wrapper stores it for flush()/close()
```

## Test results (this PC, Python 3.12, 4 runs)

```
PASS 1: identical final 320x170 bytes for 60 boxes over 30 frames (inline == async == expected, 60 presents each)
PASS 2: no write to the presenting buffer in 8 overlapping frames (deliberate write detected: buffer 0)
  full-body present 25.20 ms/box; draw 24 ms/frame x 12 frames
  inline 597.9 ms, async 329.8 ms -> 1.81x
PASS 3: async full-body wall time is 1.81x inline (>= 1.6x)
PASS 4: flush waits, close joins, pending returns to 0 (swaps pending=[1, 1, 1], inline pending=0, no thread)
PASS 5: raising present re-raised by flush() (close raised=True, 0.1 ms, worker joined; inline raises at the call)
PASS 6: 200 small boxes keep the same final image as inline (200 presents, no violations)
ALL 6 TESTS PASSED
```

Timing stability of test 3 (the one with a threshold):

| run | one full-body present | inline (12 frames) | async (12 frames) | ratio |
|---|---|---|---|---|
| 1 | 25.20 ms | 597.9 ms | 329.8 ms | **1.81x** |
| 2 | 25.37 ms | 599.5 ms | 330.8 ms | **1.81x** |
| 3 | 25.34 ms | 598.3 ms | 330.6 ms | **1.81x** |
| 4 | 25.25 ms | 596.8 ms | 329.4 ms | **1.81x** |

What each test pins down:

1. **identical output** — 60 random boxes over 30 frames, run twice from two fresh panels
   (inline vs async). Both final 320x170 images are byte-equal *and* equal to an
   independently-expected image maintained box-by-box, with 60 completed presents each.
2. **the guard works both ways** — a deliberate write to buffer 0 *during* its present is
   caught (`.violations` has exactly that entry, and `present()`'s `AssertionError` reaches
   `flush()`); then 8 genuinely overlapping frames trip nothing (`busy != back` is asserted
   on every iteration).
3. **the overlap** — per frame: 24 ms of "draw the next frame" then a full-body present
   (54400 px x 0.00046 ms = 25.02 ms, measured 25.2–25.4 ms). Inline = N x (draw+present);
   async = draw + N x present (only the very first frame's draw cannot hide). Assert >= 1.6x,
   measured 1.81x, stable across runs.
4. **lifecycle** — `pending` after each `swap()` is `[1, 1, 1]`: the second and third swaps
   *blocked* on the oldest job (unblocked, pending would have climbed to 3), `flush()` drops
   pending to 0 only after all 3 presents completed, `close()` joins the worker (then is
   idempotent), inline mode never starts a thread and keeps `pending == 0`.
5. **errors** — the worker's `RuntimeError` is re-raised by `flush()` (queue already drained,
   `pending == 0`), `close()` raises the same stored error yet exits in ~0.1 ms with the
   worker joined; inline mode raises at the `queue_present()` call itself. In-flight failing
   presents do not trip the write guard.
6. **200 small boxes** — inline == async == expected again, 200 completed presents, no
   violations.

## Limitations / open questions for the real `PanelDrm` integration

1. **`PanelDrm` has one framebuffer, one fb id.** The wrapper needs `buffers = [v0, v1]`, so
   `setup()` would allocate a second dumb buffer (`DRM_IOCTL_MODE_CREATE_DUMB`), a second fb
   (`DRM_IOCTL_MODE_ADDFB2`), and `present(i, box)` must pass `fbs[i]` to `DIRTYFB` (0xB1)
   instead of the single `self.fb`. `close()` must destroy both. **Untested assumption:**
   whether `DIRTYFB` on an fb the CRTC is *not* scanning out actually pushes those bytes to
   the SPI panel. If it doesn't, the flip has to be a page flip (`SETCRTC` with the other
   fb), which is vblank-paced and full-frame — losing the ~0.3 ms strip present that this
   whole design is built on. This needs an on-device experiment before anything is wired up.
2. **`Screen` keeps one `self.old` frame — double buffering needs one per buffer.** Damage is
   computed against `self.old` (what was shown *last frame*), but the buffer being drawn into
   holds what was shown *two frames ago*. If frame k-1's damage box overlaps frame k's box,
   the back buffer still has frame k-2 pixels inside frame k's box, and the present would push
   stale content. The fix is the standard one: `Screen.old` per output buffer (damage vs the
   buffer you draw into), or re-present the union of everything shown from the other buffer
   since this one's last present. Prototype tests 1/6 verify buffer content, not the composed
   panel image, so they do not catch this — it is a `Screen` change, deliberately out of
   scope here.
3. **`Screen`'s native paths already fit the wrapper**: `out.mm/base/stride/bpp/w/h` are
   read-only properties that follow the back buffer, and `out.present(box)` is now
   `queue_present()`. `.base`'s setter is a deliberate no-op — `Screen` only assigns `base`
   when it first reads `None`, and a wrapper value never is (a stale address across a flip
   would corrupt `cz_pack*`). The untested path is `Screen`'s `out.put(x, y, im)` fallback
   (when the native lib is missing): the wrapper has no `put`, because the target's `put`
   writes to *its* `mm`. A real target needs `put(i, x, y, im)` or the wrapper must reimplement
   the RGB565 row copy through `.mm`.
4. **`Screen.scroll()` (cz_shift_buf) shifts only the back buffer.** After a shift, the other
   buffer and the panel hold the unshifted layout — same stale-content class as (2); it must
   be covered by the per-buffer damage rule before it can be used with two buffers.
5. **The write guard only sees Python-level `mm` writes.** `Guarded.__setitem__` cannot see
   stores made through the integer `base` (that is how `cz_pack*` writes). The safety of the
   native path rests on the wrapper's invariant (queue then flip, block while the new back is
   in flight), not on the detector.
6. **Timing model.** `FakePanel.present` is a `time.sleep` (25.2 ms measured vs 25.02 ms
   theoretical; the 0.15 ms floor is used by small strips). Real `DIRTYFB` cost depends on SPI
   and vblank. Overlap requires the worker to actually run during the ioctl — a real
   `fcntl.ioctl` releases the GIL, so one core still overlaps transfer with packing, but the
   absolute numbers must be re-measured on the board.
7. **Throughput ceiling.** One worker, presents serialized: async frame time is
   max(present, draw) in steady state, so the speedup is `1 + draw/present` (capped at
   ~2 when draw ≈ present; the 1.6x threshold in test 3 needs draw ≳ 0.6 x present — the
   benchmark uses 24/25 ms). A frame whose draw is much shorter than its present gains little;
   a frame where both are large gains most.
8. **Shutdown order.** `close()` the wrapper *before* `PanelDrm.close()` (the worker must not
   `ioctl` a closed fd; if it ever does, the `EBADF` is stored and surfaces at `flush()`
   rather than hanging).
