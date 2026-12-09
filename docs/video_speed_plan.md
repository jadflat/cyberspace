# Video speed plan (0.8.1 -> 0.9)

For a team of workers. One owner per file at a time; never two workers in the same file. PC tests
gate, board numbers decide. Board access is the user's (`pscp`/`plink`, HANDOVER.md "Deploying").
Tree is dirty: `ui.py:833-835` has an uncommitted status-page change - build on it, never revert it.

## 0. What the code does now (verified, 4bd586e)

- `ui.play_video` resolves **before** mpv exists: yt-dlp child (ui.py:690-709) or fallback `yt-dlp -g`
  (ui.py:711-732), then `mpv --vo=null --pause=yes ... vurl` (ui.py:750-763), socket wait
  (ui.py:764-776), `video-params/w` + `demuxer-cache-time > 1.0` at 150 ms (ui.py:784-793),
  `screens.suspend(name)` (ui.py:799-806), `set_property vo gpu` + `pause False` (ui.py:809-810).
  Resolve, mpv start, buffering and the ~12 s vc4 GL/DRM init are strictly serial.
- The resolver child imports yt-dlp **inside `_resolve`** (`resolver.py:47`), not at start; `start()`
  /`ui.py:1164-1165` only spawn it, so each launch's first video still pays the 5-7 s import (the
  CHANGELOG's "paid at app start" is wrong). `_resolve` builds a `YoutubeDL` per request with only
  quiet/no_warnings/noplaylist/skip_download/format (`resolver.py:48-49`): no `check_formats`,
  `player_client`, retry or cachedir.
- `_vlog` (ui.py:603-609) logs only `play_video on`, `resolved in`, `mpv loading` - no phase times.
  `T` respawns mpv (ui.py:896-902), paying the init again (~13.5 s, video_player_plan.md:72-74).
  `play_video` stops `app.audio` but **not** `app.video` (ui.py:675-677): with a video left playing,
  `video_screen()` returns "panel" (HDMI is yielded, `screens.big` is None), a second mpv starts on
  the panel and `suspend` takes the app's last screen. `V` with both screens opens a "Play Video On"
  menu first (cs.py:1829-1837); `videoScreen` has no default, `videoKeep` is on.

## 1. Goal and honest targets

The floor is vc4/GL init (~12 s) plus 1-3 s buffering; resolve and mpv start are hideable, the init
is not unless a cheaper vo works (P4). Medians, HDMI 720p / panel 480p, software decode, 3 videos:

| Segment (V press -> ...) | Now | Target | Stretch |
|---|---|---|---|
| resolve, first video of a session | 14-30 s | 3 s | 1 s |
| resolve, later videos | 9-20 s (36 s tail) | 2 s hit / 8 s miss | - |
| mpv spawn -> IPC up | 5-7 s idle, 15-20 s loaded | 1 s (idle mpv) | - |
| suspend + vo=gpu | 12-14 s | 12 s | 2-4 s (`--vo=drm`/dumb) |
| **V -> first frame, HDMI** | **30-60 s** | **15 s** | **8 s** |
| **V -> first frame, panel** | **25-50 s** | **12 s** | **7 s** |
| `T` screen switch | 13.5 s | 13.5 s | 8 s (persistent mpv only) |

Do not promise < 10 s on HDMI until P4 lands. Bot-check runs (~6/20, +10-12 s then fail) are a
separate target: fail or retry within 4 s instead of burning 12 s.

## 2. Phase 0 - measurement first (owner: MEASURE; files: ui.py, tools/video_bench.py)

- Add `_vphase(tag, **kv)` next to `_vlog` (monotonic deltas since `play_video` entry, one
  `open("/tmp/cz-vkeys.log","a")` per line, never raise). Tags: `enter` (+`loadavg`, argv),
  `resolve_start`, `resolve_done` (+`err`), `mpv_spawn`, `ipc_connect`, `buffer_ready` (+`vp`,
  `cache`), `suspend_done`, `vo_sent`, `vo_ok` (`ipc.get("vo", wait=20)` non-None or 20 s),
  `pause_off`, `playing` (first non-None `time-pos`), `first_pos_gt0`. `tools/video_bench.py` turns a
  pasted `/tmp/cz-vkeys.log` into per-phase min/median/max.
- Protocol per run: `: > /tmp/cz-vkeys.log; : > /tmp/cz-video.log`; open the post, wait 2 s, `V`,
  wait until the picture moves for 3 s. Runs **A** cold app + first video, **B** warm app second
  post, **C** same post again; x5 each, on HDMI and panel-only (unplug or Video Screen = Small
  Screen). Three fixed URLs: a 10 min 720p, a 2 min, one that often bot-checks; record loadavg and
  mpv/yt-dlp versions; discard runs taken next to another job.
- Acceptance: 30 runs, every phase in every log, medians in the PR body; `python test.py /tmp/cztest
  hd`, `... panel`, `python -B test_resolver.py` still ok. Rollback: logging only.

## 3. Phases (ordered by expected gain / risk)

| Ph | Change | Gain | Risk | Owner | Files |
|---|---|---|---|---|---|
| 1 | resolver prewarm + lean opts | 5-7 s first video, less tail | low | RESOLVE | resolver.py, test_resolver.py |
| 2 | prefetch resolve on post open | 9-36 s -> ~0 | med | PLAYER | ui.py, cs.py, test.py |
| 3 | idle `mpv --vo=null` during resolve | mpv start 5-7 s | low-med | PLAYER | ui.py, test.py |
| 4 | early-GPU + cheaper vo | 2-12 s | high | SPIKE then PLAYER | ui.py, test.py |
| 5 | stop `app.video` before a new play | one mpv, no lost screen | low | PLAYER | ui.py, cs.py, test.py |
| 6 | no "Play Video On" menu | 1 keystroke + 1 draw | low | UX | cs.py, test.py, help.py |
| 7 | bot-check retry + client order | 10-12 s failures | med | RESOLVE | resolver.py, test_resolver.py |
| 8 | persistent mpv / `T` | 13.5 s switch, 12 s 2nd video | high | research only | - |

**P1 - prewarm.** `resolver.py`: move `import yt_dlp` to the top of `CHILD`, add a `warm` message
sent from `Resolver.start()` that imports the YouTube extractor and builds one cached `YoutubeDL`
(static opts; prove no leak). Add/measure one at a time: `"check_formats": False` (kills HEAD
probes), `"cachedir": False`, `"socket_timeout": 8`, `"retries": 1`. Acceptance: `test_resolver.py`
covers the warm reply, warm not eating the next id, dead-child restart; run A `resolve_start->done`
-4 s, run B -0.5 s. Rollback: revert commit, protocol unchanged.

**P2 - prefetch.** When an `Entry` with a yt link has been on top 1 s, call
`app.prefetch_video(url, fmt)`; single-flight on `app.resolver` (**ui loop only**, it is one-thread,
resolver.py:12-13 - never from `app.job`); `run()` polls it in the idle branch (ui.py:1201 area) and
stores `{"v","a","fmt","t"}` on the entry. `play_video` uses it when younger than 30 min and
fmt-compatible (720p serves both screens; panel-only prefetches 480p); cancel on pop is not a kill,
the reply is dropped by id (resolver.py:152-153). Acceptance: `test.py` - a hit spawns no yt-dlp and
no second ask, stale/failed falls back, `V` 0.5 s after opening works, no resolver restart; board
run B `resolve_done <= 1 s`, C `<= 0.3 s`, one child in `ps`. Rollback: pref `videoPrefetch`.

**P3 - idle mpv.** Spawn mpv at `play_video` entry before the resolve: `--idle=yes --vo=null
--pause=yes --input-ipc-server=<sock>` with **no file**, connect, then on `resolve_done` send
`loadfile <vurl> replace` and `audio-add <aurl>`; remove vurl from argv (test.py:1182-1183 asserts
it). `vo=null` holds no DRM master, so both screens stay the app's. One mpv per call, killed in the
`finally`. Acceptance: `mpv_spawn->ipc_connect <= 1 s`, `enter->mpv_spawn < 100 ms`, one mpv, idle
RSS <= 60 MB, no process/socket left on failure paths. Rollback: pref `videoIdleMpv`.

**P4 - the 12 s.** SPIKE first, board only, 5 runs each, mpv log timestamps: `--vo=gpu` vs
`--gpu-dumb-mode=yes` vs `--gpu-api=opengl --opengl-es=yes` vs `--vo=drm --drm-atomic=no` vs
`--vo=drm --drm-draw-plane=primary` (bar test pattern + a real H.264, check for black or wrong
colours). Then PLAYER: for `name == "hdmi"`, suspend **before** the load so the init overlaps
buffering, status page on the panel; for panel with HDMI present, status on HDMI; with no other
screen keep today's order or go blind (open question). Also measure "audio first": `pause False`
before `vo gpu`, audio as clock. Acceptance: medians in the PR; a winner shows a correct picture and
beats `--vo=gpu` by >= 2 s; the old path stays as fallback. Rollback: prefs `videoEarlyGpu`,
`videoVo` ("" = gpu).

**P5 - one player.** At `play_video` entry, if `app.video`: `app.video_stop()` and wait for its
reclaim (`video_tick` style) before choosing a screen. `test.py`: a second `V` stops the first video,
reuses its screen, starts no second mpv and leaves `screens.yielded` correct. P3/P8 depend on it.

**P6 - no menu.** Delete cs.py:1829-1837; always set `want_video = (u, t)`; add `"videoScreen":
"hdmi"` to `cs.PREF` (cs.py:113-115) so `video_screen()` is the only chooser; `help.py`/README say `V`
plays on the chosen screen, `T` moves it; `test.py` - `V` never pushes a menu. Rollback: menu behind
pref `videoAsk` if the user misses it.

**P7 - bot-check.** In `resolver.py`'s error path, on `(?i)sign in to confirm|bot|cookies|not a bot`
retry once with the next client, total budget 4 s, then return the error; never retry
404/private/unavailable. PC test: fake yt_dlp raises a bot message once then succeeds - one extra
attempt, budget honoured, no duplicate replies. Board: 10 runs per config (`extractor_args =
{"youtube": {"player_client": [...]}}`): default, `default,-visionos`, `visionos,web_safari`,
`tv_simply`; pick by P90. A JS runtime (`quickjs`/`deno`) would remove the visionos reason - research
only, needs a board package; ask the user.

**P8 - persistent mpv (research, no code).** The only way to skip the init twice: mpv alive with
`--vo=gpu` **holding the screen**, app on the other, `loadfile ... replace` per video - an opt-in
"theatre mode" that conflicts with reading on HDMI. A throwaway script must answer: does
`set_property vo null` release/re-init GL; does `loadfile replace` reset `audio-add`, pause, volume,
`--start`; RSS after 10 loads. `T` is a vo/device change mpv cannot do in place - a respawn (13.5 s)
unless two pre-initialised processes are kept.

## 4. Risks and open questions

- **DRM master / czmulti.** `display.py:430` takes master; a yielded HDMI is `drop(restore=False)`
  (ui.py:991), fd closed before mpv opens the card; `vo=gpu` while the app still owns the screen
  fails or blacks out - P4 must suspend first. The broker owns screens too (`Screens.swap_yielded`);
  test with czmulti off, no numbers under `CZ_MULTI=1`.
- **Audio.** mpv picks the default sink and the HDMI modeset can move it. Check `mpv
  --audio-device=help` before/after a hand-off; pin `--audio-device` per target if it breaks.
- **Memory/state.** 512 MB + swap with the app's pictures; `--cache-secs=10
  --demuxer-max-bytes=64MiB` for a persistent player, watch `vmstat 1`. `audio-add` accumulates
  tracks, pause/volume/speed/`--start` persist: test load->stop->load in P3.
- **Prefetch cost.** One extra YouTube request per opened post (bot-check exposure, bandwidth); URLs
  expire (~6 h, hence the 30 min cap); skip while that post's song plays here.
- **Panel-only** has no second screen for the status page: early-GPU there means a blank panel during
  the load; the user must accept it. Open: does `--vo=drm` work on vc4 with yuv420p at 320x170 and
  1280x720? Is a fast-mode pref acceptable UI? Is losing the per-video screen choice OK?

## 5. Do not do (measured or reasoned to not help)

- `--profile=fast`, `--vd-lavc-threads`, bilinear/unscaled: noise or worse (video_player_plan.md:131).
  `--hwdec=v4l2m2m` on HDMI: overlay plane, HDMI stays black (video_player_plan.md:136-137);
  panel-only hwdec is a separate, unmeasured question.
- simple-downloader-style format changes (`-f best`, dropping `bv+ba`, other caps): quality and format
  churn, not load time; keep `bv[vcodec^=avc1][height<=720]+ba`.
- Killing the resolver child on cancel or per video (the import is the 5-7 s): cancel by id
  (resolver.py:152-153), restart only when dead. Caching stream URLs: they expire.
- Removing the readiness gate or `--pause=yes` without numbers: a blank screen is worse than a slow
  one. Only P4's "audio first" unpauses early, with its own rollback. Raising `--cache-secs` to hide
  startup is memory, not speed; respawning mpv on `T` is the GPU init again (P8).
