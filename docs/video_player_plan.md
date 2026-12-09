# Video playback plan (YouTube)

Goal: play a YouTube link from an entry (attachment or text) as video, on HDMI when it is there and on
the panel otherwise. This change adds the plan only; no app code is touched.

## 1. Options

| | (a) in-app decoder | (b) hand-off to mpv/vlc | (c) browser |
|---|---|---|---|
| Shape | yt-dlp URL -> ffmpeg rawvideo -> PIL -> Screen | release DRM -> mpv -> reclaim | release DRM -> chromium kiosk |
| Complexity | high: reader thread, frame queue, A/V clock, seek, pause, resize, cleanup | moderate: reuse Screens yield/reclaim, IPC, quality selection | high: no X/Wayland, no cage, chromium on DRM, evdev keys |
| Quality | swscale only, no OSD | mpv scaler + OSD, H.264/VP9 | browser's, if it runs |
| Controls | ours everywhere | forward keys over mpv IPC; mpv OSD | none from our keyboard as is |
| Audio sync | we build it (hard) | mpv's audio clock | browser's |
| Broken display risk | low: we keep DRM | medium: guest owns DRM | high |
| Store review | lowest: looks like the app | shows a third-party GPL player | highest: a browser inside the app |

## 2. Recommendation

(b) mpv, HDMI first: mpv owns the HDMI screen full frame while the panel stays with the app as the
control surface. Fallback: panel hand-off when there is no HDMI. Last resort: audio only (the existing
ffplay path) with a toast. Reason: mpv already does A/V sync, seeking and decode; the Zero 2 W cannot
carry a 720p RGB frame pipeline in Python (2.76 MB/frame, 83 MB/s at 30 fps) and decode at the same
time. (a) is only worth it if mpv disappears from the image, and then only for the 320x170 panel.

## 3. Suspending and resuming the screens

- The player loop lives in ui.py next to opening(), because it owns keys and screens. A page sets
  `app.want_video = (url, title)`; run() starts `ui.play_video()` after the key burst.
- HDMI hand-off (preferred): `screens.yield_screen("hdmi")` exactly as today. It calls
  `drop(restore=False)` -> `Drm.close(restore=False)`: the CRTC is left alone, mmap/fb/handle/fd are
  closed, the panel keeps drawing. `yielded = "hdmi"`.
- Panel hand-off (no HDMI): a new `Screens.suspend("panel")`, the same path as yield_screen("panel")
  with the "never the only screen" rule lifted for video: mirror flag cleared, `Screen.close()` ->
  `PanelDrm.close(restore=True)` (launcher CRTC back, master released, panel.json removed). Then
  `out.save()` writes panel.json again, so a crash during the video can still be restored.
- mpv starts only after the hand-off:
  `mpv --no-terminal --input-ipc-server=<sock> --vo=gpu --gpu-context=drm --drm-device=/dev/dri/card0
  --osd-level=0 <video-url> [--audio-file=<audio-url>]`. card1 for the panel; connector names and the
  working vo are settled in M0.
- Resume: terminate mpv (TERM, 2 s, KILL), then `screens.reclaim_screen("hdmi"/"panel", now)` as today.
  HDMI goes through sync(); the panel opens a new Screen with old=None. `app.dirty = True`,
  `app.say("Video ended")`; run() recomputes the active size and the next show sends a full frame.
- Crash: mpv is spawned with PR_SET_PDEATHSIG=SIGTERM, so it dies with the app. SIGTERM/SIGINT/SIGHUP
  already raise SystemExit; play_video's finally resumes before the exception leaves. On SIGKILL the
  wrapper's back() calls `display.panel_restore()` from panel.json (hence the re-save) and restarts the
  mirror; HDMI is recovered by the mirror service.
- mpv dies but the app lives: poll() returns -> resume. If hdmi() raises NoScreen, retry 3 times at 1 s
  then stay on the panel and say why.

## 4. Controls and UX

- Entry: J plays audio as now; V plays video when the entry has a YouTube link (V is unused). Playing
  video stops app.audio first. Before playback the page shows the title, the screen ("HDMI" or "Panel
  only"), the quality, and the footer "Enter play  Esc back". No screen is released until the stream
  URL resolves.
- Keys during playback: M/space pause, ,/. seek -/+10 s, left/right -/+5 s, up/down volume, J/Q/Esc
  stop. Esc twice to quit the app is unchanged.
- HDMI hand-off: the panel page shows the title (2 lines), the state (Playing/Paused/Buffering), the
  progress `1:23 / 4:56` with a bar, and the footer "M pause  ,/. seek  J stop". Redraw at 2 Hz and
  only the changed boxes: a full panel present is ~22.8 ms, too much to spend while decoding. HDMI
  shows mpv's picture with OSD off.
- Panel-only hand-off: mpv owns 320x170 and the app cannot draw. OSD on (small font), quality capped
  at 240p, letterboxed. Esc/J ends it and the app footer comes back on the entry.

### Screen switch and keeping it playing (requested)

Two toggles on top of the player:

- **Switch screens while playing** (`V` again, or `T`): read `time-pos` over IPC, stop mpv, reclaim
  the current screen, yield the other one, and relaunch mpv with `--start=<pos>`. HDMI <-> panel in
  both directions. Cost: mpv's DRM/GPU startup is the slow part (M0 measured ~13.5 s on the HDMI
  output), so the switch must show "Switching..." on the app screen first and must never lose the
  position if the relaunch fails (fall back to the old screen at the same position).
- **Keep playing after leaving the post** (`Display > Video After Leaving`, default off): when the
  entry is popped (or the player is exited with `K`), mpv keeps the screen and the app keeps a global
  `app.video` (declared like `app.audio`), so the feed returns on the other screen and the footer
  shows the video bar (`M pause  K/L seek  J stop`); `J`/`Q` stops it and reclaims the screen. The
  player page can be re-entered to get the full controls. This turns `play_video` from a blocking
  loop into a small state machine owned by `App` (process handle, socket, screen yielded, position),
  because the current plan blocks `run()` until the video ends.

### Saving songs and videos to the device (requested)

- A "Save to Device" action in an entry with a song or video (`S` in the entry menu, or a key on the
  player page): yt-dlp fetches the audio or the video file (H.264, the screen's cap) into a persistent
  media folder - `~/.local/share/cyberspace/media/` - not the throwaway cache, so it survives a
  Clear Pictures and plays offline from disk (mpv on a local file; no stream expiry).
- `More > Saved Media` lists what is on the device (name, size, total) with Enter to play and Del to
  delete; Display shows the size. A per-file cap and a total cap keep the device from filling, and a
  partial download is removed on failure.
- Audio attachments that are plain files are saved as they are; YouTube ones go through yt-dlp.
  The existing audio cache (`~/.cache/cyberspace/audio`) stays the temporary copy - a saved file is
  moved/copied there and kept.

## 5. Sync and performance

- mpv is the sync authority: audio clock, late video frames dropped. We never touch frames.
- Wire budget: panel 320x170 RGB = 163 KB/frame (565 = 109 KB); HDMI 1280x720 RGB = 2.76 MB, BGRX =
  3.69 MB, 83/111 MB/s at 30 fps. That is why the Python pipeline cannot also decode.
- Decode (Pi Zero 2 W, 4x A53 1 GHz, the V4L2 M2M decoder through `--hwdec=v4l2m2m`): measured in
  M0 - 480p and 720p both keep up on HDMI, and the panel is fine at 480p. YouTube often serves
  VP9/AV1, so force H.264:
  `yt-dlp -S vcodec:h264,res:480 -f "bv*[height<=N]+ba/b[height<=N]/b" -g --no-playlist <url>`.
  HDMI cap 720p, panel cap 480p. Pass the video URL plus `--audio-file` when audio is a second URL.
- The status redraw and the IPC poll share the loop: keys polled with a 50 ms timeout, time-pos read
  at most 2 Hz.

## 6. Failure recovery

- No HDMI: panel hand-off; if that fails too, audio only with a toast.
- mpv missing: try vlc (`cvlc --vout=drm`); if both are missing, audio only and "No video player".
- Network gone: resolve before suspending, so most failures never blank the screen. During playback
  mpv buffers; the panel shows "Buffering...", and an unrecoverable error ends the video and resumes.
- User quits mid-video: TERM/KILL mpv in the finally, resume, pop the page. `yielded` is never left set.
- Stream URL expires (~6 h): resolve at play time, never cache it.
- Resume failure: retry reclaim 3 times; if the panel cannot reopen, keep running (panel_factory falls
  back to Fb) and say why; the wrapper restores on exit.

## 7. Milestones, tests, risks

Milestones:
1. M0 board spike outside the app: `mpv --vo=gpu --gpu-context=drm --drm-device=/dev/dri/card0 <yt-dlp url>`.
   Done 2026-12-09: HDMI is card0 (HDMI-A-1), panel card1 (SPI-1); mpv 0.40 and VLC 3.0.23 are
   installed. vo=gpu on card0 works (the dumb "high bit depth unsupported" mode; the VT
   warnings over SSH are harmless). Measured on 854x480 and 1280x720 H.264, 250 frames
   untimed, startup subtracted (the numbers are noisy under load; treat sub-2x as noise):
   480p HDMI ~105 fps baseline, ~146 fps with `--hwdec=v4l2m2m`; 720p HDMI ~34 fps
   baseline, ~62 fps with hwdec (~45/~71 in a 1280x720 mode); 480p on the panel (card1)
   ~69 fps baseline - it opens the panel fine and scales to 320x170. `--hwdec=v4l2m2m` is
   the one consistent win; `--profile=fast`, bilinear and unscaled are noise or worse.
   Realtime runs at 480p and 720p on HDMI kept up with 0 decoder and 0 VO drops. So 720p
   on HDMI is viable with hwdec, 480p is comfortable, and the panel works too.
   Startup is the real tax: 15-20 s under load, 5-7 s idle (`--vo=null --frames=1` was
   7.4 s loaded), so the player needs a visible "Starting video..." state. Audio sync: M2.
   M1 lessons (2026-12-09): the V4L2 hw decoder hands frames to a DRM overlay plane and the
   HDMI stays black while audio plays - software decode is the correct picture. AV1/VP9 must
   be filtered out (YouTube picks them), only H.264 plays. mpv's own YouTube resolution
   blocks its command socket for 20-60 s, so the app resolves with yt-dlp first and hands
   mpv direct URLs. The GPU output takes ~12 s more to initialize after the hand-off (the
   launcher shows meanwhile), and IPC replies must be matched by `request_id`, never by
   line order (mpv interleaves events).
2. M1 suspend/resume skeleton with `sleep 5` as the "player", HDMI-only and panel-only; SIGTERM,
   SIGKILL, stub crash; check panel.json, the launcher CRTC and the mirror.
3. M2 HDMI mpv + panel status page + IPC controls.
4. M3 panel-only mpv + OSD.
5. M4 URL resolution in App.job, quality by screen, all error paths.
6. M5 polish: progress bar, volume, audio-only fallback, THIRD_PARTY_NOTICES.

Tests:
- PC (test.py style): fake Screens and mpv process; the player state machine (pause/seek/stop/end/
  error), footer strings, no suspend before a URL, resume always called, `yielded` cleared.
- Device matrix: HDMI on/off, panel only, YouTube text link and audio attachment, pause/seek/stop,
  unplug HDMI mid-play, kill mpv, kill the app with TERM and KILL, network off, a 10-minute video.

Risks (top):
1. 720p H.264 does not decode in real time -> 480p/360p caps.
2. A crash between hand-off and resume leaves DRM in mpv's mode -> PDEATHSIG, re-saved panel.json,
   wrapper restore.
3. mpv/vlc absent in a store image -> audio-only fallback; declare the dependency.
4. The keyboard is evdev, not a tty: mpv cannot read it, all controls go through IPC (one socket per
   process).
5. YouTube format churn (no H.264 or no combined stream) -> `-S` fallback chain, test several videos.
6. Store review: a third-party GPL player full screen; document it and keep the app's UI on the panel.
