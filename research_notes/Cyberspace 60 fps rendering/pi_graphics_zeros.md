# Pi graphics stack (DRM/fbdev/vc4), ZeroJ's low-res/overlay pipeline, and the 60 fps architecture for Cyberspace

Scope: read-only research for Cyberspace 0.7.2 on the Cardputer Zero (Pi CM0-class board: quad Cortex-A53 @1 GHz, ~352 MB RAM, aarch64; `fb0` = 1920x1080 HDMI `vc4drmfb`, `fb1` = 320x170 `panel-mipi-dbid`) [local: dj/HANDOVER.md §START HERE; dj/work/skip/brief.md; CardputerZero/build.sh]. No device was touched. Local facts cited as `[local: file § section]`; web facts as `[Source](URL)`. Project baselines used throughout: HDMI-only key frames feed 48.8 / entry 42.6 / compose 7.1 ms; both-screen 76.5 / 52.9 / 21.8 ms; large HDMI scrolls 42–49 ms; full-body send = ~27 ms `tobytes` + ~14 ms `crop`s; zero-copy `frombuffer` gate **failed** on this Pillow [local: STATUS.md §Device/§60 fps work; 60FPS.md header].

## Q1. DRM/KMS vs fbdev: page flip/vsync, buffering, dirty-rect updates, atomic — what can a Python app realistically do?

### Takeaway

The app already runs the hard part: raw DRM ioctls through `fcntl` with a single dumb buffer mmap'd and written in place, no libraries, no X [local: display.py §Drm]. Adding tear-free presentation (page flip + vblank event) is ~30 lines of the same struct-packing Python and needs no new dependency; atomic modeset and plane damage are only needed if you hand work to the display controller's planes (Q2). The current single-buffer direct-write design has no vsync — tearing during multi-ms writes is possible but bounded, and ZeroJ has the same property.

### Cited Findings

- **Current Cyberspace HDMI path**: `Drm.setup()` does GETRESOURCES/GETCONNECTOR/GETENCODER/GETCRTC, picks 1280x720@60, `CREATE_DUMB` (0xB2) + `ADDFB` (0xAE) + `MAP_DUMB` (0xB3), one `SETCRTC` (0xA2) at startup, then `put()` mmaps and slices bytes straight into the scanned-out buffer. One buffer, no `PAGE_FLIP`, no vblank wait. The fbdev fallback (`Fb`) mmaps `/dev/fb*` RGB565 and writes rows; also no pan/vsync. [local: display.py §Drm.setup/§Drm.put/§Fb]
- **Page flip uAPI**: `DRM_IOCTL_MODE_PAGE_FLIP` with `DRM_MODE_PAGE_FLIP_EVENT` queues a vblank event delivered as `struct drm_event_vblank` (`DRM_EVENT_FLIP_COMPLETE`) on the DRM fd, which `select()`/`poll()` can watch — the classic loop is: two buffers, draw back, flip, wait fd readable [Source](https://dvdhrm.wordpress.com/2012/09/13/linux-drm-mode-setting-api/); [Source](https://docs.kernel.org/6.11/gpu/drm-uapi.html). A nonblocking flip returns **-EBUSY** if an earlier update is still pending ("no driver supports a queue of outstanding updates") [Source](https://docs.kernel.org/gpu/drm-kms.html); real projects handle EBUSY by skipping the flip or using a third buffer [Source](https://github.com/raysan5/raylib/pull/4988) or the `DRM_MODE_PAGE_FLIP_ASYNC` flag [Source](https://discourse.libsdl.org/t/sdl-kmsdrm-remove-redundant-modeset-flag/31689). Waiting for the vblank event before rendering the next frame serializes you to the display — you need triple buffering to keep the CPU busy [Source](https://github.com/slint-ui/slint/issues/6951).
- **Atomic**: one `DRM_IOCTL_MODE_ATOMIC` proposes/validates the whole pipeline (planes, properties, mode) or none of it; completion is again a vblank-synced event [Source](https://kernel-internals.org/drm/kms). Doing it from Python means packing property-ID arrays discovered via GETRESOURCES/GETPROPERTIES — possible with `fcntl.ioctl` but verbose, and only worth it for plane tricks.
- **Damage/clip**: the atomic plane property `fb_damage_clips` marks damaged regions *in framebuffer coordinates* as a driver hint [Source](https://docs.kernel.org/gpu/drm-kms.html) — it matters only for drivers that cache/flush (panels, fbdev emulation), **not** for dumb-buffer scanout, where the HVS simply re-reads memory every frame and your own write *is* the update. `DRM_IOCTL_MODE_DIRTYFB` is the legacy equivalent for fbdev-style buffers [Source](https://manpages.debian.org/testing/libdrm-dev/drm-memory.7.en.html).
- **fbdev double buffering** is `yres_virtual = 2 * yres` + `FBIOPAN_DISPLAY` to switch halves, with `FBIO_WAITFORVSYNC` for blocking sync [Source](https://bootlin.com/doc/training/graphics/graphics-slides.pdf); [Source](https://termbasehub.com/fbdev). On **DRM fbdev emulation** `FBIO_WAITFORVSYNC` is implemented by the generic helper ("Only FBIO_WAITFORVSYNC is implemented for now") [Source](https://docs.kernel.org/gpu/drm-kms-helpers.html), but panning/multi-buffer support on fbdev emulation was a long-unmerged patch series [Source](https://lists.freedesktop.org/archives/dri-devel/2017-February/134243.html) — treat `FBIOPAN` on `/dev/fb1` as unavailable until probed.
- **fbdev emulation uses a shadow buffer + deferred I/O**: mmap'd writes are page-tracked and flushed to the real buffer by a dedicated kernel worker calling `fb->funcs->dirty()` [Source](https://lists.freedesktop.org/archives/dri-devel/2016-April/105683.html); a 2023 series made generic fbdev *always* use shadow buffering [Source](https://lists.freedesktop.org/archives/dri-devel/2023-March/396486.html), and fbdev-dma got the same in 6.12 [Source](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/commit/?h=linux-6.12.y&id=0d087de947babf7ed70029d042abcc6ed06ff415). So panel writes are already damage-tracked and batched by the kernel — no app-side flush needed.
- **The panel really is a DRM fbdev**: `panel-mipi-dbid` is the drm fbdev of the tiny `panel-mipi-dbi` driver (`DRM_FBDEV_DMA_DRIVER_OPS`, atomic) [Source](https://github.com/raspberrypi/linux/blob/cc08810f89e52337a99cc6ae5f53f08588357c5f/drivers/gpu/drm/tiny/panel-mipi-dbi.c); kernel logs show `[drm] fb0: panel-mipi-dbid frame buffer device` [Source](https://github.com/raspberrypi/linux/issues/5615), and the Cardputer Zero wiki's debug output shows the same fb name [Source](https://github-wiki-see.page/m/CardputerZero/Template/wiki/Peripheral-Development-Guide). Its driver flushes damage rects to the SPI panel (`drm_atomic_helper_damage_merged`) [Source](https://lists.freedesktop.org/archives/dri-devel/2026-September/600092.html).
- **Both outputs are DRM fbdev** (`vc4drmfb` + `panel-mipi-dbid`), and `vc4drmfb` does *not* distinguish full KMS from fkms — fkms also binds the `vc4` driver and logs `fb0: switching to vc4drmfb` [Source](https://github.com/raspberrypi/linux/issues/4667); which mode the device uses is **not readable from the fb name** [local: dj/HANDOVER.md §START HERE].
- Only one **DRM master** per device; the app already claims it by stopping `cz-hdmi-mirror.service` before opening the DRM fd [local: display.py §hdmi/§MIRROR].

### Inferences

- **Page flip from Python is realistic and cheap**: `display.py` already has `iowr()`/`call()` struct-ioctl plumbing; adding a second dumb buffer + `ADDFB` + `PAGE_FLIP(0xB0, flags=EVENT)` + `select()` + `os.read()` of `drm_event_vblank` is contained in `Drm`. EBUSY → keep a third buffer or skip the flip (frame simply shows one frame late). This buys tearing-free scrolls, **not** CPU budget — do it only if tearing is user-visible.
- The panel needs no vsync work: 320x170 RGB565 writes are ≤1 MB and the kernel's deferred-IO worker batches the SPI push; measured panel frames are already 4.6–10.6 ms [local: STATUS.md §Device].
- If you ever want the display controller to do work (Q2), the legacy `SETPLANE`/atomic path exists, but the fkms-vs-kms question must be answered on-device first (fkms has fewer/limited planes) — see Q2 gaps.
- `FBIOPUT_VSCREENINFO`/`FBIOPAN_DISPLAY` double buffering on `/dev/fb0` (HDMI fbdev) is the wrong direction: the app's DRM path already bypasses fb0, and fbdev emulation panning is unreliable.

### Gaps

- Whether the device runs `vc4-kms-v3d` or `vc4-fkms-v3d` (config.txt not read; device off-limits) — decides plane availability and async-flip support.
- Whether this kernel's `drm_fb_helper_ioctl` actually serves `FBIO_WAITFORVSYNC` (merged in mainline, but the device kernel version wasn't verified).
- No device test of page-flip EBUSY behaviour on this board (fkms page-flip code paths exist [Source](https://github.com/raspberrypi/linux/commit/5cd83b91a52a7bde8b96fdabd877d721ed80dc05) but were not exercised).

## Q2. vc4/Raspberry Pi GPU: EGL/GLES, dispmanx, hardware scaling/overlay planes, bandwidth — can a 720p text UI use the GPU without X, and what is the safe path?

### Takeaway

Yes without X (surfaceless EGL/GBM exists), but for this UI it is the wrong tool: the VC4 **HVS** — not the 3D GPU — is the only hardware that cheaply scales/composites, and using it means atomic plane management, DRM-master contention with the mirror service, and an unresolved fkms/kms question, all to save a ~1–3 ms C upscale. DispmanX is dropped in Bookworm. The safe path stays CPU: draw low-res, let the C compositor (or HVS *if planes later prove free*) do the upscale.

### Cited Findings

- **DispmanX is gone**: "Support for the DispmanX API has been dropped" in Bookworm [Source](https://pip-assets.raspberrypi.com/categories/1261-transitioning/documents/RP-006519-WP-1-Transitioning%20from%20Bullseye%20to%20Bookworm.pdf); "Dispmanx has been deprecated. KMS/DRM is the replacement" [Source](https://forums.raspberrypi.com/viewtopic.php?t=358280); legacy config.txt options are unsupported on Bookworm+ [Source](https://raspberrypi.com/documentation/computers/legacy_config_txt.html). DispmanX was only ever a wrapper over the HVS, compositing the Linux framebuffer as layer −127 [Source](https://info-beamer.com/blog/raspberry-pi-hardware-video-scaler).
- **FKMS is deprecated too**: "FKMS is deprecated on the Bookworm release… we recommend moving to KMS" (Raspberry Pi engineer) [Source](https://forums.raspberrypi.com/viewtopic.php?t=358235); Bookworm "does not support Legacy or FKMS graphics stacks" per the official KMS troubleshooting doc [Source](https://pip-assets.raspberrypi.com/categories/1259-audio-camera-and-display/documents/RP-004341-WP/Troubleshooting-KMS-HDMI-output). Full KMS on a Zero-2-W-class board is `dtoverlay=vc4-kms-v3d` [Source](https://www.raspberrypi.com/documentation/computers/config_txt.html).
- **The HVS is the display-side workhorse**: "The Hardware Video Scaler (HVS) is the piece of hardware that does translation, scaling, colorspace conversion, and compositing of pixels stored in framebuffers into a FIFO of pixels going out" [Source](https://github.com/raspberrypi/linux/blob/a72a0085aeac23ac8aa76c90c476e20626046ea7/drivers/gpu/drm/vc4/vc4_hvs.c); "Each DRM plane is a layer of pixels being scanned out by the HVS" [Source](https://docs.kernel.org/gpu/vc4.html). A Raspberry Pi engineer: the HVS composes multiple planes onto HDMI in real time, and introducing EGL/GL *slows* composition unless effects are needed [Source](https://forums.raspberrypi.com/viewtopic.php?t=345953).
- **Planes on VC4**: upstream vc4 creates "3 CRTCs, 1 primary and 1 cursor each… 24 (8 planes per CRTC) overlays", already pushing the DRM 32-plane limit [Source](https://lkml.iu.edu/hypermail/linux/kernel/2005.3/04434.html); fkms exposes primary/overlay/cursor planes [Source](https://github.com/raspberrypi/linux/commit/5cd83b91a52a7bde8b96fdabd877d721ed80dc05); community reports question how many overlays actually work in practice [Source](https://forums.raspberrypi.com/viewtopic.php?t=325791). Pi 4 exposes 1 primary + 1 cursor + 16 overlays per CRTC, and a single app must be DRM master [Source](https://forums.raspberrypi.com/viewtopic.php?t=332651). Pi 5 (VC6) restricts some scanout exports, so plane tricks aren't portable across boards [Source](https://github.com/raspberrypi/linux/issues/6867).
- **Scaling capability/limits**: vc4 planes choose NEAREST/PPF/TPZ scaling modes from src/dst ratio [Source](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/vc4/vc4_plane.c); the HVS has a load tracker (max ~240 M cycles per frame at 250 MHz) to prevent underflow with scaled planes [Source](https://lists.freedesktop.org/archives/dri-devel/2018-November/195450.html). 720p with 2–3 planes is far below that budget.
- **3D GPU without X is possible but heavyweight**: headless/surfaceless EGL works (moderngl `headless_context`, pyglet `headless=True`), raw DRM+GLES examples need `dtoverlay=vc4-kms-v3d`, `video`/`render` groups, GBM [Source](https://moderngl.readthedocs.io/en/latest/); [Source](https://pyglet.readthedocs.io/en/latest/programming_guide/options.html); [Source](https://drgeoffathome.wordpress.com/2020/02/03/opengl-without-x-on-raspberry-pi-4-part-1/). Dumb buffers are CPU-mappable but "GPU access to these buffers is often not possible" — hardware accel needs GBM/EGL [Source](https://manpages.debian.org/testing/libdrm-dev/drm-memory.7.en.html); LVGL documents the same three rungs (dumb → GBM → EGL) [Source](https://lvgl.io/docs/open/integration/embedded_linux/drivers/drm).
- **Measured GPU-path reality**: HelixScreen on a Pi 5: software → EGL presentation moved CPU 39.7 % → 24.7 %, throughput +24 %, RSS +16 MB [Source](https://github.com/prestonbrown/helixscreen/blob/main/docs/devel/GPU_ACCELERATION.md); an X/GLamor-vs-Wayland study on a Pi Zero found X+GLamor *slower* than CPU-only [Source](https://symbolibre.org/graphics-acceleration-on-the-raspberry-pi-zero.html). Mesa's `vc4` driver covers Pi 0–3 VideoCore IV [Source](https://docs.mesa3d.org/drivers/vc4.html) — GLES 3.1-class, but text still needs your own glyph atlas and readback/present plumbing.
- **Bandwidth**: Zero 2 W = quad A53 @1 GHz, 512 MB LPDDR2 [Source](https://www.raspberrypi.com/products/raspberry-pi-zero-2-w/); a claim of ~3.6 GB/s theoretical LPDDR2 peak for this class exists but from a weak secondary source [Source](https://telectronichub.com/integrated-circuits/64-bit-raspberry-pi-3-goes-wireless/); a rigorous pmbw measurement exists for the Pi 3 (same die family) but I did not extract its numbers [Source](https://panthema.net/2013/pmbw/RaspberryPi3-ModelB).

### Inferences

- **Arithmetic (720p60 traffic)**: scanout alone reads 1280×720×4 B × 60 = **221 MB/s** continuously; a *full-frame* CPU compose (read frame 2.76 MB + rainbg 2.76 MB + mask 0.92 MB + write 3.69 MB ≈ 10.1 MB) at 60 fps is **~600 MB/s** — feasible on LPDDR2 but a large share of it; damage-box updates (a scroll body ≈ 2 MB/frame ≈ 120 MB/s) are comfortable. This is a bandwidth argument for damage-box composes, not against the design.
- **HVS plane scaling of a 640x360 primary plane to 720p is technically the cheapest upscale** (zero CPU), and a second ARGB overlay plane could carry text — but the rain is *full-res and behind* content, which forces either a third full-res plane under a transparent-based middle plane or rain scaled into the base (visually wrong). Layering: rain plane < base plane (BG transparent) < text plane is possible but multi-plane atomic + zpos + fkms/kms uncertainty.
- **Safe path**: keep the GPU out. The CPU nearest upscale is ~1–3 ms in C for a full 720p frame (output-bound memcpy-class work: 3.7 MB write + 0.7 MB read), and `perf/upscale/czscale.c` already exists as a branch-light prototype [local: perf/upscale/czscale.c §header]. Revisit HVS planes only if a measured gap remains after the CPU pipeline is under budget *and* the device is confirmed on full KMS.

### Gaps

- Device KMS mode (fkms/kms) and actual usable overlay-plane count — needs on-device `modetest -p`/`/sys/kernel/debug/dri/0/*` when the device is free.
- No benchmark of HVS plane scaling vs `czscale.c` on this board (forbidden to test now).
- Real sustained LPDDR2 bandwidth on the CM0 (pmbw numbers not extracted; the 3.6 GB/s figure is from a secondary source).

## Q3. ZeroJ's low-res/overlay pipeline: mechanisms, and what Cyberspace should copy — and not copy

### Takeaway

ZeroJ proves the whole pattern on this exact hardware: draw 320x170, defer text to cached full-res masks, diff boxes, compose in C on a worker thread — "mix draw+show median 34 → 2.6 ms" after 0.3.71 [local: dj/HANDOVER.md §START HERE], with `hd_frame` ≈3 ms for a full 320x170→1080p frame [local: 60FPS.md §4]. Copy its *concurrency and caching machinery* (worker `_post`/`sync`, packed 32-byte op rows, `_ptr` cache, `himasks`/`ovc` byte-capped caches, shadow→`hd_present`, `HDINLINE` test mode); do **not** copy its 320x170 base, RGB565 1080p output, 8×8 cell diff, or the overlay-undo-patch mechanism — Cyberspace's architecture doesn't need any of those four.

### Cited Findings (all local, from the assigned sources)

- **Low-res base = the panel frame**: `FastDraw` draws everything at 320x170 (the panel shows that); HDMI overlays wait in `self.ov`; `SCALE` default 6 → 1920x1020 into the 1920x1080 fb [local: dj/v132/czdj.py §FastDraw doc, §SCALE].
- **Full-res text overlays**: `himasks[(text, id(font))]` caches a full-res L mask (numpy array + address) with a **6 MB byte cap** and a Lanczos downscale fallback when the hi-res render is wider than the small-font measurement × SCALE; `ovc[(what, where)]` makes a repeated text one dict hit; `_entry` precomputes the low-res box and returns `()` when off-frame; `_bake` pastes the low-res twin into the image and drops waiting overlays when a shape is drawn over them [local: dj/v132/czdj.py §FastDraw.text/§_entry/§_bake].
- **Overlay row format**: each overlay carries `[low-res box, key, X, Y, pixels, channels(1=mask+rgb, 2=RGB565, 4=RGBA), rgb, (pos, paste src, paste mask), hd_frame row (8×int32), ptr]` — the pre-packed row is what C consumes without rebuilding structs [local: dj/v132/czdj.py §FastDraw._entry].
- **Dirty boxes**: `draw_mix_dirty` keys named boxes (`box(name, rect, key, base, draw)`) and only redraws changed boxes, producing `DirtyFrame(fr, base, ov, rects)`; changed *overlay keys* also mark their boxes [local: dj/v132/czdj.py §draw_mix_dirty/§DirtyFrame].
- **C compositor** (`dj/v044-staged/czhdmi.c`): `hd_diff` memcmp's 8×8 low-res cells and copies changed rows into `prev`; `hd_mark` marks explicit boxes; `hd_blit` nearest-scales runs of dirty cells through a 4096-px row buffer; `hd_over` alpha-blends an overlay **inside dirty cells only**, blending against the *base* colour (never reading the fb back); `hd_frame` = copy src→base, re-paste `nu` undo patches newest-first, diff, mark, blit, overlay — all in one call so Python can run it on a worker [local: dj/v044-staged/czhdmi.c §hd_diff/§hd_blit/§hd_over/§hd_frame].
- **Flicker fix**: writing base and overlays straight into the visible buffer showed text-less cells momentarily, so 0.3.87 composes into an off-screen RGB565 **shadow** and `hd_present` copies only dirty cell spans (with `own[]` lane exclusions for scroller-owned regions) [local: dj/store/repo/src/native/czhdmi.c §hd_present comment/§put_span].
- **Worker thread**: `NativeOut` runs `_work` on a daemon thread with a `threading.Condition`; `_post(fn, args, keep)` keeps every buffer alive until done; `sync()` waits; `HDINLINE` env forces inline mode for tests [local: dj/v132/czdj.py §NativeOut/§HD_INLINE].
- **Packed ops**: czmix `cmix_ov {kind,x,y,w,h,r,g,b,p}` = 32 bytes (`Struct("=8iQ")`); `_box_rows` packs overlay low-res pastes once and caches by overlay id (`_LOW`); `_ptr` caches `ctypes.data` because "making the ctypes object costs more than the C call" [local: dj/v140/czmix.c §cmix_box; dj/v132/czdj.py §_ptr/§_box_rows].
- **What Cyberspace already has**: honest damage from op-set diffing (`App.damage()` unions changed op boxes — finer than an 8×8 cell grid for a text UI) [local: ui.py §damage; 60FPS.md §1]; a C compositor fed through ctypes, but with **Python-made cropped copies** as inputs (`part.tobytes()`, `rainbg.crop().tobytes()`, `mask.crop().tobytes()`) [local: display.py §Screen.fast]; no worker thread, no low-res stage [local: 60FPS.md §1 table].

### Inferences — copy / don't copy

**Copy:**
1. **Worker-thread present** (`_post`/`sync`/keep-alive, ctypes drops the GIL) — turns `draw + send` into `max(draw, send)`; this is 60FPS Step 4 and the single biggest overlap win [local: 60FPS.md §6 Step 4].
2. **Packed 32-byte op rows + `_ptr` caching** for Option B (`cz_ops`), and packed overlay descriptors for Option C's `cz_frame` — one ctypes call per box instead of ~90 PIL calls [local: dj/v140/czmix.c §cmix_box; 60FPS.md §3].
3. **Byte-capped full-res mask/overlay caches** (`himasks` 6 MB → suggest 4 MB for Cyberspace; `ovc`-style `(text, pos, fill)` repeat dict; `lens` dict for `textlength`) [local: dj/v132/czdj.py §FastDraw; 60FPS.md §4 risks].
4. **Shadow-then-present only if a split pass would show intermediate state** — if `cz_frame` fuses upscale+overlay+rain into *one* pass per dirty box (it does, by design [local: 60FPS.md §4]), no shadow is needed; a shadow costs an extra 3.7 MB copy per frame.
5. **`HDINLINE`-style inline mode** for `test.py` determinism alongside the threaded path [local: dj/v132/czdj.py §HD_INLINE; 60FPS.md §6 Step 4].
6. **Draw-order discipline** (`_bake`'s rule): a shape drawn over waiting text must resolve the text first. Cyberspace has the same hazard — `ui.body` draws the list SEL bar *after* `p.draw(d)` [local: ui.py §body]. Either bake (paste the overlay's low-res twin) or reorder so shapes precede text in the overlay list.

**Do not copy:**
1. **320x170 base for HDMI** — see Q4; Cyberspace's HDMI layout is designed at 1280x720 with independent per-screen text sizes, and 640x360 is the exact 2× grid [local: ui.py §setup/§SIZES; STATUS.md §Code state].
2. **RGB565 1080p fbdev output** — Cyberspace's DRM BGRX 720p dumb buffer is fine and already deployed [local: display.py §Drm].
3. **The 8×8 cell diff** — ZeroJ needs it because it *re-derives* what changed from the base; Cyberspace's `App.damage()` already returns the honest box from draw ops, and a cell grid can only make the box coarser [local: ui.py §damage; 60FPS.md §1].
4. **The `hd_frame` undo-patch mechanism (`nu`)** — exists only because ZeroJ draws text at low res into the same frame the HDMI must *replace* with hi-res text [local: dj/v044-staged/czhdmi.c §hd_frame comment]. In Option C the HDMI base never contains text, so there is nothing to undo.

### Gaps

- ZeroJ's `hd_frame` ≈3 ms figure comes from `60FPS.md`'s own note, not a saved device log in the tree [local: 60FPS.md §4].
- No saved `perf/upscale/bench.py` run output in the tree — the C upscale prototype's PC numbers weren't found.

## Q4. 640x360 base vs 320x170 base + full-res overlays: visual/CPU trade-offs, pictures, rain

### Takeaway

Use **640x360** for HDMI. It is the exact half-grid of the 1280x720 design (`S()` rounds to even pixels), halves-again the base pixel work (230 K px vs 54 K vs 921 K full), and at 2× the nearest-upscale artifacts (bars on a 2-px grid) read as slightly thicker lines, while 4× "visibly chunk" [local: 60FPS.md §4]. 320x170's only advantage — it's free because it's the panel frame — doesn't apply to Cyberspace, which draws each screen separately with independent sizes. Pictures must stay full-res overlays; rain stays full-res and is composed after the upscale in the same fused C pass.

### Cited Findings

- **PC benchmark of exactly this** (`perf/lowres/run.txt`, PIL 13.0.0): draw-only full 1280x720 1.02/1.17 ms vs low 640x360 0.26/0.47 ms vs low-base-no-text 0.26/0.31 ms (**3.9×/3.7×**); NEAREST 640x360→720p = 1.60 ms, BILINEAR 6.07 ms; native `cz_pack_bgrx` 0.64 ms vs PIL `tobytes` 3.33 ms; fused overlay glyph blits 0.75 ms; whole paths: CURRENT 4.45/4.88 ms vs LOW+text 4.63/5.49 ms (**≈ parity on PC**) [local: perf/lowres/run.txt].
- **Why PC parity doesn't kill Option C**: the device win comes from *Python-call-bound* work scaling ~41–46× from PC while *single PIL-C operations* scale only ~6–9× — stated as explicit assumptions in the same file (its device-estimate section crashed on a cp1252 encode before printing, but the assumptions and rows are in the source) [local: perf/lowres/run.txt §device estimate; perf/lowres/lowres.py §device_estimate].
- **Honest correction already noted there**: 14–18 ms of the measured 45–50 ms draw was the feed row rebuild, now cached — every k_draw-scaled estimate drops ~30 % [local: perf/lowres/run.txt; STATUS.md §Code state].
- **Visual**: at 2× "separators, SEL bars, scrollbar and box outlines sit on a 2-pixel grid — axis-aligned UI barely shows it; theme backgrounds are flat, so fills are pixel-identical"; at 4× "the bars/steps visibly chunk"; text stays sharp either way because it's rendered full-res; `test.py` HDMI frames change and need visual review, not bit-identical regression [local: 60FPS.md §4].
- **Layout arithmetic**: at 640x360 (K=0.5) body 481x286, Normal 10 px, list row 43 px, **COLS 78** vs full-res body 962x572, 21 px, row 82 px, COLS 72 — the half-res font wraps slightly differently (more columns), so HDMI frames will not be pixel-identical to today's [local: perf/lowres/run.txt header].
- **PIL resize must not be the scaler**: PIL NEAREST on device would be ≈10–15 ms (PC 1.6 ms × k_pix 6–9×, same method as the pack estimate) — the upscale has to be the C pass. `czscale.c` exists precisely for this: one pass, no per-pixel division, built row memcpy'd to the rest of each source-row run, damage-box result proven pixel-identical to a crop of the full-frame upscale [local: perf/upscale/czscale.c §header/§doc].
- **ZeroJ's picture rule**: sprites stay full-res overlays (`Skin.hires` twin) for the same reason [local: dj/v132/czdj.py §FastDraw.sprite; 60FPS.md §4].
- **Rain**: full-res behind content, never scaled, composed after the upscale — `cz_frame`'s signature carries `rain`/`wet` full-res pointers and writes `dst[box]` directly [local: 60FPS.md §4].

### Inferences

- **CPU split by base size** (device, per full 720p key frame): base pixel work (fills/pastes/mask) scales ÷4 at 640x360 and ÷16 at 320x170; but the *output-side* work (upscale write + overlay blend + rain compose ≈ 4–8 ms) is identical for both because it's bound by the 921 K output pixels. Text overlay count is identical (full-res either way). So 320x170 saves only the base slice (~1–3 ms more than 640x360) while doubling every visual artifact — **640x360 is the knee**.
- **Pictures**: at K=0.5 `cs.PICW = S(720) = 360`, so a picture drawn into the base and upscaled would be 2× blocky. Keep pictures as full-res kind-3/RGBA overlays: render the source at its full-res placement (2× the base position, original pixels) into the overlay list; cache per `imgs` entry as ZeroJ does. One picture upscale per image, amortized.
- **Rain mask**: overlay text should imply "content" inside `cz_frame` (blend over rain only where `wet==0 && overlay alpha==0`), so full-res text needs **no** per-frame mask paste; only base shapes need a mask, and the base mask can be kept at 640x360 and nearest-upscaled in the same pass — removing the 9–11 ms mask line-item from key frames entirely. (During key bursts masks are already skipped [local: STATUS.md §Code state].)
- **320x170 stays the panel's native full-res size** — the panel path is untouched by Option C (it is already under budget at 4.6–10.6 ms) [local: STATUS.md §Device].

### Gaps

- No device visual diff of the 59 `test.py` frames at 640x360 (device off-limits) [local: 60FPS.md §4].
- The wrap difference (78 vs 72 columns) may shift line breaks users notice — needs a visual pass, not just timing.
- `bench.py`'s saved PC numbers for `czscale.c` were not found in the tree.

## Q5. C / Rust / NEON for scale/compose/pack, and overlapping with the GIL

### Takeaway

All three targets are already in-tree and interchangeable through ctypes; the GIL is released during every C call (documented), so a worker thread running the compose genuinely overlaps the next frame's Python/PIL draw — this is ZeroJ's proven pattern. NEON is free on AArch64 (`-mcpu=cortex_a53` includes Advanced SIMD) but the current branchy blend loops vectorize poorly; the win is structural (fewer calls, no copies, overlap), not SIMD micro-optimisation.

### Cited Findings

- **ctypes releases the GIL**: "The function will release the GIL during the call" (CDLL/standard calling convention; PyDLL variants do not) [Source](https://docs.python.org/3/library/ctypes.html); the ctypes manual states it "does release the Python global interpreter lock (GIL) just before calling the actual function, and reacquires it before returning" [Source](https://svn.python.org/projects/ctypes/branches/unaligned_branch/ctypes/docs/manual/manual.html).
- **Worker-thread pattern in-tree**: ZeroJ's `NativeOut._work`/`_post`/`sync` with `threading.Condition`, keep-alive list, `HDINLINE` inline fallback [local: dj/v132/czdj.py §NativeOut]; measured effect on device: draw+show median 34 → 2.6 ms after 0.3.71 [local: dj/HANDOVER.md §START HERE].
- **Three implementations of the same API exist**: `native/czfast.c` (C, Zig cross-build `-target aarch64-linux-gnu.2.36 -mcpu=cortex_a53 -O2`, device build `cc -O3 -fPIC -shared`) [local: CardputerZero/build.sh; cyberspace/native/czfast.c §header]; `cyberspace/rust/czfast/src/lib.rs` (byte-identical semantics, `cargo build --release`, `aarch64-unknown-linux-gnu` cross target documented) [local: rust/czfast/src/lib.rs §crate doc]; plus the standalone `perf/upscale/czscale.c` [local: perf/upscale/czscale.c].
- **mmap is a real shared buffer**: `Screen.fast`/`fast_pack` already pass `ctypes.addressof(c_char.from_buffer(self.out.mm))` into C, so C writes the framebuffer directly while the GIL is released — no Python copy in that direction [local: display.py §Screen.fast/§fast_pack]. The remaining copies are the three *inputs* (`part`, `rainbg`, `mask` cropped `tobytes()`) [local: display.py §Screen.fast line `pb, gb, mb = ...`].
- **ctypes call overhead is measurable at this call rate**: ZeroJ caches `ctypes.data` pointers because "making the ctypes object costs more than the C call" [local: dj/v132/czdj.py §_ptr].

### Inferences

- **Overlap model for Cyberspace**: one daemon worker; main thread draws frame N+1 while the worker composes frame N into the mmap'd dumb buffer; `sync()` before posting the next job and before any buffer the worker owns is mutated (ZeroJ's rule: copy the canvas rects only while the worker is idle [local: dj/v132/czdj.py §_render_dirty comment]). Because *all* output writes go through the C call, the GIL is free for the entire compose — measured overlap ≈ `max(draw, compose)` instead of `draw + compose` [local: 60FPS.md §6 Step 4].
- **C vs Rust**: no functional difference for ctypes consumers; Zig `cc` is already wired into `build.sh` and both `.c` and `.rs` exist. Prefer extending `native/czfast.c` (one build path, the deployed `.so` is built from it) unless the team wants Rust for safety — do not maintain both.
- **NEON**: AArch64 guarantees Advanced SIMD, so `-O3 -mcpu=cortex_a53` auto-vectorizes straight-line loops; the current `blend()` has `a==0/255` shortcuts that are branches [local: native/czfast.c §blend]. A branchless `((fg*a + bg*(255-a) + 127) / 255)` version vectorizes (needs a reciprocal-multiply or widening-multiply trick for exactness — verify against `test_czfast.py` 7/7 before adopting). `czscale.c` already avoids per-pixel division and memcpy's row runs — that's the right shape for SIMD [local: perf/upscale/czscale.c §doc]. Expect at most tens-of-percent on the compose line-item; the 27+14 ms send and ~90-call draw are order-of-magnitude bigger and are fixed by Q1/Q3 moves, not SIMD.
- **Pack**: `cz_pack_bgrx` already runs the full-frame pack at 0.64 ms PC (vs 3.33 ms PIL) — device ~2–4 ms, i.e. the `tobytes` fallback (Q3/60FPS Step 3) can be one pack call, not three crops [local: perf/lowres/run.txt; display.py §fast_pack].

### Gaps

- No device microbenchmark of the branchless/NEON blend variant (device off-limits).
- Python version on device matters for wheel availability of any future dependency (mem logs show python3.13 [local: dj/work/mem/mem2.log]) but the current plan needs no wheels.

## Q6. Concrete architecture and ordered plan for Cyberspace, with expected ms and risks

### Takeaway

Architecture: keep both outputs' present paths (fbdev panel untouched; DRM BGRX dumb buffer for HDMI), add a **worker-thread fused C composer** that takes a 640x360 base + full-res text/picture overlays + full-res rain/wet and writes one damage box straight into the mmap, with Python handing **pointers, not copies**. Ordered plan = 60FPS.md's Steps 0–5 unchanged in order (they were designed against the same measurements), with two research-driven amendments: the upscale must be C (`czscale.c`/fused, never PIL resize), and page flipping is an optional tear-fix, not a budget item. Expected key frames after the plan: HDMI list ~13 / entry ~12 / typing ~10 ms, both-screen ≈ max(screen) + ε ≤ ~18 ms.

### Cited Findings (design basis, all local unless noted)

- **Measured now** (device, 0.7.2): feed both 76.5 (panel 10.6, HDMI 48.8, forced frame 32.5) / entry 52.9 (8.6, 42.6) / compose 21.8 (4.6, 7.1); large HDMI scrolls 42–49 ms [local: STATUS.md §Device].
- **The both-screen gap is a send artefact, not Python**: `perf/compose/README.md` proves all instrumented stages are additive and the missing ~10 ms equals one full-frame HDMI send — the harness must pass the damage box, mask, warm `scr.old`, `rain_ok=False`, exactly as `ui.show()` does [local: perf/compose/README.md §Measured result/§Conclusion]. Note `ui.run` already passes these [local: ui.py §show].
- **Zero-copy gate failed** (`frombuffer`/`fromarray` all copy on this Pillow) → the send must keep a `tobytes` fallback; a 640x360 base is ~413 KB ≈ 2–3 ms vs 1.65 MB ≈ 27 ms full-body [local: 60FPS.md header; STATUS.md §60 fps work]. Sibling research found the likely cause (`"RGB"` isn't a Pillow `_MAPMODES` mode) and two sanctioned routes (`"RGBX"` retry or `Image.getim()` capsule pointers) [local: research_notes/Cyberspace 60 fps rendering/pillow_python_rendering.md §Q5].
- **60FPS.md's ordered plan and projections** (same tree): Step 1 cheap fixes → list ~95/entry ~50/typing ~17; Step 2 row tiles → ~65/~35/~17; Step 3 zero-copy send → ~20/~14/~12; Step 4 worker → ~13/~12/~10; Step 5 Option C only if a gap remains, key frame ≈ draw 4–10 + upscale 0.8–1.5 + overlay 0.3–0.8 + compose 3–6 → 8–16 ms [local: 60FPS.md §4/§6].
- **Already landed in the working tree**: List row-string cache; burst mask skip (full wet frame rebuilt 200 ms after last key); damage-only body→frame paste; native `cz_pack_bgrx/565` (rebuilt, *not deployed*); row-tile cache `tiles.py` (byte-budgeted 8 MB/page, 1.6–2.8× faster draw, pixel-identical) [local: STATUS.md §Code state].
- **Regression gates**: PC `ok panel 114` / `ok hd 114`; C tests 7/7; add an *incremental == full* pixel diff after key bursts; visual-check `perf.py full` [local: STATUS.md §Tests; 60FPS.md §6].

### The architecture (target state)

```
panel 320x170 (unchanged):  App.draw -> Screen.show -> cz_compose_565/cz_pack_565 into fb1 mmap
hdmi 1280x720:
  main thread:   FastDraw draws base at 640x360 (shapes/fills/pictures-small)
                 text() -> full-res himask cache hit -> overlay row appended (no PIL blit)
                 App.damage() -> one box
  worker thread: cz_frame(base640x360, overlays[], rain, wet, dst=mmap+box, box)
                 = nearest-upscale rows + overlay alpha blend + rain/mask compose, ONE pass
                 ctypes call (GIL released) ; sync() before next post
  present:       single dumb buffer (status quo) | optional PAGE_FLIP+event if tearing shows
panel stays full-res 320x170; rain full-res; pictures full-res overlays.
```

### Ordered plan with expected ms and risks

| # | Action | Expected HDMI key frame (list / entry / typing) | Risks & measures |
|---|---|---|---|
| 0 | Re-baseline `perf.py` on device after landed caches (row tiles, burst skip, damage paste) | current: ~48.8 / ~42.6 / ~7.1 (device numbers may already have improved) | device ownership handoff first [local: STATUS.md §Do not] |
| 1 | `restyle(masks_only=True)`; draw body straight into `frame` (skip 550k `frame.paste`); fix `Entry.draw` picture paste offset | ~40 / ~35 / ~12 | PC-verifiable via `test.py`; catch: picture paste must move to `frame` at `(x0+5, y0+y)` [local: 60FPS.md §6 Step 1] |
| 2 | Row tiles (landed — keep byte budget) + shift-and-patch scroll for Entry | ~25 / ~18 / ~12 | tiles are full-body width: sparse rows may cost more than glyph blits — measure `draw` per page [local: 60FPS.md §2] |
| 3 | **Send fix**: `cz_compose_*` with full-buffer pointers (retry `"RGBX"` gate or `getim()` capsule); one `tobytes`/`cz_pack` fallback only for changed buffers; kill the three `crop().tobytes()` | ~20 / ~14 / ~12 | gate already failed once for `RGB` — keep fallback; `rainstep` must stay ≪16.7 ms [local: 60FPS.md §5; pillow notes §Q5] |
| 4 | **Worker-thread compose** (ZeroJ `NativeOut` pattern: `_post` + `sync` + keep-alive; `HDINLINE` for tests) | ~13 / ~12 / ~10 | buffer-ownership rule: copy canvas only while worker idle; two screens → one worker, jobs serialized [local: 60FPS.md §6 Step 4] |
| 5 | **Option C** if draw still >16.7: 640x360 base + full-res text/picture overlays + fused `cz_frame` (C nearest upscale — `czscale.c` shape, **never PIL resize** — + overlay blend + rain compose in one pass, box at a time) | draw 4–10 + compose 4–8 → **8–16** | two coordinate grids (biggest refactor); overlay mask byte cap ~4 MB; `more.py` needs routing or PIL fallback; `test.py` HDMI frames change → visual review; wrap changes (78 vs 72 cols) [local: 60FPS.md §4/§6; perf/lowres/run.txt] |
| 6 | Optional: DRM **page flip** (2–3 dumb buffers + `PAGE_FLIP` event) | no budget change — tear-free scrolls only | only if tearing is visible; EBUSY → skip/third buffer; do *not* add before Steps 3–4 land [local inference from Q1 sources] |

**Explicitly rejected for now:** EGL/GLES render path, dispmanX (dropped in Bookworm), HVS overlay-plane compositing (needs device KMS confirmation + atomic + rain-layer solution to save ~1–3 ms), a second 2D library (sibling research: no off-the-shelf stack beats a cached-tile + C-compositor pipeline here) [local: pillow_python_rendering.md §Q1/§Q3]; [Source](https://pip-assets.raspberrypi.com/categories/1261-transitioning/documents/RP-006519-WP-1-Transitioning%20from%20Bullseye%20to%20Bookworm.pdf).

**Residual known hitch**: the after-burst frame (`restyle` + full wet send) lands ~20–25 ms after Steps 1+3 — one mild hitch when a typing pause ends; fixable later with mask-only recompose [local: 60FPS.md §6].

**Device note**: device owned by another session — run `perf.py` only when handed back; deploy `display.py` + rebuilt `libczfast.so` *together* [local: STATUS.md §Do not/§Code state].
