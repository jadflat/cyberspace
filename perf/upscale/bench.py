"""Benchmark the C nearest-neighbour upscale (czscale.c) against PIL for Option C:
640x360 RGB base -> 1280x720, BGRX and RGB565, full frame and the 962x572 body box.

Run:  python bench.py          (rebuilds czscale.dll from czscale.c when the source is newer)

Standalone prototype: no app files are read or written, the base is a seeded random RGB
image (nearest-neighbour timing does not depend on pixel values).  Verifies correctness
against PIL's NEAREST resize and an independent pixel formula, checks that sentinel
padding outside the written box is untouched, then times both paths.
"""
import ctypes
import gc
import hashlib
import os
import platform
import random
import shutil
import subprocess
import sys
import time

import PIL
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "czscale.c")
DLL = os.path.join(HERE, "czscale.dll")

W, H = 1280, 720                 # destination frame
BW, BH = 640, 360                # base
SCALE = 2
# body box in the full-res frame (ui.py: MX=32, SIDE=254, HEAD=84, FOOT=64 ->
# body at (286, 84) size 962x572; at K=0.5 the same box is (143, 42) size 481x286)
BX, BY, BWD, BHT = 286, 84, 962, 572
SBX, SBY = BX // SCALE, BY // SCALE
SBW, SBH = BWD // SCALE, BHT // SCALE

FILL = 0xCC                     # destination sentinel
PAD_COLS, PAD_ROWS = 64, 16     # extra stride/rows for the padding check

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok), detail))
    return bool(ok)


# ---------------------------------------------------------------- build + load
def build():
    if os.path.exists(DLL) and os.path.getmtime(DLL) >= os.path.getmtime(SRC):
        return
    bash = shutil.which("bash") or "bash"
    r = subprocess.run([bash, os.path.join(HERE, "build-pc.sh")], cwd=HERE,
                       capture_output=True, text=True)
    if r.returncode or not os.path.exists(DLL):
        sys.exit("build failed:\n" + r.stdout + r.stderr)


build()
lib = ctypes.CDLL(DLL)
U8P, Z = ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t
# dst, dst_stride(px), x, y, w, h, base, bw, bh, scale
lib.cz_upscale_bgrx.argtypes = [U8P, Z, Z, Z, Z, Z, U8P, Z, Z, Z]
lib.cz_upscale_bgrx.restype = None
lib.cz_upscale_565.argtypes = [U8P, Z, Z, Z, Z, Z, U8P, Z, Z, Z]
lib.cz_upscale_565.restype = None

# ---------------------------------------------------------------- base + references
rng = random.Random(20261203)
base = rng.randbytes(BW * BH * 3)
base_sha = hashlib.sha256(base).hexdigest()
base_img = Image.frombytes("RGB", (BW, BH), base)
pil_img = base_img.resize((W, H), Image.NEAREST)


def exp_bgrx(X, Y):
    """Expected BGRX at dst (X, Y): base pixel (X//2, Y//2), BGR order, X = 255."""
    o = ((Y // SCALE) * BW + (X // SCALE)) * 3
    r, g, b = base[o], base[o + 1], base[o + 2]
    return bytes((b, g, r, 255))


def exp_565(X, Y):
    """Expected little-endian RGB565 at dst (X, Y) (same packing as czfast.c)."""
    o = ((Y // SCALE) * BW + (X // SCALE)) * 3
    r, g, b = base[o], base[o + 1], base[o + 2]
    v = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
    return bytes((v & 0xFF, v >> 8))


def ref_565_from_rgb(rgb):
    """Full RGB565 image bytes from PIL-resized RGB pixels (independent of the C code)."""
    out = bytearray(len(rgb) // 3 * 2)
    j = 0
    for i in range(0, len(rgb), 3):
        r, g, b = rgb[i], rgb[i + 1], rgb[i + 2]
        v = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
        out[j] = v & 0xFF
        out[j + 1] = v >> 8
        j += 2
    return bytes(out)


pil_full_b = pil_img.tobytes("raw", "BGRX")                       # PIL full frame -> BGRX
pil_body_b = base_img.crop((SBX, SBY, SBX + SBW, SBY + SBH)) \
    .resize((BWD, BHT), Image.NEAREST).tobytes("raw", "BGRX")      # PIL body box -> BGRX
pil_full_565 = ref_565_from_rgb(pil_img.tobytes())                # PIL full frame -> 565

# ---------------------------------------------------------------- destination buffers
def mkbuf(n, fill=FILL):
    return bytearray([fill]) * n


def ptr(ba):
    return (ctypes.c_uint8 * len(ba)).from_buffer(ba)


FSTRIDE = W + PAD_COLS                      # padded full-frame destination
FROWS = H + PAD_ROWS
dst_full_b = mkbuf(FSTRIDE * FROWS * 4)
dst_full_5 = mkbuf(FSTRIDE * FROWS * 2)
dst_body_b = mkbuf(W * H * 4)               # exact-size body destination
dst_body_5 = mkbuf(W * H * 2)
dst_clip_b = mkbuf(W * H * 4)
dst_miss_b = mkbuf(W * H * 4)

p_full_b, p_full_5 = ptr(dst_full_b), ptr(dst_full_5)
p_body_b, p_body_5 = ptr(dst_body_b), ptr(dst_body_5)
p_clip, p_miss = ptr(dst_clip_b), ptr(dst_miss_b)
p_base = ctypes.cast(ctypes.c_char_p(base), U8P)


def channels_equal(a, b):
    """BGRX buffers equal in the B, G, R channels.

    The X byte is compared separately (x_is_255): PIL's raw BGRX leaves X = 0 while
    czfast/czscale write 255.  Both conventions already coexist in the app (display.py
    `put` sends PIL's bytes, cz_pack_bgrx writes 255); DRM's XRGB8888 ignores X.
    """
    return a[0::4] == b[0::4] and a[1::4] == b[1::4] and a[2::4] == b[2::4]


def x_is_255(b):
    return b[3::4] == b"\xff" * (len(b) // 4)


def rows_bytes(ba, stride_px, bpp, w, h):
    return b"".join(bytes(ba[r * stride_px * bpp:(r * stride_px + w) * bpp]) for r in range(h))


def box_bytes(ba, stride_px, bpp, x, y, w, h):
    out = bytearray()
    for r in range(y, y + h):
        o = (r * stride_px + x) * bpp
        out += ba[o:o + w * bpp]
    return bytes(out)


def with_sentinel_around(ba, stride_px, bpp, rows, box):
    """Copy of ba with everything outside `box` reset to FILL (so ba == this means
    nothing outside the box was written)."""
    ref = bytearray([FILL]) * (stride_px * rows * bpp)
    if box:
        x, y, w, h = box
        for r in range(y, y + h):
            o = (r * stride_px + x) * bpp
            ref[o:o + w * bpp] = ba[o:o + w * bpp]
    return ref


# ---------------------------------------------------------------- correctness
def verify():
    # ---- full frame, BGRX (padded stride + extra rows: sentinel must survive)
    lib.cz_upscale_bgrx(p_full_b, FSTRIDE, 0, 0, W, H, p_base, BW, BH, SCALE)
    got = rows_bytes(dst_full_b, FSTRIDE, 4, W, H)
    # PIL's raw BGRX leaves X = 0, we write 255 (both coexist in the app); compare BGR only
    check("full BGRX == PIL NEAREST resize+tobytes (BGR channels)",
          channels_equal(got, pil_full_b), f"{len(got):,} B")
    check("full BGRX X byte is 255 everywhere", x_is_255(got))
    check("full BGRX padding (64 cols + 16 rows) untouched",
          dst_full_b == with_sentinel_around(dst_full_b, FSTRIDE, 4, FROWS, (0, 0, W, H)))
    probes = [(0, 0), (W - 1, 0), (0, H - 1), (W - 1, H - 1),
              (1, 0), (2, 0), (3, 0), (0, 1), (0, 2), (0, 3),          # even/odd edge mapping
              (BX, BY), (BX + BWD - 1, BY), (BX, BY + BHT - 1), (BX + BWD - 1, BY + BHT - 1),
              (BX + BWD // 2, BY), (BX + BWD // 2, BY + BHT - 1),
              (BX, BY + BHT // 2), (BX + BWD - 1, BY + BHT // 2),
              (500, 300), (1000, 600), (641, 361), (639, 359)]
    bad = [f"{X},{Y}" for X, Y in probes
           if bytes(dst_full_b[((Y * FSTRIDE) + X) * 4:((Y * FSTRIDE) + X) * 4 + 4]) != exp_bgrx(X, Y)]
    check("full BGRX pixel probes (corners, box edges, even/odd)", not bad, ", ".join(bad))

    # ---- full frame, RGB565 (reference built from PIL's RGB output)
    lib.cz_upscale_565(p_full_5, FSTRIDE, 0, 0, W, H, p_base, BW, BH, SCALE)
    got5 = rows_bytes(dst_full_5, FSTRIDE, 2, W, H)
    check("full 565 == PIL RGB -> independent rgb565 reference", got5 == pil_full_565,
          f"{len(got5):,} B")
    check("full 565 padding untouched",
          dst_full_5 == with_sentinel_around(dst_full_5, FSTRIDE, 2, FROWS, (0, 0, W, H)))
    bad = [f"{X},{Y}" for X, Y in probes
           if bytes(dst_full_5[((Y * FSTRIDE) + X) * 2:((Y * FSTRIDE) + X) * 2 + 2]) != exp_565(X, Y)]
    check("full 565 pixel probes", not bad, ", ".join(bad))

    # ---- body box, BGRX
    lib.cz_upscale_bgrx(p_body_b, W, BX, BY, BWD, BHT, p_base, BW, BH, SCALE)
    gotb = box_bytes(dst_body_b, W, 4, BX, BY, BWD, BHT)
    check("body BGRX == PIL crop+resize+tobytes (BGR channels)",
          channels_equal(gotb, pil_body_b), f"{len(gotb):,} B")
    check("body BGRX == crop of the full-frame C result",
          gotb == box_bytes(dst_full_b, FSTRIDE, 4, BX, BY, BWD, BHT))
    check("body BGRX sentinel: everything outside the box untouched",
          dst_body_b == with_sentinel_around(dst_body_b, W, 4, H, (BX, BY, BWD, BHT)))
    bad = [f"{X},{Y}" for X, Y in [(BX, BY), (BX + BWD - 1, BY), (BX, BY + BHT - 1),
                                   (BX + BWD - 1, BY + BHT - 1), (BX + 1, BY), (BX, BY + 1),
                                   (BX + BWD - 2, BY + BHT - 1), (900, 400)]
           if bytes(dst_body_b[(Y * W + X) * 4:(Y * W + X) * 4 + 4]) != exp_bgrx(X, Y)]
    check("body BGRX box-edge pixel probes", not bad, ", ".join(bad))

    # ---- body box, RGB565
    lib.cz_upscale_565(p_body_5, W, BX, BY, BWD, BHT, p_base, BW, BH, SCALE)
    gotb5 = box_bytes(dst_body_5, W, 2, BX, BY, BWD, BHT)
    check("body 565 == crop of the full-frame C result",
          gotb5 == box_bytes(dst_full_5, FSTRIDE, 2, BX, BY, BWD, BHT), f"{len(gotb5):,} B")
    check("body 565 sentinel: everything outside the box untouched",
          dst_body_5 == with_sentinel_around(dst_body_5, W, 2, H, (BX, BY, BWD, BHT)))
    bad = [f"{X},{Y}" for X, Y in [(BX, BY), (BX + BWD - 1, BY + BHT - 1), (900, 400)]
           if bytes(dst_body_5[(Y * W + X) * 2:(Y * W + X) * 2 + 2]) != exp_565(X, Y)]
    check("body 565 box-edge pixel probes", not bad, ", ".join(bad))

    # ---- an unaligned box (odd x/y): dst(X,Y) must still be base[X//2, Y//2]
    dst_clip_b[:] = bytearray([FILL]) * len(dst_clip_b)     # fresh sentinel for this check
    ux, uy, uw, uh = 287, 85, 101, 51
    lib.cz_upscale_bgrx(p_clip, W, ux, uy, uw, uh, p_base, BW, BH, SCALE)
    gotu = box_bytes(dst_clip_b, W, 4, ux, uy, uw, uh)
    pil_u = pil_img.crop((ux, uy, ux + uw, uy + uh)).tobytes("raw", "BGRX")
    check("unaligned box (287,85) BGRX == PIL crop of full resize (BGR channels)",
          channels_equal(gotu, pil_u), f"{len(gotu):,} B")
    check("unaligned box sentinel: outside untouched",
          dst_clip_b == with_sentinel_around(dst_clip_b, W, 4, H, (ux, uy, uw, uh)))
    bad = [f"{X},{Y}" for X, Y in [(ux, uy), (ux + uw - 1, uy + uh - 1), (ux + 1, uy)]
           if bytes(dst_clip_b[(Y * W + X) * 4:(Y * W + X) * 4 + 4]) != exp_bgrx(X, Y)]
    check("unaligned box pixel probes", not bad, ", ".join(bad))

    # ---- clipping / out-of-range guards
    dst_clip_b[:] = bytearray([FILL]) * len(dst_clip_b)
    lib.cz_upscale_bgrx(p_clip, W, 1200, 700, 200, 100, p_base, BW, BH, SCALE)
    check("box past the frame is clipped (80x20 written, rest sentinel)",
          dst_clip_b == with_sentinel_around(dst_clip_b, W, 4, H, (1200, 700, 80, 20)))
    dst_miss_b[:] = bytearray([FILL]) * len(dst_miss_b)
    lib.cz_upscale_bgrx(p_miss, W, 1300, 0, 10, 10, p_base, BW, BH, SCALE)
    check("box starting outside the scaled base writes nothing",
          dst_miss_b == bytearray([FILL]) * (W * H * 4))

    # ---- the C code must not have touched the base
    check("base unchanged after all calls", hashlib.sha256(base).hexdigest() == base_sha)


# ---------------------------------------------------------------- timing
def bench(label, fn, trials=3, min_s=0.2, warm=5):
    for _ in range(warm):
        fn()
    t0 = time.perf_counter()
    fn()
    dt = time.perf_counter() - t0
    n = max(1, min(200000, int(min_s / max(dt, 1e-9))))
    means = []
    for _ in range(trials):
        gc.collect()
        gc.disable()
        t0 = time.perf_counter()
        for _ in range(n):
            fn()
        t1 = time.perf_counter()
        gc.enable()
        means.append((t1 - t0) * 1000.0 / n)
    return sum(means) / len(means), min(means), n


def main():
    print("cyberspace Option C upscale benchmark - C (czscale.dll) vs PIL, PC only, no device")
    print(f"  python {sys.version.split()[0]}, PIL {PIL.__version__}, "
          f"{platform.platform()}")
    print(f"  base {BW}x{BH} RGB ({BW * BH * 3:,} B, seeded random), dst {W}x{H}, "
          f"scale {SCALE}, body box ({BX},{BY}) {BWD}x{BHT}"
          f" = base ({SBX},{SBY}) {SBW}x{SBH}")
    with open(SRC, "rb") as f:
        print(f"  czscale.c sha256 {hashlib.sha256(f.read()).hexdigest()[:12]}, "
              f"czscale.dll {os.path.getmtime(DLL):.0f}")

    print("\ncorrectness:")
    verify()
    fails = 0
    for name, ok, detail in CHECKS:
        fails += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    print(f"  {len(CHECKS) - fails}/{len(CHECKS)} checks passed")
    if fails:
        print("\nnot timing: correctness failed")
        return 1

    # C closures over the preallocated buffers (no allocation inside the timed loop)
    c_full_b = lambda: lib.cz_upscale_bgrx(p_full_b, FSTRIDE, 0, 0, W, H, p_base, BW, BH, SCALE)
    c_full_5 = lambda: lib.cz_upscale_565(p_full_5, FSTRIDE, 0, 0, W, H, p_base, BW, BH, SCALE)
    c_body_b = lambda: lib.cz_upscale_bgrx(p_body_b, W, BX, BY, BWD, BHT, p_base, BW, BH, SCALE)
    c_body_5 = lambda: lib.cz_upscale_565(p_body_5, W, BX, BY, BWD, BHT, p_base, BW, BH, SCALE)
    pil_full = lambda: base_img.resize((W, H), Image.NEAREST).tobytes("raw", "BGRX")
    pil_resize_only = lambda: base_img.resize((W, H), Image.NEAREST)
    pil_body = lambda: base_img.crop((SBX, SBY, SBX + SBW, SBY + SBH)) \
        .resize((BWD, BHT), Image.NEAREST).tobytes("raw", "BGRX")
    base_tobytes = lambda: base_img.tobytes()

    cases = [
        ("C  full frame BGRX",   c_full_b, W * H * 4),
        ("C  full frame 565",    c_full_5, W * H * 2),
        ("C  body box BGRX",     c_body_b, BWD * BHT * 4),
        ("C  body box 565",      c_body_5, BWD * BHT * 2),
        ("PIL full resize+tobytes BGRX", pil_full, W * H * 4),
        ("PIL full resize only (info)",  pil_resize_only, 0),
        ("PIL body crop+resize+tobytes", pil_body, BWD * BHT * 4),
        ("PIL 640x360 base tobytes",     base_tobytes, BW * BH * 3),
    ]

    print("\ntiming (mean of 3 trials, ms per call; best in parentheses):")
    print(f"  {'case':34s} {'mean ms':>9s} {'best ms':>9s} {'n':>7s} {'bytes out':>11s} {'MB/s':>8s}")
    res = {}
    for label, fn, nbytes in cases:
        mean, best, n = bench(label, fn)
        res[label] = (mean, best, n, nbytes)
        mbs = nbytes / (best / 1000.0) / 1e6 if nbytes and best > 0 else 0.0
        print(f"  {label:34s} {mean:9.3f} {best:9.3f} {n:7d} {nbytes:>11,} "
              + (f"{mbs:8.0f}" if nbytes else "       -"))

    # ---------------------------------------------------------------- bytes
    print("\nbytes written per call:")
    print(f"  full frame BGRX {W * H * 4:>10,}   full frame 565 {W * H * 2:>10,}   "
          f"base read {BW * BH * 3:>9,}")
    print(f"  body box  BGRX {BWD * BHT * 4:>10,}   body box  565 {BWD * BHT * 2:>9,}   "
          f"(box = {BWD * BHT:,} dst px)")

    # ---------------------------------------------------------------- device estimate
    HD_MS, HD_W, HD_H = 3.0, 1920, 1080      # profiler: hd_frame 320x170 -> 1080p, full frame
    hd_px = HD_W * HD_H
    rate = HD_MS / hd_px                     # ms per output pixel, on the device
    full_ms, body_ms = rate * W * H, rate * BWD * BHT
    pc = res["C  full frame BGRX"][1]        # best PC ms for the same work
    pc_ns_px = pc * 1e6 / (W * H)
    dev_ns_px = rate * 1e6
    print("\ndevice estimate (Cardputer Zero), anchor = profiler hd_frame:")
    print(f"  hd_frame {HD_MS:.0f} ms full {HD_W}x{HD_H} = {hd_px:,} out px "
          f"({dev_ns_px:.2f} ns/out-px, includes 8x8 diff + nearest blit + overlay blend + base copy)")
    print(f"  scaled by output pixels -> full {W}x{H} ({W * H:,} px): {full_ms:.2f} ms, "
          f"body {BWD}x{BHT} ({BWD * BHT:,} px): {body_ms:.2f} ms")
    print(f"  two opposing effects, so treat that as central +/-~50%:")
    print(f"    - hd_frame also does an 8x8 diff and overlay blending (work a pure")
    print(f"      upscale does not) -> would push our cost below the anchor")
    print(f"    - but it writes RGB565 = {2} B/px, we write BGRX = 4 B/px -> doubles the")
    print(f"      write traffic -> would push it above")
    print(f"    band: full frame {full_ms * 0.7:.1f}-{full_ms * 1.7:.1f} ms, "
          f"body box {body_ms * 0.7:.1f}-{body_ms * 1.7:.1f} ms")
    print(f"  cross-check: 60FPS.md predicts 0.8-1.5 ms for a full-body 720p box")
    print(f"  hd_frame device rate {dev_ns_px:.2f} ns/out-px vs this PC's "
          f"{pc_ns_px:.2f} ns/out-px = {dev_ns_px / pc_ns_px:.1f}x")
    print(f"  (hd_frame's rate includes its diff+overlay work, so a pure upscale on the")
    print(f"   device should land at or under {dev_ns_px:.2f} ns/out-px if 565-shaped;")
    print(f"   BGRX write traffic is the reason to keep the +/-50% band)")
    print(f"  without Step 3's zero-copy, add the base tobytes "
          f"({res['PIL 640x360 base tobytes'][1]:.2f} ms PC) as a Python-side copy")

    # ---------------------------------------------------------------- verdict
    print("\non this PC:")
    print(f"  C full frame BGRX {res['C  full frame BGRX'][1]:.2f} ms vs PIL "
          f"{res['PIL full resize+tobytes BGRX'][1]:.2f} ms "
          f"({res['PIL full resize+tobytes BGRX'][1] / max(res['C  full frame BGRX'][1], 1e-9):.1f}x)")
    print(f"  C body box BGRX   {res['C  body box BGRX'][1]:.2f} ms vs PIL "
          f"{res['PIL body crop+resize+tobytes'][1]:.2f} ms "
          f"({res['PIL body crop+resize+tobytes'][1] / max(res['C  body box BGRX'][1], 1e-9):.1f}x)")
    print(f"  C body box 565    {res['C  body box 565'][1]:.2f} ms (PIL has no RGB565 packer: "
          f"the panel path needs a separate cz_pack_565 pass)")
    print(f"\n{'ALL CHECKS PASSED' if not fails else 'FAILURES: %d' % fails}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
