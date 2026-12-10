# Handover — HDMI video, board state and what is broken (2026-12-10, late)

This file: `C:\Users\user0\OneDrive\Documents\Arduino\CardputerZero\cyberspace\reports\handover_2026-12-10_hdmi.md`
Repo: `C:\Users\user0\OneDrive\Documents\Arduino\CardputerZero\cyberspace`
Board: `pi@192.168.2.200`, password `pi`, PuTTY `plink`/`pscp` in `C:\Program Files\PuTTY\`.

## Where the device is right now

- The **released 0.8.3** package is being reinstalled over whatever was on the board
  (`/usr/share/cyberspace` had experimental `ui.py` on it before that). Check:
  `grep -m1 '^VERSION' /usr/share/cyberspace/cs.py` must say `0.8.3`, and the experimental
  markers must be gone: `grep -c '_hd_start_async' /usr/share/cyberspace/ui.py` and
  `grep -c 'hdmi -> persistent player' /usr/share/cyberspace/ui.py` must both be **0**.
  (`def _hd_start`/`_play_hd` are in 0.8.3 as dead code, so their presence is normal.)
- `~/.config/cyberspace/ui.json` must have `"videoHd": "off"`.
- Start the app **from the launcher** (tap Cyberspace). Do not start it from SSH while the
  launcher runs: two instances fight over the keyboard and the panel ("controls don't work").
  The launcher does not auto-launch after `systemctl --user restart APPLaunch.service`.
- The TV showed a **frozen frame** because the persistent player owned HDMI and nothing was
  repainting it (the relay is now gated by `hdRelay`, off). Recovers on a replug or when the
  app/launcher draws on HDMI again.

## What is known good (shipped in 0.8.3, tested from the .deb)

- resolver URL cache (20 min, scroll-back), rows below the highlight prefetched in the
  background, Watching/Saved wrapper rows, song audio from the cached urls,
  cold player gets `--cache=auto` (HDMI could not play at all before that),
  idle panel player no longer builds a GL context it never uses,
  Esc during a video load no longer arms the two-Esc quit.
- Panel video: V → first frame **0.64 s** (sitting on the row), **1.11 s** (scroll then V).
- HDMI video on 0.8.3: **10.2 s** (socket 2.7-3.0 s + `vo=gpu` init 7.0-7.6 s, measured bare
  with nothing else running, five runs, rock steady).

## What is experimental and NOT proven (in the repo, not on the device)

`ui.py` on `main` contains the persistent HDMI player behind `cs.PREF["videoHd"]`
(and `cs.py` currently defaults it to **"on"** — change it back before deploying).

Measured good case: **2.34 s** V → first frame with a real YouTube video, and two videos in a
row at 2.97 s / 3.13 s. That only happens when the player's `vo` is configured *before* V.

Four defects were found and fixed in the experiments, all real:
1. a **paused `vo=gpu` player never demuxes** — waiting for a buffer was a deadlock; unpause
   right after `loadfile`;
2. `eof-reached` left over from the relay's image ended playback on entry — only end on eof
   *after* a frame;
3. `keep` (Esc while starting) returned without marking the video shown, so the app started a
   second player over it — keeping counts as success only when playing;
4. starting the player from V, and an auto-start in the UI loop, **freeze the keys** for up to
   10 s (`_hd_start` blocks on the socket while GL inits). `_hd_start_async` (suspend on the
   UI thread, spawn+connect in a thread) is written but NOT verified — this is the most likely
   cause of "controls don't work".

Dead ends, do not retry: `vo=drm` on HDMI (hand-off 1.35 s, then mpv stops answering IPC and
the app hangs); warming the Mesa/LLVM page cache (WILLNEED) does not remove the GL init.

## Next, in order

1. Confirm the board runs 0.8.3, `videoHd` off, launched by the launcher, and that the keys
   work (press a few; `tail /tmp/cz-vkeys.log` should show `key '<k>' ok=True`).
2. Then, with the code only (no deploy): make `_hd_start_async` correct and prove keys stay
   alive while it starts; keep something on the TV while the player idles (relay with a small
   "Waiting" frame, not a 854x480 redraw every second — that redraw itself starves the loop).
3. Prove: 3 videos in a row, keys responsive during the load, TV not frozen between videos.
4. Only then set `videoHd` default on, build 0.8.4, and **test the .deb by extracting it and
   driving it with the harness before publishing**. The user has said: **do not publish until
   they say so.**

## Test harnesses on the board (all mute every sink first)

- `/tmp/hl5.py [root]` — one video: Watching → entry → V → HDMI. Its key machine must NOT send
  `j`/`q` while a video loads (a `j` from the harness stops the player and looks like a bug).
- `/tmp/hl6.py` — two videos (list → entry → V → J → list → down → entry → V).
- `/tmp/hl7.py` — persistent player + 15 s hold before V.
- `/tmp/glbench.py bare` — five bare mpv GL starts, times socket and `vo-configured`.
- `/tmp/hdtest2.py` — the persistent player's exact argv against a local clip, with/without the
  relay image first. `/tmp/t.mp4` is a 40 s 854x480 test clip (ffmpeg is installed).
- `/tmp/hdapp.py` — the app's `_play_hd` with a local file, twice.

## Traps that cost hours today

- **Mute every sink, not the default one.** The JBL is a separate `bluez_output…` sink and mpv
  is pinned to the configured Audio Out, so `@DEFAULT_SINK@` muting does not silence it.
  `for s in $(pactl list short sinks | awk '{print $2}'); do pactl set-sink-volume "$s" 0%; done`
- Two app instances (SSH + launcher) = dead keys.
- `timeout -s INT` on a harness kills it inside `keys.poll`, which looks like a crash.
- The resolver gets bot-checked after many runs (`Sign in to confirm you're not a bot`); wait
  or use `/tmp/t.mp4` for transport tests.
- Only commit your own files: another session is actively committing `c64/` and
  `tools/csbridge.py` in the same tree.
