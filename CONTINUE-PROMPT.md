# Continuation prompt (paste into a new session)

Continue Cyberspace (Cardputer Zero client) in `CardputerZero/cyberspace`, version 0.8.1.
Read `HANDOVER.md` ("What changed in 0.8.1"), `CHANGELOG.md` and `STATUS.md` first, keep replies terse.

Open issue: app controls while a YouTube video loads or plays. The tree has a fix that is
unproven on the real board: `ui._load_key` / `_read_layout` (keys are read against the panel
layout while the HDMI loads) and Tab leaving a post (`cs.App.key`). PC tests pass
(`python test.py <out> hd|panel` -> `ok hd 122` / `ok panel 122`, `test_avatar.py`, `test_media.py`).

Do next:
1. Deploy `ui.py cs.py help.py` to `~/czapps/cyberspace` on the board (pi@192.168.2.200, plink/pscp),
   restart `cz-cyberspace`, tell the user, and let them press keys while a video loads
   (panel and HDMI). Read `/tmp/cz-vkeys.log` for the result.
2. If it works, trim the debug logging in `ui.py` (`_vlog`, the show spy), update the changelog,
   commit (noreply identity), tag 0.8.1.
3. If not, the log shows which key reached which page; investigate playback keys (`app.video_keys`).

Rules: use the free OpenCode models as workers with Claude directing; never `pkill -f` a pattern
that appears in your own command line; run tests yourself; edit files with UTF-8 encoding and
LF endings.
