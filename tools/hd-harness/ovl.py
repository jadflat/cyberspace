#!/usr/bin/env python3
"""Board probe: can the idle persistent HDMI player show the app as an OSD overlay
(overlay-add from a /dev/shm BGRA file), how much does an update cost, and how fast
is V -> first frame from that state, with the overlay kept up while it loads?"""
import mmap
import os
import subprocess
import sys
import time

sys.path.insert(0, "/usr/share/cyberspace")
import ui
from PIL import Image, ImageDraw

VID = sys.argv[1] if len(sys.argv) > 1 else "/tmp/t.mp4"
SOCK = "/tmp/ovl.sock"
SHM = "/dev/shm/cz-ovl.bgra"
W, H = 854, 480


def start():
    try:
        os.unlink(SOCK)
    except OSError:
        pass
    errf = open("/tmp/ovlmpv.log", "wb")
    p = subprocess.Popen(
        ["mpv", "--no-config", "--no-terminal", "--input-ipc-server=" + SOCK,
         "--idle=yes", "--keep-open=yes", "--force-window=immediate",
         "--vo=gpu", "--gpu-context=drm", "--gpu-api=opengl",
         "--drm-device=/dev/dri/card0", "--drm-mode=1280x720",
         "--drm-draw-surface-size=854x480", "--profile=fast", "--fbo-format=rgb8",
         "--background-color=#000000",
         "--osd-level=0", "--osc=no", "--osd-bar=no",
         "--input-default-bindings=no", "--input-terminal=no", "--ytdl=no",
         "--audio-buffer=1", "--audio-stream-silence=yes", "--mute=yes",
         "--cache=auto", "--cache-secs=20",
         "--demuxer-max-bytes=48MiB", "--demuxer-max-back-bytes=8MiB"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errf,
        start_new_session=True)
    errf.close()
    ipc = ui.MpvIPC(SOCK)
    t = time.time()
    ok = ipc.connect(wait=30.0, alive=lambda: p.poll() is None)
    print("socket %r %.2fs" % (ok, time.time() - t), flush=True)
    return p, ipc


def frame(n):
    im = Image.new("RGB", (W, H), (20, 10, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((40, 40, W - 40, H - 40), outline=(255, 160, 0), width=6)
    d.text((80, 80), "OVERLAY %d" % n, fill=(255, 200, 0))
    return im


def put(mm, im):
    t = time.time()
    a = im.convert("RGBA").tobytes("raw", "BGRA")
    mm[:] = a
    return time.time() - t


def cpu(pid):
    with open("/proc/%d/stat" % pid) as f:
        s = f.read().rsplit(")", 1)[1].split()
    return (int(s[11]) + int(s[12])) / os.sysconf("SC_CLK_TCK")


p, ipc = start()
t = time.time()
while ipc.get("vo-configured", .5) is not True and time.time() - t < 20:
    time.sleep(.1)
print("idle vo-configured=%r after %.2fs" % (ipc.get("vo-configured", .5), time.time() - t), flush=True)
fd = os.open(SHM, os.O_RDWR | os.O_CREAT, 0o600)
os.ftruncate(fd, W * H * 4)
mm = mmap.mmap(fd, W * H * 4)
lat = []
c0 = cpu(p.pid)
for n in range(10):
    dt = put(mm, frame(n))
    t = time.time()
    r = ipc.cmd_wait(5.0, "overlay-add", 1, 0, 0, SHM, 0, "bgra", W, H, W * 4)
    lat.append(time.time() - t)
    if n == 0:
        print("overlay-add -> %r (pack %.3fs)" % (r, dt), flush=True)
    time.sleep(.5)
print("overlay-add replies: max %.3fs avg %.3fs; mpv cpu for 10 updates in 5s: %.2fs" % (
    max(lat), sum(lat) / len(lat), cpu(p.pid) - c0), flush=True)
c0 = cpu(p.pid)
time.sleep(5)
print("mpv idle cpu 5s with overlay up: %.2fs" % (cpu(p.pid) - c0,), flush=True)
# V: keep the overlay (the loading page) until the first frame, then drop it
t0 = time.time()
ipc.send("set_property", "pause", False)
r = ipc.cmd_wait(5.0, "loadfile", VID, "replace")
print("loadfile -> %r %.2fs" % (r, time.time() - t0), flush=True)
first = None
while time.time() - t0 < 30 and p.poll() is None:
    pos = ipc.get("time-pos", .2)
    if isinstance(pos, (int, float)) and pos > 0:
        first = time.time() - t0
        ipc.send("overlay-remove", 1)
        break
    time.sleep(.03)
print("V -> first time-pos %s" % ("%.2fs" % first if first else "never"), flush=True)
time.sleep(2)
os.makedirs("/tmp/ovlshot", exist_ok=True)
ipc.cmd_wait(5.0, "overlay-add", 1, 0, 0, SHM, 0, "bgra", W, H, W * 4)
time.sleep(.5)
print("shot ->", ipc.cmd_wait(5.0, "screenshot-to-file", "/tmp/ovlshot/osd.png", "window"), flush=True)
ipc.send("overlay-remove", 1)
# second video straight after (the player stays up)
ipc.cmd_wait(5.0, "overlay-add", 1, 0, 0, SHM, 0, "bgra", W, H, W * 4)
ipc.cmd_wait(5.0, "stop")
time.sleep(1)
t0 = time.time()
ipc.cmd_wait(5.0, "loadfile", VID, "replace")
first = None
while time.time() - t0 < 30 and p.poll() is None:
    pos = ipc.get("time-pos", .2)
    if isinstance(pos, (int, float)) and pos > 0:
        first = time.time() - t0
        ipc.send("overlay-remove", 1)
        break
    time.sleep(.03)
print("2nd V -> first time-pos %s" % ("%.2fs" % first if first else "never"), flush=True)
try:
    ipc.cmd("quit")
    ipc.close()
except Exception:
    pass
try:
    p.wait(3)
except Exception:
    p.kill()
mm.close()
os.close(fd)
os.unlink(SHM)
print("--- mpv log tail", flush=True)
print(open("/tmp/ovlmpv.log", errors="replace").read()[-1500:], flush=True)
