# Scroll-copy for Cyberspace's 1280x720 HDMI body

A local benchmark that measures and proves the scroll-copy idea: instead of clearing and
redrawing the whole 962x572 body and sending it on every key, **shift the previous picture
by one row, redraw only the newly exposed strip, memmove the framebuffer's body rows, and
send only those boxes.**

Nothing here touches the real app: `app/` is a snapshot of `../..` taken by `snapshot.py`
(the only edit inside it is cs.py's trailing `import tiles` line, commented out so the bench
can choose the draw path itself). Re-run `python snapshot.py` after the app changes, then
`python scrollcopy.py`.

```
scrollcopy.py   the benchmark           snapshot.py   refreshes app/ from ../..
app/            snapshot of the app     app-072/      the previous snapshot, kept for comparison
results.txt     full output of the last run
debug_*.py      the one-off scripts behind the traps below; debug_entry_diff.png their picture
```

## What is measured

Geometry at 1280x720, HDMI text size Normal (21 px): body **962x572 at (286, 84)**, LH 26,
COLS 72, footer top y=656.

* **List**: row height `3*LH+4` = **82 px**, 6 rows visible (492 px), left/right = 3 rows = 246 px.
* **Entry**: line height 26 px, content 1834 px vs a 572 px page, up/down = **52 px**,
  left/right = 9 rows = 234 px, one scrollbar column at x = W-4.

Every frame runs in the state the app is in while scrolling - a key burst: `mask_off` is
set, the rain is skipped, and `display.Screen` here has no rain object, so `show()` takes
exactly the no-rain path it takes on the device during a burst.

| | path |
|---|---|
| **A FULL** | today: `app.draw()` (clear the body, draw every visible row with the page's own `draw()`), `app.damage()`, `show()` -> crop, pack, write the damage box |
| **B SCROLL** | shift the body image by dy, redraw only the boxes into box-sized pictures, memmove the framebuffer rows by dy, pack/send only those boxes |
| **C PAGE** | B with a page step (List left/right = 3 rows, Entry = 9 rows) |

Both draw paths are measured: **glyph** = `cs.FastDraw` text calls, **tiles** = the row-tile
cache from `tiles.py`. Both pack paths: **pil** = `tobytes("raw","BGRX")` + per-row write
(display.py's fallback), **native** = `cz_pack_bgrx` from `native/czfast.dll`, which is what
`Screen.fast_pack` uses on the device (the bench calls it itself - see the Pillow note
under "what else this found").

## Correctness: the naive strip is wrong, the fixed recipe is exact

One scroll, then a fresh full render of the same state, compared pixel by pixel over the
whole framebuffer *and* over the body picture:

```
  feed       glyph  naive  dy= -82 boxes=[(0, 410, 962, 492)]  sent= 308 kB  diff= 74257 px  MISMATCH
  feed       glyph  fixed  dy= -82 boxes=[(0, 328, 962, 492)]  sent= 616 kB  diff=     0 px  OK
  feedpage   glyph  naive  dy=-246 boxes=[(0, 246, 962, 492)]  sent= 924 kB  diff= 74245 px  MISMATCH
  feedpage   glyph  fixed  dy=-246 boxes=[(0, 164, 962, 492)]  sent=1233 kB  diff=     0 px  OK
  entry      glyph  naive  dy= -52 boxes=[(0, 520, 962, 572)]  sent= 195 kB  diff=   252 px  MISMATCH
  entry      glyph  fixed  dy= -52 boxes=[(0, 506, 962, 572), (958, 0, 962, 572)]  0 px  OK
  entrypage  glyph  naive  dy=-234 boxes=[(0, 338, 962, 572)]  sent= 879 kB  diff=   537 px  MISMATCH
  entrypage  glyph  fixed  dy=-234 boxes=[(0,0,962,38), (0,316,962,572), (958,0,962,572)] 0 px OK
  feed / entry  tiles  fixed  ... 0 px OK
correctness: ALL OK
```

**The naive "exposed strip only" redraw is visually wrong**, and the pixel counts say
exactly what breaks:

1. **74 257 px on the feed** = the deselected row. A List scroll moves every row, so the
   row the selection just left still carries its `SEL` background (and the 3 px CODE bar in
   `ui.body`) at its old place; the strip alone does not repaint it.
2. **252 px on the entry** = the scrollbar thumb. It is positioned from `scroll`, not from
   the shifted content, so after the shift it is in the wrong place.
3. A page step also moves the **mark band** (the entry's highlighted reply header), which
   is why the naive count grows to 537 px.

The fixed recipe - **exposed strip + deselected row + mark band + scrollbar column** - is
bit-for-bit what a full redraw produces, in the framebuffer and in the body picture, for
both draw paths.

### The two traps found while proving this

* **A glyph drawn over its own antialiased pixels is not idempotent.** The strip draw must
  be clipped: the text mask is 27 px while a row is 26 px, so a row just above the strip
  overlaps it; redrawing it blends its edge pixels a second time - 463 px of ghosting on the
  entry, accumulating over a key burst. Each box is therefore redrawn into its own
  box-sized, background-filled picture (`ClipDraw` gives it a drawing origin, PIL clips
  there), which is then pasted into the body and the frame. `debug_draw.py` measures this.
* **`img.paste(img, (0, dy))`** shifts the body in place: pixel-identical to crop+paste for
  all ten offsets tested on random content and **5x faster** (0.117 vs 0.579 ms here). It
  relies on Pillow's overlap handling, so a ping-pong body buffer (two images, alternate) is
  the safe way to keep the win.

## Numbers (this PC, v0.7.3 snapshot, wall median of 40 frames x 5 passes, native pack)

This PC is shared with other benchmark runs, so each cell is measured five times and the
median of the medians reported. The absolutes swing +/-30 % with the load; the *ratios* are
stable (the min-based ratios agree to within ~10 %), which is why the shares below are the
durable output. Full output in `results.txt`.

| case | mode | A full ms | B/C scroll ms | faster | A sent | B/C sent | fewer bytes |
|---|---|---|---|---|---|---|---|
| feed, 1 row | glyph | 6.54 | **3.50** | x1.9 | 1826 kB | **616 kB** | x3.0 |
| feed, 1 row | tiles | 4.26 | **2.95** | x1.4 | 1851 kB | **616 kB** | x3.0 |
| feed, 3 rows | glyph | 6.53 | **5.41** | x1.2 | 1826 kB | **1233 kB** | x1.5 |
| feed, 3 rows | tiles | 4.25 | **3.70** | x1.1 | 1851 kB | **1233 kB** | x1.5 |
| entry, 52 px | glyph | 7.26 | **2.75** | x2.6 | 2165 kB | **283 kB** | x7.7 |
| entry, 52 px | tiles | 4.72 | **2.63** | x1.8 | 2172 kB | **279 kB** | x7.8 |
| entry, 234 px | glyph | 7.76 | **4.58** | x1.7 | 2275 kB | **938 kB** | x2.4 |
| entry, 234 px | tiles | 4.66 | **3.57** | x1.3 | 2272 kB | **938 kB** | x2.4 |

`process_time` (the `cpu ms` column in `results.txt`) tracks the wall numbers to within the
Windows 15.6 ms tick spread over 40 frames; nothing here is I/O bound.

**Scroll-copy is never slower than the full path** - the worst case is the 3-row page step
(x1.1). The win is largest where the body is scrolled by little and the full frame is big:
the entry gains 7.7x on bytes, the feed 3.0x.

Components, native pack, ms/frame:

| | full (glyph) | full (tiles) | scroll (glyph) | scroll (tiles) |
|---|---|---|---|---|
| feed draw | 4.24 | 2.05 | 1.27 | 0.76 |
| feed send | 2.26 | 2.20 | 0.64 | 0.61 |
| feed damage | 0.07 | 0.02 | - | - |
| feed footer / count | (inside damage) | | 0.01 | 0.01 |
| feed shift image / mm | - | - | 0.73 / 0.68 | 0.77 / 0.70 |
| feed frame paste | (inside draw) | | 0.09 | 0.09 |
| feedpage draw / send | 4.33 / 2.15 | 2.01 / 2.18 | 2.47 / 1.40 | 1.02 / 1.34 |
| entry draw | 4.47 | 1.95 | 0.87 | 0.81 |
| entry send | 2.54 | 2.68 | 0.36 | 0.35 |
| entry footer | - | - | 0.01 | 0.01 |
| entry shift image / mm | - | - | 0.80 / 0.67 | 0.78 / 0.70 |
| entrypage draw / send | 4.82 / 2.82 | 1.88 / 2.74 | 1.86 / 1.26 | 0.90 / 1.35 |

Today's damage box for a feed scroll is `(291,85)-(1247,574)` = 956x489 (every row's text
ops move), i.e. 1826 kB. The scroll path sends its strip: 616 kB.

### The full path is moving under us

The first run of this bench was against the 0.7.2 tree: feed full 8.13 ms / 2895 kB, entry
full 7.06 ms / 2179 kB. The tree has since gained the glyph-compose cache, `display.block()`
and the separate frozen "count" part; the same cells now read 6.54 / 1826 and 7.26 / 2165.
Most of that is the send box: the feed's damage box lost the footer hint (2895 -> 1826 kB,
-37 %) while its strip only went 667 -> 616 kB, so the byte ratio fell from 4.3x to 3.0x.
**Scroll-copy's own cost barely moved** (the shifts and the strip are the same work), so the
time ratios fell with the full path: feed x2.1 -> x1.9, entry x3.4 -> x2.6. Re-run
`snapshot.py` + the bench whenever the tree settles; the shares below are what to carry
forward.

## Device estimate

PC numbers are relative. Using the profiler's device costs as the baseline - **draw 45-50 ms,
full send 20-30 ms** (so a full frame is 65-80 ms, 12-15 fps) - and scaling each component
by its share of the matching full frame (draw share from the PC draw times, byte share from
the bytes sent, copies x3 for the Pi's memory):

| key | draw share | device draw | byte share | device send | shifts | device frame | fps |
|---|---|---|---|---|---|---|---|
| feed down (1 row) | 0.30 | 13-15 ms | 0.34 | 7-10 ms | ~3.5 ms | **24-29 ms** | 34-42 |
| feed right (3 rows) | 0.57 | 26-29 ms | 0.68 | 14-20 ms | ~3.5 ms | **43-52 ms** | 19-23 |
| entry down (52 px) | 0.20 | 9-10 ms | 0.13 | 3-4 ms | ~3.5 ms | **15-17 ms** | 58-66 |
| entry right (234 px) | 0.39 | 18-20 ms | 0.41 | 8-12 ms | ~3.5 ms | **29-35 ms** | 29-34 |

**These are conservative**, and for one reason above all: the 45-50 ms draw was measured
before the row-string cache, the glyph-compose cache and the burst-time mask skip landed,
and before the count part shrank the send box - the current burst-time full draw is
probably ~18-27 ms, not 45-50. Re-scaling the shares to that gives the feed's one-row scroll
**16-22 ms (~45-60 fps)** and the entry's **10-13 ms** (loop-capped at 50 Hz), with the
page steps still around 30 ms. The two things that do *not* shrink with those optimizations
are the **shifts** (~3.5 ms: a 2.1 MB image copy plus a 1.9 MB framebuffer memmove) and the
strip itself, so they become the floor - which is why the entry, whose strip is 52 px of one
or two rows, reaches 60 fps and the feed, whose strip is 164 px of two rows plus the
selection band, does not quite.

**Honest summary:** scroll-copy is always faster and never visually wrong (proved pixel by
pixel), it is worth most on the entry (7.7x fewer bytes, 2.6x faster on the PC, ~60 fps on
the device estimate) and least on page steps (1.5x bytes, x1.1-x1.2 time). It is not, on its
own, a 60 fps guarantee for the feed or for page scrolling; those need the strip to get
cheaper (tiles are already 2x on the strip draw) or the full frame to keep shrinking.

## Integration requirements

1. **A `Screen` scroll hook** (`display.py`). The framebuffer is stride-padded, so the body
   moves row by row, not with one `memmove`:

   ```python
   class Drm:
       def scroll(self, x, y, w, h, dy):        # dy < 0: content moves up
           """Move a w x h block of the framebuffer by dy rows."""
           if not dy:
               return
           base = ctypes.addressof(ctypes.c_char.from_buffer(self.mm))
           n = w * 4
           if dy < 0:
               for k in range(h + dy):
                   ctypes.memmove(base + (y + k) * self.stride + x * 4,
                                  base + (y + k - dy) * self.stride + x * 4, n)
           else:
               for k in range(h - 1, dy - 1, -1): # reads below: walk backwards
                   ctypes.memmove(base + (y + k) * self.stride + x * 4,
                                  base + (y + k - dy) * self.stride + x * 4, n)
   ```
   `Fb.scroll` is the same with `n = w * 2` (RGB565). The body box on the HDMI frame is
   `(286, 84, 962, 572)`. The whole move is ~1.9 MB of memcpy: 0.5 ms here, ~1.5-2 ms on
   the Pi.

2. **A strip-only page draw.** Not a copied row loop: `ui.py` draws the box with a
   `ClipDraw(cs.FastDraw)` subclass that (a) skips draws whose box touches none of the
   redraw boxes - that is what makes 2 rows cost 2 rows - and (b) gives each box its own
   box-sized background picture plus a drawing origin, so PIL clips there and no glyph is
   blended twice (see the trap above). `tiles.py` needs the same treatment for its row blit
   (`_blit` must honour `d.boxes` and `d.org`). The bench's `ClipDraw` and `_blit_clip` are
   that code.

3. **Boxes = exposed strip + what the shift leaves behind**, in body coordinates:
   * List, content up: `[(0, max(TOP, min(content_bottom + dy, TOP + (n-1)*rh + dy)), W, content_bottom)]`
     - the exposed rows plus the row the selection just left (its `SEL` fill and CODE bar).
   * List, content down: `[(0, TOP, W, min(content_bottom, TOP+dy+rh)), (0, content_bottom, W, H)]`
     - the second box puts the background tail back (a downward shift drags the last row
       into it).
   * Entry: the exposed strip extended to the start/end of the first/last row it touches;
     plus the **mark band** `[0, max(old_mark_bottom_after_shift, new_mark_bottom))` when
     `mark` changed (the highlight moves with `scroll`, so the old bar must be erased and
     the new one drawn); plus the **scrollbar column** `(W-4, TOP, W, BOT)` - fill it with
     background and let the page redraw the separator lines and the thumb through it.
   * If a picture row intersects a box, paste it back into the body *and* the frame after
     the strip (the page pasted it while the strip covered it), or fall back to a full
     redraw. The bench does the paste; the mock entry has no pictures, so that line is
     untested.

4. **Damage box = those boxes.** The scroll path bypasses `App.damage()` for the body and
   sends exactly the planned boxes (each one `scr.show(frame, solid, box, None, rain_ok=False)`).
   The footer/count keep the app's own rule: redraw when they changed and send the union of
   the *old and new* hint ops (that is what `damage()` would have sent - the whole footer
   would waste 320 kB a scroll). Note the current tree already freezes the list's "4/20"
   count during a burst, so on v0.7.3 a feed scroll sends no footer at all (0.01 ms).

5. **Mask/rain state during the burst.** The scroll path must set, every frame:
   `app.mask_off = time.time() - app.last < cs.RAIN_GAP or cs.PREF["rain"] != "on"`
   (today only `draw()` does this, and the scroll path does not call `draw()`), and pass
   `rain_ok=False`. Then no mask is written, `Screen.fast` is not used, and the screen
   content is exactly the app frame. `screen.old` is **not** shifted: it is never read
   during a burst (the box is always given, `wet` is false), so nothing needs it until the
   restore below.

6. **The full redraw 200 ms after the burst restores everything.** The existing branch in
   `ui.run()` does it - `paused` goes false while `app.mask_off` is still true, so it calls
   `app.restyle()`, sets `app.dirty`, and sets `scr.old = None` on every screen. The next
   frame is a complete draw with masks and a whole-frame send, which repairs in one frame
   anything the scroll path left stale: `screen.old`, the rain mask, the frame's body, the
   body's ops, and the frozen count. The scroll path must therefore only set
   `app.mask_off` and leave `st["parts"]["body"]` alone - do not try to keep the ops in
   step.

7. **When *not* to take the scroll path** (fall back to today's full path): the key did not
   move the page (`dy == 0`, clamped at either end), a push/pop/tab changed the page, a
   `load()` changed the items, a theme/size change, the toast appeared, `List.fill` is set,
   or the page is not a `List`/`Entry`. The flag is one-shot: consume it only after every
   screen has drawn, because `ui.show()` runs once per screen and each computes its own
   boxes (`setup()` gives each screen its own `W/H/LH` first).

## Patch sketch

```python
# ui.py ---------------------------------------------------------------------
class StripDraw(cs.FastDraw):          # boxes in body coords, org = body -> strip
    boxes, org = None, (0, 0)          # ... the bench's ClipDraw, verbatim

def scroll_boxes(page, dy, mark0):     # the four cases listed under (3) above
    ...

def App.draw_scroll(self, dy, mark0):
    """Shift the body by dy and redraw the boxes. Returns (boxes, strips)."""
    self.mask_off = time.time() - self.last < cs.RAIN_GAP or cs.PREF["rain"] != "on"
    page, x0, y0 = self.page(), S(MX + SIDE), S(HEAD)
    boxes = scroll_boxes(page, dy, mark0)
    shift(self.img, dy)                # img.paste(img, (0, dy)): in place, 5x cheaper
    strips = []
    for b in boxes:                    # one background-filled, PIL-clipped picture per box
        s = Image.new("RGB", (b[2] - b[0], b[3] - b[1]), cs.BG)
        d = StripDraw(s); d.off = (x0 + b[0], y0 + b[1]); d.org = (-b[0], -b[1]); d.boxes = [b]
        body(page, d)                  # the app's own row drawing, clipped to the box
        strips.append((b, s))
    for b, s in strips:                # the body and the frame both get the new pixels
        self.img.paste(s, b[:2])
        self.frame.paste(s, (x0 + b[0], y0 + b[1]))
    return boxes, strips

# display.py ----------------------------------------------------------------
class Drm:  # and Fb with n = w * 2 - the memmove shown under (1)
    def scroll(self, x, y, w, h, dy): ...

class Screen:
    def scroll(self, strips, dy):
        self.out.scroll(X0, Y0, W, H, dy)          # the framebuffer first: it holds the old rows
        n = 0
        for (x0, y0, x1, y1), s in strips:         # then only the pixels that are new
            n += self.show(self.frame, self.solid, (X0 + x0, Y0 + y0, X0 + x1, Y0 + y1),
                           None, rain_ok=False)
        return n

# ui.show() -----------------------------------------------------------------
def show(app, screens, scr):
    setup(scr.w, scr.h, reload=False)
    app.resize(scr.w, scr.h)
    sc = app.take_scroll()              # one-shot: cs.App.key() sets it when only top/scroll/moved
    if sc:
        boxes, strips = app.draw_scroll(sc[0], sc[1])
        scr.scroll(strips, sc[2])
        foot = app.foot_damage()        # old ^ new hint ops (what damage() would have sent)
        if foot:
            scr.show(app.frame, app.solid, foot, None, rain_ok=False)
        return
    im = app.draw()                     # unchanged
    scr.show(im, app.solid, app.damage(), app.mask, rain_ok=not app.mask_off)
```

`cs.App.key()` is where the flag comes from: remember `(top, scroll, mark)` before
`p.key(k)`, compare after, and set `self.scroll_dy` only when the page, the items, the
toast and the theme are otherwise untouched.

## What else this found (app-level, not scroll-copy)

* **`tiles.py`'s selected row is 6791 px different from the plain draw on this PC.** The
  highlight fallback (`rectangle(SEL)` + re-blit of the tile through its coverage mask)
  applies the antialiasing twice, so the selected row's text reads ~25 % too dim: at a pixel
  with 47 % coverage the plain draw gives (132,73,2) and tiles (78,42,2), which is exactly
  `correct - c(1-c)(FG-BG)`. It only happens when `display.recolor` cannot run, and that
  needs both the native library and `rows_of()` - neither of which this process ends up
  using (the PIL rows have no library, the native rows pin `rows_of` to None below) - so
  with the rebuilt `.so` on the device the two paths should match; worth one screenshot
  there to confirm.
* **`display.rows_of()` is not safe on Pillow 13** (this PC): it chose its struct offsets
  for Pillow 11/12 and handed `fast_pack` a value ctypes refused (`OverflowError: int too
  long to convert`). The app's own PC tests never load the native library, so they do not
  hit it, but anything that sets `display.FAST` on a Pillow 13 box will - including this
  bench, which therefore pins `rows_of` to `None` and packs the box itself.
* The footer hint is what used to drag the feed's damage box to the screen edge; the
  frozen "count" part in the current tree already fixes that (1826 kB instead of 2895 kB).

## Running it

```
cd perf/scrollcopy
python snapshot.py               # refresh app/ from ../.. after the app changes
python scrollcopy.py             # ~45 s; writes nothing outside %TEMP%
PYTHONIOENCODING=utf-8 python scrollcopy.py > results.txt
```

Requires only Pillow; `native/czfast.dll` is used for the "native" pack column and, if it is
missing, that column falls back to the PIL pack with a note. It never touches the device,
the real app files or `~/.config/cardputerzero/` (cs.CONF/cs.UI are pointed at a temp folder
before anything is imported).
