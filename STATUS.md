# Cyberspace — coordination status

**Date:** 2026-12-04
**For:** whoever picks this up
**Device:** Cardputer Zero (SSH to your own board)
**Project:** this repository
**Version:** 0.7.4 (working tree — not committed, not tagged)

## Board

- **Do not touch the board until the user says so.** Testing is paused at the
  user's request; the 303 synth session also uses it.
- Last install is the **0.7.4 batch before the `/` filter** (cache, viewer,
  unread, threads, help, KMS panel, fixed wrapper). The `/` filter and the
  latest PC-side fixes are not on it.
- The board's app was left open for testing; do not restart the launcher/mirror
  or kill another session's app. Do not leave a test app running.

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
