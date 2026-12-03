# Fast 2D rendering for a Python 3 + Pillow app on a Raspberry Pi-class ARM device (Cardputer Zero)

Scope: read-only research for Cyberspace 0.7.2 on Cardputer Zero (Debian 13 arm64, 320x170 panel + 1280x720 DRM HDMI, no X/Wayland assumed). No device was touched. Local facts cited as `[local: file §section]`; web facts as `[Source](URL)`. Benchmark numbers are only transferable when the machine/Pillow version is stated; otherwise they are labelled as directional.

Project baseline (from the supplied files): feed/entry `draw()` 37–50 ms at 720p, ~19–29 ms glyph blits + ~9–11 ms rain-mask paste; `tobytes` ~27 ms for the 1.65 MB BGRX body plus ~14 ms of `crop`s; panel under 16.7 ms, HDMI list scroll 42–49 ms, both-screen compose 21.8 ms. Row tiles are 1.6–2.8x faster in a prototype; zero-copy gate failed on all three `frombuffer`/`fromarray` variants. `60FPS.md` proposes Option C: 640x360 base + full-res text overlays + C compose. [local: 60FPS.md header/§1–5; STATUS.md 60 fps work; tiles.py; display.py; native/czfast.c; ui.py; cs.py]

## Q1. Which Python 2D stacks can actually beat Pillow here?

### Takeaway

Two replacements have credible, citable evidence of large text-speed wins — **skia-python** (aarch64 wheel, CPU raster + optional GPU, glyph caching inside Skia) and a **small C/Freetype or C row-compositor extension** (already present in the project as `libczfast.so`) — but neither removes the need to fix the send path first. On Debian 13 arm64 the practical install story is: `apt python3-*` (OpenCV, Cairo, pygame) and PyPI wheels for Skia/aggdraw/moderngl/pyglet; all are CPU-first for 2D unless you write a GLES/DRM path yourself. Aggdraw, Cairo, OpenCV and SDL/pygame are unlikely to beat a *cached* Pillow glyph-tile pipeline by themselves; their value is different APIs (image-backed surfaces, texture atlases, shared buffers), not magic speed.

### Cited Findings

- **Pillow (status quo, but version matters).** Its text cost is mostly layout + mask rasterisation, not per-pixel work: the classic profile was `draw_text -> getmask2 -> Font::getsize + Font::render`, with `getsize` and `render` each calling layout. A Pillow maintainer measured `ttf.getmask2("This is a speed test", "black")` at 24 px BASIC: Pillow 13.0.0 is **7x faster** than 9.2.0 (12.3.0 wheels 2x faster). No `FTC_Manager` glyph cache was ever added to Pillow. [Source](https://github.com/python-pillow/Pillow/issues/6618) — so before replacing Pillow, check the device's `PIL.__version__`; an upgrade may be a free 2–7x on text raster.
- **skia-python.** PyPI 144.1 ships CPython 3.9–3.15 wheels for Linux aarch64 (`manylinux_2_28_aarch64`), BSD-3-Clause; requires `libfontconfig1` + OpenGL/EGL (`libegl1`, `libegl-mesa0`, `libgl1-mesa-dri` on Debian). [Source](https://pypi.org/project/skia-python) [Source](https://github.com/skia-python/skia-python/blob/main/docs/install.rst) It has both a CPU **Raster** backend and GPU backends (Ganesh/Graphite, GLX and EGL since v87.9/v138); raster surfaces can be backed by a caller-owned `numpy.ndarray` (zero-copy surface memory). [Source](https://github.com/skia-python/skia-python/blob/main/notebooks/Canvas-Creation.ipynb) Text is `drawString()`/`drawTextBlob()`, with `TextBlob` batching immutable runs; Skia owns typeface/glyph caches. [Source](https://github.com/skia-python/skia-python/blob/main/notebooks/Drawing-Texts.ipynb) The author's 2020 Mac i7 microbenchmark (2 strings, 256x256, CPU only) was Pillow 7.2.0 **3.12 ms** vs skia-python 85.0 **91.6 µs** (~34x), explicitly attributed partly to font-load caching; not transferable to this Pi or current Pillow. [Source](https://cyberagent.ai/blog/research/computervision/14129) Independent desktop data show direct `SkCanvas.DrawText` is *slower* than a prebaked glyph atlas (Skia 1.6–3.1x the time of SpriteFont/FontStashSharp at 50–1000 labels); batching labels into one text blob helps only at large counts. [Source](https://github.com/vchelaru/SkiaGameRendering/blob/master/docs/performance/text.md) Memory: a full 1200x900 RGBA8888 canvas costs ~4.12 MB resident; a whole-page read materialises a copy (~7 MB). [Source](https://raw.githubusercontent.com/l7aromeo/meo-skia-canvas/HEAD/docs/performance.md)
- **aggdraw.** PyPI 1.4.1 (Dec 2025) publishes `manylinux_2_27/28_aarch64` wheels for CPython 3.11–3.14; MIT-style AggDraw licence plus permissive AGG 2.0 licence; CPU-only AGG, draws into a PIL image (or `L/RGB/RGBA/BGR/BGRA` memory) and needs `flush()`; has `aggdraw.Font(file, size)` TTF text and `textsize()`. [Source](https://pypi.org/project/aggdraw) [Source](https://aggdraw.readthedocs.io/en/latest) piwheels also has armv6l/armv7l wheels for Bookworm/Trixie. [Source](https://www.piwheels.org/project/aggdraw) No credible published speed win over cached Pillow text was found; AGG's strength is high-quality AA paths/shapes, not a terminal text pipeline.
- **PyCairo.** `pip install pycairo` needs cairo headers on Linux (wheels are Windows-only); Debian has `python3-cairo`/`libcairo2`; LGPL-2.1-or-MPL-1.1. [Source](https://pypi.org/project/pycairo) CPU raster; `ImageSurface.create_for_data()` accepts writable buffers, useful for a shared-memory surface; toy text API (no shaping; Pango via PyGObject for real text). [Source](https://github.com/pygobject/pycairo/blob/main/NEWS) A measured skill doc reports ~58k anti-aliased circles/s at 800x600 on a desktop CPU and that Cairo renders on one CPU core; treat as provisional, not a Pi benchmark. [Source](https://github.com/oaustegard/claude-skills/blob/main/plugins/media-processing/skills/drawing-with-pycairo/SKILL.md) No basis to expect it to beat cached Pillow tiles for this UI.
- **OpenCV (`cv2`).** Debian 13 ships OpenCV 4.10.0 via `apt install python3-opencv`; PyPI 4.x/5.x publish cp37-abi3 aarch64 manylinux wheels (`opencv-python[-headless]`); Apache-2.0 since 4.5. [Source](https://www.golinuxcloud.com/install-opencv-on-debian/) [Source](https://pypi.org/project/opencv-python) [Source](https://www.issoh.co.jp/tech/details/1344/) Images are numpy arrays (BGR, zero-copy from C++ side), so `cv2.resize(..., interpolation=cv2.INTER_NEAREST)`/blends never need Pillow `tobytes`. But 4.x `putText` only has built-in Hershey vector fonts (no DejaVu, no real TTF); 5.x switched `putText` to a TrueType engine. [Source](https://www.issoh.co.jp/tech/details/1344/) Good for pixel ops/scaling/compose, not for replacing the app's text renderer.
- **pygame / SDL2.** On a KMS-only Debian system, the distro `python3-pygame` linked against system SDL2 can use `SDL_VIDEODRIVER=kmsdrm` (needs `dtoverlay=vc4-kms-v3d`, `libgbm1 libegl1 libgles2-mesa`, `video`/`input`/`render` groups); pip-wheel SDL may not include KMSDRM, and multi-display/device-index support is weak (`SDL_KMSDRM_DEVICE_INDEX`, `SDL_KMSDRM_CONNECTOR_INDEX`). [Source](https://dontpressthat.wordpress.com/2025/09/20/bookworm-drm) [Source](https://github.com/pygame-community/pygame-ce/issues/1597) Plain `pygame.display`/`Surface.blit` is CPU; SDL maintainers state HW blitting is gone — acceleration requires `SDL_Renderer`/OpenGL. [Source](https://github.com/pygame/pygame/issues/3081) SDL_ttf re-rasterises text per call unless you cache surfaces/textures; a glyph atlas texture + `SDL_SetTextureColorMod` is the standard fast path. [Source](https://stackoverflow.com/questions/29064904/how-to-render-fonts-and-text-with-sdl2-efficiently) Licences: SDL2 zlib, pygame LGPL, SDL_ttf zlib. Overall a risky display rewrite for two screens.
- **pyglet / moderngl (GLES).** `pyglet.options['headless'] = True` creates no window and needs EGL drivers; pyglet 2 supports `gles2/gles3` backends. [Source](https://pyglet.readthedocs.io/en/latest/programming_guide/options.html) ModernGL's `moderngl.headless_context()` uses Mesa **surfaceless EGL** on Linux, no X/Xvfb; needs `libegl1 libegl-mesa0 libgl1-mesa-dri`, falls back to llvmpipe with no GPU. [Source](https://moderngl.readthedocs.io/en/latest/) Note ModernGL requires GL 3.3+ (desktop GL); Pi vc4/v3d provides GLES 3.1 / GL 2.1, so a Pi GLES path would be pyglet/raw GLES, not stock ModernGL. Text still needs your own glyph atlas/shader; getting GLES output onto a DRM scanout buffer needs EGLImage/dma-buf import and DRM master — a large rewrite. [Source](https://moderngl.readthedocs.io/en/stable/topics/context.html) [Source](https://github.com/raspberrypi/linux/issues/6867)
- **numpy-based.** `np.asarray(PIL_image)` / `Image.fromarray(array)` copy on this Pillow (see Q5); once data is in numpy, `cv2`/numpy vectorised ops are fast but per-glyph work is still per-call. On one measured desktop Pillow benchmark, bulk pixel access was `getpixel` 594 ms, `load()` 65.9 ms, numpy 55.0 ms for the same workload (ratios matter, not absolutes). [Source](https://pillowpython.com/reference/image) Pillow's own `point()` is a C loop and is the recommended bulk-mapping primitive. [Source](https://pillow.readthedocs.io/en/latest/reference/PixelAccess.html)
- **Small C extension (path already in-tree).** `native/czfast.c` is plain C compiled with Zig to aarch64 and loaded with `ctypes`; `ctypes` releases the GIL during the C call, which is the basis of ZeroJ's worker-thread present. [local: 60FPS.md §1, §6 Step 4; STATUS.md code state; native/czfast.c]
- **Third-party fast text (niche).** `imagetext-py` (Rust/rusttype/tiny-skia, MIT) claims to beat Pillow in most of its author's cases but publishes no benchmark table yet; emojis are fetched online at runtime. Not a safe dependency here. [Source](https://github.com/nathanielfernandes/imagetext-py) A Freetype-cache PoC in the Pillow performance issue reported ~346 µs vs 4.13 ms Pillow 9.2 for plain text (not apples-to-apples), which is the same order of win a cached glyph atlas gives. [Source](https://github.com/python-pillow/Pillow/issues/6618)

### Inferences

- The biggest wins are architectural (fewer Python/PIL calls, no per-frame full-frame copies, overlap of send and draw), not a different 2D library. A C compositor extension already exists, so extending it is the lowest-risk way to get C-speed blits/atlas text.
- Skia is the one off-the-shelf stack with both an aarch64 wheel and a documented, internally cached text path; its CPU raster backend also supports caller-owned memory, which fits a low-res-base + full-res-overlay design. But adopting it means rewriting `FastDraw` (including its rain-mask semantics) and still solving output/readback.
- Check Pillow version first: if the device is on Pillow ≤12, a Pillow upgrade is a cheap text-speed experiment with zero API risk; if it is already 13.x, do not count on further free gains.
- Aggdraw/PyCairo/OpenCV/pygame each solve part of the problem but none has a documented speed advantage for *cached* monospace rows on this exact workload; recommending a wholesale switch would be speculation.

### Gaps

- No Pi-class benchmark of skia-python, aggdraw, Cairo, pygame or OpenCV drawing 22 lines of 21–28 px DejaVu Sans Mono into a 1280x720 frame with alpha masks was found. All cross-library numbers above come from other machines/versions.
- The device's actual `PIL.__version__` is not in the supplied files; the 7x text improvement only applies if it is older than 13.0.
- No published arm64 memory/RSS figure for skia-python on a small-RAM board was found; only the general canvas costs above.

## Q2. How to remove per-glyph `draw_bitmap`/mask cost (atlas, tiles, dirty rects, scroll-copy, buffering)

### Takeaway

The cheapest structural fix is to stop drawing glyphs per frame at all: cache at the *row/line* level (RGB tile + matching L mask tile), keep the rain mask in the tile, and hand the C compositor packed rows. For scrolling, shift-copy the existing body/mask and redraw only newly exposed rows. Dirty boxes/cells are already roughly as fine as the app's honest damage box, so a cell grid is not the next bottleneck.

### Cited Findings

- FreeType's own FAQ states that loading glyph outlines is slow for scalable formats and "any decent text-rendering sub-system must be capable of caching glyph data"; it offers `FTC_SBitCache` for lots of small bitmaps. [Source](https://freetype.org/freetype2/docs/ft2faq.html) [Source](http://freetype.org/freetype2/docs/reference/ft2-cache_subsystem.html)
- The canonical glyph-atlas pattern: cache key = (font ID, glyph ID, size), rasterise on miss, then copy from an atlas texture; line-level caching is an alternative, but for a terminal-like grid with frequently changing content the glyph/atlas level is the better memory/speed trade-off. [Source](https://www.warp.dev/blog/adventures-text-rendering-kerning-glyph-atlases) SDL_ttf's built-in cache is basic; texture atlases + one quad per glyph + `SDL_SetTextureColorMod` for colours are standard. [Source](https://www.studyplan.dev/sdl2/sdl2-text) [Source](https://discourse.libsdl.org/t/renderer-vs-sdl-gpu-for-text-rendering/31977)
- For a *static* text set, caching a whole rendered line/string texture beats a glyph atlas (fewer draw calls); for dynamic text, per-glyph atlas wins. [Source](https://stackoverflow.com/questions/29064904/how-to-render-fonts-and-text-with-sdl2-efficiently) That maps exactly to Cyberspace: list rows are static strings → **row tiles**; Compose text changes per keystroke → glyph/line cache.
- Skia's `TextBlob` is the analogous "immutable pre-shaped run" cache; batching many labels into one blob helps at high label counts. [Source](https://github.com/skia-python/skia-python/blob/main/notebooks/Drawing-Texts.ipynb) [Source](https://github.com/vchelaru/SkiaGameRendering/blob/master/docs/performance/text.md)
- In-tree evidence: `tiles.py` renders each List row / Entry line once into an RGB + L tile pair using `FastDraw` itself (bit-identical), keyed by `cs.look() + (id(F), id(FB))`, byte-budgeted (4 MB per stamp, 8 MB across two screens), giving 1.6–2.8x faster draw with identical frames and rain masks; it falls back to plain draw for side-effecting `fill` lists. [local: tiles.py; STATUS.md code state] `60FPS.md §2` estimates feed draw 37–50 → 10–16 ms from row tiles alone, but Entry (~22 lines) only ~30–40 ms, hence the need for shift-and-patch or Option C.
- `FastDraw` already caches each text string's L mask (`cache`, `MAX=600`), but still pays one `bitmap()` blit + one `mask.paste()` + `_hit()` per call; the per-frame cost is call count, not rasterisation. [local: cs.py `FastDraw.text`] `ui.App.part`/`damage()` already cache parts by signature and reduce damage to a bounding box of changed ops; a scroll legitimately reports the whole body, so damage granularity is not what makes scrolls slow. [local: ui.py `part`, `damage`; 60FPS.md §1, §2]
- `perf/scrollcopy` (shift-and-patch) and `perf/rowcache` prototypes exist; rowcache's `CAP=400` is a memory bug at HDMI tile size (~126 MB) and must be a byte budget. [local: STATUS.md 60 fps work; 60FPS.md §6 Step 2]
- C-side packed rows (ZeroJ `cmix_box` / `cmix_ov`, 32-byte ops incl. pointer) are the proven pattern for collapsing many PIL calls into one C call; `czdj.py:_ptr` caches `ctypes.data` because making the ctypes object costs more than the C call. [local: 60FPS.md §1, §3]
- Worker-thread overlap: `ctypes` drops the GIL for the C present; ZeroJ's `NativeOut._post`/`sync` turns `draw + send` into `max(draw, send)`. [local: 60FPS.md §1, §6 Step 4]

### Inferences

- Row tiles are the right first move for List; for Entry, either shift-and-patch or full-res text overlays are needed, because tiles make the blits wider even though there are fewer calls.
- Glyph-atlas work is only worth it for genuinely dynamic text (Compose, clock, byte counter); static labels are better as full-string tiles.
- Dirty cells (8x8 grid) are redundant while `damage()` is already an honest union of changed op boxes; the win is making the send cheap, not making the box smaller.

### Gaps

- No measured number for `perf/scrollcopy` on the device is in the supplied files; the 6–8 ms estimate in `60FPS.md §2` is arithmetic from measured crop costs.
- No benchmark comparing a Freetype-C glyph atlas vs PIL cached-string masks on this specific ARM CPU.

## Q3. Can the Pi GPU help a 720p text UI without X? (vc4/EGL/GLES, DRM planes, scaling)

### Takeaway

Yes in principle, but almost none of it helps a *text* UI cheaply. The VC4 hardware video scaler (HVS) can scale and composite DRM planes in hardware with no X server, so a low-res base scaled by the display controller is possible; however, EGL/GLES/GPU rasterisation still needs a custom DRM/EGL/GBM integration and readback or buffer sharing, and measured projects show only modest CPU gains for 2D UI. For this app the C nearest-upscale + `mmap` to a dumb buffer is simpler and already proven in-tree.

### Cited Findings

- Kernel docs: the vc4 driver's **HVS** does translation, scaling, colourspace conversion and compositing of framebuffer pixels into the Pixel Valve FIFO at system-clock rate; each DRM plane is an HVS layer. [Source](https://docs.kernel.org/gpu/vc4.html) A Raspberry Pi engineer states the HVS will compose multiple planes onto HDMI in real time, and that introducing EGL/GL slows composition unless effects are needed. [Source](https://forums.raspberrypi.com/viewtopic.php?t=345953)
- Pi 4 exposes 1 primary + 1 cursor plane per CRTC and 16 overlay planes; Kodi uses two planes (video + RGBA GUI); a single app must be DRM master. [Source](https://forums.raspberrypi.com/viewtopic.php?t=332651) Pi 5 VC6 restricts some scanout-framebuffer exports (`drmModeGetFB2` EINVAL for hardware overlays), so plane tricks are not portable across boards. [Source](https://github.com/raspberrypi/linux/issues/6867)
- DRM dumb buffers are CPU-mappable but "GPU access to these buffers is often not possible"; for hardware-accelerated rendering Mesa/OpenGL via GBM/EGL is required. [Source](https://manpages.debian.org/testing/libdrm-dev/drm-memory.7.en.html) LVGL's DRM driver documents the same three rungs: dumb buffer (no HW accel), GBM (allocation only), EGL (real GLES). [Source](https://lvgl.io/docs/open/integration/embedded_linux/drivers/drm)
- Headless EGL works without X: `moderngl.headless_context()` uses Mesa surfaceless EGL on Linux; pyglet `headless=True` needs EGL-capable drivers; raw DRM/GLES examples (`kmscube`, `rpi-opengl-without-x`) require `dtoverlay=vc4-kms-v3d`, `video`/`render` group membership and correct `/dev/dri/cardN` selection. [Source](https://moderngl.readthedocs.io/en/latest/) [Source](https://pyglet.readthedocs.io/en/latest/programming_guide/options.html) [Source](https://drgeoffathome.wordpress.com/2020/02/03/opengl-without-x-on-raspberry-pi-4-part-1/)
- Measured reality check: HelixScreen on Pi 5 (V3D) measured same binary with software vs EGL presentation: CPU 39.7% → 24.7%, throughput +24%, RSS +16 MB; on a Mali board throughput +91% at +70 MB RSS. Even its GPU draw units were unusable upstream. [Source](https://github.com/prestonbrown/helixscreen/blob/main/docs/devel/GPU_ACCELERATION.md) An X/GLamor-vs-Wayland study on a Pi Zero found X+GLamor slower than CPU-only while Wayland-native was fine. [Source](https://symbolibre.org/graphics-acceleration-on-the-raspberry-pi-zero.html)
- Pi Zero 2 W on Bookworm: full KMS is required; `vc4-fkms-v3d` gives no HW acceleration. [Source](https://forums.raspberrypi.com/viewtopic.php?t=378181) Pi 4-series HDMI modes need 2 pixels/clock, which filters odd-timing modes (often falling back to 1280x720). [Source](https://www.raspberrypi.com/documentation/computers/config_txt.html)
- In-tree: `display.Drm` already creates a dumb buffer, `mmap`s it, sets a 1280x720 60 Hz mode with raw ioctls, and `cz_compose_bgrx` writes straight into that mapping; no X/Wayland dependency. [local: display.py `Drm`, `Screen.fast`; native/czfast.c]

### Inferences

- Hardware plane scaling could replace the C 2x upscale of a 640x360 base, but only by taking over DRM plane setup (and giving up the app's own rain plane/compositing) — a much bigger leap than extending `czfast.c`.
- GLES text rendering does not remove the FreeType/atlas cost; it just moves the blits to textured quads, while adding EGL init, shader, texture-upload and readback/present complexity. With measured +24% throughput on a Pi 5 for a mature stack, expecting 60 fps from a GLES rewrite on a Zero-class board is not supported.
- Keep the GPU out of the design unless the HVS-plane path is explicitly measured after the CPU path is already under budget.

### Gaps

- No device verification that this card exposes usable overlay planes or a working `vc4-kms-v3d` setup; the task forbids touching the device.
- No benchmark of HVS plane scaling vs the C nearest upscale on this board.

## Q4. Low-res base + full-res overlays: formats, libraries, what stays sharp

### Takeaway

Render flat chrome/background at half resolution, keep text/pictures/rain at full resolution, and composite per dirty box in C (the ZeroJ/Option C design). The simplest formats are RGB/RGBA or RGBX 4-byte base buffers, L masks, and BGRX/XRGB8888 or RGB565 output; text masks must be rasterised at final resolution — never upscale glyph masks, or they lose the sharpness that is the whole point.

### Cited Findings

- `60FPS.md §4` specifies `cz_frame(base, bw, bh, s, overlays, rain, wet, dst, box)`: base nearest-upscaled by `s=2`, text as full-res `(text, id(font), fill) -> (bytes, w, h)` mask cache, pictures as full-res RGBA overlays, rain full-res behind; expected draw 4–10 ms, upscale ~0.8–1.5 ms, overlay blend ~0.3–0.8 ms, compose+send ~3–6 ms; at 4x the separators/bars visibly chunk, at 2x they read as slightly thicker lines. [local: 60FPS.md §4]
- ZeroJ's `hd_frame`/`hd_blit` nearest-scales dirty cells and `hd_over` blends overlays only inside dirty cells, with a shadow frame for flicker-free present; `himasks` caches full-res L masks by `(text, id(font))` with a byte cap. [local: 60FPS.md §1]
- Skia raster surfaces are BGRA/N32-style 4-byte pixels and can be created directly over caller-owned `numpy` memory; `drawImageRect` with nearest filter is the equivalent upscale if you move to Skia. [Source](https://github.com/skia-python/skia-python/blob/main/notebooks/Canvas-Creation.ipynb) Cairo `ImageSurface` is ARGB32-premultiplied with `create_for_data()` over a writable buffer; OpenCV uses BGR numpy arrays with `INTER_NEAREST` resize. [Source](https://github.com/oaustegard/claude-skills/blob/main/plugins/media-processing/skills/drawing-with-pycairo/SKILL.md) [Source](https://docs.opencv.org/4.x/db/dd1/tutorial_py_pip_install.html) DRM dumb buffers accept XRGB8888 or RGB565 for scanout. [Source](https://lvgl.io/docs/open/integration/embedded_linux/drivers/drm)
- FreeType hinting distorts glyph metrics, so measuring/scaling glyphs after rasterisation is unreliable; render at the target pixel size. [Source](https://freetype.org/freetype2/docs/ft2faq.html) Warp's atlas likewise keys on (font ID, glyph ID, size) and lets the rasteriser do scaling because it is crisper than GPU nearest/bilinear upscaling. [Source](https://www.warp.dev/blog/adventures-text-rendering-kerning-glyph-atlases)
- Panel side stays full 320x170; only HDMI (`BIG`) takes the split path; `S()` already rounds most chrome to even numbers, which suits 2x. [local: 60FPS.md §4; ui.py `S`, `setup`]

### Inferences

- Keeping the rain full-res is essential: it is a separate visual layer, and scaling it would change its drop speed/appearance; Option C already does this.
- For a half-res base, flat theme fills are pixel-identical; only 1-px lines/selection bars change, and they land on a 2-pixel grid. Text/pictures must stay full-res — moving them to the base would defeat the design.
- A C nearest-upscale is ~a few MB of memory traffic and is the lowest-risk way to get the visual benefit; HVS plane scaling is an optional later optimisation.

### Gaps

- No device visual diff of the 59 `test.py` frames under Option C; `60FPS.md §4` explicitly says HDMI frames will change and need visual review.
- No measured comparison of 2x vs 4x base legibility on this panel/TV.

## Q5. Pillow zero-copy pitfalls and feeding a C compositor without `tobytes`

### Takeaway

The failed gate is explained by Pillow's mode restriction: `frombuffer` only memory-maps `_MAPMODES = ("L","P","RGBX","RGBA","CMYK","I;16",...)`; **"RGB" is not in that list**, so `frombuffer("RGB", ...)` always goes through `frombytes` and copies. Even with a mappable mode the image is marked `readonly=1` and the first draw clones the buffer; the read/write PR was never merged. The supported way to give C a pointer to Pillow's own pixels is `Image.getim()` (capsule) unpacked in a C extension — no shared buffer or `tobytes` needed.

### Cited Findings

- Pillow source: `frombuffer` maps only when `args[0] in _MAPMODES`, sets `im.readonly = 1`, otherwise falls through to `frombytes`; docs say "Not all modes can share memory; supported modes include L, RGBX, RGBA, and CMYK". [Source](https://github.com/python-pillow/Pillow/blob/main/src/PIL/Image.py) [Source](https://pillow.readthedocs.io/en/stable/reference/Image.html)
- Pillow issue #2973: a `frombuffer("L")` image reflects external writes while readonly, but `ImageDraw.Draw(...).rectangle` copies the buffer into a private image; maintainer wiredfool: "The memory map that Pillow performs is a read-only map. At the point where the draw command happens, Pillow copies the buffer into a read/write image object." [Source](https://github.com/python-pillow/Pillow/issues/2973)
- PR #2980 ("Allow new-style buffer interfaces to be read/write") was **closed 2025-06-12 with `merged_at: null`**; issue #6768 confirms `im.readonly = 0` appears to work but "is not really supported behaviour", with warnings about concurrent access. Do not rely on it for production. [Source](https://api.github.com/repos/python-pillow/Pillow/pulls/2980) [Source](https://api.github.com/repos/python-pillow/Pillow/issues/6768) Issue #10235 shows unsanctioned in-place writes into read-only mapped memory can segfault/corrupt the source buffer. [Source](https://github.com/python-pillow/Pillow/issues/10235)
- `Image.core.ImagingCore.id` and `unsafe_ptrs` were removed in Pillow 12; the documented replacement is `Image.Image.getim()`, which calls `load()` and returns a **PyCapsule** pointing to the internal `ImagingMemoryInstance`. [Source](https://pillow.readthedocs.io/en/stable/deprecations.html) [Source](https://github.com/python-pillow/Pillow/blob/main/src/PIL/Image.py) A Cython/C-extension case study explains unpacking that capsule and casting to `UINT8**`/`INT32**` (`image8`/`image32` fields) to reach the actual pixel rows. [Source](https://blog.ty-porter.dev/development/raspberry%20pi/2025/11/08/bridging-python-cpp.html)
- `Image.fromarray(numpy_array)` calls `tobytes()` when the array is non-contiguous and then `frombuffer`; even when contiguous, numpy-side `np.asarray(im)` uses Pillow's `__array_interface__`, which renders to bytes. [Source](https://pillow.readthedocs.io/en/stable/reference/Image.html) [Source](https://github.com/python-pillow/Pillow/issues/4064)
- Pillow 11.2 added Arrow support (`fromarrow`, `__arrow_c_array__`) with a C-level read-only flag and single-block allocation; it is another *read-only* zero-copy import path, not a writable one. [Source](https://api.github.com/repos/python-pillow/Pillow/pulls/8330) [Source](https://github.com/python-pillow/Pillow/blob/main/src/PIL/Image.py)
- In-tree: `Screen.fast`/`fast_pack` already obtain a raw pointer to the DRM/fbdev `mmap` with `ctypes.addressof(ctypes.c_char.from_buffer(self.out.mm))`, but still call `part.tobytes()`, `rainbg.crop(box).tobytes()` and `mask.crop(box).tobytes()` per box before `cz_compose_*`. [local: display.py `Screen.fast`, `fast_pack`; 60FPS.md §5]
- `cz_compose_bgrx`/`cz_compose_565` already accept full pointers + strides + box coordinates; they were written to accept full-frame pointers without Python crops. [local: native/czfast.c; 60FPS.md §5]

### Inferences

- **First action:** rerun the write-through gate with `"RGBX"` and 4 bytes/pixel (or `"RGBA"`/`"L"`), before concluding zero-copy is impossible. With `"RGB"` the gate was guaranteed to fail regardless of Pillow version. If switching the app's frame buffers to RGBX also passes the write-through check, the C compositor can read the same 4-byte buffer (BGRX is RGBX byte-swapped; adjust the 4th byte or add an `X` channel).
- If `readonly=1` still blocks drawing into the shared buffer, the clean supported route is the opposite direction: keep PIL's own images, add a tiny C helper in `libczfast.so` that accepts the `Image` object, calls `PyCapsule_GetPointer(PyObject_CallMethod(im, "getim", NULL), ...)` and passes `image32`/`image8` row pointers straight to the compose function. Zero Python copies, no unsupported `readonly` flag, and `load()` guarantees the pixels are materialised.
- The `mmap` of the framebuffer is already a real shared buffer: C can write into it directly; the missing piece is sourcing the *other* two inputs (part and mask) without `tobytes`.
- `tobytes()` fallback should be at most one copy per actually-changed buffer, and the 640x360 base reduces even that to ~413 KB (2–3 ms). [local: 60FPS.md header, §5]

### Gaps

- The device's Pillow version is unknown; the `getim()` capsule API is documented in Pillow 12/13 but availability on the exact device build needs the one-line `hasattr(Image.Image, "getim")` check (read-only, no device changes).
- No test has confirmed that writing C-side into a Pillow-owned `image32` buffer while `ImageDraw` also draws into it is race-free; `load()`/single-thread ordering must be enforced.
- No public benchmark quantifying `tobytes()` vs capsule-pointer handoff on this ARM CPU; the ~27 ms figure is from the device measurements in the local files.

## Q6. Prioritised, low-risk path from the current app

### Takeaway

Follow the existing 60FPS.md order but insert two cheap checks first: (a) verify Pillow version and the `"RGBX"` zero-copy gate, (b) adopt row tiles with a byte budget. Then fix the send (full-buffer `cz_compose_*` or capsule pointers), overlap send with draw on a worker, and only then consider Option C / Option B. Do not adopt a new 2D stack or GLES until the CPU path is measured at <16.7 ms.

### Cited Findings

- Current ordering in `60FPS.md §6`: Step 0 re-baseline; Step 1 cheap fixes (`restyle(masks_only=True)`, draw straight into `frame`, skip `frame.paste`); Step 2 row tiles + shift-and-patch; Step 3 zero-copy send; Step 4 worker thread; Step 5 Option B or C only if a gap remains. Expected key frames after Step 3: list ~20 ms / entry ~14 / typing ~12; after Step 4: ~13 / ~12 / ~10. [local: 60FPS.md §6]
- Step 1 details: `ui.App.draw` can draw with `Draw(self.frame)` and `d.clip` at body coordinates; `Entry.draw`'s picture paste into `app.img` must move to `frame` at `(x0+5, y0+y)`. [local: 60FPS.md §6; ui.py `draw`; cs.py `Entry.draw`]
- Step 2: adopt `perf/rowcache/rowcache.py`; replace `CAP=400` with a byte budget; a whole feed page is ~6 MB, an entry window ~3 MB. [local: 60FPS.md §6; tiles.py]
- Step 3: `cz_compose_*` already takes full pointers + strides; the key-burst path goes through `cz_pack_*`. [local: display.py; native/czfast.c; 60FPS.md §5]
- Step 4: ZeroJ `NativeOut._post`/`sync` with `threading.Condition`; `ctypes` drops the GIL during the C call; keep inline mode for `test.py`. [local: 60FPS.md §1, §6]
- Regression gates: PC `ok panel 114` / `ok hd 114`; C tests 7/7; add an *incremental == full* pixel-diff after key bursts; visual-check `perf.py full`. [local: STATUS.md Tests; 60FPS.md §6]
- Ownership constraint: device is owned by another session; do not deploy/restart until the user confirms it is free. [local: STATUS.md Do not; 60FPS.md device note]

### Inferences

- Recommended concrete order: 0) print `PIL.__version__` and rerun the gate with RGBX; 1) cheap draw fixes; 2) row tiles (byte-budgeted) + Entry shift-copy; 3) raw-pointer handoff (capsule or RGBX shared buffer) with the existing `tobytes` fallback; 4) worker thread; 5) Option C only if fixed pixel work still dominates, Option B if call count still dominates. This is also the order that preserves bit-identical PC tests longest (Steps 1–2 are PC-verifiable).
- A Pillow upgrade is a worthwhile side experiment at Step 0 because upstream reports 7x faster text rasterisation in 13.0; it changes no app code and may shrink the glyph-blit line item.
- Skia/aggdraw/Cairo/pygame/OpenCV are fallback options, not the critical path; keep them out of the main branch until a measured gap remains after Step 4.
- The GPU/HVS route is a follow-up after the CPU pipeline is under budget; if used at all, prefer hardware plane scaling of the low-res base over GLES text rendering.

### Gaps

- No device time is available in this task, so all projected timings after Step 2 remain arithmetic from the supplied measurements, not verified results.
- The exact Python version on the device (needed for aggdraw/skia wheel compatibility: aggdraw ≥3.11, skia 3.9+) is not in the supplied files.
