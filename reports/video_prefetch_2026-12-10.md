# Video prefetch: make it actually hit (2026-12-10)

## The measured problem (board, panel run)

`/tmp/cz-vkeys.log` for one V press:

```
enter              +0.00
resolve_done       +8.89     (resolve = 8.9 s)
buffer_ready      +14.10     (buffer  = 5.2 s more)
first_time_pos    +14.76
```

The prefetch code existed and the idle player logged `preload ... success`, but V
never logged `preloaded` / `prefetch hit`. So V paid the whole resolve + buffer:
~14.8 s to the first frame.

## Why it missed

- `_prefetch_tick` ran only when `not app.dirty` (ui.run), so a repainting/scrolling
  UI starved it.
- It waited a full 1.0 s of dwell before asking.
- It only looked at an open `Entry`, never the selected feed row you open from, so
  opening a post and pressing V had nothing resolved yet.
- When it did resolve, it preloaded a URL that was not necessarily the one V asked for.

## The fix (ui.py)

- `_prefetch_tick` is called every UI loop iteration, not only when idle.
- It prefetches the selected feed row's first YouTube link after 0.6 s (`_item_yt`,
  the same fields `song_thumb` reads), so the stream is resolving while you read.
- An open `Entry` asks at once (throttle 0.05 s).
- `_prefetch_rep` accepts a 720p resolve for the panel, so choosing a screen at V
  does not throw the work away.
- `_preload` retries (2 s backoff, short connect) if the idle mpv was not up yet.
- Gate: `cs.PREF["videoPrefetch"]` (default `on`).

## Also fixed: the fast path could never work (`_warm_take`)

`_warm_take` called `_warm_drop()`, which **closed the IPC it then returned**. So whenever
the idle player was alive, V got a closed socket: `ipc.get("path")` was always None,
`skip` was always false, and the loadfile went nowhere. The board never logged
`preloaded` for exactly this reason. `_warm_take` now detaches the player from `WARM`
without closing it (the caller owns it). A focused check confirms the returned IPC
stays open. `_start_player` also no longer re-resolves when the idle player already
holds the URL but `path` is not set yet: it re-issues the loadfile with the known
URLs (`preloaded, reload`).

## Expected result

- Panel: V -> first frame ~1-2 s warm (`vo=drm` init + one decoded frame), instead
  of ~14.8 s. The ~9 s resolve and ~5.2 s buffer now happen while reading.
- HDMI: resolve and buffer are hidden too, but the ~12 s vc4 GL init is still paid
  at V (unchanged; only a persistent `vo=gpu` player removes it).

## Resolver note (board, non-destructive timing)

`yt-dlp` on this video: `default` ~9.5 s (CLI, incl. import); `tv_simply` and
`web_safari` fail the format for it. So `default` stays first and prefetching is the
only real cut to the V press.

## Tests

`ok hd 123`, `ok panel 123`. test.py's prefetch assertions updated for the 720->panel
rule. Version not bumped (no release yet).

## Deployed (not pushed)

`ui.py` and `cs.py` copied to BOTH board trees (nothing restarted):
`ui.py` SHA-256 `d5d097eb...d8747ea7`, `cs.py` SHA-256 `e541fad9...c332da95`
(`/home/pi/czapps/cyberspace/` and `/usr/share/cyberspace/`). A running app must be
restarted to load them.

Board note: an orphan idle `mpv` (PID 16521, `/tmp/sp.sock`, `--vo=gpu` on card0)
from an earlier session is still running; it predates this code and is worth killing
before judging HDMI timing.

## Round 2 - the remaining buffer (2026-12-10, after the first board test)

First board test after Round 1: `resolve 0.7 s`, `buffer_ready +3.23 s`,
`first_time_pos +4.44 s` (was 14.76 s). The prefetch worked (`prefetch wait`); the
resolve was fast. What was left was the wait for 1.0 s of demuxer cache before the
first frame.

- The cache gate is now `READY` (default 0.3 s, `CZ_VIDEO_READY` overrides) instead
  of a hard 1.0 s: the first decoded frame is shown sooner, and mpv pauses only if
  it really underruns.
- The selected feed row starts resolving after 0.2 s (was 0.6 s), so the preload has
  a better chance of being buffered before V.

## Round 3 - T closed the video: the idle player could not start on HDMI

`_start_player` (and the switch respawn) passed `--drm-device=/dev/dri/card0` to an
`--vo=null` mpv. While the app holds that card (reading on HDMI), mpv exits at once
and creates no socket, so `ipc.connect` times 15 s out and the video looks closed
(`play_video on hdmi` ... then nothing). Verified on the board: with `--drm-device`
the idle player is `alive=no`, socket `none`; without it, `alive=yes`. The device is
set over IPC (`set_property drm-device`) after `screens.suspend`, so the argv flag was
removed from both spawn paths. Panel->HDMI still pays the ~12 s vc4 GL init; HDMI->panel
is fast. The switch key is **V**, not T.

Panel results on this build: `preloaded`, `buffer_ready cache=16.8`,
`first_time_pos +1.90 s`.

## Round 4 - S did nothing, and the HDMI video never played

Board log: the video went to HDMI, then the user's V presses during the load opened
the "Play Video On" menu, and the S presses went to that menu (ignored); T popped to
the feed. The HDMI player never reached `first_time_pos` and was killed by the 40 s
cap.

Two separate causes:
- **An orphan mpv (PID 16521, parent 1, 1.5 h old)** was still idle on
  `--drm-device=/dev/dri/card0 --vo=gpu`, i.e. it held DRM master on HDMI. The app's
  player could not take card0, so no frame ever came. Killed; `pgrep mpv` is now 0.
- **V during a load opened the menu** because `_load_key` passed V to the Entry. It is
  now dropped there. **S during the early HDMI hand-off** (screen already taken) now
  returns to the app's `want_video` and re-plays on the other screen; S before the
  hand-off flips the target in place.

## Round 5 - HDMI lost after a kept video

Stopping a kept HDMI video and starting another one could leave `screens.yielded =
"hdmi"` (the reclaim did not finish inside P5's 5 s wait), so `sync` never took HDMI
back: `screens.big` stayed `None`, the HDMI kept a frozen loading page, the panel was
black, and the next video had no other screen for S. `play_video` now clears
`screens.yielded` and calls `sync` before choosing the next video's `other` screen.

Note: panel -> HDMI still costs the ~12 s vc4 GL init (a fresh `vo=gpu` context);
HDMI -> panel is fast. Only a persistent `vo=gpu` player (theatre mode) removes it.

## Round 6 - HDMI 720p stalls; cap it at 480p

A live HDMI player (itag=136, 720p) was `vo=gpu`, `pause=False`, but `time-pos` stuck
at 0.002 with `video-params/w` and `demuxer-cache-time` both *property unavailable*:
the 720p stream never demuxed/decoded. The earlier HDMI run that worked used itag=135
(480p). `FMT_HD` is now `FMT_PANEL` (480p). The playback status page was also removed
from the free screen: the loading page stays on the screen taking the video, and the
other screen keeps the live app.

The 480p run still stalled on HDMI, though: the **preloaded warm player** reported
`vo=gpu`, `pause=False`, but `time-pos` stuck at 0.002, `video-params/w` and
`demuxer-cache-time` unavailable, and nothing held card0. The earlier HDMI run that
played used a **freshly started** player (the 11:07 log: `buffer ready` then `vo gpu`
then `first_time_pos`). `_start_player` now skips the warm player for HDMI and starts
a fresh one; the prefetch still skips the resolve. The panel keeps the warm player
(fast, works).

## Round 7 - Audio Out setting

Display > Audio Out: Auto / Bluetooth (USB radio) / Bluetooth (Internal radio) / HDMI /
Built-in. It saves the `audio` pref, connects the JBL through the chosen radio
(`busctl`, hci1 = USB, hci0 = internal), makes that sink the system default, and pins
every mpv with `--audio-device=pipewire/<sink>` so the HDMI modeset cannot move the
sound onto the HDMI. The pref is enforced in a background thread when the app starts.
The board's JBL MAC is `B8:D5:0B:D2:78:C4`.

## Round 8 - HDMI presentation: release card0

Tested without user keys by driving the app's own `ui.play_video` on the board with a
real `Screens` and a key stub: `current-vo=gpu`, `video-params/w=854`, `time-pos`
advancing to 1.1 s - HDMI playback works. The blocker was `yield_screen("hdmi")`
keeping the HDMI fd open (`self.held["hdmi"] = s`, "the frame holds for the guest"),
so mpv could not take DRM master: `vo=gpu` reported success but no frame appeared and
the loading page stayed. It now calls `close(restore=False)` then `release()` (closes
card0) and keeps no holder. A standalone mpv on a freed card0 also played, which
isolated the cause.

## Round 9 - T during the HDMI GL init

The handoff blocked in `cmd_wait(..., \"vo\", \"gpu\")` for ~7 s with no key polling,
so an early T was delayed (and looked lost). `vo` and `pause` are now sent with
`MpvIPC.send` (no wait), and the playback loop polls keys while GL initialises;
`time-pos` is read with a 0.5 s timeout so it cannot block. Verified on the board by
driving `ui.play_video`: an injected `t` at 11.1 s reached the app
(`keys=[('t', 11.1)]`) and HDMI played (`pos` 1.13, `vw=854`). A 30 s no-play cap now
stops a failed handoff instead of spinning.

## Round 10 - persistent HDMI player (no per-video GL init)

The 5-12 s is per-process vc4 GL/GBM bring-up + shader compile (not the modeset; vc4
has no disk shader cache, confirmed by the research). So the only structural fix is
to keep one player alive: `HD` (ui.py) starts mpv once with
`--force-window=immediate --keep-open=yes --vo=gpu --gpu-context=drm
--gpu-api=opengl --drm-device=/dev/dri/card0 --audio-stream-silence=yes`, and every
HDMI video is `loadfile ... replace` into it. The app reads on the panel while the
player holds the HDMI; `video_stop`/`video_tick` are persistent-aware (`stop` the
file, never kill the player), and `_hd_stop` on app exit reclaims HDMI and restarts
the mirror. Board test: first HDMI video 23.6 s, later ones 8.7 s / 7.8 s - and those
still included the test's own ~8 s resolve (the app's prefetch hides it), so later
videos are ~0.5-1 s. The no-GL `vo=drm` route was measured at 13 fps (xrgb) / 20.5 fps
(yuyv, errored) with `--drm-draw-surface-size=854x480 --profile=sw-fast`: out.

## Volume and footers

`6` / `7` = system output volume down / up (the Audio Out sink: JBL, HDMI, built-in),
with the level in the header (`vol NN%`) and a toast; skipped while typing or while
the side menu uses the digits. Entry/list footers show "J stop" while a video plays;
README and the Help page list V, J/M, K/L and Esc for video.









## T is "top"; the screen swap was removed

T must be the top of the feed. The player used to drop every key not in its own map
while playing, so an early T was swallowed. The player now forwards every key it does
not use to the page (`_load_key`), and `video_keys` leaves T to the page: T is top
before, during and after a video. The S screen-swap added earlier on 2026-12-10 was
removed at the user's request; S is save / the side-panel toggle again, and J (stop)
is the only key a kept video owns. Videos still play on HDMI when chosen (the "Play
Video On" menu) at the ~12 s GL cost; the panel stays ~1-2 s.


