"""Frames from tools/demo.py to video: python tools/demo_video.py <frames-dir> [out-dir]

Each frame is held until the next one's time, then the result is resampled to 30 fps.
The panel is scaled up 4x without smoothing. Needs ffmpeg on PATH.
"""
import os
import subprocess
import sys

SRC = sys.argv[1]
OUT = sys.argv[2] if len(sys.argv) > 2 else SRC


def concat(kind):
    d = os.path.join(SRC, kind)
    rows = [l.split() for l in open(os.path.join(d, "times.txt")) if l.strip()]
    if len(rows) < 2:
        return None
    lst = os.path.join(d, "list.txt")
    with open(lst, "w", newline="") as f:
        for (t, name), (t2, _) in zip(rows, rows[1:] + [(str(float(rows[-1][0]) + 2), "")]):
            f.write("file '%s'\nduration %.3f\n" % (name, max(.001, float(t2) - float(t))))
        f.write("file '%s'\n" % rows[-1][1])
    return lst, float(rows[0][0])


def encode(kind, vf, name):
    got = concat(kind)
    if not got:
        print(kind, "no frames")
        return
    lst, start = got
    out = os.path.join(OUT, name)
    pad = "tpad=start_duration=%.3f:start_mode=clone," % start if start > .05 else ""
    subprocess.check_call(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
                           "-vf", pad + vf + ",fps=30,format=yuv420p", "-c:v", "libx264",
                           "-crf", "18", "-preset", "slow", "-movflags", "+faststart", out])
    print(out)


encode("panel", "scale=iw*4:ih*4:flags=neighbor", "cyberspace-panel.mp4")
encode("hdmi", "scale=1280:720", "cyberspace-hdmi.mp4")
