#!/usr/bin/env python3
"""Pure-stdlib reference tests for czfast.dll.

Loads czfast.dll next to this file and checks all three exported functions
against a pure-Python implementation of the documented semantics.

Run from any directory:  python native/test_czfast.py
"""
import ctypes
import os
import random
import struct
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DLL_PATH = os.path.join(HERE, "czfast.dll")

_lib = ctypes.CDLL(DLL_PATH)
U8P = ctypes.POINTER(ctypes.c_uint8)
Z = ctypes.c_size_t

# dst, dst_stride_px, x, y, w, h, part, part_stride, bg, bg_stride, mask, mask_stride
_lib.cz_compose_bgrx.argtypes = [U8P, Z, Z, Z, Z, Z, U8P, Z, U8P, Z, U8P, Z]
_lib.cz_compose_bgrx.restype = None
_lib.cz_compose_565.argtypes = [U8P, Z, Z, Z, Z, Z, U8P, Z, U8P, Z, U8P, Z]
_lib.cz_compose_565.restype = None
# dst, dst_stride_px, x, y, w, h, src, src_stride
_lib.cz_pack_bgrx.argtypes = [ctypes.c_void_p, Z, Z, Z, Z, Z, ctypes.c_void_p, Z]
_lib.cz_pack_bgrx.restype = None
_lib.cz_pack_565.argtypes = [ctypes.c_void_p, Z, Z, Z, Z, Z, ctypes.c_void_p, Z]
_lib.cz_pack_565.restype = None
# dst, dst_stride_px, x, y, w, h, rows (char *const *)
_lib.cz_pack4_bgrx.argtypes = [ctypes.c_void_p, Z, Z, Z, Z, Z, ctypes.c_void_p]
_lib.cz_pack4_bgrx.restype = None
_lib.cz_pack4_565.argtypes = [ctypes.c_void_p, Z, Z, Z, Z, Z, ctypes.c_void_p]
_lib.cz_pack4_565.restype = None
# rows, x, y, w, h, r0, g0, b0, r1, g1, b1
_lib.cz_recolor.argtypes = [ctypes.c_void_p, Z, Z, Z, Z, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8]
_lib.cz_recolor.restype = None

FILL = 0xCC       # destination sentinel: padding must stay exactly this
PAD_RGB = 0xA5    # sentinel in unused source-row padding
PAD_MASK = 0x5A


# --------------------------------------------------------------------------
# Pure-Python reference
# --------------------------------------------------------------------------
def blend(a, fg, bg):
    if a == 255:
        return fg
    if a == 0:
        return bg
    return (fg * a + bg * (255 - a) + 127) // 255


def rgb565(r, g, b):
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def make_rgb(pixels, stride=None, pad=PAD_RGB):
    """pixels: list of rows, each a list of (r, g, b) triples."""
    h = len(pixels)
    w = len(pixels[0])
    stride = w * 3 if stride is None else stride
    data = bytearray([pad]) * (stride * h)
    for row in range(h):
        assert len(pixels[row]) == w
        for col in range(w):
            o = row * stride + col * 3
            data[o:o + 3] = bytes(pixels[row][col])
    return bytes(data), stride


def make_mask(rows, stride=None, pad=PAD_MASK):
    h = len(rows)
    w = len(rows[0])
    stride = w if stride is None else stride
    data = bytearray([pad]) * (stride * h)
    for row in range(h):
        assert len(rows[row]) == w
        data[row * stride:row * stride + w] = bytes(rows[row])
    return bytes(data), stride


def cbuf(data):
    return (ctypes.c_uint8 * len(data)).from_buffer_copy(data)


def ref_bgrx(dst_stride, dst_h, x, y, w, h, part, part_stride,
             bg, bg_stride, mask, mask_stride, fill=FILL):
    out = bytearray([fill]) * (dst_stride * dst_h * 4)
    for row in range(h):
        for col in range(w):
            a = mask[row * mask_stride + col]
            pi = row * part_stride + col * 3
            bi = row * bg_stride + col * 3
            pr, pg, pb = part[pi], part[pi + 1], part[pi + 2]
            br, bg_g, bb = bg[bi], bg[bi + 1], bg[bi + 2]
            o = ((y + row) * dst_stride + x + col) * 4
            out[o] = blend(a, pb, bb)       # B
            out[o + 1] = blend(a, pg, bg_g)  # G
            out[o + 2] = blend(a, pr, br)    # R
            out[o + 3] = 255                 # X
    return bytes(out)


def ref_565(dst_stride, dst_h, x, y, w, h, part, part_stride,
            bg, bg_stride, mask, mask_stride, fill=FILL):
    out = bytearray([fill]) * (dst_stride * dst_h * 2)
    for row in range(h):
        for col in range(w):
            a = mask[row * mask_stride + col]
            pi = row * part_stride + col * 3
            bi = row * bg_stride + col * 3
            pr, pg, pb = part[pi], part[pi + 1], part[pi + 2]
            br, bg_g, bb = bg[bi], bg[bi + 1], bg[bi + 2]
            o = ((y + row) * dst_stride + x + col) * 2
            value = rgb565(blend(a, pr, br),
                           blend(a, pg, bg_g),
                           blend(a, pb, bb))
            struct.pack_into("<H", out, o, value)
    return bytes(out)


def ref_pack(dst_stride, dst_h, x, y, w, h, src, src_stride, fill=FILL):
    out = bytearray([fill]) * (dst_stride * dst_h * 4)
    for row in range(h):
        for col in range(w):
            si = row * src_stride + col * 3
            o = ((y + row) * dst_stride + x + col) * 4
            out[o:o + 4] = bytes((src[si + 2], src[si + 1], src[si], 255))
    return bytes(out)


class CzFastTests(unittest.TestCase):
    def run_compose(self, fn, ref, bpp, part, part_stride, bg, bg_stride,
                    mask, mask_stride, w, h, x, y, dst_stride, dst_h):
        dst = (ctypes.c_uint8 * (dst_stride * dst_h * bpp))()
        ctypes.memset(dst, FILL, dst_stride * dst_h * bpp)
        fn(dst, dst_stride, x, y, w, h,
           cbuf(part), part_stride, cbuf(bg), bg_stride,
           cbuf(mask), mask_stride)
        actual = bytes(dst)
        expected = ref(dst_stride, dst_h, x, y, w, h, part, part_stride,
                       bg, bg_stride, mask, mask_stride)
        self.assertEqual(actual, expected)
        return actual

    def run_pack(self, src, src_stride, w, h, x, y, dst_stride, dst_h):
        dst = (ctypes.c_uint8 * (dst_stride * dst_h * 4))()
        ctypes.memset(dst, FILL, dst_stride * dst_h * 4)
        _lib.cz_pack_bgrx(dst, dst_stride, x, y, w, h, cbuf(src), src_stride)
        actual = bytes(dst)
        expected = ref_pack(dst_stride, dst_h, x, y, w, h, src, src_stride)
        self.assertEqual(actual, expected)
        return actual

    # 1x1 ------------------------------------------------------------------
    def test_1x1_all_masks(self):
        part, ps = make_rgb([[(10, 20, 30)]])
        bg, bs = make_rgb([[(200, 100, 50)]])
        for a in (0, 128, 255):
            mask, ms = make_mask([[a]])
            bgrx = self.run_compose(_lib.cz_compose_bgrx, ref_bgrx, 4,
                                    part, ps, bg, bs, mask, ms,
                                    1, 1, 1, 1, 3, 3)
            pixel = bgrx[(1 * 3 + 1) * 4:(1 * 3 + 2) * 4]
            if a == 0:
                self.assertEqual(pixel, bytes((50, 100, 200, 255)))
            elif a == 255:
                self.assertEqual(pixel, bytes((30, 20, 10, 255)))
            else:
                # B/G/R = (40, 60, 105) after the documented rounding.
                self.assertEqual(pixel, bytes((40, 60, 105, 255)))

            word = self.run_compose(_lib.cz_compose_565, ref_565, 2,
                                    part, ps, bg, bs, mask, ms,
                                    1, 1, 1, 1, 3, 3)
            o = (1 * 3 + 1) * 2
            self.assertEqual(word[o:o + 2],
                             struct.pack("<H", rgb565(*[
                                 blend(a, f, b) for f, b in
                                 zip((10, 20, 30), (200, 100, 50))])))

    # 3x2 ------------------------------------------------------------------
    def test_3x2_uniform_masks(self):
        part, ps = make_rgb([[(1, 2, 3), (4, 5, 6), (7, 8, 9)],
                             [(10, 20, 30), (40, 50, 60), (70, 80, 90)]],
                            stride=5 * 3)
        bg, bs = make_rgb([[(90, 80, 70), (60, 50, 40), (30, 20, 10)],
                           [(250, 1, 2), (3, 250, 4), (5, 6, 250)]],
                          stride=4 * 3)
        for a in (0, 128, 255):
            mask, ms = make_mask([[a] * 3, [a] * 3], stride=5)
            self.run_compose(_lib.cz_compose_bgrx, ref_bgrx, 4,
                             part, ps, bg, bs, mask, ms, 3, 2, 1, 1, 6, 4)
            self.run_compose(_lib.cz_compose_565, ref_565, 2,
                             part, ps, bg, bs, mask, ms, 3, 2, 1, 1, 6, 4)

    # 4x3, offset, stride > box, padding untouched --------------------------
    def test_4x3_offset_stride_and_padding(self):
        part, ps = make_rgb(
            [[(r * 17 + c * 3, r * 5 + c * 41, 255 - r * 11 - c * 7)
              for c in range(4)] for r in range(3)], stride=7 * 3)
        bg, bs = make_rgb(
            [[(200 - r * 30, 10 + c * 60, 255 - c * 50)
              for c in range(4)] for r in range(3)], stride=6 * 3)
        mask, ms = make_mask([[0, 255, 128, 64],
                              [255, 0, 200, 128],
                              [128, 64, 0, 255]], stride=9)

        bgrx = self.run_compose(_lib.cz_compose_bgrx, ref_bgrx, 4,
                                part, ps, bg, bs, mask, ms,
                                4, 3, 2, 1, 8, 6)
        self.assertEqual(bgrx[0:8 * 4], bytes([FILL]) * (8 * 4))  # row y=0
        self.assertEqual(bgrx[8 * 4:8 * 4 + 2 * 4],
                         bytes([FILL]) * (2 * 4))                 # x=0,1
        self.assertEqual(bgrx[8 * 4 + 6 * 4:8 * 4 + 8 * 4],
                         bytes([FILL]) * (2 * 4))                 # x=6,7

        word = self.run_compose(_lib.cz_compose_565, ref_565, 2,
                                part, ps, bg, bs, mask, ms,
                                4, 3, 2, 1, 8, 6)
        self.assertEqual(word[0:8 * 2], bytes([FILL]) * (8 * 2))
        self.assertEqual(word[8 * 2:8 * 2 + 2 * 2], bytes([FILL]) * (2 * 2))

        packed = self.run_pack(part, ps, 4, 3, 2, 1, 8, 6)
        self.assertEqual(packed[0:8 * 4], bytes([FILL]) * (8 * 4))
        self.assertEqual(packed[8 * 4:8 * 4 + 2 * 4], bytes([FILL]) * (2 * 4))

    # RGB565 bit layout -----------------------------------------------------
    def test_rgb565_byte_layout(self):
        part, ps = make_rgb([[(255, 0, 0), (0, 255, 0),
                              (0, 0, 255), (255, 255, 255)]])
        bg, bs = make_rgb([[(0, 0, 0)] * 4])
        mask, ms = make_mask([[255] * 4])
        word = self.run_compose(_lib.cz_compose_565, ref_565, 2,
                                part, ps, bg, bs, mask, ms, 4, 1, 0, 0, 4, 1)
        self.assertEqual(word[0:2], b"\x00\xf8")  # red
        self.assertEqual(word[2:4], b"\xe0\x07")  # green
        self.assertEqual(word[4:6], b"\x1f\x00")  # blue
        self.assertEqual(word[6:8], b"\xff\xff")  # white

    # cz_pack_bgrx byte order -----------------------------------------------
    def test_pack_565_layout(self):
        src, ss = make_rgb([[(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]])
        w, h, x, y, ds, dh = 4, 1, 1, 1, 6, 3
        dst = (ctypes.c_uint8 * (ds * dh * 2))()
        ctypes.memset(dst, FILL, ds * dh * 2)
        _lib.cz_pack_565(dst, ds, x, y, w, h, cbuf(src), ss)
        o = (y * ds + x) * 2
        self.assertEqual(bytes(dst[o:o + 2]), b"\x00\xf8")        # red
        self.assertEqual(bytes(dst[o + 2:o + 4]), b"\xe0\x07")    # green
        self.assertEqual(bytes(dst[o + 4:o + 6]), b"\x1f\x00")    # blue
        self.assertEqual(bytes(dst[o + 6:o + 8]), b"\xff\xff")    # white
        self.assertEqual(dst[0], FILL)
        self.assertEqual(dst[-1], FILL)

    def test_pack_bgrx_content_order(self):
        src, ss = make_rgb([[(1, 2, 3), (200, 100, 50), (7, 8, 9), (4, 5, 6)],
                            [(10, 20, 30), (40, 50, 60), (70, 80, 90), (0, 0, 0)],
                            [(1, 1, 1), (2, 2, 2), (3, 3, 3), (4, 4, 4)]],
                           stride=6 * 3)
        packed = self.run_pack(src, ss, 4, 3, 2, 1, 8, 6)
        o = (1 * 8 + 2) * 4
        self.assertEqual(packed[o:o + 4], bytes((3, 2, 1, 255)))
        self.assertEqual(packed[o + 4:o + 8], bytes((50, 100, 200, 255)))

    # randomized 16x9 -------------------------------------------------------
    def test_random_16x9(self):
        rng = random.Random(0xC0FFEE)
        w, h = 16, 9
        part_px = [[tuple(rng.randrange(256) for _ in range(3))
                    for _ in range(w)] for _ in range(h)]
        bg_px = [[tuple(rng.randrange(256) for _ in range(3))
                  for _ in range(w)] for _ in range(h)]
        mask_px = [[rng.randrange(256) for _ in range(w)] for _ in range(h)]
        for r, c in ((0, 0), (2, 3), (4, 8), (8, 15)):
            mask_px[r][c] = (0, 128, 255, 64)[(r + c) % 4]

        part, ps = make_rgb(part_px, stride=w * 3 + 7)
        bg, bs = make_rgb(bg_px, stride=w * 3 + 5)
        mask, ms = make_mask(mask_px, stride=w + 3)

        self.run_compose(_lib.cz_compose_bgrx, ref_bgrx, 4,
                         part, ps, bg, bs, mask, ms, w, h, 3, 2, w + 6, h + 4)
        self.run_compose(_lib.cz_compose_565, ref_565, 2,
                         part, ps, bg, bs, mask, ms, w, h, 3, 2, w + 6, h + 4)
        self.run_pack(part, ps, w, h, 3, 2, w + 6, h + 4)


class FastPackTests(unittest.TestCase):
    """Screen.fast_pack: the whole Python path, from frame to output bytes."""

    class Out:
        def __init__(self, w, h):
            self.w, self.h = w, h
            self.stride = w * 4
            self.mm = bytearray(w * h * 4)

    def setUp(self):
        import sys
        from PIL import Image
        self.Image = Image
        sys.path.insert(0, os.path.dirname(HERE))
        import display
        self.display = display
        display.FAST = _lib
        self.Screen = display.Screen

    def test_pack_reads_the_frame_in_place(self):
        im = self.Image.new("RGB", (20, 8))
        im.putdata([(i * 9 % 256, i * 5 % 256, i * 13 % 256) for i in range(20 * 8)])
        out = self.Out(20, 8)
        out.mm[:] = b"\xcc" * len(out.mm)
        scr = self.Screen(out)
        n = scr.fast_pack((3, 2, 11, 6), im.crop((3, 2, 11, 6)), im)
        self.assertEqual(n, 8 * 4)
        src = im.tobytes()
        got = bytes(out.mm)
        for row in range(4):
            for col in range(8):
                i = ((2 + row) * 20 + 3 + col) * 3
                o = ((2 + row) * 20 + 3 + col) * 4
                self.assertEqual(got[o:o + 4],
                                 bytes((src[i + 2], src[i + 1], src[i], 255)), (row, col))
        self.assertEqual(got[0:4], b"\xcc" * 4)          # outside the box untouched

    def test_block_copies_a_box(self):
        rng = random.Random(5)
        src = self.Image.new("RGB", (12, 8))
        src.putdata([tuple(rng.randrange(256) for _ in range(3)) for _ in range(12 * 8)])
        dst = self.Image.new("RGB", (12, 8), (1, 2, 3))
        self.assertTrue(self.display.block(dst, src, (2, 1, 10, 7)))
        for y in range(8):
            for x in range(12):
                inside = 2 <= x < 10 and 1 <= y < 7
                self.assertEqual(dst.getpixel((x, y)),
                                 src.getpixel((x, y)) if inside else (1, 2, 3))
        dst2 = self.Image.new("RGB", (20, 20), (9, 9, 9))
        src2 = self.Image.new("RGB", (6, 5))
        src2.putdata([tuple(rng.randrange(256) for _ in range(3)) for _ in range(6 * 5)])
        self.assertTrue(self.display.block(dst2, src2, (10, 12, 16, 17), (10, 12)))
        for y in range(5):
            for x in range(6):
                self.assertEqual(dst2.getpixel((10 + x, 12 + y)), src2.getpixel((x, y)))
        self.assertEqual(dst2.getpixel((9, 12)), (9, 9, 9))
        self.assertEqual(dst2.getpixel((16, 12)), (9, 9, 9))

    def test_fallback_without_a_source(self):
        im = self.Image.new("RGB", (6, 4))
        im.putdata([(i, 2 * i, 3 * i) for i in range(24)])
        out = self.Out(8, 5)
        scr = self.Screen(out)
        n = scr.fast_pack((1, 1, 6, 4), im)
        self.assertEqual(n, 6 * 4)
        src = im.tobytes()
        got = bytes(out.mm)
        for row in range(4):
            for col in range(6):
                i = (row * 6 + col) * 3
                o = ((1 + row) * 8 + 1 + col) * 4
                self.assertEqual(got[o:o + 4], bytes((src[i + 2], src[i + 1], src[i], 255)))


class Pack4Tests(unittest.TestCase):
    """cz_pack4_*: read a Pillow RGB frame's own rows, no tobytes()."""

    def setUp(self):
        import sys
        from PIL import Image
        self.Image = Image
        sys.path.insert(0, os.path.dirname(HERE))
        import display
        self.display = display
        display.FAST = _lib

    def frame(self, w, h, seed=7):
        from PIL import Image
        rng = random.Random(seed)
        im = Image.new("RGB", (w, h))
        im.putdata([tuple(rng.randrange(256) for _ in range(3)) for _ in range(w * h)])
        return im

    def expected_bgrx(self, im, x, y, w, h, dst_stride, dst_h):
        src = im.tobytes()
        sw = im.width
        out = bytearray([FILL]) * (dst_stride * dst_h * 4)
        for row in range(h):
            for col in range(w):
                i = ((y + row) * sw + x + col) * 3
                o = ((y + row) * dst_stride + x + col) * 4
                out[o:o + 4] = bytes((src[i + 2], src[i + 1], src[i], 255))
        return bytes(out)

    def expected_565(self, im, x, y, w, h, dst_stride, dst_h):
        src = im.tobytes()
        sw = im.width
        out = bytearray([FILL]) * (dst_stride * dst_h * 2)
        for row in range(h):
            for col in range(w):
                i = ((y + row) * sw + x + col) * 3
                o = ((y + row) * dst_stride + x + col) * 2
                struct.pack_into("<H", out, o, rgb565(src[i], src[i + 1], src[i + 2]))
        return bytes(out)

    def test_rows_of(self):
        im = self.frame(9, 7)
        self.assertIsNotNone(self.display.rows_of(im))

    def test_pack4_bgrx_box(self):
        im = self.frame(13, 11)
        rows = self.display.rows_of(im)
        self.assertIsNotNone(rows)
        x, y, w, h, ds, dh = 3, 2, 8, 7, 15, 11
        dst = (ctypes.c_uint8 * (ds * dh * 4))()
        ctypes.memset(dst, FILL, ds * dh * 4)
        _lib.cz_pack4_bgrx(dst, ds, x, y, w, h, ctypes.c_void_p(rows))
        self.assertEqual(bytes(dst), self.expected_bgrx(im, x, y, w, h, ds, dh))
        # an odd width exercises the scalar tail of the two-pixel kernel
        dst = (ctypes.c_uint8 * (ds * dh * 4))()
        ctypes.memset(dst, FILL, ds * dh * 4)
        _lib.cz_pack4_bgrx(dst, ds, x, y, 7, h, ctypes.c_void_p(rows))
        self.assertEqual(bytes(dst), self.expected_bgrx(im, x, y, 7, h, ds, dh))

    def test_pack4_565_box(self):
        im = self.frame(13, 11, seed=9)
        rows = self.display.rows_of(im)
        self.assertIsNotNone(rows)
        x, y, w, h, ds, dh = 1, 3, 11, 6, 14, 12
        dst = (ctypes.c_uint8 * (ds * dh * 2))()
        ctypes.memset(dst, FILL, ds * dh * 2)
        _lib.cz_pack4_565(dst, ds, x, y, w, h, ctypes.c_void_p(rows))
        self.assertEqual(bytes(dst), self.expected_565(im, x, y, w, h, ds, dh))

    def test_recolor_exact_pixels(self):
        im = self.Image.new("RGB", (6, 4), (10, 20, 30))
        im.putpixel((1, 1), (200, 100, 50))
        im.putpixel((2, 2), (10, 20, 31))
        self.assertTrue(self.display.recolor(im, (0, 1, 6, 3), (10, 20, 30), (99, 88, 77)))
        self.assertEqual(im.getpixel((0, 1)), (99, 88, 77))
        self.assertEqual(im.getpixel((1, 1)), (200, 100, 50))
        self.assertEqual(im.getpixel((2, 2)), (10, 20, 31))
        self.assertEqual(im.getpixel((0, 0)), (10, 20, 30))
        self.assertEqual(im.getpixel((2, 3)), (10, 20, 30))

    def test_rows_of_rejects_other_modes(self):
        from PIL import Image
        self.assertIsNone(self.display.rows_of(Image.new("L", (4, 4))))
        self.assertIsNone(self.display.rows_of(Image.new("RGBA", (4, 4))))


if __name__ == "__main__":
    unittest.main(verbosity=2)
