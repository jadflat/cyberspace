# Cyberspace — coordination status

**Date:** 2026-12-04
**Branch:** `second-app` (two-app). Store branch `no-second-app` is unchanged.
**Version:** 0.7.4, not tagged.

## Now

HDMI header brand on `second-app` is `cyberspace.online` in `ui.py` `App.head` (uncommitted here). Installed on the board 2026-12-04: only `ui.py` was copied. One app is running; the launcher is paused. Store branch `no-second-app` has the same title, plus HDMI screenshots and `screenshots/cyberspace.gif`, pushed as `d9e5aeb`. Not tagged. Do not publish the store release until asked.

## Do not

- Do not restart the device app unless the user asks. The board copy of `czmultid.py` is newer than this branch; do not overwrite it.
- Do not restart the launcher or the HDMI mirror under another session.
- Do not overwrite `~/.config/cardputerzero/`.
- Do not read or print real site content.

## Files

- `ui.py` — HDMI chrome; the header brand string
- `czmultid.py` — broker; guest launch is live on this branch
- `more.py` — Apps is on Display and the More grid here
- `HANDOVER.md` / `SUBMISSION.md` — device notes and the store publish steps

## Next

1. User looks at the HDMI title on the two-app version.
2. If it is right, apply the same `ui.py` change on `no-second-app`.
3. Store publish (tag, GitHub release, store) stays waiting.

## Known

Device feed-move was 56.2 ms mean; the panel present was about 22.8 ms of that. Async panel present stays off.
