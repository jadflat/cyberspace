# Cyberspace at 60 fps — design

**Goal:** every key frame under 16.7 ms on the Cardputer Zero, for both screens.

> **Verified 2026-12-03 (device):** `Image.frombuffer(bytearray/memoryview)` and
> `Image.fromarray(numpy)` all copy on this Pillow build — drawing into the PIL
> image never reaches the source buffer. But **`Image.getim()` is a real
> pointer**: it returns a capsule to Pillow's `Imaging` struct, whose `image`
> field is the live `char *rows[ysize]` array. `display.rows_of()` reads that
> (layout pinned for Pillow 11 on the device and 13 on the PC, with a per-image
> check and a `tobytes` fallback), and `cz_pack4_bgrx` / `cz_pack4_565` pack
> straight from those rows. On the device a 347k-px key-frame send is now
> ~5.6 ms and a 1280x720 `tobytes` is no longer on the path (it was ~10 ms).
> So a full-res scroll send *can* be cheap; Option C is no longer forced by the
> send, only by draw/pack if that remains over budget.
**Measured baseline** (device, HANDOVER/STATUS, before the row-string cache and the
key-burst mask skip landed):

| Case | Panel 320x170 | HDMI 1280x720 |
|---|---|---|
| typing (Compose key) | ~9 ms | **19–21 ms** |
| entry scroll | ~12 ms | **58 ms** |
| list scroll | ~22 ms | **112 ms** |

Phase split from the profiler (STATUS.md): feed/entry `app.draw()` is **37–50 ms**,
of which ~14–18 ms was the feed row rebuild (now cached per item), **~19–29 ms glyph
blits**, **~9–11 ms rain-mask paste**. The rest of a scroll frame is the send: a
full-body native send costs **~27 ms Python `tobytes` + ~14 ms `crop`s**, plus the
C compose and the mmap write. `perf.py` (the existing device harness; its PC
cProfile twin is `prof.py`) reports exactly these phases: `draw`, `frame` (wet
send), `full`, `key`, `dry`, `rainstep`, `to565` per page per size.

Two structural facts drive the whole design:

1. **Draw is per-call, not per-pixel.** PIL glyph blits are tight-bbox C loops;
   the measured 19–29 ms is mostly ~90 Python/PIL calls per frame
   (4 text calls + mask pastes per list row, ~22 lines in an entry).
2. **A scroll's damage box is the whole body.** Every row's `y` changes, so
   `App.damage()` legitimately returns the full body. Sending it costs
   crop+tobytes ×3 buffers ≈ 41 ms before the C composer even runs. No amount
   of draw optimisation fixes a scroll frame unless the send becomes cheap.

So the budget has to be won in three places: **draw** (row/text caching or
fewer calls), **send** (stop cropping/tobytes-ing PIL buffers in Python), and
**overlap** (run the send beside the next draw, as ZeroJ does).

---

## 1. What ZeroJ does for speed, and what maps to Cyberspace

ZeroJ (`dj/v132/czdj.py` + `dj/v044-staged`/`v140/czhdmi.c`) renders at 320x170
and presents to HDMI like this:

| ZeroJ mechanism | Where | Cyberspace counterpart today | Gap |
|---|---|---|---|
| **Low-res base**: everything is drawn at 320x170; that is also the panel frame | `FastDraw` over the panel image | body/chrome drawn at full 1280x720 into `self.img`, then `frame.paste` | Cyberspace has no low-res stage (Option C) |
| **Full-res text overlays**: `FastDraw.text` defers to `himasks[(text, id(font))]` — a cached full-res L mask with its address — and appends an overlay row; `ovc[(what,where)]` makes a repeat text one dict hit; `_bake` pastes at low res when a shape covers waiting text | `czdj.py:248–460` | `FastDraw.text` blits the cached glyph mask into the frame **and** pastes it into the rain mask, every frame | text costs 2 PIL passes + 1 Python call each (Options B/C) |
| **Dirty boxes/cells**: `draw_mix_dirty` keys named boxes; only changed boxes redraw, producing `DirtyFrame(fr, base, ov, rects)` | `czdj.py:463, 10060–10242` | `App.damage()` diffs the op sets and returns one box — already finer than a full frame | good enough; a cell grid is not needed while the box is honest |
| **C present**: `hd_frame`/`hd_frame_r` diff 8x8 cells, `hd_blit` nearest-scales dirty cells, `hd_over` alpha-blends overlays inside dirty cells only, `hd_present` copies the composed shadow to the fb (no flicker); the whole thing runs on a worker thread (`ctypes` drops the GIL) and `sync()` waits | `czhdmi.c:21–194, 221–289, 553–570`, `NativeOut` `czdj.py:3858–4000` | `cz_compose_bgrx/565` blends `part`+`rainbg`+`mask` into the fb — but Python feeds it **cropped copies** (`part.tobytes()`, `rainbg.crop().tobytes()`, `mask.crop().tobytes()`) | no upscale stage, no worker thread, no zero-copy buffers |
| **0.3.75 czmix helpers**: `cmix_box(dst, src, W, x0,y0,x1,y1, rows, n)` copies a dirty box then blends packed overlay rows (`cmix_ov {kind,x,y,w,h,r,g,b,p}`, 32 bytes); `_box_rows` packs them once and caches by overlay id (`_LOW`); `_ptr` caches `ctypes.data` because *"making the ctypes object costs more than the C call"*; `cmix_wave_x`/`cmix_ovx` move whole drawings to C | `dj/v140/czmix.c:400–442`, `czdj.py:472–542` | `FastDraw` records `(key, box)` ops only; the actual pixels are drawn by PIL at call time | this packed-rows pattern is the template for Option B |

The mapping in one sentence: **Cyberspace already has ZeroJ's dirty-box
bookkeeping and its C compositor; it is missing the low-res base + deferred
full-res text overlays, and it feeds the compositor through Python copies
instead of shared buffers.**

---

## 2. Option A — row/image cache for List and Entry at 1280x720

A prototype already exists: `perf/rowcache/rowcache.py` (bench-only, the app
never imports it). It patches `cs.List.draw` / `cs.Entry.draw` to render each
row **once** into an RGB tile plus a matching L mask tile, then blit those.

### What to cache

- **List row** (`rh = 3*LH+4`, 962x82 at Normal): separator line, SEL bar when
  selected, the four strings — exactly what `List.draw` draws today.
- **Entry row** (`cs.W x r[1]`): one text tile, or a head tile (with/without
  the `mark` highlight), or the line/scrollbar as today. Pictures stay direct
  pastes (they already are one blit).
- Keep the pair **(RGB tile, L mask tile)** together: one `d._hit` records the
  damage box, one mask paste feeds the rain — the tile carries its own mask so
  the per-glyph mask pass disappears with the glyph pass.

### Keys and invalidation

```python
def _stamp():                      # starts every tile key
    return cs.look() + (id(cs.F), id(cs.FB))   # (W, H, COLS, LH, theme) + fonts
# List:  key = (row4strings, sel)      # the strings ARE the key (rowof() already caches them)
# Entry: key = ("t", h, text, colour, bold) / ("h", h, text, mark_on)
# restyle()/theme/size change -> stamp misses -> fresh dict (as rowcache.py does)
# CAP must be a BYTE budget, not a count — see risks
```

### Expected draw time (arithmetic from the measured split)

- Feed (6 rows x 4 texts = 24 text ops): the row part of the measured
  **19–29 ms glyph + 9–11 ms mask** is replaced by 6 dict hits + 6 RGB pastes
  (962x82 = 79k px ≈ 0.1–0.3 ms memcpy each) + 6 mask pastes (79k px blend ≈
  0.2–0.4 ms each) ≈ **2–4 ms**. Chrome (head/side/foot) is already
  signature-cached. Remaining fixed cost: body BG fill (550k px ≈ 1–2 ms),
  `frame.paste(img)` (≈ 1–2 ms), ops/damage union (<1 ms) →
  **feed draw ≈ 10–16 ms** (from 37–50).
- Entry (~22 visible lines): tiles halve the call count (22 texts → 22 tile
  pastes) but each tile is *wider* than a glyph bbox, so pixel work rises.
  Expect only **40–50 → ~30–40 ms** from row tiles alone. Entry needs the
  second technique below to actually land.
- **Shift-and-patch scrolling** (Entry, and List if tiles disappoint): a scroll
  by Δ is a content shift — `body.paste(body.crop(shifted_box), dest)` for the
  frame **and** the mask (≈ 6–8 ms for 1.65 MB crop+paste, measured crops are
  ~4–5 ms per 1.65 MB buffer), then redraw only the 1–2 newly revealed rows
  (≈ 1 ms). Entry scroll draw ≈ **15–20 ms**.
- Panel: same code path, 1/16 the pixels — list 22 ms → expected **<14 ms**.

**What Option A does not fix:** the send. A scroll still dirties the whole
body; `key` after A is roughly `draw + full-body send ≈ 13 + 55 ≈ 65+ ms` for
the list until Step 3 below lands. Typing (19–21) barely moves — Compose has
2–3 lines; its cost is the fixed per-frame work.

**Files:** `cs.py` (`List.draw`, `Entry.draw`, small `_tile` helpers;
`rowof()` already exists), adopting `perf/rowcache/rowcache.py`.
**Risks:** tile memory (below), `List.fill` has per-row side effects —
rowcache.py already falls back to the plain draw for `fill` lists; tiles are
full body width so sparse rows do more pixel work than glyph blits (the
prototype's own README warning — measure, don't assume).
**Measure:** `perf.py` `draw` for feed/entry/panel, and `key` to confirm no
regression; `test.py` PNGs must be unchanged (tiles are bit-identical by
construction — the prototype builds them with `FastDraw` itself).

---

## 3. Option B — direct C text/mask blit or a C row compositor

Model: czmix's `cmix_box` packed rows. Extend `native/czfast.c`:

```c
typedef struct { int32_t kind, x, y, w, h, r, g, b; uint64_t p; } cz_op;  /* 32 B, cmix_ov layout */
/* One box: dst[y0:y1][x0:x1] (and msk, same box) = the ops applied in order.
   kind 1: p = w*h L mask, colour r,g,b   (text glyph run, line, rect outline)
   kind 2: solid rect fill r,g,b
   kind 3: p = w*h*4 RGBA patch           (pictures)
   kind 4: p = cz_pair { const uint8_t *rgb, const uint8_t *mask }  (Option A row tile) */
void cz_ops(uint8_t *dst, int32_t dst_stride, uint8_t *msk, int32_t msk_stride,
            int32_t x0, int32_t y0, int32_t x1, int32_t y1, const cz_op *ops, int32_t n);
```

Python side: `FastDraw` gains a packed mode — `text`/`rectangle`/`line`
append `struct.Struct("=8iQ")` rows (as `czdj.py:_box_rows` does) instead of
calling PIL; `App.draw` / `App.part` flush each part box with **one** `cz_ops`
call. `msk == NULL` during a key burst (`mask_off`) skips the mask half.
Glyph masks and row tiles are converted to `bytes` **once** at cache time
(`mask.tobytes()`), so their pointers are stable and no per-frame copy exists.

### What PIL work disappears

- every per-text `bitmap()` + separate `mask.paste()` — the measured
  **19–29 ms glyph + 9–11 ms mask** become one C pass over the same pixels
  (blend ≈ 0.3–0.8 ms for feed's ~150–250k glyph px, frame+mask in one loop);
- the body BG `rectangle`, the lines/rects, and the `frame.paste(img)` (C
  writes straight into the frame at `off`, the paste is not needed);
- ~90 Python calls/frame → ~5 (one per part box).

### Expected

Feed/entry **draw ≈ 8–15 ms**; compose/typing draw ≈ 6–10 ms (its fixed
costs shrink too: no PIL text, no body paste). Chrome in `more.py` pages keeps
a PIL fallback (menus are cheap and few), so the blast radius is `cs.FastDraw`
plus `ui.App.part`.

**Files:** `native/czfast.c` (+ `build.sh`, Zig cross-build), `cs.py`
(`FastDraw`, `App.draw`), `display.py` only if the flush moves into `show`.
**Risks:** draw order must be preserved (selection bars over text — execute
ops in append order, no `_bake` needed if order holds); unrepresentable ops
(diagonals, `rounded_rectangle` in `more.py`) must fall back per-op; the C
library must be rebuilt on device / re-Zigged for aarch64.
**Measure:** `perf.py` `draw` per page; then `key`. Verify
incremental == full: after N keys force `scr.old = None` and diff the pixels
(ZeroJ's `tframe` pattern) — add to `test.py`.

---

## 4. Option C — render at 640x360 (or 320x170), upscale in C, full-res text overlays

The full ZeroJ pipeline: draw the **base** (backgrounds, separators, selection
bars, scrollbar, pictures) at half resolution; keep **text as full-res
overlays**; let C nearest-upscale the base, blend the overlays, and compose the
rain, per dirty box.

```c
/* base: bh x bw x 3 at scale s; overlays: full-res rows as in hd_over (ch=1 mask+rgb, ch=4 RGBA).
   rain/rainmask: full-res layers behind the content (the rain never scales).
   Writes dst[box] directly, one call per show(). */
void cz_frame(const uint8_t *base, int bw, int bh, int s,
              int no, const int32_t *oi, const uint8_t *const *op,   /* text + picture overlays */
              const uint8_t *rain,  int rain_stride,                 /* full-res rainbg */
              const uint8_t *wet,   int wet_stride,                  /* full-res rain mask */
              uint8_t *dst, int dst_stride, int x, int y, int w, int h);   /* BGRX or 565 */
```

Python side (`cs.FastDraw`, HDMI/`BIG` only — the panel stays 320x170
full-res):

- `text()` → full-res mask cache `(text, id(font), fill) -> (bytes, w, h)`
  (ZeroJ's `himasks`, byte-capped), overlay row appended; **no PIL blit at all**;
- `rectangle`/`line`/fills → routed to the base at `(x>>1, y>>1)` (layout
  stays at full-res coordinates; only pixels are halved — `S()` already rounds
  most chrome to even numbers);
- pictures → full-res kind-3 overlays (never upscaled);
- `App.draw` returns the base + overlay list; `display.Screen.show` passes
  pointers instead of `tobytes()` (Step 3's zero-copy gate, shared by all
  options).

### Expected numbers (arithmetic)

- **draw:** base pixel work ÷4 (BG fill 550k→138k px ≈ 0.3–0.8 ms,
  `frame.paste` ≈ 0.3 ms); text = dict hit + append ≈ 0.02–0.05 ms × ~30
  ≈ 1–2 ms; ops/damage ≈ 1 ms → **draw ≈ 4–10 ms**.
- **upscale:** analog is ZeroJ's `hd_frame` ≈ 3 ms for a full 320x170→1080p
  frame (2.07M out px) on this Pi; a full-body 720p box is 550k out px →
  **≈ 0.8–1.5 ms**.
- **overlay blend:** feed's ~150–250k glyph px ≈ **0.3–0.8 ms**.
- **rain compose + send:** reads rainbg 1.65 MB + wet 0.55 MB, writes 2.2 MB
  BGRX ≈ 4.4 MB traffic + branchy blend → **≈ 3–6 ms** (vs ~55 ms today's
  crop+tobytes send). With Step 3's shared buffers there is no Python copy at
  all; without them, add one 413 KB base `tobytes` (÷4 of today's 1.65 MB
  ≈ 2–3 ms).
- **key frame ≈ draw + send ≈ 8–16 ms**, and below 16.7 with the Step 4
  worker-thread overlap.

### Visual trade-offs

- Base is nearest-upscaled **2x**: separators, SEL bars, scrollbar and box
  outlines sit on a 2-pixel grid — axis-aligned UI barely shows it; the theme
  backgrounds are flat, so fills are pixel-identical.
- **Text stays sharp** (full-res masks) — this is the point of the design and
  why 640x360 beats 320x170: at 4x the bars/steps visibly chunk, at 2x they
  read as slightly thicker lines.
- Pictures must stay full-res overlays or they become blocky (ZeroJ keeps
  sprites as overlays for the same reason).
- Rain is unchanged (full-res, composed after the upscale).
- `test.py` PNGs will change on the base — visual review, not bit-identical
  regression, for HDMI only.

**Files:** `cs.py` (`FastDraw` split, `ui` sizes unchanged), `ui.py`
(`App.draw`/`part` return base+overlays), `display.py` (`Screen.show` →
`cz_frame`), `native/czfast.c`.
**Risks:** two coordinate grids (biggest refactor of the three); `d.clip`/`off`
machinery must split; memory for overlay mask bytes (cap ~4 MB, as ZeroJ's
6 MB `himasks` cap); `more.py` pages need the same routing or a PIL fallback.
**Measure:** `perf.py` `draw`, `frame`, `key`, plus a visual pass over the
59 `test.py` frames at each text size.

---

## 5. The send fix (needed by every option)

Independent of A/B/C: **stop making three cropped copies per frame.**

```c
/* czfast.c — same per-pixel code, but the three pointers are the FULL buffers;
   C applies y*stride + x*3 itself. */
void cz_compose_bgrx(uint8_t *dst, size_t dst_stride, size_t x, size_t y, size_t w, size_t h,
                     const uint8_t *frame, size_t frame_stride,
                     const uint8_t *bg,    size_t bg_stride,
                     const uint8_t *mask,  size_t mask_stride);
```

Python must hand over raw pointers to the full frame / rainbg / mask. Gate:

```python
buf = bytearray(w * h * 3)
im = Image.frombuffer("RGB", (w, h), buf, "raw", "RGB", 0, 1)
ImageDraw.Draw(im).rectangle((0, 0, 9, 9), fill=(1, 2, 3))
assert bytes(buf[:3]) == bytes((1, 2, 3))     # write-through: zero-copy send is possible
```

- **Gate passes:** frame, mask and rainbg become `frombuffer` views of
  bytearrays (keep the buffers alive); `show()` passes pointers; the
  full-body send drops from ~55–67 ms to the C compose alone (**~4–8 ms**).
  The key-burst path (`rain_ok=False`, which skips `fast()` and goes through
  `out.put`) must switch to the existing **`cz_pack_bgrx`** with the full-frame
  pointer + box — it was written for exactly this packing.
- **Gate fails:** fall back to **one** `im.tobytes()` per frame (the measured
  27 ms covered ~3.9 MB across three buffers, so ~10 ms for a 1.65 MB frame)
  and `tobytes` rainbg/mask only when they actually changed (rainbg: on
  `step()`; mask: on non-burst frames). Burst send ≈ 10–14 ms — still a large
  win, just not free.

**Files:** `native/czfast.c`, `display.py` (`Screen.fast`, `Screen.step`,
`Screen.mixed`), possibly `ui.py` (buffer creation in `App.resize`).
**Risks:** Pillow may copy in `frombuffer` (hence the gate); `Screen.step`'s
per-column boxes use the same call and benefit identically; the pure-PIL
fallback path must keep working when `libczfast.so` is absent.
**Measure:** `perf.py` `frame` and `key` for feed (the full-body case) and
`rainstep` (must stay well under 16.7 ms — it runs at 5 fps between keys).

---

## 6. Recommended order

| Step | What | Expected key frame (HDMI list / entry / typing) | Measure |
|---|---|---|---|
| 0 | Re-baseline with `perf.py` after the landed row-string cache + burst mask skip | current, split per phase | `perf.py` all pages, both sizes |
| 1 | Cheap fixes: split `restyle()` so the after-burst mask rebuild does **not** clear `rcache`/`layouts`; draw the body straight into `frame` (skip the 550k `frame.paste`) | list ~95 / entry ~50 / typing ~17 | `draw`, `key`, `full` |
| 2 | **Option A** row tiles (+ shift-and-patch for Entry) | list ~65 / entry ~35 / typing ~17 (send still dominates) | `draw` per page; panel list |
| 3 | **Zero-copy send** (gate → `cz_compose_*` full-buffer) | list ~20 / entry ~14 / typing ~12 | `frame`, `key`, `rainstep` |
| 4 | Worker-thread compose (ZeroJ `NativeOut` pattern: `_post` + `sync`, ctypes drops the GIL during the C call) | send hidden behind draw → **list ~13 / entry ~12 / typing ~10** | `key` |
| 5 | Only if still over: **Option B** (packed C ops) for remaining draw, or **Option C** if the profiler shows fixed pixel work (fills/pastes) dominating instead of calls | < 16.7 everywhere | `draw`, then full `perf.py` |

Why this order: Step 3 is the only change that attacks the largest measured
number (the ~55 ms full-body send) and it is a prerequisite for every option's
projected numbers; Step 2 is pure Python with an existing prototype and no
build step; Step 4 is ~30 lines and turns `draw + send` into `max(draw, send)`;
Options B/C are the most invasive and are only justified if steps 1–4 leave a
measurable gap.

Concrete interfaces per step:

- **Step 1:** `cs.App.restyle()` gains a `masks_only=True` mode (clear
  `st["sigs"]` parts only — the body redraws every frame anyway and row tiles
  carry their own masks); `ui.App.draw` draws with `Draw(self.frame)` and
  `d.clip = (x0, y0, x0+cs.W, y0+cs.H)` (both already exist), dropping
  `self.img` + `self.frame.paste` for `BIG`. **Catch:** `Entry.draw` pastes
  pictures into `app.img` at body coordinates (`self.app.img.paste(r[3], (5, y))`)
  — that paste must move to `frame` at `(x0+5, y0+y)`, or `app.img` stays as a
  body-sized buffer that is blitted only when the body has pictures.
- **Step 2:** adopt `perf/rowcache/rowcache.py` (`_tile`, `_blit`,
  `_stamp`, `patch()`), replace `CAP = 400` with a byte budget
  (`sum(t[0].width * t[0].height * 4 for ...) > 8 << 20` → clear): 400 list
  tiles at 962x82 are ~126 MB — the count cap is a memory bug at HDMI size;
  a whole feed page is ~6 MB, an entry's visible window ~3 MB.
- **Step 3:** signature above; `Screen.fast`/`step` pass `ctypes.addressof`
  of the three shared buffers + box coords.
- **Step 4:** `display.Screen` gains `post(fn, args, keep)` / `sync()` with a
  `threading.Condition`, copied from `NativeOut._work` (`czdj.py:3887–3913`);
  `show()` posts the compose and returns; the next frame `sync()`s first.
  Keep `HDINLINE`-style inline mode for `test.py`.
- **Step 5:** Option B/C as specified in sections 3/4.

Regression safety at every step: PC `test.py` must stay `ok hd 114` /
`ok panel 114`; add an *incremental == full* check (after a burst of keys,
force `scr.old = None`, full send, pixel-diff against the incremental
result); visual-check `perf.py`'s `full` frame after each step (it is the
post-burst rebuild the user actually sees during a typing pause).

Known residual: the after-burst frame (`restyle` + `scr.old = None` full
wet send) is not a key frame but is user-visible; after Steps 1+3 it should
land around 20–25 ms — one mild hitch when a typing pause ends. If that
matters, rebuild the mask without discarding `scr.old`'s validity (mask-only
recompose) as a follow-up.

**Device note:** the device is owned by another session (STATUS.md) — run
`perf.py` only when it is handed back, and deploy nothing until the user
confirms it is free. Steps 1–2 are PC-verifiable with `test.py` and
`prof.py`; Steps 3–5 need the device for real numbers.
