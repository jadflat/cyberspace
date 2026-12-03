# Changelog

## 0.7.4

- **Page turns send only the exposed rows:** the destination framebuffer rows are
  shifted natively and the body image/frame follow, so a page step sends two rows
  instead of the whole body. Pixel-identical to a full render (test.py checks it).
- The body shift is O(1): Pillow's row pointers are rotated in C (`cz_rotate4`)
  instead of copying ~2 MB; direction reversals are covered by the strip test.
- The panel caches its header, footer and counter parts (they redraw only when
  their content changes).
- Bundle the Cardputer Zero keyboard helper (`cz.py`) so the packaged app starts
  outside the launcher's Python path too; declare `python3-evdev`.
- Version 0.7.4.

## 0.7.3

- **In-place send:** the frame is packed from Pillow's own pixels through
  `Image.getim()` and `libczfast` (`cz_pack4_bgrx` two pixels per 64-bit round
  trip), so a key frame no longer copies the screen through `tobytes()`.
- **Row tiles** for List and Entry with text-only keys, lazy rain masks, LRU
  eviction per screen/theme/size, and `cz_recolor` for the selected row.
- **Cached glyph text composer** for the monospaced font: new lines cost pastes,
  not a FreeType pass per string (pixel-identical at 12/15/20/21 px).
- **One-row page steps** move the body image instead of re-blitting every tile,
  and the next row's tile is built while the app is idle.
- The list counter is its own footer part and holds still during a key burst, so
  moving the selection damages one or two rows instead of the whole screen.
- Fixes from the new-path audit: the HDMI body no longer blanks after a restyle,
  Text/Chat pages scroll, row strings are cached per width, text never punches
  rain holes in the mask, mask clips are 1-px exact, watched rows refresh.
- The **More** tab is now a 3-column section grid (the whole site on one
  screen) with a Display menu for app options and Settings for the server form.
- The background rain was removed; it made the small panel hard to read.
- The panel text sizes are one step larger, and the default is now Normal+.
- Version 0.7.3.

## 0.7.2

- Both screens redraw on every change; the temporary panel throttle is gone.
- Rain and mask work are skipped during a key burst; one full rain-corrected
  frame follows 200 ms after the last key.
- Fn+1/Fn+2 set the panel text size, Fn+3/Fn+4 the HDMI one (seven steps each).
- Esc asks before quitting (a second Esc within three seconds quits).
- Removed the old `cyberspace.v04` deployment and the separate web app.

## 0.7.1

- Seven text sizes, halfway between the old ones.

## 0.7.0

- First dual-screen release: panel + HDMI, one app.
