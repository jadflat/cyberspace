# compose: why "both 22.8 ms" != "panel 4.7 + HDMI 7.8"

Local PC harness only. It imports the real app modules from `../..` (`cs`, `ui`,
`more`, `display`; `tiles` installs itself), mocks the API, never touches the
device and never edits app files. It builds the App at 1280x720, adds one
`cs.Compose` page, and per iteration presses one printable key (`x`) and
draws/shows the panel (320x170, RGB565) and HDMI (1280x720, BGRX) through
`FakeOut` bytearrays using the real `display.Screen.show()` and the real native
`czfast.dll` packer. Four scenarios: `panel`, `hdmi`, `both` (ui.run order:
big then panel), `both-rev` (panel then big). 5 warm-ups + 30 timed iterations.

```
python perf/compose/compose.py                 # native pack, warm caches, damage send
python perf/compose/compose.py --cold          # glyph/part caches emptied every key
python perf/compose/compose.py --full          # force full-frame sends (scr.old=None)
python perf/compose/compose.py --wet           # rain_ok=True instead of key-burst False
python perf/compose/compose.py --pil           # no native pack (PIL fallback)
python perf/compose/compose.py --steady         # reset text each key (zero damage)
```

Saved runs: `run-native.txt`, `run-full.txt`, `run-cold.txt`, `run-pil.txt`.

## Measured result (PC, 30 iterations, ms/iteration)

From `run-native.txt`, warm caches, native pack, damage-box send:

| stage | panel | hdmi | both | both-rev |
|---|---:|---:|---:|---:|
| `U.setup` | 0.038 (2x) | 0.034 (2x) | 0.121 (4x) | 0.115 (4x) |
| `App.resize` | 0.002 (2x) | 0.003 (2x) | 0.005 (3x) | 0.004 (3x) |
| `App.key` | 0.002 | 0.007 | 0.006 | 0.005 |
| `App.draw` | 0.474 | 1.629 | 1.602 (2x) | 1.399 (2x) |
| `App.damage` | 0.006 | 0.008 | 0.019 (2x) | 0.017 (2x) |
| `Screen.show` | 0.030 | 0.097 | 0.136 (2x) | 0.118 (2x) |
| `Compose.draw` | 0.356 | 1.269 | 0.525 (2x) | — |
| `cs.wrap` | 0.005 | 0.009 | 0.017 (2x) | — |
| `FastDraw.text` | 0.375 (11 calls) | 1.237 (7) | 1.043 (18) | 0.894 (18) |
| `_hit`/ops | 0.021 (16) | 0.019 (8) | ~0.04 (24) | — |
| `fast_pack` | 0.016 / 2698 px | 0.069 / 14674 px | 0.083 / 17372 px | — |
| wall | 0.557 | 1.788 | 1.905 | 1.674 |

**The gap is negative on PC:** core (key+draw+damage+show) is 2.34 ms for
panel+hdmi and 1.66 ms for both; wall is 2.35 vs 1.91 ms. Both is ~0.4-0.7 ms
*cheaper* than the sum, because the two draws share the global glyph/ops caches
(`FastDraw.cache`, `lens`, `App.part` sigs). With cold caches (`run-cold.txt`)
the gap is also negative (-2.3 ms) and cache misses are exactly additive:
9 (panel) + 19 (HDMI) = 28 (both) per key. Reversing the screen order changes
nothing structural.

So **none of the instrumented Python stages can account for +10 ms**. Counts
are additive by construction: setup 4 = 2+2, resize 3 <= 2+2, key 1, wrap 2 =
1+1, text 18 = 11+7, ops 24 = 16+8, damage 2 = 1+1, fast_pack px 17372 =
2698+14674. The only both-mode addition is one extra `U.setup` per frame
(real `ui.run`: 4 vs 3+3=6, so actually *fewer* than two separate runs) plus
one extra damage comparison. Per-call costs on PC: setup 0.02-0.05 ms, resize
0.001 ms, wrap 0.005-0.014 ms; even at a 10x device factor these are well under
1 ms/frame.

## Where the ~10 ms must come from

`run-full.txt` is the decisive test. Forcing `scr.old = None` (a full-frame send)
changes the HDMI `Screen.show()` from **0.097 ms (14,674 px)** to **4.894 ms
(921,600 px)** on this PC; the panel goes 0.030 -> 0.137 ms. The C packer
scales with pixels: ~3.0 ms to pack the full 1280x720 frame here. `60FPS.md`
and STATUS measure that same full-body pack on the device at **20-30 ms**; a
damage-box pack is ~1-2 ms. A single full-frame HDMI send in the "both" variant
is therefore worth roughly the missing 10 ms (and on a cold/fresh-frame carry,
the whole gap).

`--wet` (rain composed instead of the key-burst path) also adds a large send:
`compose/rain` 0.146 ms -> 0.200 ms for both here, and on the device that path
does three extra big `crop().tobytes()` copies (60FPS.md: ~14 ms of crops).
But `ui.run` sets `mask_off` on every key, so `ui.show()` passes
`rain_ok=False`; a harness calling `scr.show(im, solid, box)` with the default
`rain_ok=True` would hit this path.

## Conclusion / concrete fix

- The +10 ms is **not** in Compose.draw/wrap/FastDraw.text/mask/ops, not in
  setup/resize/key, and not in the damage-box pixel send. All are additive.
- It is consistent with the big screen sending a **full 1280x720 frame** in the
  "both" variant (or, second best, composing over rain because `rain_ok` was
  left True). `display.Screen.show()` silently falls back to full frame when
  `box` is omitted/`None`, `scr.old` is unset, or `mask is None` and the
  `solid` list changes.
- No app change is required for the key-burst path: `ui.show()` already passes
  `app.damage()` and `app.mask` and `rain_ok=False`. The fix is in the device
  harness: pass the damage box, pass `app.mask`, keep `scr.old` warm, and pass
  `rain_ok=False`, exactly as `ui.show()` does. (Optional small app cleanup:
  skip the redundant `setup()`/`resize()` pairs in `ui.show()` / `ui.run()`
  when the active screen size has not changed - saves ~0.1 ms/frame here,
  ~1 ms on device, but not the 10 ms gap.)
