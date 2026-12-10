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

## Still open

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
