//! Fast pixels for Cyberspace.
//!
//! The Python UI draws a plain RGB frame and keeps an 8-bit mask of what is not background.
//! `display.Screen` used to composite that frame over the rain with Pillow (`paste` twice) and
//! then convert the result to the screen's packing. For a 962x572 body that is about 75 ms of
//! Pillow and 33-53 ms of packing on the Cardputer Zero's Cortex-A53.
//!
//! These routines do the same work once, in one pass, straight into the output buffer:
//!
//! * `cz_compose_bgrx` - blend the app RGB over a precomputed rain RGB background with an L mask,
//!   writing XRGB8888/BGRX bytes for the DRM dumb buffer.
//! * `cz_compose_565` - the same for the 320x170 panel's RGB565 framebuffer.
//! * `cz_pack_bgrx` - just convert an RGB rectangle to BGRX (no rain).
//!
//! The mask convention matches `display.Screen`: 0 = background (rain shows), 255 = content.
//! Anti-aliased glyph edges are partial, so they blend like Pillow's `paste(..., mask)`.
//!
//! Build on the device (aarch64):
//!
//!     cargo build --release
//!     cp target/release/libczfast.so ..
//!
//! Or cross-compile with `aarch64-unknown-linux-gnu`.

#![allow(clippy::missing_safety_doc)]

#[inline(always)]
fn blend(a: u8, fg: u8, bg: u8) -> u8 {
    if a == 255 {
        fg
    } else if a == 0 {
        bg
    } else {
        let a = a as u32;
        (((fg as u32) * a + (bg as u32) * (255 - a) + 127) / 255) as u8
    }
}

#[inline(always)]
fn rgb565(r: u8, g: u8, b: u8) -> u16 {
    (((r as u16) & 0xF8) << 8) | (((g as u16) & 0xFC) << 3) | ((b as u16) >> 3)
}

/// Compose `part` (RGB) over `bg` (RGB) with `mask` (L) and write BGRX pixels.
///
/// `dst` points at the top-left of the whole output buffer, `dst_stride` is its width in pixels.
/// `part`, `bg` and `mask` point at the top-left of the source rectangles, and their strides are
/// in bytes (RGB = 3 * width, L = width). The rectangle is written at (x, y).
#[no_mangle]
pub unsafe extern "C" fn cz_compose_bgrx(
    dst: *mut u8,
    dst_stride: usize,
    x: usize,
    y: usize,
    w: usize,
    h: usize,
    part: *const u8,
    part_stride: usize,
    bg: *const u8,
    bg_stride: usize,
    mask: *const u8,
    mask_stride: usize,
) {
    if dst.is_null() || part.is_null() || bg.is_null() || mask.is_null() || w == 0 || h == 0 {
        return;
    }
    for row in 0..h {
        let p = part.add(row * part_stride);
        let b = bg.add(row * bg_stride);
        let m = mask.add(row * mask_stride);
        let d = dst.add((y + row) * dst_stride * 4 + x * 4);
        for col in 0..w {
            let a = *m.add(col);
            let i = col * 3;
            let g = *b.add(i + 1);
            let blue = blend(a, *p.add(i + 2), *b.add(i + 2));
            let green = blend(a, *p.add(i + 1), g);
            let red = blend(a, *p.add(i), *b.add(i));
            let o = col * 4;
            *d.add(o) = blue;
            *d.add(o + 1) = green;
            *d.add(o + 2) = red;
            *d.add(o + 3) = 255;
        }
    }
}

/// Compose `part` (RGB) over `bg` (RGB) with `mask` (L) into little-endian RGB565.
#[no_mangle]
pub unsafe extern "C" fn cz_compose_565(
    dst: *mut u8,
    dst_stride: usize,
    x: usize,
    y: usize,
    w: usize,
    h: usize,
    part: *const u8,
    part_stride: usize,
    bg: *const u8,
    bg_stride: usize,
    mask: *const u8,
    mask_stride: usize,
) {
    if dst.is_null() || part.is_null() || bg.is_null() || mask.is_null() || w == 0 || h == 0 {
        return;
    }
    for row in 0..h {
        let p = part.add(row * part_stride);
        let b = bg.add(row * bg_stride);
        let m = mask.add(row * mask_stride);
        let d = dst.add((y + row) * dst_stride * 2 + x * 2);
        for col in 0..w {
            let a = *m.add(col);
            let i = col * 3;
            let v = rgb565(
                blend(a, *p.add(i), *b.add(i)),
                blend(a, *p.add(i + 1), *b.add(i + 1)),
                blend(a, *p.add(i + 2), *b.add(i + 2)),
            );
            let o = col * 2;
            *d.add(o) = v as u8;
            *d.add(o + 1) = (v >> 8) as u8;
        }
    }
}

/// Convert an RGB rectangle to BGRX (no mask, no rain).
#[no_mangle]
pub unsafe extern "C" fn cz_pack_bgrx(
    dst: *mut u8,
    dst_stride: usize,
    x: usize,
    y: usize,
    w: usize,
    h: usize,
    src: *const u8,
    src_stride: usize,
) {
    if dst.is_null() || src.is_null() || w == 0 || h == 0 {
        return;
    }
    for row in 0..h {
        let s = src.add(row * src_stride);
        let d = dst.add((y + row) * dst_stride * 4 + x * 4);
        for col in 0..w {
            let i = col * 3;
            let o = col * 4;
            *d.add(o) = *s.add(i + 2);
            *d.add(o + 1) = *s.add(i + 1);
            *d.add(o + 2) = *s.add(i);
            *d.add(o + 3) = 255;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn px(r: u8, g: u8, b: u8) -> [u8; 3] {
        [r, g, b]
    }

    #[test]
    fn blend_keeps_content_and_background() {
        assert_eq!(blend(0, 200, 10), 10);
        assert_eq!(blend(255, 200, 10), 200);
        assert_eq!(blend(128, 200, 0), 100);
    }

    #[test]
    fn compose_bgrx_mixes_and_packs() {
        let part = [px(200, 100, 50), px(10, 20, 30)];
        let bg = [px(0, 0, 0), px(40, 50, 60)];
        let mask = [255u8, 0u8];
        let mut out = [0u8; 8];
        unsafe {
            cz_compose_bgrx(
                out.as_mut_ptr(), 2, 0, 0, 2, 1,
                part.as_ptr(), 6, bg.as_ptr(), 6, mask.as_ptr(), 2,
            );
        }
        assert_eq!(&out[0..4], &[50, 100, 200, 255]); // BGRX content
        assert_eq!(&out[4..8], &[60, 50, 40, 255]); // BGRX rain background
    }

    #[test]
    fn compose_565_is_little_endian() {
        let part = [px(255, 0, 0)];
        let bg = [px(0, 0, 0)];
        let mask = [255u8];
        let mut out = [0u8; 2];
        unsafe {
            cz_compose_565(
                out.as_mut_ptr(), 1, 0, 0, 1, 1,
                part.as_ptr(), 3, bg.as_ptr(), 3, mask.as_ptr(), 1,
            );
        }
        // 0xF800 = red, little-endian: 00 F8
        assert_eq!(out, [0x00, 0xF8]);
    }
}
