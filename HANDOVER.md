# Cyberspace handover

**Project:** this repository
**Device:** Cardputer Zero, Debian 13 arm64 (SSH to your own board)
**Date:** 2026-12-09
**Version:** 0.8.0 — native **1280x720 HDMI** and **320x170 panel** UIs, both live at the same time.

## What changed in 0.8.1 (not yet tagged; see CHANGELOG.md for the full list)

Last open issue: **app controls while a YouTube video loads/plays.** State on 2026-12-09:

- `ui.play_video` has two loading loops (yt-dlp resolving, mpv loading over the IPC socket).
  Both call `ui._load_key(app, screens, other, k)`: it re-reads the panel layout
  (`_read_layout`: `setup(p.w,p.h,reload=False); app.resize(p.w,p.h)`), calls `app.key(k, False)`
  in a try/except, drops a pending `want_video`, then `show()`s the free screen and re-reads the
  layout again (the show of the HDMI leaves the size globals at the HDMI's; that was a suspect).
- `/tmp/cz-vkeys.log` on the board (`_vlog`) records each key, the page state and the pixels the
  free screen sent. Findings: keys do reach `app.key()` during load and `show()` does not raise;
  later redraws send 0 pixels (`box=()`) because nothing visible changed. Most of the
  "didn't work" was that **Tab and arrows do nothing on a short post** and Esc is swallowed by
  `play_video` to stop the video. Fix: **Tab now pops a post** (`App.key`, cs.py, only for an
  `Entry` on the stack); help line updated.
- **Unproven on the board:** the user has not yet retested with the latest tree. The board still
  runs a build with `_vlog` and the spy but without `_read_layout` / the Tab change.
- During playback with Keep Video Playing: `app.video_keys` takes M/K/L/J; other keys go to the page.
  Not investigated further.
- Tests (PC): `python test.py <out> hd` and `... panel` print `ok hd 122` / `ok panel 122`;
  `test_avatar.py` `ok 64`; `test_media.py` `ok 25`. The new tests cover keys while resolving,
  a raising page, a dropped V, the `_read_layout` regression and Tab-pops-a-post.
- Deploy: copy `ui.py cs.py help.py` to `~/czapps/cyberspace` on the board and restart
  `cz-cyberspace`. Never `pkill -f` a pattern that is in your own plink command line.
- Next: board retest of load-time keys (Tab/arrows/Esc/J on the panel while the HDMI loads and
  the reverse); then trim the `_vlog`/spy logging if it is solved; then tag 0.8.1.

## What changed in 0.8.0

- **HDMI feed thumbnails:** a picture entry reserves a thumbnail column in the feed row
  (`tiles._thumb_w`); the text wraps narrower and the thumbnail is pasted into the reserved
  column. Display > Feed Pictures hides it. Fetching goes through `cs.Thumbs` (4 MB LRU,
  two jobs at most, a failed url is not retried for 60 s; R or re-opening the list retries).
- **Picture cache on disk:** `cache.PicStore` keeps processed pictures as PNG under
  `~/.cache/cyberspace/pics`, keyed by url and target width, 32 MB with the oldest pruned
  (after every 25 puts and at startup). `Api.picture` reads through it, so a picture is
  decoded once and still shows offline. Display lists `Pictures: 12.3 MB` and
  `Clear Pictures` (behind a Yes); a Clear drops a fetch that started before it.
- **The viewer reaches every picture:** `Entry.imgs` is an 8 MB LRU of url -> picture;
  `I` opens `viewer.open_viewer(app, srcs, get=entry.pic, want=entry.want_pic)` with every
  url in the entry and loads them on demand (the first four eagerly). The viewer keeps the
  picture on screen even after an LRU eviction. `ui.App.push` drops the other entries'
  pictures through `Entry.drop_pics()` (which also drops answers still on their way).
- **Pictures load when a post opens:** `Entry.load_visible()` wants the pictures of the rows
  on screen as soon as an entry is drawn (and more as it scrolls); `I` is only the viewer.
- **The marked post or reply is highlighted as a whole block** in an entry (SEL tint plus a
  3 px CODE bar), not just its header, so it is clear which one R replies to, B saves, U opens.
  Scrolling to the bottom marks the last reply.
- **Profile pictures (avatars)** (`avatar.py`): the URL comes from Firebase (Firestore
  `users/<uid>.profilePictureUrl`, RTDB `pfp_users` as the index - RTDB wants the token in
  `?auth=`, Firestore a Bearer header) with the app's token, cached for 10 minutes; the
  picture is dithered 2-bit Bayer in the theme colours. Shown left of entry headers and on
  the profile page; Display > Avatars turns them off.
- **Scrolling the HDMI side bar switches views:** with Tab focus on the side menu, up/down
  moves and the five views switch as they scroll; a page still opens with Enter. Hovering a
  page entry preloads it (`App.preload`, `App.pre`), and Enter switches to the ready page.
- **An entry scrolls to the true bottom:** `Entry._view` returns row starts plus the exact
  bottom (`total - page`), and partially visible top rows are drawn (Pillow clips them).
- **Both screens scroll an entry to their own bottom:** `Entry.ys` is per layout
  (`look()`), keys move in the panel's own line height (`screens.primary()`), and
  `Entry.sync_scroll` gives every other layout the same place - `Entry._same_place` maps the
  top edge (the first visible line) to the same part of the same block in its own line
  height and clamps to its own `total - page`; the HDMI (taller page) reaches its end first
  and holds. `entry_draw` fills a missing place from another layout (the smallest page is
  the panel), never from a pixel value of a different line height. A post of many short
  lines is taller on the HDMI; both screens reach their own bottom together. `jump` and
  `goto_end` set each screen's own top/end. A two-screen test loop must `setup()` the panel
  again before the next key, like `ui.run()` does after drawing both screens.
- **Song posts:** `cs.song_thumb` gives a song's own picture (the YouTube thumbnail of an
  audio attachment or a YouTube link in the text; `i.ytimg.com` is an allowed picture
  host) and `tiles._pic_url` falls back to the post's image attachment. `cs.is_song` marks
  the row: its text is drawn in `cs.SONG`, a shade of the theme's text colour
  (`mix(FG, BG, .35)`), and the row-tile key carries that flag.
- **Feed rows fill the body:** `tiles.row_h` grows the configured preview lines to share
  the body height, and `_paint_list` draws `(rh - 4) // LH - 1` lines; `_avh` follows.
- **Feed thumbnails are contained, per size:** `Thumbs.fits` keeps each screen's fitted
  copy (`(url, w, h)`), and `put` drops the stale ones - a fit is never written back over
  the fetched picture (that write-back zoomed and degraded it on every screen switch).
  Entry pictures are fitted per screen too, up to the full body height.
- **Audio seek is on K/L** (K rewinds, L fast-forwards 10 s) instead of `,`/`.`.
- **The intro shows the version under the title on both screens**, HDMI included and scaled
  for the big screen. `tools/intro_gif.py` renders the opening as `screenshots/intro.gif`.

## State right now

- `0.8.0` is the released tree (tag `v0.8.0`), deployed to both board copies
  (`/home/pi/czapps/cyberspace` and `/usr/share/cyberspace`) and running.
- Tests: PC `ok hd 118` and `ok panel 118` on this tree (the picture, viewer,
  entry-highlight and side-bar tests included); `ok 64` for the avatar tests, the
  module tests (`find`, `threads`, `unread`, `cache`, the UI integration script)
  and `native/test_czfast.py` (15/15) pass.
- Device re-baseline (both screens, key-frame ms): feed move **56.2** (min 40.9),
  feed page **45.4**, entry scroll **9.0**, compose **12.2**. On the feed move,
  the panel's synchronous present is **22.8 ms** of it (the panel's damage box is
  the whole body because only three list rows fit); HDMI is 5.1. Async panel
  present is the next performance change. See `STATUS.md` for the table.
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
- Text sizes: panel **8 to 20 px** (Tiny, Tiny+, Small-, Small, Small+, Small++,
  Small+++, Normal, Normal+, Large, Large+, Huge, Huge+, Max, Max+), HDMI
  **18 to 34 px** (Small to Max). A font size is whole pixels, so Small++ and
  Small+++ are Small+'s letters with one and two more pixels of line spacing
  (`cs.GAP`). Panel and HDMI are independent (`size` / `size_hdmi`). Every
  label (header, side menu, hints, version) follows its screen's chosen size;
  the panel's bars grow with it.
- Live check: the panel and HDMI scanout were captured showing `v0.7.2` and the
  live feed. The M5 launcher stays paused (`T`) while the app runs and is
  mirrored to HDMI again after the app exits.
- 60 fps work in the current tree: both screens redraw on every change; row
  strings are cached; rain/mask work is skipped during a key burst and a full
  rain-corrected frame is rebuilt 200 ms after it ends; body mask writes are
  clipped. Remaining above-budget path: large HDMI scrolls (full-body draw/send).
- Device re-baseline (2026-12-04, both screens): feed move 56.2 ms mean, feed
  page 45.4, entry 9.0, compose 12.2. The feed move is dominated by the panel's
  synchronous present (22.8 ms); the panel redraws its whole body on a move
  because only three rows fit. `STATUS.md` has the table and phase split.
- `libczfast.so` is deployed next to `display.py`; without it `display.py` uses
  the pure-PIL path.
- The old `cyberspace.v04` deployment and the separate `cz-website` web app are
  gone; only `/home/pi/czapps/cyberspace` remains, with one launcher entry.
- Old device app backed up to `..\backup\cyberspace-device-v05-20261203.tgz`
  (also on the Pi at `/tmp/cyberspace-device-v05-20261203-191058.tgz`).

## What changed in 0.7.4

- **The panel is KMS, not fbdev:** `display.PanelDrm` takes `card1`, keeps the
  launcher's CRTC in `~/.cache/cyberspace/panel.json`, renders into a dumb
  buffer and sends each damage box with `DRM_IOCTL_MODE_DIRTYFB` (0.5 ms for two
  rows, ~25 ms for the body), instead of the kernel's 50 ms fbdev batch. It only
  takes a 320x170 connector, falls back to fbdev, restores the CRTC on exit, and
  the wrapper restores it after a crash. The `cz-cyberspace` wrapper now finds
  the launcher with `pgrep -f` (its name is longer than `pidof` matches) and
  exports the session bus before `systemctl --user`.
- **Held directions repeat in the app:** after 0.32 s, one step every 75 ms for
  the arrows and, outside typing, the printed `F` `X` `Z` `C`; the kernel's
  auto-repeat is filtered for those keys so it cannot double-step.
- **Printed arrow keys** (`F` `X` `Z` `C`) work without Fn; typing pages still
  receive the letters. `Display > Arrow Keys` remaps the four directions
  (`cs.set_key`), and Help shows the current map. Saved/watched remove moved from
  `X` (now down) to `Del`.
- **`1`–`2` step the panel text size, `3`–`4` the HDMI one, and `5` hides/shows
  the HDMI side panel** (full width when hidden). They accept 1–5 or F1–F5, so
  a held/locked Fn layer still does the right thing. Views are on Tab/Shift+Tab.
  The footer shows a keycap legend: `[1-2] Panel`, `[3-4] HDMI`, `[5] Side`,
  `[?] Help`. The side
  menu is configurable (`Display → Side Menu`): eight entries by default (the
  five views plus Search, New entry, Help), up to eight from the views and More
  sections, in any order; the editor's first five rows have no number because
  the dock is display-only (the digits are the 4–8 keys under the screen).
  A **Side Panel** entry is in the picker, so a slot can hide/show the panel.
- **The footer's key strip** shows `-/+ zoom` (the printed −/+ keys), `S side`
  (HDMI) and `? Help` on
  every page; the page hints name their own keys, including `/` filter.
- **`S` hides the HDMI side panel** (also Display → Side Panel), remembered; the
  text column widens and is capped at 1040 px so lines do not get too long.
- **Whole-line scrolling:** Entry, Text and Chat use a whole number of `LH`
  lines, snap to a row start, keep the last row whole (`more.fit_lines`), and
  Home/End jump to the top/bottom.
- **`?` Help page** (`help.py`, also Display → Help): every shortcut and the
  current arrow map, whole-line scrolling; both footers show `? Help`, and the
  counter moved left to make room.
- **`/` filters the current list** (`find.py`, `more.FilterPage`): plain
  casefolded tokens in any order, Enter opens, Esc clears then closes and
  restores the original list and cursor.
- **Unread dots:** `unread.py` keeps `~/.config/cyberspace/reads.json`; the first
  feed load seeds it, new posts get `• `, and opening an entry (feed, saved or a
  reply) marks it and drops the cached row strings so the dot goes at once.
- **Threaded replies:** `threads.py` indents only the author header by two
  columns per level (capped at 6); the body keeps the full width and the
  `> @parent` marker stays.
- **Picture viewer:** `I` loads up to four pictures; press `I` again (or Enter →
  Pictures) to open `viewer.py` with left/right, fit/actual and 2x–4x zoom.
- **Offline cache:** `cache.py` caches GET answers for 10 minutes under
  `~/.config/cyberspace/cache`, retries network errors, and falls back to the
  stale answer with an "Offline: showing cached" toast. `/auth` is never cached.
- **Drafts:** Compose saves one draft per title in
  `~/.cache/cyberspace/drafts.json` and restores it next time; send or discard
  clears it. The five views remember selection/scroll and the last view opens on
  the next launch (`App.remember`).
- **Display gains Line spacing** (tight/normal/loose), the **High contrast**
  theme, and long usernames wrap in the HDMI side panel.
- **Page turns send only the exposed rows:** `cz_shift_buf` shifts the output
  rows and `cz_rotate4` rotates Pillow's row pointers, so a page step sends two
  rows; test.py checks it equals a full render, both directions. The panel caches
  its header/footer/counter parts.
- Version `0.7.4`.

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
- **The panel is KMS, not fbdev, when available:** `/dev/fb1` goes through the
  kernel's deferred-IO workqueue, which holds damage for 50 ms and caps the panel
  at ~20 updates/s. `display.PanelDrm` takes card1, renders into a dumb buffer and
  sends damage with `DRM_IOCTL_MODE_DIRTYFB` (0.5 ms for two rows, ~25 ms for the
  whole body); the launcher's CRTC is saved in `~/.cache/cyberspace/panel.json`
  and restored on exit, and the packaged wrapper calls `display.panel_restore()`
  after a crash. Any failure falls back to the fbdev path.
- **Held directions repeat in the app:** after 0.32 s, one step every 75 ms; the
  repeat set is the arrow keys plus, outside typing, `f` `x` `z` `c`.
  `cz.Keys.no_repeat` is updated per page so their kernel repeats cannot stack,
  while typing keeps the kernel's normal letter repeat.
- **The printed arrow keys work without Fn:** `f`/`x`/`z`/`c` become
  up/down/left/right in the non-typing branch; typing pages still get the letters.
  The Saved list's remove is now `Del` (X is the down arrow).
- **The HDMI side panel is optional:** `S` (or Display → Side Panel) toggles
  `PREF["side"]`; `ui.setup()` widens the body by `SIDE` when it is off, and the
  buffers are rebuilt because `cs.W` changes. The choice is saved in `ui.json`.
- **Entry scrolling is by whole rows:** `Entry._page()` rounds the body to whole
  `LH` lines, `Entry._view()` snaps the scroll to a row start and to the first row
  whose remainder fits; `more.fit_lines()` does the same for Text and Chat.
- **Display settings:** `PREF["line"]` is tight/normal/loose (feeds `cs.LH`), the
  theme list includes High contrast, and `PREF["side"]` hides the HDMI side panel.
- **Home/End** call a page's `jump()`; List, Entry, Text and Chat implement it.
- **View position:** `PREF["pos"]` and `PREF["view"]` are saved in `App.remember()`
  on exit and restored in `App.start()`; an app kill loses only that session's move.
- **Drafts:** `cs.DRAFT` (`~/.cache/cyberspace/drafts.json`) holds one text per
  compose title; `Compose` restores/saves it and clears it on send/discard.
- **Help:** `help.py` is a page (`?`, or Display → Help) that lists the keys and
  `cs.keys_now()`; `tools/build-deb.sh` must install it (`help.py` in the loop).
- **Unread:** `unread.ReadStore(READS)` (`~/.config/cyberspace/reads.json`) marks
  `feed` ids on `open_post`; `post_row` prefixes `• `; the first `/posts` load of a
  fresh store marks the visible page read (`App.reads_fresh`), so the install does
  not light up the whole feed.
- **Threads:** `threads.prefixes()` indents only the reply author header; the body
  wrap width is unchanged (the panel has ~40 columns).
- **Cache:** `cache.install(api, path=CACHE)` wraps `Api.call` after class Err;
  GETs cached 10 min, stale fallback on network errors, `/auth` never cached;
  `App.logout` prunes it. `test.py` sets `C.CACHE = None`.
- **Viewer:** `viewer.open_viewer(app, images)` from Entry `I`; `Viewer.zoomkeys`
  lets `ui.App.key` pass -/+ through instead of changing text size.
- **The live Entry renderer is `tiles.entry_draw`, not `cs.Entry.draw`:** `tiles.py`
  monkey-patches the class at import; the whole-line `_page`/`_view` logic must stay
  in both copies or the footer will cut a line again.
- **`1`–`2` panel size, `3`–`4` HDMI size, `5` side panel.**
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
| `more.py` | menus, themes, settings, chat, C-Mail, guilds, notes, search, `FilterPage`, `KeyMap` |
| `ui.py` | HDMI/panel setup, chrome, screen switching, main loop, hold-to-repeat |
| `display.py` | DRM/framebuffer output (KMS panel + HDMI), damage updates; loads `libczfast.so` with ctypes |
| `cache.py` | 10-minute GET cache and the offline stale fallback |
| `unread.py` | the read store behind the feed dots |
| `threads.py` | reply depth/prefixes for the indented author headers |
| `viewer.py` | the Entry picture viewer |
| `find.py` | the local, stdlib-only list filter behind `/` |
| `help.py` | the `?` Help page |
| `native/czfast.c`, `native/build.sh` | native compositor source and its on-device build script |
| `libczfast.so` | built compositor placed next to `display.py`; pure-PIL fallback when absent |
| `rust/czfast/` | Rust reference crate with the same algorithms; not deployed |
| `rain.py` | matrix background |
| `intro.py` | panel opening |
| `test.py` | off-screen PC/device test and screenshots |
| `cz-cyberspace` | launcher; pauses the M5 launcher (`pgrep -f`), restores the panel CRTC after a crash, restarts the HDMI mirror on exit |

## Two-app mode

- Run the broker as the user (DBUS/XDG set): `python3 -B czmultid.py`.
  Cyberspace detects its socket at start and takes keys from it; with no
  broker it grabs the keyboard exactly as before.
- `Alt+Tab` moves the controls between apps; `Alt+Delete` swaps screens. The header's version shows
  `◉ v0.7.4` when Cyberspace has them, `○ v0.7.4` when the other app does.
- Any app can be a guest; a guest app must use the same client (`czmulti.py`) to
  get keys while the broker runs. `czguest.py` is a tiny test guest: install
  `packaging/czguest.desktop` into `~/.local/share/applications/`, start the
  broker, then Display → Apps → Guest → On the Panel/HDMI. It yields the
  screen, launches the guest, and reclaims the screen when the guest exits.
- Still next: ZeroJ's adoption of the client, and the mirror takeover.
- The panel's present worker is behind `CZ_PANEL_ASYNC=1`; it copies each box to
  a snapshot and dirties it off-thread. Test `perf/present/test_paneljobs.py`.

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
  cs.py more.py ui.py display.py rain.py intro.py cyberspace.py cz-cyberspace tiles.py \
  help.py cache.py viewer.py unread.py threads.py find.py libczfast.so modem.wav \
  tools/mkmodem.py \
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
