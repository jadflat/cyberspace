# Cyberspace — coordination status

**Date:** 2026-12-04
**For:** whoever picks this up
**Device:** Cardputer Zero (SSH to your own board)
**Project:** this repository
**Version:** 0.7.4 (working tree — not committed, not tagged)

## Board

- The current tree is deployed and running on the board (`v0.7.4`, panel + HDMI);
  the wrapper at `/usr/local/bin/cz-cyberspace` is synced. Restore was confirmed:
  launcher stopped (`T`) while the app runs, mirror starts on exit.
- **Device re-baseline 2026-12-04 (both real screens, key frames, ms):**

| page | mean | min | max |
|---|---:|---:|---:|
| feed move | 56.2 | 40.9 | 66.0 |
| feed page | 45.4 | 8.8 | 90.9 |
| entry scroll | 9.0 | 7.8 | 11.3 |
| compose type | 12.2 | 9.1 | 14.5 |

  Feed-move phase split: HDMI show 5.1, panel draw 10.9, **panel present 22.8**,
  damage <0.2. The panel damage box for a one-row move is the whole body
  `(0,22,321,166)` because 320x170 shows only three list rows, so every move
  scrolls them all. HDMI's box is ~964x207 (5 ms). The panel's synchronous KMS
  `dirtyfb` is the single biggest cost on the worst path — async/double-buffered
  present is the next change.
- Do not restart the launcher/mirror under another session's app.

## Two-app mode (new)

- Cyberspace now speaks to the czmulti broker (`czmultid.py`, vendored):
  keys and Shift arrive from the broker, the header shows a filled dot when
  this app has the controls, a hollow one when the other app does, and a dead
  broker falls back to the local keyboard. Broker is running on the board now,
  focused on Cyberspace.
- Still to do for the feature: the Apps page (launch a guest on panel/HDMI),
  screen yield/re-take, mirror takeover, and ZeroJ's adoption of the client.
  A guest without client support gets no keys while the broker runs.

## Panel async (new)

- `display.PanelJobs` + `CZ_PANEL_ASYNC=1`: each damage box is copied into one
  of two snapshot buffers and dirtied on a worker, so the 22 ms full-body panel
  transfer no longer blocks the loop. Off by default until measured on the
  board. Test: `python perf/present/test_paneljobs.py` (ALL PASS).

## Tree state

- 0.7.4 features are in: KMS panel (`display.PanelDrm`), hold-to-repeat,
  printed arrows + remap, `1`–`5`, `S`, whole-line scrolling, Home/End,
  `?` Help, `/` filter, unread dots, threaded replies, picture viewer, offline
  cache, drafts, view memory, line spacing, High contrast, strip page turns.
- `cz-cyberspace` now finds the launcher with `pgrep -f` (its name is longer
  than `pidof` matches), exports the session bus and restores the panel CRTC
  after a crash.
- `native/libczfast.so` is rebuilt from the current `native/czfast.c`
  (aarch64, Zig cross-build) and exports `cz_shift_buf` / `cz_rotate4`.

## Tests (PC, all green on this tree)

```sh
python test.py /tmp/cztest panel     # ok panel 115
python test.py /tmp/cztest hd        # ok hd 116
python native/test_czfast.py         # 15/15
python perf/runloop/test_run.py      # PASS
```

Plus the module tests (`find`, `threads`, `unread`, `cache`) and a UI
integration script (side panel, view jump, remap, view memory, Help, filter,
unread dot, threading, drafts). Screenshots render at both sizes without error.

## Release pass (needs the board)

1. Deploy the tree (`cs.py`, `ui.py`, `more.py`, `display.py`, `tiles.py`,
   `cz-cyberspace`, `help.py`, `cache.py`, `viewer.py`, `unread.py`,
   `threads.py`, `find.py`, `libczfast.so`) and sync `/usr/local/bin/cz-cyberspace`.
2. Run `python3 -B test.py /tmp/czdevtest hd` on the device; remove test.py after.
3. Rebuild `dist/cyberspace_0.7.4_arm64.deb`, install-test it (`apt install`,
   run `/usr/bin/cyberspace`, uninstall, restore the manual install), then tag
   `v0.7.4`, publish the `.deb` + `.sha256` + `.release.json`, and submit the
   store manifest (share code CYBR) with the final asset URL.

## Do not

- Do not deploy or restart the device app until the user confirms it is free.
- Do not remove the launcher home state or restart APPLaunch.
- Do not overwrite the user's `~/.config/cardputerzero/` config.
- Do not read or print real site content; the site forbids bots/scraping.
