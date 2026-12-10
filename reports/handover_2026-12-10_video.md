# Handover — Cyberspace video loading & HDMI hand-off (2026-12-10)

Full path of this file:
`C:\Users\user0\OneDrive\Documents\Arduino\CardputerZero\cyberspace\reports\handover_2026-12-10_video.md`

Repo: `C:\Users\user0\OneDrive\Documents\Arduino\CardputerZero\cyberspace`
Board: `pi@192.168.2.200` (password `pi`), PuTTY at `C:\Program Files\PuTTY\` (`plink`, `pscp`).
Board left: no app, no mpv, `cz-hdmi-fix.service` active (the handover called it
`cz-hdmi-mirror`, which is not a unit on this board), sink volume restored (60 % before the
last runs), CMA ~21 MB free, yt-dlp 2026.11.23,
build `eb9cd094…` in **both** trees (`/usr/share/cyberspace`, `/home/pi/czapps/cyberspace`),
with `resolver.py` `bd1b1f16…` (the cache, `busy()`/`cached()`/`urls()`), `cs.py` `925810fe…`
(`audio_url`, the song path uses the cache), `ui.py` `92c06de0…` (wrapper rows, row prefetch,
failed-row backoff) and `more.py` `c38fcdcf…` (the `post_of` hook) deployed to both on
2026-12-10 17:44-18:35.

## What shipped (committed, deployed, suite green)

| commit | what |
|---|---|
| `31a024d` | HDMI hand-off without launcher/black: `Drm.detach()` (drop DRM master, close fd, keep mmap), `Drm.drop_page()`, `Screens.detach()/hand_over()`/`soft`, `play_video` keeps painting the loading page through the GL init; `--drm-mode=1280x720` pin; `--background-color`; direct-media fast path; yt-dlp CLI fallback; `POSIX_FADV_WILLNEED` readahead; stream warm-up; stop signal ignored while a video starts; failure logging |
| `3029c1a` | loading page painted as the first thing `play_video` does (was 5 s late on HDMI) |
| `5c7c0d8` | `--ytdl=no` for every mpv (it is only ever handed a direct URL) |
| `a91f865` | unpause as soon as `vo=gpu` is set (first frame lands with mpv's commit); rain animation 4 fps while a kept video plays |

Suite at handover: `test.py hd` 123, `test.py panel` 123, `test_resolver.py` 74, `test_media.py` 25, `test_avatar.py` 68 — all `ok`.

## Measured facts (do not re-derive)

Panel, real app, YouTube: resolve 3.1 s (prefetch hit ≈ 0.0–0.1 s), buffer→first frame 4.4 s,
`vo=drm` hand-off 0.7 s. V→picture with a 3 s preload head start: **0.35 s**.

HDMI: first frame costs **6–12 s** of SD-card page-in inside `gbm_create_device` — 62–90 MB,
~0.4 s CPU. The bytes are `libgallium-26.2.7.so` (51.7 MB) plus its DT_NEEDED `libLLVM.so.19.1`
(123 MB) and `libz3` (27 MB), opened by `libgbm`/`dri_gbm.so` with `RTLD_NOW` (eager relocation).
The app's loading page now stays on screen for that whole window (hand-off at the first frame);
the residual black is ~0.4 s.

Closed routes (measured, do not reopen): page-cache warming (`cat`, `WILLNEED`) 1–2 s only;
`mlock` holder *worse* (16 s); render-node `gbm_create_device` holder does not help
(5.9 s / 70 MB read with it resident); `LD_PRELOAD` shim clearing `RTLD_NOW` breaks mpv start;
`vo=drm` on HDMI 21 fps at 240 % CPU (fill-rate); custom Mesa rebuild / system-lib patching —
not shippable; node (+0 s, 13 vs 9 s) and deno (21/16 s, "challenge solver script distribution"
warnings) do not speed up yt-dlp.

## Open items, in priority order

1. **The audio (J) path for a link the resolver has not seen yet** still runs the yt-dlp CLI.
   After the fix below it only happens when the post was never prefetched (e.g. a link in a
   reply). A cheap next step: make `audio_toggle` ask the resolver over the pipe (it needs the
   ui thread to poll, so via `app.job` + a callback) instead of falling back to the CLI.
2. **Resolve the top rows** — done (`ui.ROWS`); what remains when you move and press V at once
   is the buffer, not the resolve.
3. **Do not add node/deno to `packaging/control`** — measured worse; `Recommends: yt-dlp, ffmpeg`
   stays as it is. If extraction must get faster, update yt-dlp itself (image ships 2026.11.23).
4. Optional, unmeasured: `--extractor-args youtube:player_skip=webpage` in the resolver ladder.
5. HDMI V→picture, measured on 2026-12-10 (Watching post, prefetch hit): **13.3 s**, split
   5.6 s starting mpv and connecting its socket + 1.6 s buffering + 5.0 s vc4 GL init. The resolve
   is 0. The persistent player is wired in behind `cs.PREF["videoHd"]` (default **off**): with it
   on, `loadfile` is instant but playback dies because the idle player loses the TV when
   `screens.sync` re-takes HDMI; with the player started at V instead, the first video is 12.3 s.
   Next: hold HDMI for the player while it idles, then enable the preference.

## Done on 2026-12-10 (after the handover)

**Resolver URL cache** (`resolver.py`, uncommitted at the time of writing): `ask()` takes a
`(url, fmt)` key first and, on a live entry, holds the reply for `poll()` (`_eager`) with no
child at all; a good reply is stored for `Resolver.TTL` = 1200 s, `CACHE_MAX` = 24 entries,
oldest out. Failures are never cached. Replies to cancelled ids are not returned but *are*
cached (that is the scroll-back win), and `ask()` drains a reply already sitting in the pipe
before deciding it has to send (`_take()`), because the ui only polls while it wants something.
`ask()`'s original order (start → id → `_want` → write) is unchanged below that.

Board numbers (`/tmp/cache_probe.py`, two real videos, panel fmt; the repeat, other-row and
other-fmt misses match the handover's 3.5 s repeat / 4–8.5 s cold resolve):

| ask | measured |
|---|---|
| cold | 7.7 s |
| same url again | **0.000 s** |
| other row | 4.0 s |
| back to a row resolved earlier | **0.000 s** |
| same url, other fmt | 4.6 s |
| row abandoned by scrolling, then scrolled back | **0.000 s** (4.5 s until `ask()` learned to drain) |

Tests: `test_resolver.py` 74 on the PC and 74 on the board (new: `test_cache`,
`test_cache_scrollback`, `test_cache_expiry`); `test.py hd` 123, `test.py panel` 123,
`test_media.py` 25, `test_avatar.py` 68. Deployed to both trees.

**List-highlight prefetch measured end to end** (panel, real feed, scripted keys — no hands on
the keyboard): the feed row is 1.20 s, and the user's own test post (More → Watching → first
thread) is
**0.64 s** to first frame, resolve 0.0 s (prefetch hit), 20.2 s already buffered by the idle
player; the rest is the panel hand-off. That test post also found a real gap, now fixed: a
Watching row is only `{postId}`, so `_item_yt` saw no link and the prefetch never fired there —
`_item_yt` now unwraps `{"post": ...}` wrappers (Saved too) and `_prefetch_tick` asks the page's
new `post_of(row)` hook, which `more.watched()` provides. Details and `/tmp/hl.py` (which sets
the sink to 8 % for the run and restores it):
`reports/video_prefetch_list_2026-12-10.md`. Note V is Entry-only, so the probe presses
`enter` to open the resolved row; with HDMI up a "Play Video On" menu appears (`down` `enter` =
Small Screen), and a song post needs a second V (the first plays its audio in place).

## Board workflow that works (and the traps)

```powershell
cd "C:\Users\user0\OneDrive\Documents\Arduino\CardputerZero\cyberspace"
& "C:\Program Files\PuTTY\pscp.exe" -batch -pw pi ui.py pi@192.168.2.200:/tmp/ui.py
& "C:\Program Files\PuTTY\plink.exe" -batch -ssh -l pi -pw pi 192.168.2.200 `
  'echo pi | sudo -S cp /tmp/ui.py /usr/share/cyberspace/ui.py; cp /tmp/ui.py /home/pi/czapps/cyberspace/ui.py; sha256sum /usr/share/cyberspace/ui.py /home/pi/czapps/cyberspace/ui.py'
```

- **Always deploy `ui.py` and `cs.py` together** when either references new names (`cs.VOL`,
  `Screens.soft`), and `display.py` with `ui.py`.
- **PowerShell eats inner double quotes and `$( )`/`$3`.** Put remote work in a `.sh`, `pscp` it,
  run `sh /tmp/x.sh`. Never `pkill -f <pattern>` where the pattern appears in your own command
  line (`pkill -f holdgl` kills the ssh session); use `pkill -f 'holdg[l]'` or kill by pid.
- **Python's `mmap` dups the fd.** Closing our DRM fd does not release the file, so the app stays
  master and mpv can never take the CRTC — that was the launcher + black. `detach()` must
  `DRM_IOCTL_DROP_MASTER` (0x641F) before closing.
- **64 MB CMA total.** At 1080p output the GL buffers do not fit (mpv dies, launcher appears).
  Keep `--drm-draw-surface-size=854x480`; `--drm-mode=1280x720` avoids the TV's 1080p modeset.
- **Do not run parallel workers against the board.** Several sessions of this work were corrupted
  by a worker's `pkill -KILL -x mpv` cleanup killing the app's own player mid-load ("loading
  screen disappears, back to the feed"). Worker cleanup must kill its own pids.
- Logs that tell the truth: `/tmp/cz-vkeys.log` (`vphase` phase timings, `vo pending`, `hand_over`,
  `taking screen`, `player died before the buffer`), `/tmp/cz-video.log` (mpv stderr, now with
  `--msg-level=all=warn`).

## Test harness left on the board

`/tmp/vtest.mp4` (20 s 854x480 clip), `/tmp/apphd.py` (drives the real `play_video` with a local
http URL; needs `python3 -m http.server 8099` in `/tmp`), `/tmp/probe4.py` (mpv GL-init timing +
read_bytes), `/tmp/handtest.sh`, `/tmp/clean.sh`, `/tmp/look3.sh`, `/tmp/deno` (2.9.9),
`/tmp/cache_probe.py` (the resolver cache: two real videos, cold/repeat/scroll-back — 45 s),
`/tmp/test_resolver.py` + `/tmp/bres/` (the suite, run `python3 -B` there), `/tmp/hl.py`
(the list-highlight prefetch end to end, scripted keys through the real `ui.run` — 3 min;
needs the board's real feed and network, leaves `/tmp/hl.log` + `/tmp/cz-vkeys.log`).
