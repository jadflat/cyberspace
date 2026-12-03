# Cyberspace handover

**Project:** this repository
**Device:** Cardputer Zero, Debian 13 arm64 (SSH to your own board)
**Date:** 2026-12-03
**Version:** 0.7.4 — native **1280x720 HDMI** and **320x170 panel** UIs, both live at the same time.

## State right now

- Deployed at `/home/pi/czapps/cyberspace` (0.7.3 on the board; **0.7.4 is tagged
  locally/pushed but its `.deb` still has to be rebuilt and install-tested**). **Cyberspace is running on
  both screens now** with the real feed; the launcher is paused and the app owns
  HDMI. `Esc` twice returns the home + mirror.
- The device was used by the **303 synth session** between tests; coordinate
  before taking it back. Outside a test, do not restart the launcher/mirror or
  kill another session's app.
- The app is started/restarted on the device with the existing `cz-cyberspace`
  command; no process id is kept here. `Esc` twice returns to the launcher.
- The launcher entry runs `/usr/local/bin/cz-cyberspace`; that copy is synced
  with the app-folder script (the deploy section below includes it).
- `cz-hdmi-mirror` follows the panel. While an app owns the screen the mirror
  is inactive; on exit `cz-cyberspace` starts it again. If another app/CLI is on
  the panel, the mirror reflects that app — the mirror is not independently
  broken. Do not restart the launcher/mirror under another session's use.
- Current UI config: `{"theme":"VT320","size":"Normal","size_hdmi":"Normal","hdmi":"on"}`.
- Text sizes (seven, halves of the old gaps): panel **10/11/12/13/14/15/16 px**,
  HDMI **18/20/21/23/25/26/28 px** for Small, Small+, Normal, Normal+, Large,
  Large+, Huge. Panel and HDMI are independent (`size` / `size_hdmi`). Every
  label (header, side menu, hints, version) follows its screen's chosen size;
  the panel's bars grow with it, so Huge does not clip.
- Tests: PC `ok hd 114` and `ok panel 114` with the current tree; the latest
  device deploy/run also passed `ok hd 114`. The deployed Fn handler passed a
  device check (`ok fn panel/hdmi`). Device tests are paused while the 303
  session owns the Pi.
- Live check: the panel and HDMI scanout were captured showing `v0.7.2` and the
  live feed. The M5 launcher stays paused (`T`) while the app runs and is
  mirrored to HDMI again after the app exits.
- 60 fps work in the current tree: both screens redraw on every change; row
  strings are cached; rain/mask work is skipped during a key burst and a full
  rain-corrected frame is rebuilt 200 ms after it ends; body mask writes are
  clipped. Remaining above-budget path: large HDMI scrolls (full-body draw/send).
- Measured on the device with the native compositor: panel list/entry/compose
  keys ~22/12/9 ms; HDMI ~112/58/19 ms (list scroll/entry/compose). Typing is
  ~19-22 ms; the rest is text drawing, not the rain.
- `libczfast.so` is deployed next to `display.py`; without it `display.py` uses
  the pure-PIL path.
- The old `cyberspace.v04` deployment and the separate `cz-website` web app are
  gone; only `/home/pi/czapps/cyberspace` remains, with one launcher entry.
- Old device app backed up to `..\backup\cyberspace-device-v05-20261203.tgz`
  (also on the Pi at `/tmp/cyberspace-device-v05-20261203-191058.tgz`).

## What changed in 0.7.3

- **Sending is in place:** `display.rows_of()` + `cz_pack4_bgrx` / `cz_pack4_565`
  pack a frame straight out of Pillow's pixels (no `tobytes()`), two pixels per
  64-bit round trip for BGRX. Optional symbols: an older `libczfast.so` still
  composes and packs the old way.
- **Row tiles with lazy masks** (`tiles.py`): one text render per new row on a
  key burst, LRU-evicted per screen/theme/size stamp (10 MB List, 4 MB Entry),
  and `restyle()` keeps the tiles. The selected row is the normal tile with its
  background recoloured to the highlight (`cz_recolor`), so moving the selection
  rebuilds nothing.
- **Text from cached glyphs:** `cs.FastDraw.text` composes a new line from per-glyph
  masks (`_compose`) for the monospaced font, with Pillow's pen rounding; pixel-identical
  to `ImageDraw.text` at 12/15/20/21 px, 4 pixels different at 11 px. Only new strings
  pay anything, and that is a handful of pastes instead of FreeType for the whole line.
- **Footer counter is a separate part** and holds still during a key burst, so moving the
  selection damages one or two rows, not the whole screen.
- **The background rain is gone** (0.7.3): it competed with the text for legibility. No rain
  mask is ever built (`mask_off` is always on), the idle rain steps and the 200 ms
  rain-corrected full frame are gone too.
- **Page turns are strip sends:** the output buffer rows shift in C
  (`cz_shift_buf`), the body image shifts by rotating Pillow's row pointers
  (`cz_rotate4`, no pixel copy), and only the repainted rows are sent; `test.py`
  and `striptest` prove the result equals a full render, both directions.
- The panel caches its header/footer/counter parts; the list body fill no longer
  covers the footer separator row.
- **The More tab is a section grid:** 18 buttons on one panel screen (Discussions,
  Interests, Notices, Saved, Forums, Following, Friends, Watching, Mail, Chat, My
  guilds, Notes, Programs, New entry, Me, Search, Display, Settings); `Display`
  holds theme/text size/HDMI/log out.
- **Panel text is larger and bold:** the seven panel sizes moved up one step
  (11..17 px), the default is Normal+ and the panel body uses the bold face; the HDMI keeps
  its own scale and Book body.
- **One-row page steps shift the body image** on both screens (HDMI in place, the panel
  within TOP..BOT), repainting only the new row and the row that lost the highlight; the
  idle prefetch builds the next row for both layouts.
- **Settings live in `~/.config/cyberspace/`** with a copy-once migration from the old
  `~/.config/cardputerzero/` files (never moved, fallback preserved).
- **Idle prefetch:** a List builds the next row's tile while the app is idle, so a page
  step usually finds it cached; `cz_recolor` now changes two pixels per 64-bit compare.
- **Fixes found by the new-path audit:** the HDMI body is repainted after every
  restyle (it used to go blank); `Text`/`Chat` pages scroll again; row strings
  are cached per width; text never punches rain holes in the mask; mask clip
  boxes are exclusive; watched-thread rows refresh when their fetch lands.
- Version `v0.7.3`.

## What changed in 0.7.2

- **Fn+1 / Fn+2** change the **panel** text size down/up; **Fn+3 / Fn+4**
  change the **HDMI** text size down/up. The kernel maps Fn+1..4 to `f1`..`f4`,
  so they are distinct from typed characters; this gives each screen its own
  two keys. The `Sym+R` / `Sym+T` −/+ keys still change the current screen.
- The text-size menus show `Fn+1/2 panel  Fn+3/4 HDMI` in their hint line.
- Both the panel and HDMI redraw on every change. During a key burst the rain
  and mask work are skipped; 200 ms after the last key one full, rain-corrected
  frame is rebuilt. (There is no panel frame-rate throttle.)
- The rain is paused for 120 ms after a key, so typing and scrolling do not
  compete with rain steps; it resumes when the key burst stops.
- **Row-tile cache** (`tiles.py`, installed by `cs.py`): each List row and Entry
  text/header line is rendered once into an RGB tile and blitted. Rows are keyed
  by their text, never by the selection; the selected row is the normal tile with
  `cz_recolor` turning its background into the highlight, so moving the selection
  rebuilds nothing. A tile's rain mask is built only when the rain needs it, so a
  key burst never pays for it. LRU-evicted within a byte budget (10 MB List, 4 MB
  Entry per screen), with the plain List draw kept for `fill` pages.
- **In-place send** (`display.rows_of` + `native/czfast.c`): `Image.getim()`
  yields the real Pillow pixel rows, so `cz_pack4_bgrx` (two pixels per 64-bit
  round trip) / `cz_pack4_565` pack a key frame without `tobytes()`. Falls back
  to the bytes path if the Pillow layout or the symbol is not there (11.x and
  12+ layouts are handled; the new symbols are optional).
- Removed the old `cyberspace.v04` deployment and the separate `cz-website`
  web app (`cz-website`, its desktop entry, `hdmifirst.c/.so`, `quitkey.py`);
  the launcher now runs the synced `/usr/local/bin/cz-cyberspace`.
- Version `v0.7.2`.

## What changed in 0.7.1

- Seven text sizes, halfway between the old ones: panel **Small 10, Small+ 11,
  Normal 12, Normal+ 13, Large 14, Large+ 15, Huge 16 px**; HDMI **18, 20, 21,
  23, 25, 26, 28 px**.
- The panel and HDMI text sizes are **independent**: `PREF["size"]` and
  `PREF["size_hdmi"]`, with `cs.SIZE_KEY` selecting the screen being used.
  The `+`/`-` keys change that screen's size; More has separate
  **Text size (panel)** and **Text size (HDMI)** lists. `cs.set_size(name, key)`
  stores the other screen's choice and applies it the next time that screen is
  drawn.
- `cz-cyberspace` now **always starts `cz-hdmi-mirror.service` on exit** (it no
  longer depends on the mirror having been active at startup). HDMI returns to
  the launcher after the app closes.
- The main loop no longer reloads `cyberspace-ui.json` on every iteration; it
  uses `setup(..., reload=False)` and caps itself at 50 Hz (20 ms), so a stream
  of non-key input events cannot make it spin. Idle CPU after the 30 s rain was
  measured at ~3% on the device.
- Startup waits until the M5 launcher is really stopped (`T`) and then forces
  one full frame on both screens, so a stale launcher status bar cannot remain
  over the panel header (this was visible at Huge before the fix).
- Version `v0.7.1`.

## What changed in 0.7.0

- The full official Cardputer Zero **Sym keymap** is now in `cs.SYM`: the printed
  blue symbols arrive on the Sym layer and are used when typing in compose
  fields (`test.py`'s `ty()` uses the same map). **Sym+R / Sym+T** are the −/+
  keys (`kp7`/`kp8`) that change the text size.
- The version `v0.7.0` is shown at the top right of both the panel and HDMI
  headers, and under the name on both launch screens (the panel intro and
  `ui.opening()`).
- The **320x170 panel and the 1280x720 HDMI screen are live at the same time**:
  one App and one API session serve both, with per-screen drawing buffers
  (`ui.App.resize`) and per-size wrapped-layout caches keyed by `cs.look()`.
  `ui.show()` draws each screen at its own size and `App.damage()` sends only
  the regions that changed there.
- **Esc at the top level (and on the login screen) asks first**:
  "Press Esc again to quit". A second Esc within three seconds quits; any other
  key cancels. Compose fields keep their own "Esc again = yes" prompt.
- Performance work: `cs.FastDraw` caches glyph masks and text lengths; each
  draw records the boxes it touched so `App.damage()` compares and sends only
  changed regions; the rain mask is built from the same glyph/shape draws
  instead of a pixel scan; the rain background is precomputed and updated only
  for the columns that moved; and a **native C compositor** (`native/czfast.c`)
  blends content over the rain and writes BGRX/RGB565 straight into the
  framebuffer. It is built as `libczfast.so` and loaded with ctypes in
  `display.py`, with a pure-PIL fallback when the library is absent.
- Every text element follows the chosen Text size: the header title, side
  menu, footer hints and version use the same font size as the body (bold for
  titles). The panel's `TOP`/`BOT` grow with the line height, so Huge fits.
- The launcher is paused for the whole run: `cz-cyberspace` resolves
  `M5CardputerZero-APPLaunch` with `pidof` and keeps it stopped (`T`). If it is
  running (`S`), its ZeroJ/last screen paints over the panel.
- There is a Rust reference crate at `rust/czfast` with the same algorithms. It
  is **not deployed**: there is no Rust toolchain on the device.

## What changed in 0.6.1

- The Cardputer Zero has no `-`/`=` keys. Its printed **−** and **+** are on the
  Sym layer and arrive as evdev `kp7` and `kp8` (the official keymap maps
  keycodes 71/72 to `-`/`+`). The text-size handler now accepts both names, and
  typing in a compose field inserts `-`/`+` for them.
- `test.py` checks `kp7`/`kp8` size changes and the typing map.
- The version is shown at the top right of both the panel and HDMI UIs, and
  under the name on both launch screens.

## What changed in 0.6

- `ui.py` chooses a real 1280x720 DRM output when HDMI is connected and
  `hdmi` is on; otherwise it uses the normal 320x170 panel.
- `display.py` sets a 1280x720 mode through DRM dumb buffers, with the
  framebuffer as fallback. It stops `cz-hdmi-mirror` while it owns the screen
  and starts it again on exit.
- `rain.py` adds the matrix rain behind the text, only where the background is
  visible; it redraws only the columns that moved.
- The old `web.py` (cog/web-page-on-HDMI view) was removed. The native UI is
  now the HDMI view.
- Themes now include `VT320 Green`, `VT220 Green` and `VT220 Amber`.
- `intro.py` is the panel intro; `ui.opening()` is the HDMI opening.
- `test.py` renders the real UI off-screen at 1280x720 or 320x170.

## Files

| File | Role |
|---|---|
| `cyberspace.py` | entry point; runs `ui.main()` |
| `cs.py` | API, models, lists, entries, compose, login, app loop helpers; `SYM`, `FastDraw`, `look()` |
| `tiles.py` | row-tile cache for List/Entry, byte-budgeted; installed by cs.py |
| `more.py` | menus, themes, settings, chat, C-Mail, guilds, notes, search |
| `ui.py` | HDMI/panel setup, chrome, screen switching, main loop |
| `display.py` | DRM/framebuffer output, rain compositing, damage updates; loads `libczfast.so` with ctypes |
| `native/czfast.c`, `native/build.sh` | native compositor source and its on-device build script |
| `libczfast.so` | built compositor placed next to `display.py`; pure-PIL fallback when absent |
| `rust/czfast/` | Rust reference crate with the same algorithms; not deployed |
| `rain.py` | matrix background |
| `intro.py` | panel opening |
| `test.py` | off-screen PC/device test and screenshots |
| `cz-cyberspace` | launcher; pauses the M5 launcher and restarts the HDMI mirror on exit |

## Running and restarting

Start on the device:

```sh
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
setsid nohup /home/pi/czapps/cyberspace/cz-cyberspace >/tmp/cyberspace.log 2>&1 </dev/null &
```

Stop it cleanly:

```sh
pkill -TERM -f '^/usr/bin/python3 -B /home/pi/czapps/cyberspace/cyberspace.py$'
```

The `cz-cyberspace` trap restores the M5 launcher and starts
`cz-hdmi-mirror` again. Use the same `cz-cyberspace` command to start or restart
the app; no process id is assumed.

**Esc at the top level (or on the login screen) asks first** with
"Press Esc again to quit": a second Esc within three seconds quits, and any
other key cancels. Compose fields keep their own "Esc again = yes" prompt.

After editing any `.py` file, restart the app; it does not hot-reload. After
editing `native/czfast.c`, rebuild and copy `libczfast.so` too.

## Building the native compositor

Cross-build on the PC with Zig:

```sh
zig cc -target aarch64-linux-gnu -O3 -fPIC -shared -o native/libczfast.so native/czfast.c
```

On the device, from the cyberspace folder:

```sh
sh native/build.sh          # uses cc; writes libczfast.so next to display.py
```

Copy `libczfast.so` next to `display.py` (the pscp command below does this).
The library is optional: without it `display.py` composites with pure PIL. The
Rust crate in `rust/czfast` is a reference for the same algorithms only — there
is no Rust toolchain on the device and the crate is not deployed.

## Deploying

From the project folder:

```sh
pscp -batch -q -pw <password> \
  cs.py more.py ui.py display.py rain.py intro.py cyberspace.py cz-cyberspace tiles.py libczfast.so \
  <device>:/home/pi/czapps/cyberspace/
```

Then sync the copy the launcher entry actually runs:

```sh
plink -batch -pw <password> <device> \
  "sudo -n cp /home/pi/czapps/cyberspace/cz-cyberspace /usr/local/bin/cz-cyberspace && sudo -n chmod 755 /usr/local/bin/cz-cyberspace"
```

`libczfast.so` must sit next to `display.py`: build it with `sh native/build.sh`
on the device or use the Zig cross-build above.

Do **not** copy over `~/.config/cardputerzero/` unless you intend to reset
the user's theme/size/login.

## Testing

PC:

```sh
python test.py /tmp/cztest hd
python test.py /tmp/cztest-panel panel
```

Device:

```sh
cd /home/pi/czapps/cyberspace
python3 -B test.py /tmp/czdevtest hd
```

`test.py` is not kept on the device after a test; copy it there first, then
remove it. It renders 59 PNGs at the chosen size.

## Text size

Change `SIZES` at the top of `ui.py`:

```python
SIZES = {"Small": 18, "Normal": 21, "Large": 24, "Huge": 28}
```

That is the HDMI body text. The fixed chrome fonts are set just below in
`setup()` (`UF`, `UFB`, `HF`). Panel sizes are separate in `cs.py` and were
left unchanged.

The preference is saved in `~/.config/cardputerzero/cyberspace-ui.json`.
**Sym+R** / **Sym+T** (the printed −/+ keys, `kp7`/`kp8` on the Sym layer)
change size from the app; the menu shows the names above. The full official
Cardputer Zero Sym map is in `cs.SYM`; it is also used when typing into compose
fields and by `test.py`'s `ty()`.

## Config

- `~/.config/cardputerzero/cyberspace.json` — login tokens, mode 0600.
- `~/.config/cardputerzero/cyberspace-ui.json` — theme, size, HDMI, rain.

## Screen selection

- The 320x170 panel is always live; HDMI is added when
  `~/.config/.../cyberspace-ui.json` has `"hdmi":"on"` and a
  `/sys/class/drm/card*-HDMI*/status` says `connected`.
- `display.hdmi()` prefers a 1280x720 mode; otherwise the largest mode up to
  1920x1080, scaled by `ui.setup()`.
- If HDMI is unplugged, the app drops that screen and keeps the same page on
  the panel; if it is plugged in again, HDMI comes back with the same page.
- `display.plugged()` is polled every 3 seconds.
- One App/one API session feeds both screens; each screen has its own drawing
  buffers and its own wrapped-layout cache keyed by `cs.look()`.

## Known notes

- `oc_launch/` and the old `v06/` working copy were removed; the app root is
  now the 0.7 tree (source reports version 0.7.2).
- `__pycache__` is generated by local tests; remove it before archiving.
- The old `cyberspace.v04` deployment and the separate `cz-website` web app
  (`cz-website`, its desktop entry, `hdmifirst.c/.so` and `quitkey.py`) were
  removed in 0.7.2. The launcher entry runs `/usr/local/bin/cz-cyberspace`;
  after editing the app-folder `cz-cyberspace`, copy it there too.
- If the HDMI mode cannot be set, the app falls back to the HDMI framebuffer,
  then to the panel; the reason is shown as a toast.
- Device `/tmp/czdevtest` contains the last test frames and can be deleted.
- `libczfast.so` is optional; `display.py` falls back to pure PIL when it is
  missing or cannot be loaded.
- `rust/czfast` is a reference crate only: no Rust toolchain on the device and
  it is not part of the deploy.

## Possible next steps

1. Look at the live HDMI view and decide whether 21 px Normal is right; if not,
   adjust `SIZES` and redeploy.
2. If a smaller step is wanted below 18, add a `Tiny` entry to `SIZES`.
3. Re-check rain smoothness on both screens while typing and while scrolling
   long entries.
4. Finish the website launcher separately if the cog view is still wanted.
