# Video prefetch on a highlighted LIST row: measured end to end (2026-12-10)

Panel, real app (`ui.run`), real feed and the user's own test post (More → Watching → the
first thread), scripted keys. Volume is set to 8 % for a run and put back afterwards.

| row | V -> first frame | resolve at V | buffer at V |
|---|---|---|---|
| feed, row with a YouTube link | 1.20 s | 0.0 s (prefetch hit) | 20.2 s cached |
| **More → Watching, first thread** | **0.64 s** | 0.0 s (prefetch hit) | 20.2 s cached |
| Watching, moved down one row and V at once | 14.7 s → **1.11 s** | 0.06 s (cache hit) | 10.2 s cached |

The third run is the row prefetch (`ui.ROWS`): the rows below the highlighted one are resolved
in the background too, so moving down and pressing V no longer pays the resolve. The buffer,
however, is paid at V because the idle player had just been reloaded with that row, and in that
run the song post's own audio path (yt-dlp CLI in `audio_toggle`) starved mpv as well.

## The Watching bug the test post found (fixed)

A row of the "Watched Threads" list is only `{postId, createdAt}`: `more.watched()` fetches
the post per visible row (`fill`) and builds the row from it. So `ui._item_yt(row)` found no
YouTube link, the prefetch never fired, and the whole 4-6 s resolve was paid at V (plus the
post fetch on Enter).

Fixed:

- `ui._item_yt` also looks inside a wrapper row (`{"post": ...}`, `{"reply": ...}`), which
  fixes Saved/bookmark rows the same way.
- `ui._prefetch_tick` falls back to an optional `page.post_of(row)`, and `more.watched()` sets
  it to the post it has already fetched for that row. The list path still asks only after the
  usual 0.2 s dwell, so scrolling does not fire off resolves.

Board run (the Watching row): post loaded 430.2, prefetch asked 430.9, resolved 436.8
(5.9 s, hidden), idle player preloaded 436.8; Enter 436.8, first V 437.4 (this is a song post:
V plays the audio in place), second V 441.4, "Play Video On" menu -> Small Screen, and:

```
vphase enter           +0.000  url=https://youtu.be/orZKbc9_j24
vphase resolve_start   +0.110
preloaded
resolved in 0.0s
vphase resolve_done    +0.115
buffer ready cache=20.19
vphase buffer_ready    +0.140
took screen panel ok=True
vo drm
vphase first_time_pos  +0.640  pos=0.0
```

## How it was driven (no hands on the keyboard)

`/tmp/hl.py` on the board runs the real `ui.run(screens, keys, shift)` with a scripted `keys`
object and a recorded `App` (subclass of `cs.App`, so `page()` and `video` are visible):

1. `x` to skip the intro, then `more.menu_open(app, "watching")` (More → Watching);
2. wait until the highlighted row's own url is the one `ui.PF` resolved
   (`PF["url"] == url(page)` including the `post_of` fallback, `PF["rep"]` set);
3. `enter`, then `v` (twice for a song post), then `down` `enter` for "Small Screen";
4. 20 s of playback, `j`, exit. `/tmp/cz-vkeys.log` has the phases, `/tmp/hl.log` what the
   script saw, and the sink volume is set to 8 % and restored.

## What is left in the 0.64 s

0.11 s to take the warm player, 0.14 s to see 20 s of cache, 0.15 s to take the panel,
~0.5 s mpv `vo=drm` + the first frame. That is the panel floor.

## HDMI: 13.3 s, and the player never starting was a real bug (fixed)

Same Watching post, HDMI chosen in the "Play Video On" menu:

```
vphase enter           +0.000
vphase resolve_start   +0.461
prefetch hit / resolved in 0.0s
gl prewarm asked
ipc ready              +6.11      <- mpv spawn + socket: 5.6 s
buffer ready cache=6.77
vphase buffer_ready    +7.758
taking screen hdmi / took screen hdmi ok=True
vo gpu
vo pending 0..4s
vphase hand_over       +13.295  s=5.03
vphase first_time_pos  +13.297  pos=0.03
```

Breakdown: resolve 0.0 s (prefetch), **5.6 s** to start mpv and connect its socket, 1.6 s
to buffer, **5.0 s** of vc4 GL init, 13.3 s to the first frame.

The first HDMI attempt of the day never played at all ("The video did not load" after the
40 s cap). Cause: `_start_player` starts a cold mpv **without mpv's cache options**, and a
paused `vo=null` player only demuxes when it is told to cache ahead - so `demuxer-cache-time`
and `video-params/w` stayed unavailable. The warm player has those options, which is why the
panel path worked and hid it. Also fixed: the readiness loop read properties with their long
default timeout, so a busy player made the 40 s cap take 120 s.

## A persistent HDMI player does not slow the panel (measured)

Same feed, the same ten rows scrolled down and back (pictures already cached), one key +
redraw per step, 96 steps per phase (`/tmp/persist2.py`):

| state | mean | median | worst | CMA free | mpv RSS |
|---|---|---|---|---|---|
| no player | 27.8 ms | 27.3 ms | 36 ms | 34 MB | - |
| persistent player idle | 29.6 ms | 29.0 ms | 37 ms | 37 MB | 80 MB |
| persistent player playing 480p | 31.6 ms | 28.9 ms | **162 ms** | **1 MB** | 84 MB |
| idle again after the video | 28.1 ms | 27.8 ms | 32 ms | 2 MB | 60 MB |

So: scrolling costs the same (~28-29 ms per key, 34 keys/s) with the player resident, and a
video playing adds occasional hitches (one 162 ms stall in 96 steps) but no sustained
slowdown. The cost is elsewhere: **while it plays, free CMA drops to ~1 MB** (from 34), and
mpv holds 60-84 MB of RAM. Idle costs no CMA.

That is the gate for wiring `_hd_start` in: fine while idle, very tight while playing, so a
second player (or an app that needs a GL surface) cannot start during playback.

- **Buffer, not resolve, is what a move-then-V press costs.** The rows below the highlighted one
  are resolved in the background (`ui.ROWS`, 1.5 s apart, after the list has been still for 1 s,
  only while the highlight has nothing in flight; a row whose resolve failed is skipped for
  90 s). Measured: two rows resolved during 14 s of idle time, and the highlight move then
  resolved in **0.06 s**. The idle player has just been reloaded with the new row, so the buffer
  is still paid at V - 10.2 s of it was already there when V came 0.7 s after the move.

## The audio path was the 14.3 s (fixed)

The first run of the move-then-V case gave `buffer ready cache=0.44` after **14.3 s**. The
cause was the song post: `Entry.audio_toggle` called `cs.yt_url()`, i.e. the **yt-dlp CLI**
(5-9 s of CPU on this board) to start the audio, while mpv was trying to buffer the video.

`Entry.audio_url()` now asks the resolver's cache first (`Resolver.urls(url)` returns the
`{"v", "a"}` pair kept for that link under any format) and the CLI is only the fallback when
the link has not been resolved yet. The answer comes from the prefetch, so the audio starts at
once and the CPU stays with mpv. Same run after the fix: V -> first frame **1.11 s**
(`resolve_done +0.245`, `buffer_ready +0.292 cache=10.16`).
- The prefetch covers the rows just below the highlight. Sitting on a row costs ~4-6 s of resolve
  (44 s once, on a bot-checked extract), which the highlight prefetch hides if you stay put.
- HDMI is unchanged: its cost is the 6-12 s vc4 GL init, and the persistent HDMI player
  (`_hd_start`/`_play_hd`) is the answer there.

## Wiring the persistent player in: first attempt, not shippable yet (2026-12-10)

`_play_video` now branches to the existing `_play_hd` for HDMI, behind `cs.PREF["videoHd"]`
(**default off**), and the player is started during the intro when HDMI is there. Board runs:

- **Player started at boot:** `loadfile` was instant (0.28 s after V), then no `video-params`
  and no cache for 30 s - the video never played. The player had been idle ~40 s and the app had
  re-taken HDMI in between (`screens.sync`), so mpv's window was gone. The app must stay off
  HDMI while the player waits, not only while it plays.
- **Without the early start:** the first video took **12.3 s**, no better than the 13.3 s cold
  path, because the GL/GBM bring-up blocks the player's own command socket (the `loadfile`
  waited 9.4 s). It only helps if the player is already up before V.
- **Stopping a kept persistent video took 94 s**: `cs.video_tick` polled `eof-reached` with no
  timeout, so a busy player froze the app loop. Fixed (`.3` s); J clears at once now.

The missing piece is HDMI ownership while the player idles (a "held" state `sync` respects);
after that the early start should give the ~1-2 s the benchmark predicts.
