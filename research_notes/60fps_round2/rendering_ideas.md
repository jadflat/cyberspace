# Round-2 rendering ideas: page turn and panel draw (read-only research)

Date 2026-12-04. No app files edited, no device touched. Sources are the files under `../../` plus the
links at the end. Everything marked **EST** is an extrapolation/arithmetic estimate, not a device
measurement; numbers stated as "measured" come from `../../STATUS.md` §60 fps work, `../../60FPS.md`,
or the brief supplied with this task.

**Tree caveat:** the working tree changed while this research was running (other sessions are
writing). As read now, scroll-copy has already landed: `tiles.py:_scroll_shift` shifts the body
image, sets `p.scrolled=(dy, strip)`, `display.Screen.scroll` calls `cz_shift_buf` on the HDMI mmap,
`ui.App.draw` forces the strip box and `ui.show` calls `scr.scroll` for the big screen only
(`../../tiles.py:130-219`, `../../display.py:27-30,354-366`, `../../ui.py:160-189,219-225,424-440`,
`../../native/czfast.c:76-91`, `../../test.py:462-475`). Ideas below are **beyond** that.

## 0. Do this first: the page-turn phase budget does not add up

Given: page turn **21.6 ms**; body shift ~2, 2 row repaints ~1, frame strip copy ~0.3, output row
shift ~1, strip send ~1.6, panel draw 5-7, setup ~0.7 → **11.6-13.6 ms accounted, 8-10 ms missing**.

Two concrete hypotheses, each worth several ms and each testable without changing app code:

- **A full-frame send on one screen.** `Screen.show` falls back to the whole frame when `box is None`
  (`../../display.py:438-456`). `app.damage()` returns `None` when `st["ops"]` is unset
  (`../../ui.py:226-227`), e.g. after a `restyle()`/`resize()`/screen hot-plug. A full 1280x720
  `cz_pack4_bgrx` is ~15 ms by the device anchor (347k px → 5.6 ms, `../../60FPS.md` header),
  i.e. ~13 ms *above* the 1.6 ms strip send — this alone explains the gap. `perf/compose` already
  found this exact failure mode in the harness (`../../perf/compose/README.md` §Where the ~10 ms).
  **Test:** log `(box, pixels)` from `Screen.show` for both screens on a page turn; expect ~158k px
  HDMI strip + ~54k px panel. If it shows 921600 px, fix damage bookkeeping first.
- **An incoming-row tile miss.** prefetch builds only **one** next row (`tiles.py:299-314`); any
  row never seen (a 9-row page jump, a new theme/size stamp, a fetch finishing) costs a ~7.9 ms
  `_compose`/tile build. **Test:** count `_tile` misses per page turn; one miss ≈ the whole gap.

Everything below assumes these are fixed; otherwise their payoff is masked.

## Ranked shortlist (new ideas only)

| # | Idea | Expected saving on a page turn / panel | Risk / effort | Payoff condition |
|---|---|---|---|---|
| 1 | O(1) row-pointer rotation of the body image (`cz_rotate4` on `rows_of(img)`) | **~2 ms HDMI + ~0.3-0.5 ms panel** (removes the 2 ms image shift) **EST** | med / low (private Pillow layout, already pinned) | every scroll step |
| 2 | Diagnose-and-fix full-frame send / tile miss (§0) | up to **8-13 ms** / 0 | low / low | if either hypothesis fires |
| 3 | Worker-thread overlap of C send with draw | **1-4 ms** (hide 2.9 ms C path behind 5-7 ms panel draw) **EST** | med / low (~30-60 lines) | every frame |
| 4 | C glyph blit / baked strips (§1) | **~6 ms per tile miss**; **2-5 ms panel draw** **EST** | med-high / med-high | misses or panel call-bound frames |
| 5 | Framebuffer-as-truth: pack from body rows, drop `self.frame` + `self.old` on the dry path | **~0.5-0.8 ms** **EST** | low-med / low | every frame |
| 6 | Panel chrome signature parts (head/nav/foot) | **~1-2 ms panel** **EST** | low / low | steady frames |
| 7 | Bake row strips in destination format (BGRX/565) at tile-build time | **~1-1.5 ms send** **EST** | high / high | warm page turns after #1 |
| 8 | DRM page flip / double buffer / planes | **0 CPU ms**; possibly 1 ms if a plane does the scroll | high / high | only for tearing |
| 9 | Fused shift+pack; 565 body; tiled rows | 0.1-1 ms, or quality loss | varies / med | last-resort micro-tuning |

---

## 1. Text composition in C: atlas, baked strips, or `cz_ops`

Rain is off in the current app (`ui.run` sets `on = False`, `../../ui.py:459-464`), so `FastDraw.text`'s
mask paste is dead and the wet `cz_compose_*` path is unused. That removes the main complication
that made `60FPS.md` §3/§4 cautious: **there is no second (L-mask) output to keep in sync**.

### 1a. C glyph blit from precomputed masks — best risk/benefit in this group

API (one call for a whole row/line; box + clip passed, no PIL images):

```c
typedef struct { int16_t x, y; uint16_t glyph; } cz_place;   /* 6 B */
/* glyphs[i] = bytes of one 8-bit L mask, gw[i]/gh[i] its size */
void cz_glyphs(uint8_t *dst, size_t dst_stride, size_t dx, size_t dy,
               int32_t x0, int32_t y0, int32_t x1, int32_t y1,
               uint8_t r, uint8_t g, uint8_t b,
               const cz_place *places, size_t n,
               const uint8_t *const *glyphs, const uint16_t *gw, const uint16_t *gh);
```

Precomputed once, not per frame: one `bytes` per `(id(font), char)` from the existing `_GLYPHS`
`Image` (`cs.py:190-204`), kept alive in a Python dict; pen rounding, bearings, word grouping and
the `_RULE` fallback stay in Python (`cs.py:215-279`), so **only the paste loop moves to C**. To avoid
one ctypes arg per glyph, pass a `bytes` of packed `(x,y,index)` rows plus one array of stable glyph
pointers (ZeroJ caches `ctypes.data` because "making the ctypes object costs more than the C call",
`pi_graphics_zeros.md` Q3; `60FPS.md` §1).

Expected: measured `_compose` miss **7.9 ms for 4 lines**, warm 0.3 ms. ~4 lines × 72 cols × ~14×21 px
≈ 85k glyph px; a read-alpha/write-RGB loop at the measured packer throughput (158k px → 1.6 ms,
~100k px/ms) gives **~1-2 ms** → **save ~6 ms per miss (EST)**; 0 on warm frames. Panel: ~32 text
calls/frame at ~0.15-0.2 ms each on this CPU; collapsing them into 2-3 C calls should take 5-7 ms →
**~2-3 ms (EST)**. No memory cost beyond the masks already cached (~1-2 MB of `bytes` per font,
**EST**).

What could be lost:
- **AA exactness:** none if the same 8-bit mask and the same rounding are used. Pillow's
  `paste(mask)` rounds differently from `cz_compose_*`'s `+127` divider; verify against
  `test.py`'s 59 PNGs (bit-exact gate) and fall back per string on mismatch. Box-drawing strings
  already fall back to Pillow (`cs.py:243-254,257-258`) — keep that.
- **Memory:** adds stable `bytes` copies of glyph masks; byte-cap them like `himasks` (ZeroJ 6 MB,
  suggest 4 MB, `pi_graphics_zeros.md` Q3).
- Layout/overhang logic stays in Python, so no shaping fidelity is lost. FreeType itself says a
  glyph cache is mandatory (`text_glyph_terminals.md` Q1, FreeType FAQ).

Risk: med-high (new C API, rebuild `libczfast.so` for aarch64 together with `display.py`).
**Test:** PC `test.py` `ok hd 114` / `ok panel 114` bit-identical; a microbench comparing
`_compose(text)` ms vs `cz_glyphs` ms for the same 4-line row; `native/test_czfast.py` extended with
random masks/colours/clip boxes; device `perf.py draw` for a forced tile miss and for panel.

### 1b. Per-row RGB strips baked in C

Bake each row tile as *opaque* RGB (BG + glyphs, incl. separator/SEL) at cache time with 1a, then
per frame it is just `cz_copy4`/`memcpy` (already how `tiles.py` works, but the bake is C instead of
Pillow). Add an optional BGRX/565-baked copy so the send is a memcpy (see §7). API:
`cz_bake_row(dst, stride, glyphs, places, n, bg, fg...)`; cache key = current `tiles._stamp()`.
Expected: same ~6 ms/miss as 1a, plus ~0.1-0.3 ms/row warm; memory +316 KB per HDMI row tile
(962×82×4) and +another 316 KB if BGRX-baked; the current cap is 10 MB/List stamp — budget 20 MB,
still small against ~352 MB RAM. Loss: theme/font invalidation must be exact (already via `_stamp`),
AA must match. Risk high; test = 59 PNGs + `test.py` scroll-copy equality.

### 1c. `cz_ops` packed-op renderer — biggest structural win, biggest blast radius

32-byte ops (ZeroJ `cmix_ov`, `60FPS.md` §3): `kind, x, y, w, h, r, g, b, ptr`; kind 1 = L mask +
colour, 2 = solid rect, 3 = RGBA patch, 4 = row tile. `FastDraw` appends packed rows instead of
calling PIL; one `cz_ops` call per part box writes straight into `frame` at `off`, no `self.img`
body copy, no `frame.paste`. With rain off, `msk == NULL` — half of the original Option B work is
gone. Expected draw: feed 12.3 ms → **~3-5 ms EST**, panel 5-7 → **~1-2 ms EST**; ~90 Python calls →
~5. Loss: unrepresentable ops (`more.py` diagonals/`rounded_rectangle`, text anchors) need a per-op
PIL fallback; draw order must be append order (selection bars after text). Test: `test.py` both
screens, `incremental == full` pixel diff after a key burst, `more.py` visual pass.

**Verdict:** do 1a first (contained, fixes the expensive miss and the panel call count); only go to
1c if profiling after #1-#6 still shows draw > 8 ms.

## 2. DRM/KMS page flip, double buffering, damage rects, planes

- Current path: one dumb buffer, `mmap`, direct writes, one `SETCRTC`, no vblank (`display.py:193-249`).
- **Can the compositor skip rows the hardware already has? No, not on this path.** Dumb-buffer
  scanout has no damage memory: the HVS re-reads memory every frame, so the CPU write *is* the
  update. `fb_damage_clips` / `DIRTYFB` are driver hints for caching/shadow-buffered drivers
  (panels, fbdev emulation), not a CPU saving for scanout (`pi_graphics_zeros.md` Q1). The panel's
  `panel-mipi-dbid` fbdev already damage-tracks mmap writes in the kernel's deferred-IO worker, so
  app-side damage hints add nothing.
- **Page flip** (2-3 dumb buffers, `PAGE_FLIP` + event, `select()` on the drm fd) is a tear fix. It
  adds an ioctl + vblank wait, needs an EBUSY/third-buffer policy, and does not reduce the bytes
  written. Expected CPU saving **0 ms**; possible latency *increase*. Risk: EBUSY on this board
  unknown, mirror-service DRM-master contention, extra 3.7 MB/buffer. Test: phone high-speed video
  of a scrolling feed for tearing; `perf.py key` must not regress >0.5 ms. Only if tearing is visible.
- **Planes**: a body plane whose `src_y` moves by one row would remove `cz_shift_buf` (~1 ms EST),
  but the text/picture/rain still need a full-res plane, zpos+atomic, and a confirmed full-KMS
  stack; fkms/kms is unverified on the device (`pi_graphics_zeros.md` Q1/Q2 gaps). The panel has no
  usable panning path (fbdev emulation). **Do not** pursue for budget.
- One real sub-idea: **pan the scanout with a virtual-height buffer** (e.g. body scrolled by CRTC
  `src_y`) to replace the 1 ms row memmove. Still needs the new strip written into the back buffer,
  and a modeset/pan ioctl per key; net gain ≤1 ms with high EBUSY risk. Low priority.

Rank: **8/9** — no CPU win, high complexity.

## 3. Framebuffer-as-truth (read-modify-write) instead of a Python frame copy

Two distinct versions:

- **Pillow drawing into mmap: still blocked.** `frombuffer("RGB", …)` copies ("RGB" is not in
  `_MAPMODES`), and mapped images are `readonly=1`; the first draw clones. `im.readonly = 0` works
  but is explicitly unsupported and can corrupt/segfault (`pillow_python_rendering.md` Q5,
  Pillow issues #2973/#6768/#10235, PR #2980 closed). A `"RGBX"` gate retry is the suggested cheap
  experiment, but BGRX byte order means Pillow's R channel would land in the fb's B byte — you'd
  need `frombuffer("RGBX", buf, "raw", "BGRX", 0, 1)` plus a swap, or do all writes in C.
- **C reads the body directly — practical and partly already there.** `cz_pack4_bgrx` takes
  `rows` + `(x,y,w,h)`, so it can pack from `rows_of(self.img)` at body coordinates straight into
  the fb with an output offset, skipping `ui.App.draw`'s `display.block(self.frame, self.img, q)`
  strip copy (0.3 ms). Add a source-offset argument to `fast_pack` (or pass a `rows` pointer from
  `img` and destination `(x0, y0+strip_y)`).
- **Drop `self.old` on the dry path.** `Screen.show` still does `self.old.paste(part, b[:2])` on
  every frame (`display.py` around 452-461), solely for `ImageChops.difference` when `box is None`.
  With rain off and `ui.show` always passing a box (or intentionally treating `None` as full), that
  bookkeeping is dead: remove it and the 2.76 MB `old` image. Saving ~0.1-0.3 ms/frame **EST**,
  plus it makes the whole send a pure-C job (prerequisite for §4 overlap).
- Dropping `self.frame` entirely saves 2.76 MB and the strip copy; but `test.py` compares frames,
  so keep a PC/reference frame path or compose a test-only frame.

Expected: **~0.5-0.8 ms/page turn EST**. Risk low-med (crop/mask edge cases, `test.py` reference).
**Test:** `ok hd 114` / `ok panel 114`; pixel-diff `self.frame` vs a fully-redrawn reference for
the strip; `native/test_czfast.py` pack4 with a source offset. Rank **5**.

## 4. Worker-thread overlap (ctypes releases the GIL)

Concrete design, adapted from ZeroJ `NativeOut` (`pi_graphics_zeros.md` Q3/Q5):

```
jobs = queue of (fn, args, keep_alive)   # one daemon worker, Condition
post(job): enqueue, signal; return immediately
sync():    wait until queue empty and job_done == posted_seq
show():    post([cz_shift_buf(mmap, body, dy), cz_copy4(frame<-img strip) or
                 cz_pack4_bgrx(mmap <- rows_of(img) strip),
                 cz_pack4_565(mmap_panel <- rows_of(img_panel))])
           return                       # main thread draws the NEXT frame
next frame: sync() before mutating img/frame/mmap, then draw
```

Rules: (1) only post **C calls** — `tobytes()`, `crop()`, `paste()`, `ImageChops` hold the GIL and
would serialize; gate on `FAST` + `rows_of`; (2) keep `mmap`, `img`, `frame` and any `bytes` alive in
`keep` until the job is done; (3) one worker, jobs serialized, two screens share it; (4) sync before
`Drm.close`/hot-plug and before any `scr.scroll` on the same buffer; (5) inline mode (`CZ_INLINE`
env) for `test.py` determinism.

Expected: on a page turn the C path is shift 1 + copy 0.3 + send 1.6 ≈ **2.9 ms**; overlapping it
with the panel draw (5-7 ms) or the next frame's draw hides most of it → **~1-4 ms saved EST**
(`60FPS.md` §6 Step 4 projected ~2-4 ms; ZeroJ's 34 → 2.6 ms is its whole pipeline, not transferable
verbatim). Risk med: buffer ownership, two screens, fallback paths; tearing if presented mid-write
(page flip is orthogonal). **Test:** `perf.py key` on/off, inline-mode `test.py`, `incremental ==
full` pixel diff, phone video for tearing. Rank **3**.

## 5. Cheaper panel draw (5-7 ms)

Panel draw is call-bound: `cs.App.draw()` issues ~24 list-row text ops + ~8 chrome ops
(`../../cs.py:1417-1449`), each an LRU hit + `_hit` tuple; warm `_compose` is ~0.3 ms/4-line row,
so ~5-7 ms is ~30 × 0.15-0.2 ms of Python/PIL call overhead on this CPU (EST).

- **(a) Route panel text through §1a** — collapse ~30 `bitmap()` + `_hit` calls into 2-3 C calls.
  **Save ~2-5 ms EST**, highest-impact item here, but shares the §1 risk.
- **(b) Panel chrome parts.** `ui.App.part()` already signature-caches head/side/foot/count for HDMI
  only (`ui.py:132-142,190-215`); `cs.App.draw()` redraws them every frame on the panel
  (`cs.py:1426-1448`). Cache title/version, views bar + unread, hint/toast and separator lines into
  a small RGB image keyed by `(theme, title, stack, view, unread, clock, toast)`. **Save ~1-2 ms EST**
  on steady frames; risk low (invalidation: clock/unread/toast/stack). The report already listed this
  as unmeasured (`reports/Cyberspace 60 fps rendering.md` §6 Step 2).
- **(c) Per-screen dirty rect list instead of one union box.** `App.damage()` unions all changed ops
  into one box (`ui.py:219-235`); on a page turn the panel has no `scr.scroll` call (`ui.show` calls
  it only for `screens.big`), so the panel sends the full 320x170. Emitting the strip box (as HDMI
  does via `st["force"]`) saves ~0.2-0.4 ms of panel pack EST; small.
- **(d) Skip the redundant body BG fill** when row tiles cover the body (`tiles.py:200`, `cs.py:1423`):
  ~48k px ≈ 0.1 ms EST; cosmetic risk if a row is short.
- **(e) Prebake a whole page image** keyed by `(top, sel, size, theme)`: 1 paste instead of 6 tile
  pastes; neutral on a step (the page image must be rebuilt), helps only repeated frames.

**Test for all:** `python test.py /tmp/cztest panel` → `ok panel 114`; `perf.py draw` panel;
clock/unread/toast/size-change screenshots. Rank **(a) 4, (b) 6, (c)/(d) minor**.

## 6. Memory bandwidth / cache-friendly layout

Traffic per page turn (HDMI, EST from the given ms and byte counts): body shift 2.2 MB read + 2.2 MB
write; 2 tile pastes 0.6 MB; frame strip copy 0.6+0.6 MB; output shift 1.9+1.9 MB; strip send
0.63 MB read + 0.63 MB write ≈ **10.7 MB**.

- **(a) O(1) row-pointer rotation — remove the 2.2+2.2 MB body shift.** The `char *rows[h]` array
  returned by `display.rows_of()` is Pillow's live row table. A C helper
  `cz_rotate4(void **rows, int h, int dy)` that rotates (not copies) entries scrolls the image with
  zero pixel traffic. For `dy>0` swap `rows[i]` and `rows[i+dy]` over the body range; for `dy<0`
  walk the other way. `_scroll_shift` becomes one ctypes call instead of `img.paste(img, …)`;
  `test.py`'s scroll-copy equality test is the gate. Caveats: only rotate while no other op holds
  row pointers (all calls are synchronous); rotate back or track a logical offset before a full
  redraw/themes/size change; the L mask would need the same rotation if rain were re-enabled (it is
  off); must keep the `Imaging` struct's row array address unchanged (we only swap entries). Risk is
  the same private-struct class already accepted by `rows_of()` (`display.py:30-136`), but it is a
  new class of mutation, so gate it with a byte-equality probe. **Save ~2 ms HDMI + ~0.3-0.5 ms
  panel EST. Rank 1.**
- **(b) Pack straight from body rows** (§3): removes the 0.6+0.6 MB strip copy, ~0.3 ms.
- **(c) Fuse `cz_shift_buf` + strip pack** into one call: same traffic, fewer ctypes round trips and
  better locality; ~0.1-0.2 ms EST. Low value.
- **(d) Bake BGRX row strips at tile time** (§1b): the send becomes a straight memcpy of 0.63 MB
  instead of a read-convert-write; **~1-1.5 ms EST**, memory +316 KB/tile. Needs §1a/1b.
- **(e) RGB565 body**: halves body shift traffic (2.2→1.1 MB) and strip read (0.63→0.32 MB), but
  Pillow has no writable 565 image mode and HDMI would lose 8-bit colour fidelity — **not
  recommended**; only revisit if text rendering has fully moved to C (§1c). Save ~0.5-1 ms EST,
  quality loss certain.
- **(f) Tiled/interleaved rows**: no gain — `memmove` per row is already sequential and cache-friendly;
  the strip and shift boxes are full-width, so tiling cannot reduce bytes.

Rank **(a) 1, (b) 5, (d) 7, (c) 9, (e) reject**.

## 7. Smaller ideas not in the six

- **Prefetch N rows, not 1** (`tiles.py:299-314`): if a "page turn" is really a 9-row page jump
  (List left/right), only one new tile can be cached; each miss costs ~7.9 ms. Build the next `n`
  rows one per idle tick (>50 ms idle already used for prefetch, `ui.py:473-481`) and a page turn
  becomes shift + 9 tile pastes with no FreeType/compose. **Save up to ~7 ms × (misses) EST**, risk
  low (memory already byte-capped). First check whether the measured 21.6 ms turn contains a miss.
- **RLE/span glyph masks**: most glyph rows are 0 or 255 alpha; store opaque spans as `(x,len)` and
  `memcpy` a constant colour, blend only edge spans. EST 1.5-2× on §1a's blit loop, tiny memory,
  extra build cost at glyph-cache time. Same test as §1a.
- **Pillow upgrade on device**: upstream measured `getmask2` ~7× faster in 13.0 vs 9.2
  (`pillow_python_rendering.md` Q1, Pillow issue #6618); device is 11.1.0. Helps only the *first*
  glyph raster, not the cached paste path, and changes `getim()` struct offsets (already pinned for
  12+ in `display.py:33`) and possibly PNGs. Cheap A/B, expect 0 on warm frames.
- **`-O3 -mcpu=cortex_a53` branchless blend**: with rain off, almost nothing calls `blend()`; skip.

## 8. Already done / explicitly rejected

Done: row tiles + lazy masks + `cz_recolor`, per-glyph `_compose`, damage-box sends, `cz_pack4_*`
in-place send, footer/count split, one-row body shift + `cz_shift_buf` + strip send, idle 1-row
prefetch, rain removed (no mask work at all). Don't redo these.
Rejected for budget: HVS/overlay planes, EGL/GLES, new 2D libraries, page flip (tear only),
640x360 base + full-res overlays (helps cold/full frames, not the already damage-limited warm page
turn; introduces a second grid and 78-vs-72-column wrap changes — `perf/lowres/REPORT.md`).

## Sources

Local: `../../60FPS.md` §§1-6; `../../STATUS.md` §60 fps work; `../../reports/Cyberspace 60 fps
rendering.md`; `../../cs.py` (`_glyph`, `_word`, `_compose`, `FastDraw`, `App.draw`); `../../tiles.py`;
`../../ui.py`; `../../display.py`; `../../native/czfast.c`; `../../perf/{rowcache,scrollcopy,compose,
lowres,upscale}` README/REPORT; research notes under `../../research_notes/Cyberspace 60 fps
rendering/`. Web (via those notes): [ctypes GIL release](https://docs.python.org/3/library/ctypes.html);
[FreeType FAQ glyph cache](https://freetype.org/freetype2/docs/ft2faq.html);
[Pillow issue 6618](https://github.com/python-pillow/Pillow/issues/6618);
[Pillow issue 2973](https://github.com/python-pillow/Pillow/issues/2973),
[#6768](https://api.github.com/repos/python-pillow/Pillow/issues/6768),
[#10235](https://api.github.com/repos/python-pillow/Pillow/issues/10235),
[PR 2980](https://api.github.com/repos/python-pillow/Pillow/pulls/2980);
[DRM KMS uAPI / page flip](https://docs.kernel.org/gpu/drm-kms.html),
[drm-memory(7)](https://manpages.debian.org/testing/libdrm-dev/drm-memory.7.en.html),
[vc4 HVS](https://docs.kernel.org/gpu/vc4.html);
[foot scroll performance](https://codeberg.org/dnkl/foot/wiki/Performance),
[libvterm damage API](https://raw.githubusercontent.com/neovim/libvterm/master/include/vterm.h),
[notcurses HACKING](https://github.com/dankamongmen/notcurses/blob/master/doc/HACKING.md),
[CRT rendering pipeline](https://colliery-io.github.io/crt/explanation/rendering-pipeline).
