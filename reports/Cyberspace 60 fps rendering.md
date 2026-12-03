# Cyberspace 60 fps rendering — synthesis report

*Scope: read-only synthesis of four finished research notes plus the app source and `perf/` prototypes. No device was touched and no app files were edited. All numbers below are either device measurements recorded in `STATUS.md` / `60FPS.md`, PC prototype numbers from `perf/**`, or explicitly labelled extrapolations.*

## 1. Goal and facts

**Goal:** every key frame under **16.7 ms** on the Cardputer Zero, on **both** outputs at once — the **320x170 panel** and the **1280x720 HDMI** scanout — with **full-resolution text** on both. The 59-frame `test.py` suite must stay green (`ok hd 114` / `ok panel 114`).

Hardware / software facts that constrain the design:

| Fact | Consequence |
|---|---|
| Debian 13 **aarch64**, Pi-class ARM (quad A53-class CPU, ~352 MB RAM) | CPU is the renderer; no GPU assumed |
| **Pillow 11.1.0 on the device**, Pillow 13.x on the PC | Pillow version changes both text cost and the `getim()` struct layout; any headline text number must name its version |
| **Python 3.13** on the device | Wheels for newer 2D stacks are not guaranteed; in-tree ctypes + C is the safe path |
| **No X / Wayland** — HDMI is raw DRM dumb buffer + mmap, panel is DRM fbdev | DRM/KMS page flip is possible but not free; compositor damage must be app-side |
| `libczfast.so` compiled with Zig for aarch64 and loaded via ctypes | GIL is released during C calls — the basis for worker-thread overlap ([ctypes docs](https://docs.python.org/3/library/ctypes.html)) |
| Both screens live at once | One App, two buffers; a redraw/send on one must not invalidate the other |

The original bottleneck was quantified as: `app.draw()` 37–50 ms at 720p (≈19–29 ms glyph blits + 9–11 ms rain-mask paste), and a scroll's send ≈27 ms `tobytes` + ≈14 ms `crop`s. Two structural facts drove the work: **draw is per-call, not per-pixel** (~90 PIL calls/frame), and **a scroll's damage box is the whole body** because every row's `y` changes. See [`60FPS.md`](<../60FPS.md>) §header/§1 and the [Pillow note](<../research_notes/Cyberspace 60 fps rendering/pillow_python_rendering.md>) Q2.

## 2. Where we are now (measured device numbers)

These are device measurements from `STATUS.md` §60 fps work (0.7.3 build), **before the just-landed footer-counter split**:

| Case / phase | Device measurement | Budget 16.7 ms? |
|---|---:|---|
| Typing / Compose, both screens | **15.4 ms** (~65 fps) | ✅ |
| Entry key frame, both screens | **19.6 ms** | ❌ (mild) |
| Feed key frame, both screens | **33.0 ms** | ❌ |
| Big-screen (HDMI) send | **4.1 ms** | ✅ |
| HDMI draw | **15.6 ms** | ✅ (just) |
| Panel draw | **5.9 ms** | ✅ |
| New row tile (cache miss) | **~7.7 ms** (reported, cold path) | ⚠️ per-miss hitch |

For historical context, the same table before the 0.7.3 changes was feed **76.5 ms**, entry **52.9 ms**, compose **21.8 ms** both screens, with panel-only 10.6/8.6/4.6 ms and HDMI-only 48.8/42.6/7.1 ms ([`STATUS.md`](<../STATUS.md>) §Device). The earlier baseline (before the row-string cache and burst mask skip) was list ~112 ms and entry ~58 ms HDMI ([`60FPS.md`](<../60FPS.md>) header). The direction of travel is real: roughly a 2–4× improvement on the interactive path in one week.

**Important caveat:** the numbers above predate the **just-landed footer-counter split**. That change is expected to remove **~2.5 ms of draw** and to shrink typical key-burst damage boxes from **full-screen to one or two rows (≈165 px tall)** — it has *not* been re-measured yet (`ui.py:187–199`). Treat every "both screens" number as a pre-split upper bound until `perf.py` is re-run. The panel is now comfortably under budget; the remaining work is the HDMI feed and the entry/page-step paths.

## 3. What changed and why it worked

### 3.1 In-place send: `Image.getim()` + `rows_of()` + `cz_pack4_*`

The old path made three cropped `tobytes()` copies per frame. The `frombuffer`/`fromarray` zero-copy gate **failed** on this Pillow: `frombuffer("RGB", …)` always copies because `"RGB"` is not in Pillow's `_MAPMODES`, and even mappable modes are marked `readonly=1`, with the first draw cloning the buffer ([Pillow source](https://github.com/python-pillow/Pillow/blob/main/src/PIL/Image.py), [issue #2973](https://github.com/python-pillow/Pillow/issues/2973), [PR #2980 closed](https://api.github.com/repos/python-pillow/Pillow/pulls/2980)).

The route that worked is the opposite direction: **`Image.getim()`** returns a PyCapsule to Pillow's own `Imaging` struct; `display.rows_of()` unpacks it and reads the live `char *rows[ysize]` array, checking width, height, pixel size and stride per image with a `tobytes` fallback ([Pillow deprecations](https://pillow.readthedocs.io/en/stable/deprecations.html); [capsule unpacking case study](https://blog.ty-porter.dev/development/raspberry%20pi/2025/11/08/bridging-python-cpp.html)). The struct layout is pinned for **Pillow 11 (device)** and **12+** in `display.py:33`, plus a one-time pixel probe.

`native/czfast.c:cz_pack4_bgrx` then packs straight from those rows — **two pixels per 64-bit round trip** by swapping R/B bytes inside each 8-byte group — and `cz_pack4_565` writes RGB565 directly. The result: the 1280x720 `tobytes` (≈10 ms) is off the key path and the big-screen send is **4.1 ms**. The older `cz_pack_bgrx` / `cz_compose_*` path and the pure-PIL fallback remain for wet frames and older `.so` files ([`display.py`](<../display.py>) §`fast_pack`/`fast`/`show`).

### 3.2 Row-tile cache with text-only keys, lazy masks, and `cz_recolor`

`tiles.py` renders each List row / Entry line **once** with `FastDraw` itself, producing byte-identical pixels. The key is the row's **own text**, never the selection; the selected row is the normal tile with its background changed to the highlight by **`cz_recolor`** (only pixels still exactly `BG` change, so antialiased glyphs keep their colour). This makes a selection move rebuild nothing. The rain mask is built **lazily** — `mask=None` during a key burst, so a new row pays one text render, not two. Eviction is LRU within a per-screen/theme/size stamp: 10 MB List, 4 MB Entry per stamp, 4 stamps, count cap 400 ([`tiles.py`](<../tiles.py>)). The prototype measured **1.6–2.8× faster draw** and byte-identical frame *and* mask across five scenarios ([rowcache README](<../perf/rowcache/README.md>)). The count cap is a legacy guard; the byte budget is what matters at HDMI tile size.

### 3.3 Cached per-glyph text composer (`_compose` in `cs.py`)

`FastDraw.text` still caches whole-string L masks, but a **new** string no longer pays FreeType for the whole line. `_compose` (`cs.py:176–201`) pastes cached **per-glyph** masks at a monospaced advance, with Pillow's pen rounding and an overhang-aware path for glyphs that reach into a neighbour's cell. Widening glyphs fall back to Pillow. It is **pixel-identical to `ImageDraw.text` at 12/15/20/21 px** and four pixels different at 11 px, on Pillow 11.1.0 (device) and 13 (PC). Effect: Compose draw 14.7 → **9.3 ms**, panel draw 9.5 → **5.9 ms**. The "no FTC_Manager glyph cache in Pillow" finding ([Pillow issue #6618](https://github.com/python-pillow/Pillow/issues/6618)) is exactly why this had to be done in the app.

### 3.4 Footer counter as a separate part

The list's "4/20" counter changes on every selection move and was stretching `damage()` to the full screen. It is now its own `part` (`ui.py:187–199`) and **freezes during a key burst**, updating only when the burst ends. Expected effect (not yet measured): ~2.5 ms less draw and damage boxes of one or two rows instead of the whole body.

## 4. Synthesis of the four research notes

### 4.1 Pillow alternatives — none is the critical path

Skia-python is the one off-the-shelf stack with an aarch64 wheel and internally cached text ([PyPI](https://pypi.org/project/skia-python), [install](https://github.com/skia-python/skia-python/blob/main/docs/install.rst)), and its raster surfaces can be backed by caller-owned memory ([Canvas creation](https://github.com/skia-python/skia-python/blob/main/notebooks/Canvas-Creation.ipynb)). But independent desktop data show a prebaked glyph atlas beating direct `DrawText` by 1.6–3.1× ([text benchmark](https://github.com/vchelaru/SkiaGameRendering/blob/master/docs/performance/text.md)); the famous 34× Mac benchmark is not transferable. Aggdraw, PyCairo, OpenCV/pygame each solve a slice (paths, shared surfaces, numpy ops, KMSDRM) but none has a documented win for *cached monospace rows* on this workload ([aggdraw](https://pypi.org/project/aggdraw), [pycairo](https://pypi.org/project/pycairo), [opencv-python](https://pypi.org/project/opencv-python), [KMSDRM notes](https://dontpressthat.wordpress.com/2025/09/20/bookworm-drm)). **Verdict:** the wins have been architectural (fewer calls, no copies, overlap), not a library swap. Revisit only if a measured gap survives steps 1–4 below.

### 4.2 Text / terminal lessons — we already have the right model

Fast terminals cache glyphs in an atlas, track dirty rows/rects, move unchanged content on scroll, and present from a shadow buffer. FreeType itself says a glyph cache is mandatory ([FAQ](https://freetype.org/freetype2/docs/ft2faq.html)); Alacritty rasterizes once into an atlas and draws the screen in two calls ([announcement](https://jwilm.io/blog/announcing-alacritty/)); CRT reuses its text texture while the background animates ([pipeline](https://colliery-io.github.io/crt/explanation/rendering-pipeline)). Cyberspace's cached whole-string masks + row tiles are the software equivalent; `App.damage()` already returns an honest **box** (finer than libvterm's cell buckets, [vterm.h](https://raw.githubusercontent.com/neovim/libvterm/master/include/vterm.h)) and notcurses' 2D damage map ([HACKING.md](https://github.com/dankamongmen/notcurses/blob/master/doc/HACKING.md)). A fixed 8×8 cell grid would only make our box coarser. What we still lack is **copy-on-scroll** and **worker-thread present**. foot's rule applies verbatim: scroll-copy only when some original content stays on screen; a jump ≥1 page forces a full redraw ([foot Performance](https://codeberg.org/dnkl/foot/wiki/Performance)). Our up/down is 2 lines and left/right/space is 9 lines — both sub-page.

### 4.3 Pi graphics — keep the GPU out

The app already does the hard part: raw DRM ioctls, one dumb buffer, mmap, no X ([`display.py`](<../display.py>) §`Drm`). The VC4 **HVS** — not the 3D GPU — is the hardware that scales/composites planes ([kernel docs](https://docs.kernel.org/gpu/vc4.html), [Pi engineer](https://forums.raspberrypi.com/viewtopic.php?t=345953)), but quick plane scaling means taking over atomic KMS, DRM-master contention with the mirror service, an unresolved fkms/kms question, and a solution for the full-res rain layer. Dumb buffers are CPU-mappable but generally not GPU-accessible ([drm-memory(7)](https://manpages.debian.org/testing/libdrm-dev/drm-memory.7.en.html)); even a mature EGL stack measured only +24% throughput on a Pi 5 at +16 MB RSS ([HelixScreen](https://github.com/prestonbrown/helixscreen/blob/main/docs/devel/GPU_ACCELERATION.md)), and X/GLamor was slower than CPU-only on a Pi Zero ([study](https://symbolibre.org/graphics-acceleration-on-the-raspberry-pi-zero.html)). DispmanX is gone in Bookworm. **Page flip** ([uAPI](https://dvdhrm.wordpress.com/2012/09/13/linux-drm-mode-setting-api/)) is a ~30-line tear fix, not a budget item. Keep the C nearest-upscale path.

### 4.4 ZeroJ — copy the machinery, not the architecture

Copy: the worker-thread present (`_post`/`sync` with `threading.Condition`, `ctypes` releases the GIL), packed 32-byte op rows and cached `ctypes.data` pointers ("making the ctypes object costs more than the C call"), byte-capped full-res mask caches, shadow-then-present only if a split pass would show intermediate state, and an inline mode for `test.py`. Do **not** copy ZeroJ's 320x170 HDMI base (Cyberspace's HDMI layout is designed at 720p), its RGB565 1080p fbdev output, its 8×8 cell diff (we have honest damage), or its `hd_frame` undo-patch mechanism (exists only because ZeroJ draws text into the low-res base). Full notes: [pi_graphics_zeros.md](<../research_notes/Cyberspace 60 fps rendering/pi_graphics_zeros.md>) Q3, [60FPS.md](<../60FPS.md>) §1.

### 4.5 Agent workflow

The useful findings are about *method*, not tooling. Fan out **read-only** research widely, keep **write** work partitioned by file (one writer per file group per wave), treat the Pi as a **leased singleton** with an explicit "device free" confirmation in `STATUS.md`, and hand off via **filesystem** (`research_notes/**`, `perf/**`, `STATUS.md`), not conversation history ([multi-agent research](https://www.anthropic.com/research/multi-agent-research-system), [one-file-one-agent](https://danielmeppiel.github.io/agentic-sdlc-handbook/handbook/ch17-multi-agent-orchestration.html)). OpenCode V2 subagents always run in the background, so "parallel then synthesize" means dispatch all, wait for all, then have one writer produce the report ([agents](https://opencode.ai/v2/docs/agents/)). `chgame-perf` is a **pattern card** — worst case, one change at a time, measure on the target, no trust in host timings — but its commands and 33.3 ms budget are for a different board ([agent_skills_workflow.md](<../research_notes/Cyberspace 60 fps rendering/agent_skills_workflow.md>) Q1/Q2).

## 5. The low-res 640x360 option

The prototype draws flat chrome at half scale, keeps text full-res, and composes in one fused C pass ([lowres REPORT](<../perf/lowres/REPORT.md>)). **PC measurements** (Pillow 13.0.0): full-res draw 1.32/1.12 ms vs low-res 0.38/0.36 ms for Feed/Entry (3.4×/3.1×); NEAREST upscale 1.21 ms vs BILINEAR 5.36 ms; fused overlay glyph paint 0.85 ms vs layer+composite 2.96 ms; whole paths CURRENT 4.41/4.34 ms vs LOW+text 4.82/6.59 ms — **PC parity**, because every path is pack-bound there.

**Device numbers are extrapolations**, not measurements: the report's stated scaling assumptions give ~24–45 ms (Feed) and ~29–51 ms (Entry) for a full frame through a fused C pass, dropping ~30% if the now-cached row rebuild is discounted. **Extrapolated verdict, verbatim in spirit:** full-frame 16.7 ms is **not plausible** — the 19–29 ms of full-res glyph blits is exactly what crisp text costs. **Damage-limited key frames plausibly are**: a one-row change is a small box, so base draw + upscale + overlay + pack on that box is single-digit ms, *provided* the compose is fused in C and damage-limited.

So 640x360 is worth it **only if** full-res text stays and frames are already damage-limited — it is *not* a way to make page/first frames hit 60 fps. Its costs: a second coordinate grid, wrap changes (78 vs 72 columns, 86 px vs 82 px rows), `more.py` routing or a PIL fallback, and a mandatory visual pass over the 59 HDMI frames. The C upscale helper exists (`perf/upscale/czscale.c`) and is verified pixel-identical to PIL NEAREST, including unaligned boxes and padding; no saved PC timing output is in the tree, and device cost is extrapolated at ~1–2 ms for a full-body box (bench anchor: `hd_frame` ≈3 ms for a full 1080p frame, [bench.py](<../perf/upscale/bench.py>)).

## 6. Plan to close the remaining gap

### Already landed

| Change | Status / measured effect |
|---|---|
| Row-string cache, burst mask skip, damage-only body→frame paste | Landed 0.7.2; feed 76.5 → 33 ms both screens |
| In-place `getim()`/`rows_of()` send + `cz_pack4_*` | Landed 0.7.3; send 4.1 ms |
| Row tiles + lazy masks + `cz_recolor` | Landed 0.7.3; 1.6–2.8× draw on PC |
| `_compose` cached glyph text | Landed 0.7.3; Compose 14.7 → 9.3 ms |
| Footer counter part split | **Just landed, unmeasured**: expected ~2.5 ms draw, 1–2 row damage boxes |

### Next, in priority order

| # | Action | Expected effect (ms, label) | Risk | Verify |
|---|---|---|---|---|
| 0 | Re-baseline `perf.py` after the footer split | Confirm ~2.5 ms draw off, boxes 1–2 rows; compose should drop under 13 | Low — measurement only; device is leased | `perf.py` all pages, both sizes; record in `STATUS.md` |
| 1 | Shrink body blits: draw body straight into `frame` with `d.clip`, drop the 550k `frame.paste`; use `cz_copy4` / `display.block` for the damage union | ~1–2 ms HDMI draw (arithmetic from `60FPS.md` §6 Step 1) | Picture paste must move to `frame` at `(x0+5, y0+y)` | `test.py` `ok hd 114`; picture rows visual |
| 2 | Panel part caching (head/side/foot signature caches on the 320x170 path) | ~1–2 ms panel draw (estimate; panel already 5.9 ms) | Clock/unread/toast signatures must invalidate | `test.py` `ok panel 114` |
| 3 | Scroll-copy for List/Entry page steps (`perf/scrollcopy`) | PC: feed 8.13 → 3.84 ms, entry 7.06 → 2.08 ms, 4.3–7.8× fewer bytes. Device estimate: feed down ≈15 ms, entry down ≈10 ms; **page steps still ≈31–42 ms** (extrapolation) | Naive strip is wrong: deselected row, scrollbar, mark band; glyph redraw is not idempotent; must set `mask_off` and rely on the 200 ms full restore | Pixel-diff vs full render for 4 scroll cases; `incremental == full` after key bursts |
| 4 | Worker-thread compose (ZeroJ `NativeOut` pattern; one worker, jobs serialized, inline mode for tests) | Turns `draw + send` into `max(draw, send)`; ~2–4 ms on key frames (estimate) | Buffer ownership: copy canvas rects only while worker idle; two screens | `perf.py key`; `test.py` in inline mode; no tearing observation |
| 5 | Only if a gap remains: fused C compose / Option C 640x360 base + full-res overlays, C nearest upscale | Draw 4–10 + upscale ~1–2 + compose ~3–6 → ~8–16 ms (arithmetic, [60FPS.md](<../60FPS.md>) §4); **not for full-body page frames** | Two coordinate grids; overlay mask byte cap ~4 MB; `more.py`; wrap/visual changes | Visual pass over 59 HDMI frames; `incremental == full` |
| 6 | Optional: DRM page flip (2–3 buffers + vblank event) | Tear-free scrolls; **no CPU-budget change** | EBUSY on fkms; unknown plane support | Only if tearing is visible, after steps 0–4 |

The honest read: after the footer split the panel and Compose should be comfortably inside budget, and the big-screen send is already solved. The remaining hard cases are **feed key frames (~33 ms)** and **page-step scrolls**. Steps 0–2 are cheap and PC-verifiable; step 3 is a contained, well-tested prototype with a known-correct recipe; step 4 is the main overlap win. Option C is a fallback, not the next move.

## 7. How to measure

- **On the device:** `perf.py` (in `/home/pi/czapps/cyberspace`) reports phases `draw`, `frame`, `full`, `key`, `dry`, `rainstep`, `to565` per page per size. Its PC cProfile twin is `prof.py`. Measure worst case, one change at a time, fresh app per variant, and record in `STATUS.md`. **Coordinate with the owning session before any device run** (`STATUS.md` §Do not; `HANDOVER.md` §State right now).
- **Correctness:** `python test.py /tmp/cztest hd` and `... panel` must stay `ok hd 114` / `ok panel 114` (59 PNGs). Add an *incremental == full* pixel diff: after a key burst force `scr.old = None`, send full, compare pixels.
- **Native:** `native/test_czfast.py` (compose, 565, pack, pack4, recolor, random) — 7/7 for the base API, 13/13 including the newer symbols. Rebuild `libczfast.so` whenever `native/czfast.c` changes (`zig cc …` on PC or `sh native/build.sh` on device), and deploy it **together with** `display.py`.
- **Prototypes (PC, no device):** `perf/rowcache/bench.py`, `perf/scrollcopy/scrollcopy.py`, `perf/lowres/lowres.py`, `perf/compose/compose.py` (`--cold`/`--full`/`--wet`/`--pil`), `perf/upscale/bench.py`, `perf/runloop/test_run.py`. All print their own A/B numbers and pixel checks; none imports prototypes into the app.

## 8. Traps we hit

| Trap | Symptom | Fix / rule |
|---|---|---|
| `frombuffer` / `fromarray` zero-copy | Bytearray, memoryview and numpy variants all copy; drawing never reached the source buffer | `"RGB"` is not a Pillow `_MAPMODES` mode and mapped images are `readonly=1`; use `Image.getim()` capsule pointers with a `tobytes` fallback ([Pillow source](https://github.com/python-pillow/Pillow/blob/main/src/PIL/Image.py), [issue #6768](https://api.github.com/repos/python-pillow/Pillow/issues/6768)) |
| Footer changing the damage box | The "4/20" counter stretches damage to the full screen on every selection move | Separate `count` part, frozen during a key burst (`ui.py:187–199`) |
| `Font.render` / layout cost | Repeated `ImageDraw.text` was slow even with cached whole-string masks | Pillow has no FTC glyph cache; compose new lines from cached per-glyph masks ([issue #6618](https://github.com/python-pillow/Pillow/issues/6618)) |
| Emoji / wide glyphs | A glyph whose advance ≠ `M` breaks the monospaced grid | `_compose` returns `None` and the caller falls back to Pillow's own text placement |
| `restyle()` blanking the body | HDMI body went blank after a theme/size change | Audit fix in 0.7.3: HDMI body is repainted after every `restyle()`; `restyle(masks_only=True)` keeps hot tiles |
| Naive scroll strip | 74k px wrong on feed (stale `SEL` row), 252 px wrong on entry (scrollbar thumb), mark band on page steps | Redraw exposed strip **+ deselected row + mark band + scrollbar column**; pixel-diff against a full render ([scrollcopy README](<../perf/scrollcopy/README.md>)) |
| Non-idempotent glyph redraw | Redrawing a row over its own antialiased edge accumulates ghost frames | Draw each redraw box into its own background-filled, clipped picture, then paste |
| Row-tile edge quirks | Mask line at the clip's right edge; `SEL` painted past `W-5` | Tile is `W+1` wide; tiles are filled with `BG`, never `SEL`; highlight via `cz_recolor` ([rowcache README](<../perf/rowcache/README.md>)) |
| Measurement harness silent full-frame send | Both-screen compose appeared ~10 ms slower than panel + HDMI | `Screen.show()` falls back to full frame when the damage box is omitted or `scr.old` is unset; pass the box, `app.mask`, keep `scr.old` warm, `rain_ok=False` ([compose README](<../perf/compose/README.md>)) |

## Sources

Research notes (all under `research_notes/Cyberspace 60 fps rendering/`): [pillow_python_rendering.md](<../research_notes/Cyberspace 60 fps rendering/pillow_python_rendering.md>), [text_glyph_terminals.md](<../research_notes/Cyberspace 60 fps rendering/text_glyph_terminals.md>), [pi_graphics_zeros.md](<../research_notes/Cyberspace 60 fps rendering/pi_graphics_zeros.md>), [agent_skills_workflow.md](<../research_notes/Cyberspace 60 fps rendering/agent_skills_workflow.md>). App evidence: [`60FPS.md`](<../60FPS.md>), [`STATUS.md`](<../STATUS.md>), [`HANDOVER.md`](<../HANDOVER.md>), [`cs.py`](<../cs.py>), [`ui.py`](<../ui.py>), [`display.py`](<../display.py>), [`tiles.py`](<../tiles.py>), [`native/czfast.c`](<../native/czfast.c>), and the `perf/rowcache`, `perf/lowres`, `perf/upscale`, `perf/compose`, `perf/scrollcopy` folders. Web sources are linked inline where they support a claim; external benchmark numbers are only transferable when the machine/Pillow version is stated, and every device projection in this report is labelled as an extrapolation.
