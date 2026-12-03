# Cyberspace — coordination status

**Date:** 2026-12-03
**For:** the other session / whoever picks this up
**Device:** Cardputer Zero (SSH to your own board)
**Project:** this repository

## Device — testing now

- The user requested device testing. Cyberspace **0.7.2 is running on both
  screens** (real feed, `v0.7.2` on panel + HDMI); the launcher is paused (`T`)
  and the app owns HDMI. No ZeroJ/CLI app is running.
- `Esc` twice quits; `cz-cyberspace` then starts `cz-hdmi-mirror` and returns
  the launcher home to both screens.
- Latest device test: **`ok hd 114`** (with the new `display.py` +
  `libczfast.so` pair deployed).
- Both-screen key-frame measurement (fresh app per variant, 15 keys each,
  panel 320x170 + HDMI 1280x720, rain paused as in a key burst):

| page | both | panel only | HDMI only | forced frame |
|---|---|---|---|---|
| feed | 76.5 ms | 10.6 | 48.8 | 32.5 |
| entry | 52.9 ms | 8.6 | 42.6 | 52.1 |
| compose | 21.8 ms | 4.6 | 7.1 | 10.9 |

- The panel is comfortably inside 16.7 ms; HDMI compose is 7.1 ms. The two
  remaining above-budget cases are **large HDMI scrolls** (full-body draw/send,
  42–49 ms) and the **both-screen compose frame** (21.8 ms). The scroll-copy /
  low-res workers are on these.
- When testing is done, do not leave the test app on the device: quit it, or
  coordinate with the 303 synth session before handing the device back. Do not
  interfere with the 303 session outside a test.
- Earlier launcher/CLI/ZeroJ restarts were an attempt to restore the desktop
  before the 303 ownership was known; do not repeat them.

## Code state

- Version `0.7.2` in `cs.py`.
- Both screens redraw on every change (the temporary 10 Hz panel throttle was
  removed).
- Panels/HDMI text sizes are independent: `PREF["size"]` / `PREF["size_hdmi"]`,
  seven steps.
- Fn+1/2 = panel size, Fn+3/4 = HDMI size (`f1`..`f4`); Sym+R/T = current screen;
  More has both explicit size menus.
- Performance changes in the working tree (PC tests passing):
  - `List` row strings (`post_row`/`summary`/`clean`) cached per item.
  - During a key burst, rain and mask work are skipped on **both** screens; a
    full rain-corrected frame is rebuilt 200 ms after the last key.
  - Body mask writes are clipped to the body; parts to their box; clipped
    lines also clamp their endpoints.
  - Damage-only body→frame paste: the 962x572 body is copied into the frame
    only in boxes whose draw ops changed (full on first/page/theme/size/scroll).
  - Native `cz_pack_bgrx` / `cz_pack_565` fast pack for the no-rain key path
    (`Screen.fast_pack`), so the panel/HDMI send box is packed in C rather than
    PIL. `native/libczfast.so` was rebuilt locally for aarch64; **not deployed**.
    The C tests pass 7/7 (`native/test_czfast.py`).
  - Row-tile cache (`tiles.py`): each List row / Entry line rendered once into an
    RGB+mask tile; byte-budgeted at 8 MB/page. Prototype: 1.6–2.8× faster draw,
    pixel-identical frames and rain masks.
  - Esc-ask reset on size keys; HDMI reconnect backoff; OSError handling in
    `Screens.sync`; theme preview restyle; picture width snapshot; Compose pop.
- Deployment pairing: deploy `display.py` and the rebuilt `libczfast.so`
  **together**. The old `libczfast.so` has no `cz_pack_565`; the new
  `display.py` then falls back to pure PIL (correct but slower).
- Native compositor `native/czfast.c` → `libczfast.so` (aarch64, built with
  Zig), loaded by ctypes in `display.py`, with PIL fallback.
- Old `cyberspace.v04` and the separate `cz-website` web app are removed from
  the device and the tree; `/usr/local/bin/cz-cyberspace` is synced with the
  app-folder script.

## Tests

- PC: `ok panel 114` and `ok hd 114` with the current tree, including the
  frame-damage paste and the native-pack path (PC uses the PIL fallback because
  the aarch64 `.so` is not loaded there).
- C: `native/test_czfast.py` 7/7 (compose, 565, pack_bgrx, pack_565, random).
- Device: the headless run from the in-flight command is the pending result.
  Earlier 0.7.1 device run was `ok hd 115`; the 0.7.2 Fn handler passed a
  device check (`ok fn panel/hdmi`).

## 60 fps work

- **Text raster is now cheap.** `cs.FastDraw.text` builds a new line from cached per-glyph
  masks (`_compose`) for the monospaced font, with Pillow's own pen rounding; verified
  pixel-identical to `ImageDraw.text` at 12/15/20/21 px on Pillow 11.1.0 (device) and 13
  (PC), 4 pixels different at 11 px. Compose draw 14.7 → 9.3 ms, panel draw 9.5 → 5.9 ms.
- **The footer's "4/20" is its own part and freezes during a key burst**, so a selection
  move no longer redraws the footer or stretches the damage box to the full screen. Burst
  damage boxes are now one or two rows (165 px tall) instead of the whole body.
- **Latest device numbers (0.7.3, live):** in-page selection move **11.7 ms (85 fps)
  both screens**; page step **34.8 ms** (was 40.7); typing/compose 16.8 ms; entry
  19.1 ms; averaged feed key 28 ms. Feed draw 12.3, send 3.0, panel draw 6.0, setup 0.8.
- **Idle prefetch:** a List builds the next row's tile while the app is idle (>50 ms since
  the last key), so a page step usually finds it cached. The C recolour now does two
  pixels per 64-bit compare.
- **Panel page steps shift too:** the panel body (TOP..BOT) moves the same way as the HDMI
  body, and list pages clear only the body on both screens. The idle prefetch now builds
  the next row for both layouts, so the shift can engage without a tile build.
- **Settings moved** to `~/.config/cyberspace/{config,ui}.json` with a copy-once migration
  from `~/.config/cardputerzero/` (legacy kept; writes fall back to it if the new directory
  is unwritable). The test/perf harnesses isolate the legacy paths.
- Review round 1 fixed: profile page fill (`cs.User.covers_body=False`), page-scoped counter
  freeze, box-drawing strings fall back to Pillow (no join gaps).
- **Readability pass (user request):** the background rain is removed (no mask work at all,
  no rain steps, no post-burst full frame); panel sizes moved up one step (11..17) with
  Normal+ as the default and a bold body face; the HDMI scale is unchanged.
- **Launcher status bar over the app:** caused by a stray `fb_mirror` and by perf scripts
  resuming `APPLaunch` with `-CONT` while an app was running. A device test must restore the
  launcher's *original* state, not blindly resume it; the app's wrapper pauses it at start.
- **0.7.3 is public:** github.com/jadflat/cyberspace, tag `v0.7.3`, release with the
  `.deb` (+ `.sha256`, `.release.json`). The 0.7.3 package needs APPLaunch's Python
  path for `cz.py`; 0.7.4 bundles it.
- **0.7.4 is committed and pushed** (bundled `cz.py`, `python3-evdev`, section grid).
  Pending the board: rebuild `dist/cyberspace_0.7.4_arm64.deb`, install-test it
  (`apt install`, run `/usr/bin/cyberspace`, uninstall, restore the manual desktop
  entry, restart the app), tag `v0.7.4`, publish the release asset and its
  `.release.json`.
- Store: manifest validated (0.7.4, share code CYBR, network + external display
  only). Submission is a write to CardputerZero/packages (czdev or a PR) and needs
  the final asset URL from the 0.7.4 release.
- Live report: `reports/Cyberspace 60 fps rendering.md` (synthesis of the four notes).
- Audit fixes in the same build: HDMI body repainted after every `restyle()` (it used to
  go blank), `Text`/`Chat` scroll again, row strings cached per width, text never punches
  rain holes, mask clips are 1-px exact, the new native symbols are optional, watched
  rows refresh.
- Live team sessions:
  - `perf/rowcache` — row-tile prototype (1.6–2.8x, pixel-identical).
  - `perf/scrollcopy` — shift-and-patch scroll prototype.
  - `perf/lowres` — low-res base + full-res text benchmark.
  - `perf/compose` — compose both-screens profile: the 10 ms gap is a full-frame
    send/measurement artefact, not per-call overhead; no app change.
  - `perf/upscale` — native 640x360 upscale prototype (still out).
  - `perf/runloop/test_run.py` — PASS (headless ui.run, both screens, sizes,
    rain transition, quit).
  - `native/test_czfast.py` — 13/13 (compose, pack, pack4, `Screen.fast_pack`).

## Do not

- The user lent the board to another session for 15 minutes (from ~23:10);
  after that it is ours again. Outside that, do not deploy or restart the
  device app until the user confirms the device is free.
- Do not remove the launcher home state again; do not restart APPLaunch.
- Do not overwrite the user's `~/.config/cardputerzero/` config.
