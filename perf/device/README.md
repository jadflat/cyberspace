# device: the real two-screen re-baseline

`rebaseline.py` is the measurement used for the 2026-12-04 numbers. It opens
the real panel (KMS) and a real HDMI output, drives the real app with mock
data, and times whole key frames on both screens at once. It never starts,
stops or deploys the app; run it with the app stopped and the board free.

```sh
# on the Cardputer Zero
cd /home/pi/czapps/cyberspace
python3 -B perf/device/rebaseline.py    # after copying this folder across
```

It prints one line per page (mean/median/min/max ms) and closes both outputs,
which restores the launcher's panel CRTC. The 2026-12-04 result:

| page | mean | min | max |
|---|---:|---:|---:|
| feed move | 56.2 | 40.9 | 66.0 |
| feed page | 45.4 | 8.8 | 90.9 |
| entry scroll | 9.0 | 7.8 | 11.3 |
| compose type | 12.2 | 9.1 | 14.5 |

On a feed move, a phase split (same day) showed HDMI show 5.1 ms, panel draw
10.9 ms and **panel present 22.8 ms**. The panel's damage box is the whole body
`(0,22,321,166)` because 320x170 shows only three list rows, so a one-row move
scrolls all of them; HDMI's box is ~964x207.
