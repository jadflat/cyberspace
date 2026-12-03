# Row-cache prototype for `cs.List` / `cs.Entry` at 1280x720 — benchmark report

**Question:** does caching each row's text as a tile (and blitting the tile per frame) beat the
current draw?

**Answer: yes — 1.6x–2.8x on every measured scenario**, and the result is pixel-for-pixel
identical to the current draw (frame *and* rain mask, verified — see below).

## What is here

| file | what |
|---|---|
| `bench.py` | the harness: mock pages, scenarios, timings, pixel check. `python bench.py` |
| `rowcache.py` | the prototype: `patch()` swaps `cs.List.draw` / `cs.Entry.draw` |
| `app/` | a **copy** of the app modules (the originals in `../../` were being edited while this ran; the shas are printed by the bench: `cs.py d4e345747e53`, `ui.py 85c5b6d98eaf` — verified identical to the live files after the last run) |
| `debug.py`, `debug3.py` | helpers that located the two pixel mismatches found on the way |

Nothing outside `perf/rowcache/` is touched; no app file is modified.

The mock API, `post()` and `LONG` are the ones from `../../test.py`. The pages: a Feed `List`
of 20 posts (first one has the long markdown, one CW, one empty) and an `Entry` with 12 replies
plus one loaded picture, 2080 px of text / 90 rows, at 1280x720 (body 962x572, 82 px rows →
6 list rows on screen, 22 entry lines). Theme Dark, size Normal, DejaVu Sans Mono 21 px.

## The prototype (`rowcache.py`)

Each visible row is rendered **once** into an RGB tile + a matching rain-mask `L` tile, using
`cs.FastDraw` itself with the *same* primitive calls the current draw makes, so a tile's pixels
are bit-for-bit what the current draw writes. Per frame: one dict lookup, one `Image.paste`,
one mask paste, one op record per row — instead of four `d.text` calls (glyph-cache lookup,
`draw_bitmap`, mask blit, op record each).

* **Selection is not baked in**: a row exists in its `SEL` flavour only once it has been
  selected (one extra tile, built on demand); the highlight rect is drawn into that tile.
* **Invalidation**: every key starts with `cs.look()` (W, H, COLS, LH, theme) + the font ids →
  a theme/size/width change swaps in a fresh dict on the next draw (verified: the Light-theme
  snapshot matches). The rest of the key is the row's own strings (via `rowof`) → changed row
  data simply misses. Selection/mark flags are part of the key for the one row they affect.
* **Cap** 400 tiles per page (a long scroll cannot grow past it).
* `List.fill` (a per-row callback with side effects — unused by the app) falls back to the plain draw.
* Image rows in `Entry` are left as the direct paste they already are (already a blit).
* Two quirks of the current `FastDraw` had to be reproduced exactly (both found by the pixel
  check, both fixed): the tile is `W+1` wide because the separator line ends **on** the clip's
  right edge (`md.line` is inclusive there while a cropped mask paste is not), and tiles are
  filled with `BG`, never `SEL`, because the current draw's highlight rect stops at `W-5`
  (list) / `W-1`.

## Numbers — 50 draws per trial, 3 trials, mean ms/draw, GC off, two runs

`cpu` = `time.process_time`, `wall` = `time.perf_counter`. Keyed scenarios press one key and
draw (that key press *is* the draw); the rain mask is off during a key burst (`RAIN_GAP` 0.2 s)
exactly as in the app, the un-keyed scenarios draw with the mask on.

| scenario | run | base cpu | base wall | cache cpu | cache wall | wall × | hit rate |
|---|---|---|---|---|---|---|---|
| Feed full frame (`a.draw`) | 1 | 1.56 | 1.57 | 0.83 | 0.93 | **1.69x** | 100 % |
| | 2 | 1.67 | 1.55 | 1.04 | 0.99 | **1.57x** | 100 % |
| Feed body only | 1 | 1.56 | 1.60 | 0.94 | 0.95 | **1.69x** | 100 % |
| | 2 | 1.56 | 1.56 | 0.94 | 0.92 | **1.69x** | 100 % |
| Feed selection move (one key, down/up) | 1 | 1.56 | 1.58 | 0.62 | 0.63 | **2.50x** | 100 % |
| | 2 | 1.67 | 1.76 | 0.62 | 0.58 | **3.03x** | 100 % |
| Feed page scroll (right/left ×7) | 1 | 2.92 | 2.93 | 1.46 | 1.50 | **1.95x** | 97 % |
| | 2 | 2.40 | 2.61 | 1.35 | 1.43 | **1.82x** | 97 % |
| Entry full frame | 1 | 2.71 | 2.68 | 0.94 | 1.15 | **2.33x** | 100 % |
| | 2 | 2.60 | 2.56 | 1.15 | 1.16 | **2.21x** | 100 % |
| Entry body only | 1 | 2.60 | 2.57 | 1.25 | 1.11 | **2.31x** | 100 % |
| | 2 | 2.50 | 2.56 | 1.04 | 1.11 | **2.30x** | 100 % |
| Entry mark move (n/p, one key) | 1 | 2.71 | 2.87 | 1.25 | 1.26 | **2.28x** | 100 % |
| | 2 | 3.02 | 2.95 | 1.25 | 1.25 | **2.36x** | 100 % |
| Entry page scroll (right/left ×6) | 1 | 3.12 | 3.14 | 1.35 | 1.36 | **2.31x** | 100 % |
| | 2 | 3.33 | 3.17 | 1.35 | 1.30 | **2.43x** | 100 % |

Hit rate: tiles already built ÷ tiles needed. Static frames 100 %; a page scroll first revealing
rows it has never shown sits at 97 % (8 misses over 150 presses, i.e. the new rows it must
render anyway), 100 % once those rows are known.

**Cold first draw** (glyph cache + tiles empty — start, or a theme/size change):
Feed 7.0 → **8.1 ms** (tile builds cost ~1 ms more once), Entry 5.4 → **5.1 ms** (about even).

**Memory**: 2.8 MB of tiles after the runs above (6 feed + 9 entry tiles). Worst case with a
fully-scrolled Feed + Entry ≈ 15 MB (feed row 963×82×4 B ≈ 0.32 MB, entry line 962×26×4 B ≈ 0.10 MB).

## Why it wins: pixel count vs call count

Steady-state body draw, counted (`bench.py` wraps the `FastDraw` methods):

| page | current | cached |
|---|---|---|
| Feed | 21 `text` + 7 other calls, **314 829 px** | 0 text + 6 blits, **473 796 px** (+51 %) |
| Entry | 22 `text` + 5 other calls, **465 365 px** | 0 text + 4 other + 22 blits, **559 423 px** (+20 %) |

The cached path touches **more** pixels — a tile pastes the whole row (background included)
where the current draw only touches glyph bounding boxes — but it still wins, because:

* `Image.paste` is a memcpy-grade C loop (~0.4 ns/px at this size), while `draw_bitmap` +
  the masked `mask.paste` behind every `d.text` are per-pixel blend/mask loops several times
  slower per pixel;
* 21–28 Python calls per frame (each: LRU lookup, `move_to_end`, rounding, `_hit` tuple
  building, `_mval`) collapse into 6–22 dict lookups + pastes — about 0.6 ms/frame saved
  even where the pixel count goes up.

So the win is *call count and per-pixel cost*, not pixel count. It gets bigger the more lines
are on screen (Entry 2.3x > Feed 1.7x), and it would shrink if rows were mostly short strings
(narrow glyph boxes) — the pixel overhead of a full-width tile then dominates. At 1280x720
list rows are two full-width wrapped lines, so the trade is favourable.

## Correctness check (part of `bench.py`)

Baseline and patched frames + rain masks are byte-compared for: Feed sel=0, Feed sel=1 (the
highlight), Entry scroll=0 (marked header, picture row), Entry scroll=600 (partially visible
rows), Feed under the Light theme (invalidation). **All 5 SAME** in every run. The two
mismatches found on the way (mask line at the clip edge; SEL painted past `W-5`) are fixed and
documented in `rowcache.py`.

## Patch sketch (the win is ≥ 1.5x, so here it is)

```python
# rowcache.py — the whole idea, condensed (full version beside this file)
def list_draw(self, d):
    # ... identical preamble: load, empty, rh, n, per-size top ...
    for k, it in enumerate(self.items[top:top + n]):
        y, sel = TOP + k * rh, top + k == self.sel
        row = self.rowof(it)
        tile = _tile(self, (row, sel), lambda: _list_tile(row, rh, sel))   # miss: build once
        img, msk = tile
        d._image.paste(img, (0, y))                    # the frame half
        d._hit(("rc", y, sel, row), (0, y, W, y + rh)) # damage box = the row
        if d.mask is not None:                         # the rain half, clipped like FastDraw
            ... d.mask.paste(255, (x0, y0), msk.crop(...))

def _list_tile(row, rh, sel):                 # built with FastDraw itself -> identical pixels
    img = Image.new("RGB", (W + 1, rh), BG)   # W+1: the separator line ends at x=W
    msk = Image.new("L",   (W + 1, rh), 0)
    td = cs.FastDraw(img, mask=msk)
    if sel: td.rectangle((0, 0, W - 1, rh - 2), fill=SEL)
    td.text((5, 1), h[:COLS - len(r) - 1], font=FB, fill=CODE)
    td.text((W - 5 - td.textlength(r, font=F), 1), r, font=F, fill=DIM)
    td.text((5, 1 + LH), a[:COLS], font=F, fill=FG)
    td.text((5, 1 + 2 * LH), b[:COLS], font=F, fill=DIM)
    td.line((0, rh - 1, W, rh - 1), fill=LINE)
    return img, msk

_tile() keys every tile with cs.look() + (id(F), id(FB)) first, so a theme/size/width/text-size
change drops the whole dict on the next draw; the row's own strings are the rest of the key, so
changed row data just misses. CAP = 400 tiles per page.
```

`cs.Entry.draw` is the same idea per text/header line (`_text_tile`, `_head_tile`), with the
mark's `SEL` bar as a per-row flag in the key; image rows and spacer lines stay as they are.

## Caveats

* Measured on this Windows PC with Pillow 13.0.0 — absolute times differ on the Cardputer
  Zero, but the call/pixel trade is the same shape; the panel path (320x170, `clip=None`) is
  implemented but not benchmarked here.
* Ops recorded per row are now row-sized instead of glyph-sized: `damage()` boxes on a content
  change become one row instead of one text line (the `SEL` bar already spanned a row, so a
  selection move is unchanged).
* The first frame after a theme/size change costs ~1 ms more on a Feed (tiles rebuild) — a
  one-off.
* The app was edited repeatedly during this session; everything above is against the snapshot
  whose shas the bench prints (verified equal to the live files after the final run).
