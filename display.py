"""The HDMI output for Cyberspace HD: a real 1280x720 mode through DRM (one dumb buffer, plain ioctls, no libraries),
or the framebuffer at its own size when DRM can't be used. No numpy: Pillow does the pixel packing."""
import ctypes, errno, glob, json, mmap, os, queue, struct, subprocess, threading, time
try:
    import fcntl
except ImportError:                              # PC tests put a stand-in here
    fcntl = None
from PIL import Image, ImageChops
import PIL

try:                                             # the native compositor, if it was built
    FAST = ctypes.CDLL(os.path.join(os.path.dirname(os.path.abspath(__file__)), "libczfast.so"))
    _P, _S = ctypes.c_void_p, ctypes.c_size_t
    FAST.cz_compose_bgrx.argtypes = [_P, _S, _S, _S, _S, _S, _P, _S, _P, _S, _P, _S]
    FAST.cz_compose_565.argtypes = [_P, _S, _S, _S, _S, _S, _P, _S, _P, _S, _P, _S]
    FAST.cz_pack_bgrx.argtypes = [_P, _S, _S, _S, _S, _S, _P, _S]
    FAST.cz_pack_565.argtypes = [_P, _S, _S, _S, _S, _S, _P, _S]
except (OSError, AttributeError):
    FAST = None
if FAST is not None:                             # optional: an older .so still composes and packs
    try:
        _c = ctypes.c_uint8
        FAST.cz_pack4_bgrx.argtypes = [_P, _S, _S, _S, _S, _S, _P]
        FAST.cz_pack4_565.argtypes = [_P, _S, _S, _S, _S, _S, _P]
        FAST.cz_recolor.argtypes = [_P, _S, _S, _S, _S, _c, _c, _c, _c, _c, _c]
        FAST.cz_copy4.argtypes = [_P, _S, _S, _P, _S, _S, _S, _S]
        FAST.cz_shift_buf.argtypes = [_P, _S, _S, _S, _S, _S, ctypes.c_long, _S]
        FAST.cz_rotate4.argtypes = [_P, _S, _S, ctypes.c_long]
    except AttributeError:
        FAST.cz_pack4_bgrx = FAST.cz_pack4_565 = FAST.cz_recolor = FAST.cz_copy4 = None
        FAST.cz_shift_buf = FAST.cz_rotate4 = None

# Pillow's Imaging struct: getim() hands out a capsule to it, and `image` is the
# talloc'd `char *rows[ysize]`. The layout moved in Pillow 12 (mode became an
# enum int), so the offsets are picked by major version and checked per image.
_OFF = {11: (20, 24, 56, 80, 84), 12: (16, 20, 48, 72, 76)}   # xsize, ysize, image, pixelsize, linesize
_PIX = None                                            # None: untested, False: off
_cap_name = _cap_ptr = None
try:
    _py = ctypes.pythonapi
    _py.PyCapsule_GetName.restype = ctypes.c_char_p
    _py.PyCapsule_GetName.argtypes = [ctypes.py_object]
    _py.PyCapsule_GetPointer.restype = ctypes.c_void_p
    _py.PyCapsule_GetPointer.argtypes = [ctypes.py_object, ctypes.c_char_p]
    _cap_name, _cap_ptr = _py.PyCapsule_GetName, _py.PyCapsule_GetPointer
except AttributeError:
    pass


def block(dst, src, box, off=(0, 0)):
    """Copy a box of RGB pixels from src to dst natively (no crop/temporary image)."""
    if FAST is None or getattr(FAST, "cz_copy4", None) is None:
        return False
    d, s = rows_of(dst), rows_of(src)
    if d is None or s is None:
        return False
    x0, y0, x1, y1 = box
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(dst.width, x1), min(dst.height, y1)
    sx, sy = x0 - off[0], y0 - off[1]
    if (x1 <= x0 or y1 <= y0 or sx < 0 or sy < 0
            or sx + (x1 - x0) > src.width or sy + (y1 - y0) > src.height):
        return False
    FAST.cz_copy4(ctypes.c_void_p(d), x0, y0, ctypes.c_void_p(s), sx, sy, x1 - x0, y1 - y0)
    return True


def rotate_rows(im, y, h, dy):
    """Move an image's rows by dy by rotating Pillow's row pointers (no pixel copy)."""
    if FAST is None or getattr(FAST, "cz_rotate4", None) is None:
        return False
    rows = rows_of(im)
    if rows is None:
        return False
    FAST.cz_rotate4(ctypes.c_void_p(rows), max(0, y), max(0, h), dy)
    return True


def can_recolor():
    """True when the native recolour is usable (the selected row can stay a cached tile)."""
    return FAST is not None and getattr(FAST, "cz_recolor", None) is not None and _PIX is not False


def recolor(im, box, a, b):
    """Replace the tile-background pixels of a just-pasted row with the highlight colour.

    Only pixels still exactly `a` change, so the antialiased glyph pixels keep the exact
    colour they were drawn with. False when the native helper is not available."""
    if FAST is None or getattr(FAST, "cz_recolor", None) is None:
        return False
    rows = rows_of(im)
    if rows is None:
        return False
    x0, y0, x1, y1 = box
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(im.width, x1), min(im.height, y1)
    if x1 <= x0 or y1 <= y0:
        return False
    FAST.cz_recolor(ctypes.c_void_p(rows), x0, y0, x1 - x0, y1 - y0,
                    a[0], a[1], a[2], b[0], b[1], b[2])
    return True


def rows_of(im):
    """The `char *rows[ysize]` of a Pillow RGB image, or None.

    Lets the native packers read the frame in place instead of a full
    `tobytes()` copy. Any doubt about the struct (Pillow build, mode, size)
    returns None, and the caller uses the ordinary bytes path.
    """
    global _PIX
    if _PIX is False or _cap_ptr is None:
        return None
    if im.mode != "RGB" or not im.width or not im.height:
        return None
    try:
        cap = im.getim()
        p = _cap_ptr(cap, _cap_name(cap))
        if not p:
            return None
        try:
            major = int(str(PIL.__version__).split(".")[0])
        except ValueError:
            major = 12
        off = _OFF.get(major) or _OFF[12]
        i32 = ctypes.c_int32.from_address
        if i32(p + off[0]).value != im.width or i32(p + off[1]).value != im.height:
            _PIX = False
            return None
        if i32(p + off[3]).value != 4:
            _PIX = False
            return None
        if i32(p + off[4]).value < im.width * 4:
            _PIX = False
            return None
        rows = ctypes.c_void_p.from_address(p + off[2]).value
        if not rows:
            _PIX = False
            return None
        if _PIX is None:
            first = ctypes.string_at(ctypes.c_void_p.from_address(rows).value, 4)
            r, g, b = im.getpixel((0, 0))
            if (first[0], first[1], first[2]) != (r, g, b):
                _PIX = False
                return None
            _PIX = True
        return rows
    except Exception:
        _PIX = False
        return None

MIRROR = "cz-hdmi-mirror.service"
W, H = 1280, 720
MODE = struct.Struct("=I10H3I32s")
RES, CONN, ENC = struct.Struct("=4Q8I"), struct.Struct("=4Q12I"), struct.Struct("=5I")
CRTC = struct.Struct("=Q7I68s")
FB, DUMB, MAP = struct.Struct("=7I"), struct.Struct("=6IQ"), struct.Struct("=2IQ")
DIRTY, CLIP = struct.Struct("=4IQ"), struct.Struct("=4H")


class NoScreen(Exception):
    """With a text that can be shown to the user."""


def iowr(nr, size):
    return 3 << 30 | size << 16 | ord("d") << 8 | nr


def plugged():
    for p in glob.glob("/sys/class/drm/card*-HDMI*/status"):
        try:
            with open(p) as f:
                if f.read().strip() == "connected":
                    return True
        except OSError:
            pass
    return False


def call(fd, nr, st, *v):
    b = bytearray(st.pack(*v))
    fcntl.ioctl(fd, iowr(nr, st.size), b, True)
    return list(st.unpack(b))


def ids(n, size=4):
    return (ctypes.c_uint8 * max(1, n * size))()


def words(a, n):
    return struct.unpack_from(f"={n}I", a)


def addr(a):
    return ctypes.addressof(a)


HD_MODE = "1920x1080"                    # what the HDMI runs now: the video player asks for the same


def hd_size():
    """The persistent HDMI player's draw surface (and the app's page on it): 854x480,
    scaled up to the TV mode. Measured 2026-12-11 on the board with 64 MB CMA:
    1920x1080 - mpv dies at the first overlay (CMA allocation fails);
    1280x720  - works, but CMA drops to ~1 MB: the first video took 17.8 s, keys froze 7 s;
    854x480   - video in 1.5 s, longest key gap 0.6 s, ~20 ms of mpv CPU a page update.
    With the player off (Settings) the app draws the TV at its full mode itself."""
    return 854, 480


def hd_surface():
    return "%dx%d" % hd_size()


def best(modes):
    """1920x1080 at 60 Hz if there is one, then 1280x720, else the biggest that is not over 1920x1080."""
    ok = [m for m in modes if not m[12] & 0x30 and m[1] >= 640 and m[6] >= 400]      # not interlaced or doubled
    for size in ((1920, 1080), (W, H)):
        hd = [m for m in ok if (m[1], m[6]) == size]
        if hd:
            return min(hd, key=lambda m: abs(m[11] - 60))
    ok = [m for m in ok if m[1] <= 1920 and m[6] <= 1080]
    return max(ok, key=lambda m: (m[1] * m[6], -abs(m[11] - 60))) if ok else None


HD720 = (74250, 1280, 1390, 1430, 1650, 0, 720, 725, 730, 750, 0, 60, 5, 0x40, b"1280x720")   # CEA VIC 4
HD1080 = (148500, 1920, 2008, 2052, 2200, 0, 1080, 1084, 1089, 1125, 0, 60, 5, 0x40, b"1920x1080")  # VIC 16


def edid_has(card, size):
    """True when the screen's EDID offers size at 60 Hz (its CEA VIC or a detailed timing)."""
    vic = {(1280, 720): 4, (1920, 1080): 16}[size]
    for p in glob.glob("/sys/class/drm/%s-HDMI*/edid" % os.path.basename(card)):
        try:
            with open(p, "rb") as f:
                e = f.read()
        except OSError:
            continue
        for k in range(54, min(len(e), 126), 18):                  # detailed timings
            t = e[k:k + 18]
            if len(t) == 18 and (t[0] or t[1]) and (t[2] | t[4] >> 4 << 8, t[5] | t[7] >> 4 << 8) == size:
                return True
        for b in range(128, len(e) - 127, 128):                    # CEA extensions
            x = e[b:b + 128]
            if x[0] != 2:
                continue
            i, end = 4, min(x[2], 127)
            while i < end:
                tag, n = x[i] >> 5, x[i] & 31
                if tag == 2 and any(v & 127 == vic for v in x[i + 1:i + 1 + n]):
                    return True
                i += n + 1
    return False


class Drm:
    bpp = 4
    detachable = True                    # the page can outlive the card (see detach)
    detached = False
    def __init__(self, path):
        self.mm, self.fb, self.handle, self.old, self.con = None, 0, 0, None, 0
        self.path = path                         # the HDMI card: a guest player opens the same one
        self.fd = os.open(path, os.O_RDWR | getattr(os, "O_CLOEXEC", 0))
        try:
            self.setup()
        except BaseException:
            self.close()
            raise

    def setup(self):
        fd = self.fd
        try:
            fcntl.ioctl(fd, 0x641E)              # master, so the zero-count query below re-probes the screen
        except OSError:
            pass
        r = call(fd, 0xA0, RES, *[0] * 12)
        nf, nc, nk, ne = r[4:8]
        a = [ids(n) for n in (nf, nc, nk, ne)]
        r = call(fd, 0xA0, RES, *map(addr, a), nf, nc, nk, ne, 0, 0, 0, 0)
        crtcs = words(a[1], min(nc, r[5]))
        for con in words(a[2], min(nk, r[6])):
            c = call(fd, 0xA7, CONN, *[0] * 8, con, *[0] * 7)
            if c[9] not in (11, 12) or c[11] != 1 or not c[4]:        # HDMI-A or -B, connected, with modes
                continue
            nm, np, n = c[4:7]
            b = [ids(n), ids(nm, MODE.size), ids(np), ids(np, 8)]
            c = call(fd, 0xA7, CONN, *map(addr, b), nm, np, n, 0, con, *[0] * 7)
            mode = listed = best([MODE.unpack_from(b[1], k * MODE.size) for k in range(min(nm, c[4]))])
            # A boot without a readable EDID leaves only 640x480..1024x768 in the list.
            if mode and (mode[1], mode[6]) != (1920, 1080):
                mode = next((m for m in (HD1080, HD720)
                             if (mode[1], mode[6]) != (m[1], m[6]) and m[1] * m[6] > mode[1] * mode[6]
                             and edid_has(self.path, (m[1], m[6]))), mode)
            encs = words(b[0], min(n, c[6]))
            if not mode or not encs:
                continue
            e = call(fd, 0xA6, ENC, c[7] or encs[0], 0, 0, 0, 0)
            crtc = e[2] if e[2] in crtcs else next((x for k, x in enumerate(crtcs) if e[3] >> k & 1), 0)
            if crtc:
                break
        else:
            raise NoScreen("no HDMI screen on this device")
        self.con, self.w, self.h = con, mode[1], mode[6]
        global HD_MODE                           # the player's --drm-mode must name a mode the connector lists
        HD_MODE = "%dx%d" % (listed[1], listed[6]) if listed else "%dx%d" % (self.w, self.h)
        self.old = call(fd, 0xA1, CRTC, 0, 0, crtc, 0, 0, 0, 0, 0, bytes(68))
        d = call(fd, 0xB2, DUMB, self.h, self.w, 32, 0, 0, 0, 0)
        self.handle, self.stride, self.size = d[4], d[5], d[6]
        self.fb = call(fd, 0xAE, FB, 0, self.w, self.h, self.stride, 32, 24, self.handle)[0]
        self.mm = mmap.mmap(fd, self.size, offset=call(fd, 0xB3, MAP, self.handle, 0, 0)[2])
        self.mm[:] = bytes(self.size)
        one = (ctypes.c_uint32 * 1)(con)
        try:
            call(fd, 0xA2, CRTC, addr(one), 1, crtc, self.fb, 0, 0, 0, 1, MODE.pack(*mode))
        except OSError as e:
            if e.errno in (errno.EACCES, errno.EPERM, errno.EBUSY):
                raise NoScreen("Another program is using the HDMI screen")
            raise

    def put(self, x, y, im):
        if self.mm is None:                      # detached: the page is not ours to write
            return
        b, n = im.tobytes("raw", "BGRX"), im.width * 4
        if x == 0 and n == self.stride:
            self.mm[y * n:y * n + len(b)] = b
            return
        for k in range(im.height):
            o = (y + k) * self.stride + x * 4
            self.mm[o:o + n] = b[k * n:k * n + n]

    def detach(self):
        """Close the card but keep the page in memory.

        The pixels stay on the CRTC (the fb still references the GEM object) and we can keep
        painting them, so the app's loading page stays up while a guest (mpv) builds its own
        output. The guest takes DRM master and its first commit replaces the page.

        Master must be dropped here: python's mmap dups the fd, so closing ours alone leaves
        the DRM file alive and we would stay master (mpv then never gets the CRTC)."""
        if self.mm is None:
            return False
        self.detached = True
        if self.fd >= 0:
            try:
                import fcntl
                fcntl.ioctl(self.fd, 0x641F)      # DRM_IOCTL_DROP_MASTER
            except OSError:
                pass
        self.release()                           # close the fd only: not master any more
        return True

    def drop_page(self):
        """Give the page up. The kernel keeps the pixels: the fb still holds its reference."""
        self.detached = True
        if self.mm is not None:
            try:
                self.mm.close()
            except (OSError, ValueError, BufferError):
                pass
            self.mm = None
        self.base = None                         # a cached pointer into the old mapping
        self.fb = self.handle = 0                # ids died with the fd: never ioctl them

    def close(self, restore=True):
        def quiet(fn):
            try:
                fn()
            except (OSError, ValueError):
                pass
        if restore and self.old and self.old[3] and self.fb:   # the picture that was there before
            o, one = self.old, (ctypes.c_uint32 * 1)(self.con)
            quiet(lambda: call(self.fd, 0xA2, CRTC, addr(one), 1, *o[2:6], 0, o[7], o[8]))
        if self.mm:
            quiet(self.mm.close)
        if restore:                              # a guest handoff keeps the fb up: holder fd
            if self.fb:
                quiet(lambda: call(self.fd, 0xAF, struct.Struct("=I"), self.fb))
                self.fb = 0
            if self.handle:
                quiet(lambda: call(self.fd, 0xB4, struct.Struct("=I"), self.handle))
                self.handle = 0
            quiet(lambda: os.close(self.fd))
            self.fd = -1

    def release(self):
        """Drops a fd held across a guest handoff: the new screen is open by now."""
        if getattr(self, "fd", -1) >= 0:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = -1


class MpvOut:
    """HDMI through the persistent mpv player: the app's page is an OSD overlay.

    The player owns DRM (its GL context costs 5-7 s to build, so it is built once and kept);
    the app draws into a BGRA page in /dev/shm and `overlay-add` shows it over mpv's idle
    window. A video plays under it: hide() takes the overlay away at the first frame, show()
    puts the app back. Updates are coalesced: one overlay-add costs mpv ~35 ms of CPU."""
    bpp = 4
    detachable = False
    mpv = True
    GAP = .08                            # at most ~12 overlay updates a second

    def __init__(self, ipc, w=854, h=480, on_close=None):
        self.ipc, self.w, self.h, self.on_close = ipc, w, h, on_close
        self.stride = w * 4
        self.path = "/dev/shm/cz-hd-%d.bgra" % os.getpid()
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o600)
        os.ftruncate(self.fd, self.stride * h)
        self.mm = mmap.mmap(self.fd, self.stride * h)
        self.hidden = False
        self.due = False                 # drawn but not yet sent to mpv
        self.at = 0.0

    def put(self, x, y, im):
        if self.mm is None:
            return
        b, n = im.convert("RGBA").tobytes("raw", "BGRA"), im.width * 4
        for k in range(im.height):
            o = (y + k) * self.stride + x * 4
            self.mm[o:o + n] = b[k * n:k * n + n]

    def present(self, box=None):
        self.due = True
        self.flush()

    def flush(self, force=False):
        """Send the page to mpv when it changed (rate-limited unless forced)."""
        if not self.due or self.hidden or self.mm is None or self.ipc is None:
            return False
        now = time.monotonic()
        if not force and now - self.at < self.GAP:
            return False
        self.at, self.due = now, False
        self.ipc.send("overlay-add", 1, 0, 0, self.path, 0, "bgra", self.w, self.h, self.stride)
        return True

    def hide(self):
        """The video's first frame is up: take the app's page off the TV."""
        self.hidden = True
        if self.ipc is not None:
            self.ipc.send("overlay-remove", 1)

    def show(self):
        """The video is over: the app's page goes back on (the caller redraws it whole)."""
        self.hidden = False
        self.due = True

    def close(self, restore=True):
        if self.ipc is not None:
            self.ipc.send("overlay-remove", 1)
        if self.mm is not None:
            try:
                self.mm.close()
            except (BufferError, ValueError):
                pass
            self.mm = None
        self.base = None
        if self.fd >= 0:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = -1
        try:
            os.unlink(self.path)
        except OSError:
            pass
        cb, self.on_close = self.on_close, None
        if cb is not None:
            cb()                         # the player goes with its page

    def release(self):
        self.close()


def to565(im):
    """RGB565 bytes, little-endian: the two bytes are the two channels of an LA picture."""
    r, g, b = im.split()
    hi = ImageChops.add(r.point([v & 0xF8 for v in range(256)]), g.point([v >> 5 for v in range(256)]))
    lo = ImageChops.add(g.point([v << 3 & 0xE0 for v in range(256)]), b.point([v >> 3 for v in range(256)]))
    return Image.merge("LA", (lo, hi)).tobytes()


class Fb:
    """A 16-bit framebuffer: big = the HDMI one, else the panel (fb0 and fb1 can swap)."""
    bpp = 2
    detachable = False                   # an fbdev page cannot survive a guest's modeset
    def __init__(self, big=True):
        for p in sorted(glob.glob("/dev/fb*")):
            try:
                f = open(p, "r+b", buffering=0)
            except OSError:
                continue
            v = struct.unpack("40I", fcntl.ioctl(f, 0x4600, bytes(160)))
            if v[6] == 16 and ((v[0] >= 640 and v[1] >= 400) if big else (v[0], v[1]) == (320, 170)):
                break
            f.close()
        else:
            raise NoScreen("no HDMI framebuffer" if big else "no panel")
        self.f, self.w, self.h = f, v[0], v[1]
        self.stride = struct.unpack_from("I", fcntl.ioctl(f, 0x4602, bytes(80)), 48)[0]
        if big:
            try:
                fcntl.ioctl(f, 0x4611, 0)        # wake a screen plugged in after the start
            except OSError:
                pass
        self.mm = mmap.mmap(f.fileno(), self.stride * self.h)
        self.keep = None if big else self.mm[:]

    def put(self, x, y, im):
        b, n = to565(im), im.width * 2
        for k in range(im.height):
            o = (y + k) * self.stride + x * 2
            self.mm[o:o + n] = b[k * n:k * n + n]

    def close(self):
        self.mm[:] = self.keep or bytes(self.stride * self.h)
        self.mm.close()
        self.f.close()


class PanelJobs:
    """Sends panel boxes on one worker thread, so drawing never waits for the panel.

    DIRTYFB copies the shown buffer to the panel over SPI (25 ms for the whole panel) and
    acts only on the framebuffer the CRTC scans out: dirtying any other buffer is a no-op
    (measured on the board, 0.1 ms and nothing drawn). So the worker dirties the live
    buffer. `present(box)` merges the box into the one waiting and returns at once; a
    frame drawn during a send goes out with the next one. A dirty error falls back to
    synchronous sends.
    """
    def __init__(self, dirty, fb):
        self.dirty, self.fb = dirty, fb
        self.cv = threading.Condition()
        self.box, self.busy, self.stop, self.error = None, False, False, None
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def present(self, b):
        if b[2] <= b[0] or b[3] <= b[1]:
            return
        if self.error is not None or not self.th.is_alive():
            self.dirty(self.fb, b)
            return
        with self.cv:
            o = self.box
            self.box = b if o is None else (min(o[0], b[0]), min(o[1], b[1]),
                                            max(o[2], b[2]), max(o[3], b[3]))
            self.cv.notify_all()

    def _run(self):
        while True:
            with self.cv:
                while self.box is None and not self.stop:
                    self.cv.wait()
                if self.box is None:
                    return
                b, self.box, self.busy = self.box, None, True
            try:
                self.dirty(self.fb, b)
            except Exception as e:               # recorded; present() now goes synchronous
                self.error = e
            finally:
                with self.cv:
                    self.busy = False
                    self.cv.notify_all()

    def flush(self, timeout=1.0):
        end = time.monotonic() + timeout
        with self.cv:
            while (self.box is not None or self.busy) and self.th.is_alive():
                left = end - time.monotonic()
                if left <= 0:
                    break
                self.cv.wait(left)

    def close(self):
        self.flush()
        with self.cv:
            self.stop = True
            self.cv.notify_all()
        self.th.join(1.0)


class PanelDrm:
    """The 320x170 panel through KMS.

    The fbdev path batches damage in a 50 ms workqueue; a key burst then reaches the
    panel late and at ~20 fps.  A dumb buffer plus DRM_IOCTL_MODE_DIRTYFB sends each
    box now: a two-row strip is 0.5 ms, a whole 320x170 frame 25 ms.
    """
    bpp = 2
    STATE = os.path.join(os.path.expanduser("~"), ".cache", "cyberspace", "panel.json")

    def __init__(self, path="/dev/dri/card1"):
        self.path = path
        self.mm = None
        self.jobs = None
        self.fb = self.handle = 0
        self.old = None
        self.con = self.crtc = 0
        self.master = False
        self.mirror = subprocess.call(["systemctl", "--user", "is-active", "-q", MIRROR],
                                      stderr=subprocess.DEVNULL) == 0
        if self.mirror:
            subprocess.call(["systemctl", "--user", "stop", MIRROR], stderr=subprocess.DEVNULL)
        self.fd = -1
        try:
            self.fd = os.open(path, os.O_RDWR | getattr(os, "O_CLOEXEC", 0))
            self.setup()
        except BaseException:
            self.close()
            raise

    def setup(self):
        fd = self.fd
        fcntl.ioctl(fd, 0x641E)                  # DRM_IOCTL_SET_MASTER
        self.master = True
        r = call(fd, 0xA0, RES, *[0] * 12)
        nf, nc, nk, ne = r[4:8]
        a = [ids(n) for n in (nf, nc, nk, ne)]
        r = call(fd, 0xA0, RES, *map(addr, a), nf, nc, nk, ne, 0, 0, 0, 0)
        crtcs = words(a[1], min(nc, r[5]))
        crtc = mode = con = None
        for cid in words(a[2], min(nk, r[6])):
            c = call(fd, 0xA7, CONN, *[0] * 8, cid, *[0] * 7)
            if c[11] != 1 or not c[4]:           # connected, with modes
                continue
            nm, np, n = c[4:7]
            b = [ids(n), ids(nm, MODE.size), ids(np), ids(np, 8)]
            c = call(fd, 0xA7, CONN, *map(addr, b), nm, np, n, 0, cid, *[0] * 7)
            modes = [MODE.unpack_from(b[1], k * MODE.size) for k in range(min(nm, c[4]))]
            # The panel is the 320x170 connector; never take an HDMI card by its first mode.
            m = next((x for x in modes if (x[1], x[6]) == (320, 170)), None)
            encs = words(b[0], min(n, c[6]))
            if not m or not encs:
                continue
            e = call(fd, 0xA6, ENC, c[7] or encs[0], 0, 0, 0, 0)
            cr = e[2] if e[2] in crtcs else next((x for k, x in enumerate(crtcs) if e[3] >> k & 1), 0)
            if cr:
                crtc, mode, con = cr, m, cid
                break
        if not crtc:
            raise NoScreen("no panel screen on this device")
        self.con, self.w, self.h = con, mode[1], mode[6]
        self.old = call(fd, 0xA1, CRTC, 0, 0, crtc, 0, 0, 0, 0, 0, bytes(68))
        d = call(fd, 0xB2, DUMB, self.h, self.w, 16, 0, 0, 0, 0)
        self.handle, self.stride, self.size = d[4], d[5], d[6]
        self.fb = call(fd, 0xAE, FB, 0, self.w, self.h, self.stride, 16, 16, self.handle)[0]
        self.mm = mmap.mmap(fd, self.size, offset=call(fd, 0xB3, MAP, self.handle, 0, 0)[2])
        self.mm[:] = bytes(self.size)
        self.crtc = crtc
        self.save()                              # before the switch, so a crash can be undone
        if os.environ.get("CZ_PANEL_ASYNC", "1") != "0":   # send boxes on a worker
            self.jobs = PanelJobs(self._dirty, self.fb)
        one = (ctypes.c_uint32 * 1)(con)
        try:
            call(fd, 0xA2, CRTC, addr(one), 1, crtc, self.fb, 0, 0, 0, 1, MODE.pack(*mode))
        except OSError as e:
            if e.errno in (errno.EACCES, errno.EPERM, errno.EBUSY):
                raise NoScreen("the panel is in use")
            raise

    def save(self):
        """The launcher's CRTC, so panel_restore() can put it back after a crash."""
        try:
            os.makedirs(os.path.dirname(self.STATE), exist_ok=True)
            with open(self.STATE, "w") as f:
                json.dump({"card": self.path, "crtc": self.crtc, "fb": self.old[3],
                           "conn": self.con, "mode_valid": self.old[7],
                           "mode": bytes(self.old[8]).hex()}, f)
        except (OSError, TypeError, ValueError):
            pass

    def _dirty(self, fb, box):
        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            return
        clip = bytearray(CLIP.pack(x0, y0, x1, y1))
        call(self.fd, 0xB1, DIRTY, fb, 0, 0, 1,
             ctypes.addressof(ctypes.c_char.from_buffer(clip)))

    def present(self, box):
        """Send one box on the worker (CZ_PANEL_ASYNC=0: now, in the caller)."""
        b = self.box(box)
        if self.jobs is not None:
            self.jobs.present(b)
            return
        self._dirty(self.fb, b)

    def box(self, box):
        return (max(0, int(box[0])), max(0, int(box[1])),
                min(self.w, int(box[2])), min(self.h, int(box[3])))

    def put(self, x, y, im):
        b, n = to565(im), im.width * 2
        for k in range(im.height):
            o = (y + k) * self.stride + x * 2
            self.mm[o:o + n] = b[k * n:k * n + n]

    def close(self, restore=True):
        def quiet(fn):
            try:
                fn()
            except (OSError, ValueError):
                pass
        if self.jobs is not None:                # the last box goes out before the restore
            quiet(self.jobs.close)
            self.jobs = None
        restored = False
        if restore and self.old and self.old[3] and self.fb and self.crtc:
            o, one = self.old, (ctypes.c_uint32 * 1)(self.con)
            try:
                call(self.fd, 0xA2, CRTC, addr(one), 1, *o[2:6], 0, o[7], o[8])
                restored = True
            except OSError:
                pass                             # the state file stays for the wrapper
        if self.mm:
            quiet(self.mm.close)
            self.mm = None
        if restore:                              # a guest handoff keeps the fb up: holder fd
            if self.fb:
                quiet(lambda: call(self.fd, 0xAF, struct.Struct("=I"), self.fb))
                self.fb = 0
            if self.handle:
                quiet(lambda: call(self.fd, 0xB4, struct.Struct("=I"), self.handle))
                self.handle = 0
        if self.master:
            quiet(lambda: fcntl.ioctl(self.fd, 0x641F))
            self.master = False
        if getattr(self, "fd", -1) >= 0 and restore:
            quiet(lambda: os.close(self.fd))
            self.fd = -1
        if restored:
            quiet(lambda: os.remove(self.STATE))
        if self.mirror and restore:
            unmirror(True)                       # the mirror reads fb1, which is current again
            self.mirror = False

    def release(self):
        """Drops a fd held across a guest handoff: the new screen is open by now."""
        if getattr(self, "fd", -1) >= 0:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = -1


def panel():
    """The panel: direct KMS when possible (no 50 ms fbdev batch), else its framebuffer."""
    if os.path.exists("/dev/dri/card1"):
        try:
            return PanelDrm()
        except Exception:
            pass
    return Fb(False)


def panel_restore():
    """After a crash: put the launcher's CRTC back on the panel. True when it did."""
    try:
        with open(PanelDrm.STATE) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return False
    fd, ok = -1, False
    try:
        fd = os.open(d["card"], os.O_RDWR | getattr(os, "O_CLOEXEC", 0))
        fcntl.ioctl(fd, 0x641E)
        one = (ctypes.c_uint32 * 1)(int(d["conn"]))
        call(fd, 0xA2, CRTC, addr(one), 1, int(d["crtc"]), int(d["fb"]), 0, 0, 0,
             int(d["mode_valid"]), bytes.fromhex(d["mode"]))
        ok = True
    except (OSError, KeyError, TypeError, ValueError):
        pass
    finally:
        if fd >= 0:
            try:
                fcntl.ioctl(fd, 0x641F)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass
    if ok:
        try:
            os.remove(PanelDrm.STATE)
        except OSError:
            pass
    return ok


def hdmi():
    """The HDMI screen and whether the mirror was stopped for it; raises NoScreen with the reason."""
    if not plugged():
        raise NoScreen("")
    mirror = subprocess.call(["systemctl", "--user", "is-active", "-q", MIRROR], stderr=subprocess.DEVNULL) == 0
    if mirror:
        subprocess.call(["systemctl", "--user", "stop", MIRROR], stderr=subprocess.DEVNULL)
    try:
        for p in sorted(glob.glob("/dev/dri/card*")):
            try:
                return Drm(p), mirror
            except NoScreen as e:
                if str(e).startswith("Another"):
                    raise
            except (OSError, ValueError):
                pass
        try:
            return Fb(), mirror
        except OSError as e:
            raise NoScreen(f"HDMI can't be opened ({e.strerror})")
    except BaseException:
        unmirror(mirror)
        raise


def unmirror(was):
    if was:
        subprocess.call(["systemctl", "--user", "start", MIRROR], stderr=subprocess.DEVNULL)


class Screen:
    """Shows pictures on an output, sending only what changed, with the rain behind whatever is background-coloured."""
    STRIP = 24

    def __init__(self, out, mirror=False):
        self.out, self.mirror, self.w, self.h = out, mirror, out.w, out.h
        self.old = self.rain = self.mask = self.rainbg = None
        self.solid, self.back = [], None

    def scroll(self, x, y, w, h, dy):
        """Move the output rows in place, so only the repainted rows need sending."""
        if FAST is None or getattr(FAST, "cz_shift_buf", None) is None or not hasattr(self.out, "mm"):
            return False
        base = getattr(self.out, "base", None)
        if base is None:
            try:
                base = self.out.base = ctypes.addressof(ctypes.c_char.from_buffer(self.out.mm))
            except (TypeError, ValueError):
                return False
        bpp = getattr(self.out, "bpp", 4)
        FAST.cz_shift_buf(base, self.out.stride, x, y, w, h, dy, bpp)
        return True

    def set_rain(self, on):
        if on != bool(self.rain):
            import rain
            self.rain = rain.Rain(self.w, self.h) if on else None
            self.mask = Image.new("L", (self.w, self.h)) if on else None
            self.rainbg = None
            if on:
                import cs
                self.rainbg = Image.new("RGB", (self.w, self.h), cs.BG)
                self.rainbg.paste(cs.mix(cs.BG, cs.FG, rain.STRENGTH), (0, 0), self.rain.im)
            self.old = None

    def fast_pack(self, box, part, src=None):
        """Writes an RGB box straight to the output with the native packer (no rain).
        src: the whole frame; when given, its pixels are read in place (no tobytes)."""
        if FAST is None or not hasattr(self.out, "mm"):
            return None
        base = getattr(self.out, "base", None)
        if base is None:
            try:
                base = self.out.base = ctypes.addressof(ctypes.c_char.from_buffer(self.out.mm))
            except (TypeError, ValueError):
                return None
        rows = rows_of(src) if src is not None else None
        if rows is not None and getattr(FAST, "cz_pack4_bgrx", None) is not None:
            w, h = box[2] - box[0], box[3] - box[1]
            if getattr(self.out, "bpp", 4) == 2:
                f, stride = FAST.cz_pack4_565, self.out.stride // 2
            else:
                f, stride = FAST.cz_pack4_bgrx, self.out.stride // 4
            f(base, stride, box[0], box[1], w, h, ctypes.c_void_p(rows))
            return w * h
        if part is None:
            return None
        w, h = part.size
        pb = part.tobytes()
        if getattr(self.out, "bpp", 4) == 2:
            f, stride = FAST.cz_pack_565, self.out.stride // 2
        else:
            f, stride = FAST.cz_pack_bgrx, self.out.stride // 4
        f(base, stride, box[0], box[1], w, h, ctypes.cast(ctypes.c_char_p(pb), ctypes.c_void_p), w * 3)
        return w * h

    def mixed(self, box, part):
        """The picture's part over the rain."""
        c = self.rainbg.crop(box)
        c.paste(part, (0, 0), self.mask.crop(box))
        return c

    def fast(self, box, part):
        """Composes the box over the rain and writes it with the native library; None if it cannot."""
        if FAST is None or not hasattr(self.out, "mm"):
            return None
        base = getattr(self.out, "base", None)
        if base is None:
            try:
                base = self.out.base = ctypes.addressof(ctypes.c_char.from_buffer(self.out.mm))
            except (TypeError, ValueError):
                return None
        w, h = part.size
        pb, gb, mb = part.tobytes(), self.rainbg.crop(box).tobytes(), self.mask.crop(box).tobytes()
        vp = ctypes.c_void_p
        if getattr(self.out, "bpp", 4) == 2:
            f, stride = FAST.cz_compose_565, self.out.stride // 2
        else:
            f, stride = FAST.cz_compose_bgrx, self.out.stride // 4
        f(base, stride, box[0], box[1], w, h,
          ctypes.cast(ctypes.c_char_p(pb), vp), w * 3,
          ctypes.cast(ctypes.c_char_p(gb), vp), w * 3,
          ctypes.cast(ctypes.c_char_p(mb), vp), w)
        return w * h

    def show(self, im, solid=(), box=None, mask=None, rain_ok=True):
        """solid: boxes (pictures) with no rain inside. box: where drawing changed (None: compare all).
        mask: the rain mask built while drawing (None: work it out from the pixels). rain_ok=False
        sends the content as-is (a key burst: rain is paused, no mask work). Gives pixels sent."""
        import cs
        if getattr(self.out, "mm", "keep") is None:    # the page was given away for good
            return 0
        new_theme = self.back != (cs.BG, cs.FG)
        if self.rain and new_theme:
            import rain
            self.rainbg = Image.new("RGB", (self.w, self.h), cs.BG)
            self.rainbg.paste(cs.mix(cs.BG, cs.FG, rain.STRENGTH), (0, 0), self.rain.im)
        if self.rain and (new_theme or (mask is None and list(solid) != self.solid)):
            self.old = None
        self.solid, self.back = list(solid), (cs.BG, cs.FG)
        wet = self.rain is not None and rain_ok
        if self.old is None:
            b = (0, 0, self.w, self.h)
        elif box == ():
            return 0
        else:
            b = box or (0, 0, self.w, self.h)
            b = (max(0, b[0]), max(0, b[1]), min(self.w, b[2]), min(self.h, b[3]))
            if b[2] <= b[0] or b[3] <= b[1]:
                return 0
            if box is None and mask is None:
                d = ImageChops.difference(im.crop(b), self.old.crop(b)).getbbox()
                if not d:
                    return 0
                b = (b[0] + d[0], b[1] + d[1], b[0] + d[2], b[1] + d[3])
        part = None if (not wet and getattr(FAST, "cz_pack4_bgrx", None) is not None) else im.crop(b)
        whole = self.old is None or box is None
        if self.old is None:
            self.old = im.copy()
        elif part is not None:
            self.old.paste(part, b[:2])
        elif not block(self.old, im, b):
            part = im.crop(b)
            self.old.paste(part, b[:2])
        if wet:
            if mask is not None:
                if whole:
                    self.mask.paste(mask, (0, 0))
                else:
                    self.mask.paste(mask.crop(b), b[:2])
            else:
                r, g, bl = ImageChops.difference(part, Image.new("RGB", part.size, cs.BG)).split()
                m = ImageChops.lighter(ImageChops.lighter(r, g), bl).point([0] + [255] * 255)
                self.mask.paste(m, b[:2])
            for s in self.solid:
                s = (max(0, s[0] - b[0]), max(0, s[1] - b[1]), min(b[2] - b[0], s[2] - b[0]),
                     min(b[3] - b[1], s[3] - b[1]))
                if s[2] > s[0] and s[3] > s[1]:
                    self.mask.paste(255, (b[0] + s[0], b[1] + s[1], b[0] + s[2], b[1] + s[3]))
        n = self.fast(b, part) if wet else self.fast_pack(b, part, im)
        if n is None:
            if part is None:
                part = im.crop(b)
            if wet:
                part = self.mixed(b, part)
            self.out.put(b[0], b[1], part)
            n = part.width * part.height
        pres = getattr(self.out, "present", None)
        if pres is not None:
            pres(b)                       # panel KMS sends the box now; fbdev/HDMI need nothing
        return n

    def step(self):
        """One step of the rain: only the columns that moved."""
        import cs, rain
        n, col = 0, cs.mix(cs.BG, cs.FG, rain.STRENGTH)
        if self.rain and self.old:
            for box in self.rain.step():
                self.rainbg.paste(cs.BG, box)
                self.rainbg.paste(col, box, self.rain.im.crop(box))
                part = self.old.crop(box)
                got = self.fast(box, part)
                if got is None:
                    self.out.put(box[0], box[1], self.mixed(box, part))
                    got = (box[2] - box[0]) * (box[3] - box[1])
                n += got
        return n

    def close(self, restore=True):
        try:
            self.out.close(restore=restore)
        except TypeError:
            self.out.close()
        finally:
            unmirror(self.mirror)

    def release(self):
        """Lets go of a held fd after the guest: no CRTC or fb changes."""
        fn = getattr(self.out, "release", None)
        if fn is not None:
            fn()
        else:
            self.close()
