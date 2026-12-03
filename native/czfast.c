/* Fast pixels for Cyberspace: compose the app's RGB frame over the precomputed rain background
 * with an 8-bit mask, straight into the screen buffer.  Called from display.py with ctypes.
 *
 * Build on the device:  cc -O3 -fPIC -shared -o libczfast.so native/czfast.c
 * The mask is 0 for background (rain shows) and 255 for content; glyph edges are partial.
 */
#include <stddef.h>
#include <stdint.h>
#include <string.h>

static inline uint8_t blend(uint8_t a, uint8_t fg, uint8_t bg) {
    if (a == 255) return fg;
    if (a == 0) return bg;
    return (uint8_t)(((uint32_t)fg * a + (uint32_t)bg * (255u - a) + 127u) / 255u);
}

static inline uint16_t rgb565(uint8_t r, uint8_t g, uint8_t b) {
    return (uint16_t)((((uint16_t)r & 0xF8u) << 8) | (((uint16_t)g & 0xFCu) << 3) | ((uint16_t)b >> 3));
}

/* Crop-pack straight out of a Pillow image, no Python tobytes().
 *
 * Pillow keeps an "RGB" image as 4 bytes per pixel (R,G,B,unused) and one
 * allocated row per scanline; Imaging->image is that `char *rows[ysize]`
 * array.  display.rows_of() hands us the array, so the packer can read the
 * pixels in place.  dst_stride is in destination pixels (as for cz_pack_*). */
void cz_pack4_bgrx(uint8_t *dst, size_t dst_stride,
                   size_t x, size_t y, size_t w, size_t h,
                   const uint8_t *const *rows) {
    if (!dst || !rows || !w || !h) return;
    /* Two pixels at a time: swap R and B inside each 4-byte group with one 64-bit
     * round trip. Source is Pillow's R,G,B,X; destination is B,G,R,X. */
    size_t pairs = w >> 1;
    for (size_t row = 0; row < h; row++) {
        const uint8_t *s = rows[y + row] + x * 4;
        uint8_t *d = dst + (y + row) * dst_stride * 4 + x * 4;
        for (size_t col = 0; col < pairs; col++, s += 8, d += 8) {
            uint64_t v;
            memcpy(&v, s, 8);
            uint64_t r = v & 0x000000FF000000FFull;   /* R of both pixels */
            uint64_t b = v & 0x00FF000000FF0000ull;   /* B of both pixels */
            v = (v & 0xFF00FF00FF00FF00ull) | (r << 16) | (b >> 16) | 0xFF000000FF000000ull;
            memcpy(d, &v, 8);
        }
        if (w & 1) {
            d[0] = s[2]; d[1] = s[1]; d[2] = s[0]; d[3] = 255;
        }
    }
}

void cz_pack4_565(uint8_t *dst, size_t dst_stride,
                  size_t x, size_t y, size_t w, size_t h,
                  const uint8_t *const *rows) {
    if (!dst || !rows || !w || !h) return;
    for (size_t row = 0; row < h; row++) {
        const uint8_t *s = rows[y + row] + x * 4;
        uint8_t *d = dst + (y + row) * dst_stride * 2 + x * 2;
        for (size_t col = 0; col < w; col++) {
            uint16_t v = rgb565(s[0], s[1], s[2]);
            d[0] = (uint8_t)(v & 0xFFu); d[1] = (uint8_t)(v >> 8);
            s += 4; d += 2;
        }
    }
}

/* Copy a box between two Pillow RGB images, one row at a time.  Used for the app's
 * body -> frame update, which used to pay for a cropped temporary image. */
void cz_copy4(uint8_t *const *dst, size_t dx, size_t dy,
              const uint8_t *const *src, size_t sx, size_t sy, size_t w, size_t h) {
    if (!dst || !src || !w || !h) return;
    for (size_t row = 0; row < h; row++) {
        memcpy(dst[dy + row] + dx * 4, src[sy + row] + sx * 4, w * 4);
    }
}

/* Rotate the row pointers of a Pillow RGB image: content moves by dy rows with no
 * pixel traffic.  The |dy| rows left at the end are stale and must be repainted. */
void cz_rotate4(uint8_t **rows, size_t y, size_t h, long dy) {
    uint8_t *tmp[512];
    if (!rows || !h || dy == 0) return;
    size_t n = (size_t)(dy > 0 ? dy : -dy);
    if (n >= h || n > 512) return;
    uint8_t **r = rows + y;
    if (dy > 0) {
        for (size_t i = 0; i < n; i++) tmp[i] = r[i];
        for (size_t i = 0; i + n < h; i++) r[i] = r[i + n];
        for (size_t i = 0; i < n; i++) r[h - n + i] = tmp[i];
    } else {
        for (size_t i = 0; i < n; i++) tmp[i] = r[h - n + i];
        for (size_t i = h; i-- > n; ) r[i] = r[i - n];
        for (size_t i = 0; i < n; i++) r[i] = tmp[i];
    }
}

/* Shift rows of a raw output buffer (BGRX or RGB565) inside a box by dy pixels. */
void cz_shift_buf(uint8_t *base, size_t stride, size_t x, size_t y,
                  size_t w, size_t h, long dy, size_t bpp) {
    if (!base || !w || !h || dy == 0) return;
    size_t n = (size_t)(dy > 0 ? dy : -dy);
    if (n >= h) return;
    if (dy > 0) {
        for (size_t r = 0; r + n < h; r++)
            memmove(base + (y + r) * stride + x * bpp,
                    base + (y + r + n) * stride + x * bpp, w * bpp);
    } else {
        for (size_t r = h; r-- > n; )
            memmove(base + (y + r) * stride + x * bpp,
                    base + (y + r - n) * stride + x * bpp, w * bpp);
    }
}

/* Replace exactly `from` pixels with `to` inside a box of a Pillow RGB image (4-byte
 * pixels).  The list's selected row is a cached BG tile; this turns its background into
 * the highlight colour without touching the antialiased glyph pixels. */
void cz_recolor(uint8_t *const *rows, size_t x, size_t y, size_t w, size_t h,
                uint8_t r0, uint8_t g0, uint8_t b0,
                uint8_t r1, uint8_t g1, uint8_t b1) {
    if (!rows || !w || !h) return;
    uint32_t from = (uint32_t)r0 | ((uint32_t)g0 << 8) | ((uint32_t)b0 << 16);
    uint32_t to = (uint32_t)r1 | ((uint32_t)g1 << 8) | ((uint32_t)b1 << 16);
    uint32_t keep = 0xFF000000u;
    size_t pairs = w >> 1;
    for (size_t row = 0; row < h; row++) {
        uint8_t *p = rows[y + row] + x * 4;
        for (size_t col = 0; col < pairs; col++, p += 8) {
            uint64_t v;
            memcpy(&v, p, 8);
            uint32_t a = (uint32_t)v, b = (uint32_t)(v >> 32);
            if ((a & 0x00FFFFFFu) == from) a = (a & keep) | to;
            if ((b & 0x00FFFFFFu) == from) b = (b & keep) | to;
            v = (uint64_t)a | ((uint64_t)b << 32);
            memcpy(p, &v, 8);
        }
        if (w & 1) {
            if ((p[0] | (p[1] << 8) | (p[2] << 16)) == from) {
                p[0] = r1; p[1] = g1; p[2] = b1;
            }
        }
    }
}

void cz_compose_bgrx(uint8_t *dst, size_t dst_stride,
                     size_t x, size_t y, size_t w, size_t h,
                     const uint8_t *part, size_t part_stride,
                     const uint8_t *bg, size_t bg_stride,
                     const uint8_t *mask, size_t mask_stride) {
    if (!dst || !part || !bg || !mask || !w || !h) return;
    for (size_t row = 0; row < h; row++) {
        const uint8_t *p = part + row * part_stride;
        const uint8_t *b = bg + row * bg_stride;
        const uint8_t *m = mask + row * mask_stride;
        uint8_t *d = dst + (y + row) * dst_stride * 4 + x * 4;
        for (size_t col = 0; col < w; col++) {
            uint8_t a = m[col];
            size_t i = col * 3, o = col * 4;
            if (a == 0) {
                d[o] = b[i + 2]; d[o + 1] = b[i + 1]; d[o + 2] = b[i]; d[o + 3] = 255;
            } else if (a == 255) {
                d[o] = p[i + 2]; d[o + 1] = p[i + 1]; d[o + 2] = p[i]; d[o + 3] = 255;
            } else {
                d[o] = blend(a, p[i + 2], b[i + 2]);
                d[o + 1] = blend(a, p[i + 1], b[i + 1]);
                d[o + 2] = blend(a, p[i], b[i]);
                d[o + 3] = 255;
            }
        }
    }
}

void cz_compose_565(uint8_t *dst, size_t dst_stride,
                    size_t x, size_t y, size_t w, size_t h,
                    const uint8_t *part, size_t part_stride,
                    const uint8_t *bg, size_t bg_stride,
                    const uint8_t *mask, size_t mask_stride) {
    if (!dst || !part || !bg || !mask || !w || !h) return;
    for (size_t row = 0; row < h; row++) {
        const uint8_t *p = part + row * part_stride;
        const uint8_t *b = bg + row * bg_stride;
        const uint8_t *m = mask + row * mask_stride;
        uint8_t *d = dst + (y + row) * dst_stride * 2 + x * 2;
        for (size_t col = 0; col < w; col++) {
            uint8_t a = m[col];
            size_t i = col * 3, o = col * 2;
            uint8_t r, g, bl;
            if (a == 0) {
                r = b[i]; g = b[i + 1]; bl = b[i + 2];
            } else if (a == 255) {
                r = p[i]; g = p[i + 1]; bl = p[i + 2];
            } else {
                r = blend(a, p[i], b[i]);
                g = blend(a, p[i + 1], b[i + 1]);
                bl = blend(a, p[i + 2], b[i + 2]);
            }
            uint16_t v = rgb565(r, g, bl);
            d[o] = (uint8_t)v;
            d[o + 1] = (uint8_t)(v >> 8);
        }
    }
}

void cz_pack_bgrx(uint8_t *dst, size_t dst_stride,
                  size_t x, size_t y, size_t w, size_t h,
                  const uint8_t *src, size_t src_stride) {
    if (!dst || !src || !w || !h) return;
    for (size_t row = 0; row < h; row++) {
        const uint8_t *s = src + row * src_stride;
        uint8_t *d = dst + (y + row) * dst_stride * 4 + x * 4;
        for (size_t col = 0; col < w; col++) {
            size_t i = col * 3, o = col * 4;
            d[o] = s[i + 2]; d[o + 1] = s[i + 1]; d[o + 2] = s[i]; d[o + 3] = 255;
        }
    }
}

void cz_pack_565(uint8_t *dst, size_t dst_stride,
                 size_t x, size_t y, size_t w, size_t h,
                 const uint8_t *src, size_t src_stride) {
    if (!dst || !src || !w || !h) return;
    for (size_t row = 0; row < h; row++) {
        const uint8_t *s = src + row * src_stride;
        uint8_t *d = dst + (y + row) * dst_stride * 2 + x * 2;
        for (size_t col = 0; col < w; col++) {
            size_t i = col * 3, o = col * 2;
            uint16_t v = rgb565(s[i], s[i + 1], s[i + 2]);
            d[o] = (uint8_t)v;
            d[o + 1] = (uint8_t)(v >> 8);
        }
    }
}
