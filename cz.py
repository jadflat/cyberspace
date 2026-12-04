"""Cardputer Zero screen (320x170 RGB565 /dev/fb0) and keyboard (tca8418) for test apps."""
import fcntl, mmap, os, select, struct, subprocess
import numpy as np
import evdev
from PIL import Image, ImageDraw, ImageFont

W, H = 320, 170
FONT_DIR = "/usr/share/fonts/truetype/dejavu/"


def font(size, bold=False):
    try:
        return ImageFont.truetype(FONT_DIR + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), size)
    except OSError:
        return ImageFont.load_default()


def find_panel():
    """The 320x170 panel; fb0/fb1 swap when HDMI is attached at boot."""
    for n in range(4):
        path = f"/dev/fb{n}"
        try:
            with open(path, "rb") as f:
                v = struct.unpack("40I", fcntl.ioctl(f, 0x4600, bytes(160)))
        except OSError:
            continue
        if (v[0], v[1], v[6]) == (W, H, 16):
            return path
    return "/dev/fb0"


class Screen:
    def __init__(self, path=None):
        path = path or find_panel()
        self.f = open(path, "r+b", buffering=0)
        v = struct.unpack("40I", fcntl.ioctl(self.f, 0x4600, bytes(160)))
        self.w, self.h, bits = v[0], v[1], v[6]
        fix = fcntl.ioctl(self.f, 0x4602, bytes(80))
        self.stride = struct.unpack_from("I", fix, 48)[0]  # line_length (64-bit layout)
        if bits != 16 or (self.w, self.h) != (W, H):
            raise SystemExit(f"unexpected screen {self.w}x{self.h} {bits} bpp")
        self.mm = mmap.mmap(self.f.fileno(), self.stride * self.h)
        self.saved = self.mm[:]

    def show(self, img):
        a = np.asarray(img.convert("RGB"), dtype=np.uint16)
        px = ((a[..., 0] >> 3) << 11) | ((a[..., 1] >> 2) << 5) | (a[..., 2] >> 3)
        if self.stride == W * 2:
            self.mm[:] = px.astype("<u2").tobytes()
        else:
            for y in range(H):
                self.mm[y * self.stride:y * self.stride + W * 2] = px[y].astype("<u2").tobytes()

    def close(self):
        self.mm[:] = self.saved
        self.mm.close()
        self.f.close()


VOL_CMDS = {"volumeup": "pactl set-sink-mute @DEFAULT_SINK@ 0; pactl set-sink-volume @DEFAULT_SINK@ +5%;"
                        " v=$(pactl get-sink-volume @DEFAULT_SINK@ | grep -o '[0-9]*%' | head -1 | tr -d %);"
                        " [ \"${v:-0}\" -gt 100 ] && pactl set-sink-volume @DEFAULT_SINK@ 100%",
            "volumedown": "pactl set-sink-mute @DEFAULT_SINK@ 0; pactl set-sink-volume @DEFAULT_SINK@ -5%",
            "mute": "pactl set-sink-mute @DEFAULT_SINK@ toggle"}
# remember the level for the next app start (osd.h vol_restore reads ~/.czvolume: "percent muted")
VOL_SAVE = ("; v=$(pactl get-sink-volume @DEFAULT_SINK@ | grep -o '[0-9]*%' | head -1 | tr -d %);"
            " m=$(pactl get-sink-mute @DEFAULT_SINK@ | grep -q yes && echo 1 || echo 0);"
            " [ \"${v:-0}\" -gt 100 ] && v=100;"
            " [ -n \"$v\" ] && echo \"$v $m\" > \"$HOME/.czvolume\"")
VOL_CMDS = {k: "{ " + c + "; }" + VOL_SAVE for k, c in VOL_CMDS.items()}


class Keys:
    def __init__(self, volume=True):
        """volume: the Fn volume keys set the volume here (we grab the keyboard, so the system
        never sees them) and are not passed on; False passes them on (the radio does its own)."""
        self.volume = volume
        self.on_up = None  # opt-in: called with the key name on release
        self.repeat = True  # pass the kernel's auto-repeat events (value 2) on
        self.no_repeat = set()  # except these key names (the app repeats them itself)
        self.dev = None
        for p in evdev.list_devices():
            d = evdev.InputDevice(p)
            if "tca8418" in d.name.lower():
                self.dev = d
                break
            d.close()
        if not self.dev:
            raise SystemExit("keyboard not found")
        self.grab()
        # drop anything already queued (the key that launched us)
        try:
            while self.dev.read_one():
                pass
        except (BlockingIOError, OSError):
            pass

    @staticmethod
    def name(code):
        """The key name for an evdev code, e.g. KEY_UP -> 'up'."""
        n = evdev.ecodes.KEY.get(code, "")
        if isinstance(n, (list, tuple)):
            n = n[0]
        return n.removeprefix("KEY_").lower()

    def held(self):
        """Names of the keys held now (the kernel's state, not the event queue)."""
        try:
            return {self.name(c) for c in self.dev.active_keys()}
        except OSError:
            return set()

    def poll(self, timeout):
        """Yields key names (e.g. 'up', 'enter', 'esc', 'a') on press and auto-repeat
        (with self.repeat off, or a name in self.no_repeat, the kernel's value-2
        events are dropped, so an app can do its own hold-to-repeat)."""
        if not select.select([self.dev.fd], [], [], timeout)[0]:
            return
        try:
            for e in self.dev.read():
                if e.type == evdev.ecodes.EV_KEY and (e.value in (1, 2) or (e.value == 0 and self.on_up)):
                    n = self.name(e.code)
                    if e.value == 2 and (not self.repeat or n in self.no_repeat):
                        continue
                    if e.value == 0:
                        if not (self.volume and n in VOL_CMDS):
                            self.on_up(n)
                        continue
                    if self.volume and n in VOL_CMDS:
                        if e.value == 1 or n != "mute":
                            subprocess.Popen(["sh", "-c", VOL_CMDS[n]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        continue
                    yield n
        except BlockingIOError:
            return

    def grab(self):
        """Keys come only to us (the launcher behind must not see them)."""
        try:
            self.dev.grab()
        except OSError:
            pass

    def ungrab(self):
        """Before running a game that reads the keyboard itself."""
        try:
            self.dev.ungrab()
        except OSError:
            pass

    def close(self):
        self.ungrab()
        self.dev.close()


# per-emulator settings and recently played list: ~/.config/cardputerzero/emu-<name>.json
RECENT_MAX = 12


def _emu_path(name):
    return os.path.expanduser(f"~/.config/cardputerzero/emu-{name}.json")


def emu_load(name):
    import json
    try:
        with open(_emu_path(name)) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def emu_save(name, d):
    import json
    p = _emu_path(name)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".tmp", "w") as f:
            json.dump(d, f, indent=0)
        os.replace(p + ".tmp", p)
    except OSError:
        pass


def recent_add(d, path):
    """Put path (a full path) first in d['recent']."""
    r = [p for p in d.get("recent", []) if p != path]
    d["recent"] = ([path] + r)[:RECENT_MAX]


def recent_list(d):
    """The recently played paths that still exist."""
    return [p for p in d.get("recent", []) if os.path.isfile(p)]
