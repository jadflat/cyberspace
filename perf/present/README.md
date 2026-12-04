# present: the panel's blocking KMS present on the both-screens key path

Local PC harness only. It imports the real app modules from `../..` (`cs`, `ui`, `more`,
`display`; `tiles` installs itself), mocks the API exactly as `test.py` does — `test.py`
executes on import, so `post()` / `raw()` / `LONG` are copied into the bench — builds the
App at 1280x720 (`C.CACHE` off, `C.READS`/`C.DRAFT` in a temp dir), and gives a `FakeOut`
panel a **calibrated blocking present**: `present(box)` sleeps `area * 0.00046 ms/px`,
min 0.15 ms (the device calibration: a 640 px two-row strip = 0.294 ms, the full 54400 px
body = 25.024 ms). The FakeOut HDMI (1280x720 BGRX) has no present, like the device's
`Drm`; the panel is a `Fb` so the real `native/czfast.dll` packer writes into its
bytearray exactly as on the device.

Three real pages — a 20-post Feed, an Entry with 3 replies, a Compose page — are built,
warmed with 5 frames, then driven with 20 row-changing keys: `down` on entry and
compose, `down` x19 + `up` on the feed (its 20th down would clamp without moving).
Every key does exactly what `ui.show()` does for both screens, **HDMI first then
panel**: `U.setup(w,h,reload=False)` + `App.resize` + `App.draw` + `App.damage` +
`display.Screen.show(frame, solid, box, mask, rain_ok=False)` into the FakeOut
bytearrays, then back to the active screen — the real `ui.run()`/`ui.show()` code path,
including the native output shift on scroll. The bench asserts every timed key changed
both screens' damage box.

Each run does **both passes** — present on and present off — and asserts the frames are
byte-identical either way (per key: crc32 of both framebuffers plus both damage boxes).
The sleep changes the wall clock, never the pixels.

## Command

```
python perf/present/bench.py > perf/present/run.txt   # present ON is reported; the OFF pass asserts
python perf/present/bench.py --no-present             # present OFF is reported; the ON pass asserts
```

Saved run: `run.txt` — 20 keys x 3 pages, 5 warm frames/page, native czfast pack,
file hashes in the header (re-run after any app edit; the numbers below are that run's).

## Measured result (medians of 20 keys, ms, present ON — from `run.txt`)

| page | wall | panel present | panel d+s | HDMI d+s | async wall | max(ds) floor | key |
|---|---:|---:|---:|---:|---:|---:|---:|
| feed | 26.655 | 22.553 | 1.253 | 2.533 | 4.054 | 3.483 | 0.053 |
| entry | 21.847 | 19.310 | 0.562 | 1.652 | 2.484 | 1.791 | 0.065 |
| compose | 8.083 | 3.102 | 0.946 | 3.642 | 4.713 | 4.189 | 0.026 |

What the boxes look like (medians, same run):

| page | draw side | send side | panel box | HDMI box | panel present range |
|---|---:|---:|---:|---:|---:|
| feed | 3.483 | 0.573 | 48000 px | 473796 px | 22.3..22.8 ms |
| entry | 1.791 | 0.682 | 40960 px | 550836 px | 18.9..19.5 ms |
| compose | 4.189 | 0.350 | 5871 px | 282000 px | 2.8..18.9 ms |

- **wall** = key + HDMI stage + panel stage + tail, in `ui.run()`'s order; each stage
  includes its `U.setup`/`App.resize`.
- **panel present** = time inside `FakePanelOut.present` (the blocking DIRTYFB stand-in),
  inside the panel stage. Sub-ms sleeps round up ~0.5 ms (Windows timer granularity);
  the model value is `box px * 0.00046` (printed in the run header).
- **panel d+s / HDMI d+s** = stage minus the present (HDMI has none): draw + damage +
  pack/send.
- **async wall** = `wall - panel present`: the frame if the present were
  double-buffered or sent from a worker.
- **max(ds) floor** = `max(draw side, send side)` per key: the floor if draw and send
  also overlapped (the 60FPS Step 4 worker present).
- **box px** = the box the present actually ships: `App.damage()`'s bounding box of *all*
  changed ops, not the changed pixels.

Pass order: the OFF pass runs second with fully warm glyph caches (`wall medians
ON/OFF: feed 26.655/2.144, entry 21.847/2.044, compose 8.083/3.403`); it exists for the
frame-identity assertion, not as a projection — the projection is `wall - present`
within one pass.

## Why the present is this big on a "one-row" key

The blocking ioctl sends the whole **box**, and the box is a bounding box:

- **Feed:** the panel's list window is always rows at y19..y123, and the footer counter
  ("12/20") changes on every key. `damage()` unions the changed row with the counter, so
  even a one-row selection move presents **48000 px — 88% of the full 54400 px body** →
  22.5 ms (model 22.1 ms), on every key, scroll or not.
- **Entry:** a `down` scroll moves every row's y → the whole body, **40960 px** →
  19.3 ms (model 18.8 ms).
- **Compose:** no counter part, only the caret's rows → **5871 px** → 3.1 ms; the
  18.9 ms maximum is a view-scroll key, when the caret crosses the page edge and the
  visible text shifts.

The send itself is cheap (panel d+s 0.6-1.3 ms, HDMI d+s 1.7-3.6 ms here): the blocking
present is 85% / 88% / 38% of the feed / entry / compose frame.

## Conclusion

**Moving the panel present off the key path saves 22.6 ms (feed), 19.4 ms (entry) and
3.4 ms (compose) per frame here — walls drop 26.7 → 4.1, 21.8 → 2.5, 8.1 → 4.7 ms,
i.e. 85% / 89% / 42% of the frame — and yes, on this path it is easily enough to
matter.**

Device context: after 0.7.3 the feed key frame measured **33 ms both screens**, and the
panel's blocking `DIRTYFB` present is calibrated at 0.5 ms for a two-row strip and
**~25 ms for the full body** — "only on full-body boxes". This bench shows that caveat
is narrower than it sounds: by the real `damage()` boxes of the real pages, a feed key
*is* an effectively full-body box on the panel (48000/54400 px, because the bounding box
spans the changed row down to the footer counter) and an entry key is one too
(40960 px). Same code on the device means the same boxes, so those keys carry ~19-23 ms
of blocking present inside that 33 ms frame — the largest single item in it. A
double-buffered / worker-thread present (ZeroJ's pattern, 60FPS Step 4) removes exactly
that: the feed frame projects to ~11 ms, inside the 16.7 ms budget, with draw the next
limit; the `max(ds)` floor (1.8-4.2 ms here, draw+send fully overlapped) is the headroom
beyond it. Compose is the exception — 3.4 ms of 8.1 is worth having, but typing is
already the fastest of the three frames.

Nothing here is a device measurement: the walls are PC, the present is the calibrated
model applied to real `damage()` boxes, and the run header records the app hashes it
was measured against.
