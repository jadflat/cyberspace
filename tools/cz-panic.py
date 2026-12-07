#!/usr/bin/python3
"""cz-panic: hold Esc for 3 seconds -> run cz-recover.

Watches the merged keyboard stream (event5) directly, so it works no matter which
app is frozen. The keyboard chip is kept alive by cz-kbd-watch, so the hold always
reaches here. Debounced: one recovery per 15 s. Runs as a root service.
"""
import select, subprocess, sys, time

EV_KEY, KEY_ESC = 0x01, 1
HOLD = 6.0
COOLDOWN = 15.0

fd = os_open = None
import os
fd = os.open("/dev/input/event5", os.O_RDONLY | os.O_NONBLOCK)
down_at = None
last = 0.0
print("cz-panic: watching event5 - hold Esc for 3 s to recover", flush=True)
while True:
    r, _, _ = select.select([fd], [], [], .25)
    now = time.monotonic()
    if r:
        try:
            data = os.read(fd, 256)
        except BlockingIOError:
            data = b""
        for i in range(0, len(data) - 15, 24):
            t, _ms, typ, code, val = data[i:i+16], data[i+8:i+16], data[i+16], data[i+18], data[i+20]
            if typ == EV_KEY and code == KEY_ESC:
                if val == 1 and down_at is None:
                    down_at = now
                elif val == 0:
                    down_at = None
    if down_at is not None and now - down_at >= HOLD and now - last >= COOLDOWN:
        print(time.strftime("%H:%M:%S"), "esc held 3 s: running cz-recover", flush=True)
        last = now
        down_at = None
        subprocess.run(["/usr/local/bin/cz-recover"], stdout=sys.stdout, stderr=sys.stderr)
