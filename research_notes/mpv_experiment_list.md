# Prioritized Experiments to Cut mpv's 12s GPU Init on vc4

## Context
- Current `play_video` (ui.py:728-731) starts mpv with `--vo=null --pause=yes --gpu-context=drm --drm-device=/dev/dri/card0`, then at ui.py:787 switches via IPC: `set_property vo gpu` — this second step costs ~12s.
- The M0 plan recommended starting with `--vo=gpu` from the get-go (video_player_plan.md:38-40).
- vc4 "high bit depth unsupported" message forces mpv into dumb mode automatically.
- Goal: reduce the total time from video-request to first frame.

---

## Experiment 1: Start mpv with `--vo=gpu` from the beginning (eliminate the second init)
| Expected gain | Risk | Exact change | Measurement |
|---|---|---|---|
| **~8–10 s** (remove the 12s second init; total may drop from ~20s to ~10–12s) | **Black screen** if DRM/GL fails before first frame is decoded. Fall back to `--vo=null` switch. | In `play_video` (ui.py:728-731), change `--vo=null` to `--vo=gpu`. Remove the IPC `set_property vo gpu` at ui.py:787. Keep `--pause=yes` so the video stays paused until data is ready. | Measure time-from-spawn to `video-params/w` property appearing. Compare: (a) current two-phase vs (b) single `--vo=gpu` phase. Use `--log-file=/tmp/cz-mpv.log --msg-level=all=v` and look for "VO initialized", "DRM mode set", "GL context created" lines. |

**How to measure:** Run each variant 5 times, extract the timestamp of the first `video-params/w` line in the log, compute mean±median. Gain = mean(current) − mean(new).

---

## Experiment 2: Force dumb/non-GL GPU mode with `--gpu-dumb-mode=yes`
| Expected gain | Risk | Exact change | Measurement |
|---|---|---|---|
| **Unknown, measure** — may avoid GL context init entirely if vc4 can dumb‑mode the KMS plane. | **No video** if the dumb buffer cannot accept the video format/colorspace. Fall back to removing the flag. | Add `--gpu-dumb-mode=yes` to the mpv argv at ui.py:729. Keep `--vo=gpu` (or `--vo=null` → switch if kept). | Same log analysis as Experiment 1: look for "dumb mode" or "GL" lines in the init sequence. If init is faster but no picture, drop the flag. |

**Rationale:** The M0 notes say the "high bit depth unsupported" message makes mpv pick dumb mode automatically. Forcing it may skip GL init entirely.

---

## Experiment 3: Use `--vd-lavc-threads` + `--profile=fast` to shorten the decode-to-display path
| Expected gain | Risk | Exact change | Measurement |
|---|---|---|---|
| **Unknown, measure** — these affect decode threading, not VO init, but may overlap with the 12s window if mpv starts rendering sooner. | **None expected** — these only affect decode speed, not visual output. | Add `--vd-lavc-threads=4` and `--profile=fast` to the argv at ui.py:729. | Measure time from mpv spawn to `cache-buffering-state` > 1.0 (the current readiness check at ui.py:764). Also measure time-to-first-frame after `vo` is set. |

**Note:** M0 already found `--profile=fast` was noise/worse for sustained fps, but it may still reduce *startup* time.

---

## Experiment 4: Use `--hwdec=v4l2m2m` — confirmed video handoff path (from video_player_plan.md)
| Expected gain | Risk | Exact change | Measurement |
|---|---|---|---|
| **~2–4 s** if hwdec + VO init can overlap; **0 s** if they are sequential (hwdec after VO). | **HDMI stays black** — the plan (video_player_plan.md:136-137) warns: "the V4L2 M2M decoder hands frames to a DRM overlay plane and the HDMI stays black while audio plays — software decode is the correct picture." | Add `--hwdec=v4l2m2m` to the argv at ui.py:729 **only when the video is on the panel** (card1). Keep software decode on HDMI (card0). | Measure time-to-first-frame with hwdec on panel vs HDMI. Compare to baseline. If HDMI goes black, revert to software decode on HDMI. |

**Critical:** The docs explicitly state that v4l2m2m + DRM overlay leaves HDMI black. Only apply to the panel path.

---

## Experiment 5: Use `--drm-mode` + `--drm-connector` to pick the native mode upfront
| Expected gain | Risk | Exact change | Measurement |
|---|---|---|---|
| **Unknown, measure** — may avoid modeset negotiation delay during VO init. | **No video** if the specified mode/connector is wrong. Use the current auto-detect as fallback. | Determine the active HDMI connector name (e.g., `HDMI-A-1`) and add `--drm-mode=1280x720@60` and `--drm-connector=HDMI-A-1` to the argv. For panel (card1), keep auto. | Measure time from mpv start to first `video-params/w` appearing. Compare auto vs. fixed mode. |

**How:** On the board, `cat /sys/class/drm/card0-HDMI*/status` gives the connector name.

---

## Experiment 6: Disable scaling/downsampling during VO init with `--zoom=1` or `--reshaped`
| Expected gain | Risk | Exact change | Measurement |
|---|---|---|---|
| **Unknown, measure** — may skip a scaling pass that GL init otherwise performs. | **Letterboxed/incorrect video** if the zoom conflicts with the mode. | Add `--zoom=1` (or `--reshaped=1280x720`) to the argv. | Measure init time with/without. Check log for "scaling" or "resize" lines during init. |

---

## Experiment 7: Switch video screen earlier — `--vo=gpu` on the panel (card1) from the start
| Expected gain | Risk | Exact change | Measurement |
|---|---|---|---|
| **Unknown** — panel is 320x170; may init faster than HDMI vc4. | **Panel may go black** if vc4 dumb mode fails on the small connector. | In `play_video` (ui.py:673), the dev is already chosen per screen: `dev = "/dev/dri/card0" if name == "hdmi" else "/dev/dri/card1"`. Change the mpv argv to always use `--vo=gpu` regardless of `--vo=null` switch, i.e., remove the null→gpu switch entirely for both screens. | Measure time-to-first-frame on panel vs HDMI. Compare to current null→gpu switch time. |

---

## Summary of Prioritized Course of Action

1. **Try Experiment 1 first** — starting with `--vo=gpu` from the beginning eliminates the most costly second init. It's a single code change (ui.py:728-731 + remove ui.py:787) and has the highest potential gain (~8–10 s). Measure with the log setup described.

2. **If Experiment 1 gives a black screen**, fall back to Experiment 2 (`--gpu-dumb-mode=yes`) which forces the mode that mpv auto-detects anyway (per M0 notes).

3. **If Experiment 1 works but we want more gain**, add Experiment 3 (`--vd-lavc-threads=4 --profile=fast`) and Experiment 5 (`--drm-mode` / `--drm-connector`) — these are incremental and low-risk.

4. **Only if the video is on the panel** (not HDMI), try Experiment 4 (`--hwdec=v4l2m2m`). Do **not** use it on HDMI because the plan explicitly says HDMI stays black with v4l2m2m + DRM overlay.

5. **Always keep a fallback**: the current code path (`--vo=null` → `set_property vo gpu`) should remain reachable by restoring `--vo=null` and the IPC switch if any experiment causes a hang.

**Measurement protocol for all experiments:**
- Command: `mpv --no-config --no-terminal --input-ipc-server=<sock> --log-file=/tmp/cz-mpv.log --msg-level=all=v <args> <url> --pause=yes`
- Log level: `all=v` shows every property change, log level messages, and init steps.
- Look for these key lines in the log (order matters):
  - `CLI: set_property "vo" = "gpu"` / `CLI: set_property "vo" = "null"`
  - `VO: initialize`
  - `DRM: mode set`
  - `GL: context created`
  - `EGL: probe`
  - `video-params/w` (property value, indicates first frame ready)
  - `cache-buffering-state` (when it exceeds 1.0)
- Extract the timestamp of the first `video-params/w` appearance. That is the "time-to-first-frame."

**Fallback strategy:** If an experiment makes mpv unresponsive (no socket, no log), kill the process and compare log timestamps from the previous run. The code in `play_video` already handles proc death gracefully (terminate → wait → reclaim screen).
