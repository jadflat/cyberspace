# Prompt for the next agent (Cyberspace 0.8.1)

You are continuing work on Cyberspace, a Python reader app for the Cardputer Zero
(Raspberry Pi Zero 2 W, 512 MB, Debian arm64, mpv 0.40, 320x170 panel + 1280x720 HDMI).

Read first:
- reports/handover_2026-12-10.md (current state)
- reports/review_2026-12-09.md (full code review, ranked fixes)
- docs/video_speed_plan.md (master plan, phases P0-P8)
- STATUS.md, HANDOVER.md (deploying + board access)

Repo: github.com/jadflat/cyberspace, branch main, HEAD 4f2d904 (and later commits).
Board: pi@192.168.2.200, password pi. Use plink/pscp from PuTTY.
Deploy to BOTH /home/pi/czapps/cyberspace and /usr/share/cyberspace (launcher runs the second).

Tests (must stay green): `python -B test.py <out> hd`, `... panel`, `test_resolver.py`,
`test_avatar.py`, `test_media.py`, `perf/present/test_paneljobs.py`.

Top priorities:
1. Verify IPC timeout fix on board: run the app, play a video, confirm no "loaded but never played".
2. Verify resolver retry (P7): measure resolve times with the new tv_simply client.
3. Panel async present: test `CZ_PANEL_ASYNC=1` for tearing; flip default if clean.
4. Theatre mode spike: retry the mpv persistent-player experiment (previous spike failed with empty log).
5. BT wake: test continuous silent stream during preload; measure if it reduces the 7 s wake.

Constraints:
- Do not restart the device app unless the user asks.
- Async panel present stays off by default until board-verified.
- Never `pkill -f` a pattern in your own command line.
- Write a report after each round that can be grouped into a handover.