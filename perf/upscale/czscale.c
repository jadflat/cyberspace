/* czscale.c - nearest-neighbour upscale for Cyberspace's Option C (640x360 base +
 * full-res text overlays).  Standalone prototype, no dependencies, measured by bench.py.
 *
 *   cz_upscale_bgrx(dst, dst_stride, x, y, w, h, base, bw, bh, scale)
 *   cz_upscale_565 (dst, dst_stride, x, y, w, h, base, bw, bh, scale)   little-endian RGB565
 *
 * base is a tightly packed bw*bh RGB image (row stride bw*3) that covers the whole scaled
 * frame: bw*scale x bh*scale destination pixels.  The destination box (x, y, w, h) receives
 * exactly the pixels the full-frame upscale would put there:
 *
 *     dst(X, Y) <- base[(Y / scale) * bw + (X / scale)]        X in [x, x+w), Y in [y, y+h)
 *
 * so a damage box is pixel-identical to a crop of the full-frame result (the property the
 * Option C damage path needs).  dst_stride is the destination width in PIXELS (czfast.c
 * convention).  The box is clipped to the scaled base: a box hanging off the base writes
 * only the part inside it, and never reads past the base.
 *
 * Branch-light: one pass, no per-pixel division (the source column/row runs are walked with
 * counters), one built row memcpy'd to the remaining rows of each source-row run.
 *
 * Build (PC):   zig cc -target x86_64-windows-gnu -O2 -shared -o czscale.dll czscale.c
 * Build (dev):  cc -O3 -fPIC -shared -o libczscale.so czscale.c
 */
#include <stddef.h>
#include <stdint.h>
#include <string.h>

static inline uint16_t rgb565(uint8_t r, uint8_t g, uint8_t b) {
    return (uint16_t)((((uint16_t)r & 0xF8u) << 8) | (((uint16_t)g & 0xFCu) << 3) | ((uint16_t)b >> 3));
}

void cz_upscale_bgrx(uint8_t *dst, size_t dst_stride, size_t x, size_t y, size_t w, size_t h,
                     const uint8_t *base, size_t bw, size_t bh, size_t scale) {
    if (!dst || !base || !w || !h || !scale || !bw || !bh) return;
    if (x >= bw * scale || y >= bh * scale) return;         /* box starts outside the scaled base */
    if (w > bw * scale - x) w = bw * scale - x;             /* clip to it, never read past it */
    if (h > bh * scale - y) h = bh * scale - y;

    size_t cw = scale - (x % scale);                        /* dst cols fed by the first source col */
    if (cw > w) cw = w;
    const uint8_t *s = base + (y / scale) * bw * 3 + (x / scale) * 3;
    uint8_t *d = dst + y * dst_stride * 4 + x * 4;
    size_t rh = scale - (y % scale);                        /* dst rows fed by the first source row */
    if (rh > h) rh = h;
    size_t rows = h;

    while (rows) {
        size_t n = rh < rows ? rh : rows;                   /* dst rows sharing this source row */
        const uint8_t *p = s;                               /* build the first of them ... */
        uint8_t *q = d;
        size_t cols = w, c = cw;
        while (cols) {
            size_t m = c < cols ? c : cols;
            uint8_t b = p[2], g = p[1], r = p[0];           /* base is RGB, dst is BGRX */
            for (size_t k = 0; k < m; k++) { q[0] = b; q[1] = g; q[2] = r; q[3] = 255; q += 4; }
            cols -= m;
            p += 3;
            c = scale;
        }
        for (size_t k = 1; k < n; k++)                      /* ... copy it to the rest */
            memcpy(d + k * dst_stride * 4, d, w * 4);
        d += n * dst_stride * 4;
        rows -= n;
        s += bw * 3;
        rh = scale;
    }
}

void cz_upscale_565(uint8_t *dst, size_t dst_stride, size_t x, size_t y, size_t w, size_t h,
                    const uint8_t *base, size_t bw, size_t bh, size_t scale) {
    if (!dst || !base || !w || !h || !scale || !bw || !bh) return;
    if (x >= bw * scale || y >= bh * scale) return;
    if (w > bw * scale - x) w = bw * scale - x;
    if (h > bh * scale - y) h = bh * scale - y;

    size_t cw = scale - (x % scale);
    if (cw > w) cw = w;
    const uint8_t *s = base + (y / scale) * bw * 3 + (x / scale) * 3;
    uint8_t *d = dst + y * dst_stride * 2 + x * 2;
    size_t rh = scale - (y % scale);
    if (rh > h) rh = h;
    size_t rows = h;

    while (rows) {
        size_t n = rh < rows ? rh : rows;
        const uint8_t *p = s;
        uint8_t *q = d;
        size_t cols = w, c = cw;
        while (cols) {
            size_t m = c < cols ? c : cols;
            uint16_t v = rgb565(p[0], p[1], p[2]);
            for (size_t k = 0; k < m; k++) { q[0] = (uint8_t)v; q[1] = (uint8_t)(v >> 8); q += 2; }
            cols -= m;
            p += 3;
            c = scale;
        }
        for (size_t k = 1; k < n; k++)
            memcpy(d + k * dst_stride * 2, d, w * 2);
        d += n * dst_stride * 2;
        rows -= n;
        s += bw * 3;
        rh = scale;
    }
}
