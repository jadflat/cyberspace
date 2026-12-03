# Low-res base + full-res text overlay for the 1280x720 HDMI screen — PC measurement

Local prototype only: no device touched, no app files edited, no network (mock API).
Run with `python perf/lowres/lowres.py`; full output in `run.txt`; visuals in
`compare-{feed,entry}.png` (A current, B low-res blocky, C shapes-only base,
D NEAREST+overlay, E BILINEAR+overlay) and `zoom-{feed,entry}.png`.

## What was measured

`ui.setup(640, 360)` (BIG, K = 0.5) draws a realistic Feed (20 posts) and Entry
(1 + 12 replies + picture) at half scale. The overlay prototype holds text out of
the base (FastDraw.bitmap suppressed, so the row-tile cache in `tiles.py` bakes
shapes only), upscales 640x360 -> 1280x720 with PIL, and paints the same text at
2x positions with 2x fonts reconstructed from the draw's ops (czdj.py
FastDraw/HIRES style). Each run snapshots the app into `./app/` first — the live
tree changed several times during this session; `run.txt` records the exact shas
measured (cs 248dfe415950, ui 3504a5124ef5, more f19d659d25d7, display
68b6b8a5d51d, tiles 2581f52bccd7).

## PC results (steady wall ms, 30 timed frames after 6 warm-ups; cold = all caches emptied)

| step / path | Feed | Entry |
|---|---|---|
| CURRENT full-res draw (rain on) | 1.32 (cold 12.1) | 1.12 (cold 7.6) |
| low 640x360 draw (text in base) | 0.38 (cold 6.0) | 0.36 (cold 4.9) |
| low base, text held out | 0.38 | 0.52 |
| CURRENT draw + pack (end to end) | 4.41 | 4.34 |
| LOW pure: draw + NEAREST + pack | 4.68 | 4.10 |
| LOW+text: base + NEAREST + overlay + pack | 4.82 | 6.59 |
| LOW+text with BILINEAR | 14.40 | 13.21 |
| draw speed-up full -> low | 3.4x | 3.1x |

Steps: pack 1280x720 PIL tobytes 2.42 (native `cz_pack_bgrx` 0.70, 3.5x, RGB
identical), upscale NEAREST 1.21 / BILINEAR 5.36, text draw at 2x into a layer
1.14 (cold 6.0 building masks), layer composite 2.96, **fused overlay paint
(27 glyph blits onto the base) 0.85** — the layer+composite pair costs 4.8x more
than blitting the glyphs straight onto the upscaled base, so use the fused form.

Bytes: 640x360 base = 691,200 RGB / 921,600 BGRX; the HDMI frame is always
2,764,800 RGB / 3,686,400 BGRX (4x). On this PC every path is pack-bound, so the
end-to-end ratios hover around 1.0x — the low-res case is a device case.

## Device estimate (assumptions in run.txt)

Given by the profiler: full-res draw 45-50 ms, pack 20-30 ms, send crops ~14 ms.
k_draw = (45..50)/PC-draw = 37-41x for python-driven work, k_pix = (20..30)/PC-pack
= 8-12x for single PIL C ops; the pack stays 20-30 ms unless a C compositor writes
the framebuffer directly.

| full 1280x720 frame, device ms | Feed | Entry |
|---|---|---|
| CURRENT draw + pack + crops | 79 .. 94 | 79 .. 94 |
| LOW pure (all PIL) | 44 .. 61 | 43 .. 60 |
| LOW+text (all PIL) | 75 .. 95 | 81 .. 101 |
| LOW+text + one fused C pass (scale+blend+pack) | 24 .. 45 | 29 .. 51 |

STATUS.md notes 14-18 ms of the 45-50 was the feed row rebuild, now cached; every
k_draw-scaled row drops ~30% with that in mind (fused C: ~17-36 ms).

## Verdict

- **Full-frame 16.7 ms: no, not plausibly.** Even fused in C the full frame lands
  ~24-51 ms (best case ~30 fps); the full-resolution glyph blits the profiler
  measured at 19-29 ms do not shrink — that is the point of crisp text. The
  all-PIL pipeline is worse than current and is a measurement device only.
- **Typical key frames: plausibly yes.** Everything scales with the damage box
  (Screen.show already sends boxes); a one-row scroll/selection change is a small
  box, so base draw + upscale + overlay + pack on a small box is single-digit ms
  on device — provided the compose is fused in C and damage-limited.
- So: low-res + overlay gets full-body frames from ~80-94 ms to ~25-50 ms (30 fps
  class), and together with the landed row cache + damage boxes it can put the
  common interactive frames under 16.7 ms. 60 fps for page/theme/first frames
  would additionally need the overlay composite to be cached and only re-blended
  in dirty cells (czdj's 8x8 dirty-cell model).

## Visual trade-offs (see the PNGs)

- NEAREST: crisp blocky shapes, 1px lines become 2px, retro look; BILINEAR only
  softens edges and costs 4.4x more resize time — NEAREST is the right choice.
- Layout differs from today's full-res: half-scale Normal is 10px (S(21) rounds
  to 10), x2 = 20px vs today's 21px (~5% smaller glyphs, guaranteed to fit the
  low-res line breaks); list rows 43px->86px vs 82px (6 rows visible vs 7) and
  78 columns vs 72 (different wrap points); text indent 10px vs 5px.
- No halos: the base carries no text (verified — only glyph pixels differ from
  the text-in-base frame), so crisp overlay text never fights blocky text.
- Pictures and rain stay in the base (blocky); pictures are dithered art and the
  rain mask is 4x cheaper at 640x360 (the profiler's 9-11 ms mask paste -> ~2-3 ms).
- Cold frames cost more (2x glyph masks: 6 ms PC for feed); cache them per
  (text, font) as czdj's himasks does.

## Integration sketch (nothing implemented, nothing deployed)

1. Add a "low-res HDMI" mode: run the HDMI screen's buffers through
   `ui.setup(640, 360)` (the BIG half-scale path already exists and works).
2. Hold text out of the base: a `hold_text` flag on FastDraw (bitmap no-op during
   the base pass, rain-mask writes kept) — tiles.py then bakes shapes only.
3. Keep a persistent overlay list czdj-style (`ovc`/himasks): (2x pos, cached
   full-size glyph mask, rgb, row clip box) per string, one dict hit when nothing
   changed. `overlay_calls()` in lowres.py shows how to derive it from the draw
   ops; production should record it during the draw instead.
4. New native present in libczfast (czdj's czhdmi.c `hd_frame` is the reference):
   nearest-scale x2 the base + blend the overlay rows + write BGRX/RGB565 straight
   into the DRM mmap for the damage box only — replaces PIL resize, the composite,
   Python `tobytes` (~27 ms device) and the send crops (~14 ms). display.py already
   has `cz_pack_bgrx`/`cz_compose_bgrx` to build on; run it on a worker thread
   (ctypes drops the GIL) beside the next frame's draw.
5. Damage: ops are low-res, so `app.damage()` x2 is the full-res box; compose only
   that box. Rain: keep the mask at low res and scale it inside the C pass.
6. Keep the current full-res path behind a flag for A/B; PC tests keep the PIL
   fallback (exactly this benchmark's pipeline).

## Caveats

- The app tree was edited repeatedly during the session (tiles.py landed and
  changed 4+ times; cs/ui/more/display too). lowres.py snapshots `./app` at each
  run and prints the shas; results in run.txt belong to the snapshot above.
- Device numbers are extrapolations from the profiler's two figures with the
  stated scaling assumptions — not measurements; no device was touched.
