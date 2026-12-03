# Page turn round 2 — strip send vs the alternatives, for this exact app

*Read-only research. No app file was edited and no device was touched. Sources are the working tree at
`C:/Users/djcli/OneDrive/Documents/Arduino/CardputerZero/cyberspace` plus primary web docs. The owning
session was editing the tree while I read it: the "implemented strip send" below is commit `ce14291`
("Page turns: shift the output buffer and send only the repainted rows", 2026-12-04), which landed during
this research, plus the further uncommitted `cs.py`/`display.py`/`native/czfast.c`/`tiles.py` edits that
were in flight afterwards. Line numbers are from the `ce14291` snapshot. The commit message claims
pixel-identical results in a `striptest` (12/12) and in `test.py` on the device path; no `striptest`
source is in the tree. Provenance of every number is tagged: **[P]** parent session's device report
(given in the task, not in a repo file); **[F]** file/measurement in the tree; **[L]** local PC
reproduction in this research; **[E]** arithmetic extrapolation/estimate.*

*Post-commit update (same observation window): the further uncommitted edits add `display.rotate_rows` /
`cz_rotate4`, which shifts the body image by rotating Pillow's row pointers instead of copying pixels, with
the old in-place `paste` as fallback (`display.py`, `tiles.py` diffs). This changes the ~0.7 ms PC
`shift_img` cost but not the strip boxes, the `scrolled`/`force` flag timing, or any Q5 finding.*

## Facts and baseline

- **[P]** In-page moves 12–17 ms (60+ fps); page turn 21.6 ms *before* the strip send was wired; strip
  send ~1.6 ms, output shift ~1 ms, draw ~9 ms, panel draw ~5–7 ms. So a wired HDMI page turn is roughly
  9 + 1 + 1.6 ≈ **11.6 ms HDMI**, ≈ **16.6–18.6 ms both screens [E]** (the two screens are drawn
  sequentially in `ui.run`, `for scr in screens.all(): show(...)` — `ui.py:513-515`).
- **[F]** HDMI geometry: `ui.setup` sets `cs.W=962, cs.H=572, cs.TOP=0, cs.BOT=572` at 1280x720
  (`ui.py:44-46`); body is pasted at `(x0,y0)=(S(MX+SIDE),S(HEAD))=(286,84)`. LH=26, COLS=72,
  List row `rh=3*LH+4=82`, n=6 visible rows = 492 px plus an 80 px BG tail to BOT
  (`perf/scrollcopy/README.md:22-27`). Panel: `TOP=17, BOT=h-15` (`ui.py:48`).
- **[F]** Rain is gone (`STATUS.md:104-105`, `ui.py:484-489`), `App.draw` sets `mask_off=True` always
  (`cs.py:1418`, `ui.py:149`). There is no rain mask to shift and no post-burst wet rebuild any more;
  the prototype's mask-shift and 200 ms restore requirements are now moot, but `Screen.old` still exists
  as a diff shadow (`display.py:440-500`).
- **[F]** `tiles.py` is installed globally (`cs.List.draw = list_draw`, `cs.Entry.draw = entry_draw`,
  `tiles.py:297-301`), so the same page object is drawn for both screens; `App.serials[look()]` is
  incremented once per draw on each path (`cs.py:1419`, `ui.py:150`).

## Q1 — The implemented strip send vs `perf/scrollcopy`: what is missing, and the correct boxes

### Takeaway
The prototype proves a **general recipe**: shift the content image, then redraw *exactly the symmetric
difference* between the shifted picture and a full render — exposed strip **+ deselected row + mark band
+ scrollbar column + pictures** — into per-box background-filled clipped pictures, shift the output rows,
and send only those boxes. The in-app implementation is a **special case for one-row List steps only**: it
shifts the body tile image, repaints the two affected rows, shifts the framebuffer and sends one full-width
two-row strip. It gets the List/deselected-row case right for a steady downward burst, but it has no Entry
path at all and it is one frame late engaging (see Q5). The prototype's 0-pixel result is not transferable
to the app's strip without adding those boxes and fixing the flag timing.

### Cited findings — what the prototype does that the app does not

| Prototype step (`perf/scrollcopy/scrollcopy.py`) | In-app strip send | Consequence |
|---|---|---|
| `shift_img` shifts the **whole body** `app.img` by `dy` (`:309-315`) | `tiles._scroll_shift` shifts the body in place: `img.paste(img,(0,±rh))` when `TOP==0,BOT==H`, else crop+paste; clears BG tail (`tiles.py:157-174`) | Equivalent for List, TOP=0/BOT=H. `img.paste(img,…)` was verified pixel-identical to crop+paste at 10 offsets and 5× cheaper (`README.md:86-89`). |
| `plan_list`/`plan_entry` return **all** boxes in the symmetric difference (`:369-418`) | `tiles._scroll_shift` returns one `strip` = `(0,TOP+(n-2)*rh,W,BOT)` for `dy>0`, `(0,TOP,W,TOP+2*rh)` for `dy<0` (`tiles.py:164,172`) | Covers new row + old highlight row for **dy=±1 only**; `dy` of ±3 (left/right) or 0 returns `None` → full repaint. |
| **Mark band**: when Entry `mark` changes on a page step, union `(0,0,W,min(BOT,max([band]+row ends)))` where `band=max(old_mark_bottom_after_shift,new_mark_bottom)` (`:407-415`) | absent — no Entry strip path exists | Entry page-step strip would leave the old SEL bar and miss the new one; prototype measured 537 px wrong on `entrypage` before adding it (`results.txt:14`). |
| **Scrollbar column** `(W-4,TOP,W,BOT)` always redrawn when `total>page` (`:416-417`) | absent | Thumb position is computed from `scroll`, not from shifted pixels. Naive entry strip was 252 px wrong (`:12-13`). |
| **Pictures**: rows of kind `"i"` intersecting a box are pasted back into `app.img` **and** `app.frame` after the strips (`:461-468`) | absent (List has no pictures; `List.fill` pages fall back to plain draw) | If Entry strip is added, pictures would be erased by the BG-filled strip. The prototype admits its mock entry has no pictures, so *this line itself is untested* (`README.md:224-227`). |
| **Content+mask shift**: during a burst, set `mask_off`, skip the rain/mask, leave `screen.old` unshifted, rely on the full restore (`:435-436`, `README.md:236-251`) | rain removed entirely; no mask, no restore needed; `Screen.old` is not shifted, but a full frame with `box=None` would diff against stale `old` and send everything (safe) | No stale-mask hazard now; but `Screen.old` divergence must be remembered for any future full-frame send. |
| **ClipDraw**: each box drawn into its own BG-filled box-sized picture with an origin; draws whose bbox misses every box are skipped (`:231-303`) | not needed for List: repainted rows are **opaque tiles** (`tiles._blit`, `tiles.py:66-85`) that paste a full BG-backed row, so no second alpha blend | Important distinction: `cs.FastDraw.text` blends an L mask into existing pixels (`cs.py:327-344`), which is **not idempotent** (mask is 27 px vs 26 px row; prototype measured **463 px** ghosting on the entry, `README.md:80-85`). Opaque tile blit is safe; glyph-mask redraw over its own edges is not. Adopting an Entry strip with plain `FastDraw` requires the prototype's clipped-picture discipline. |
| `foot()` sends old∪new hint ops, not the whole footer (`:486-...`) | footer/count are `part`s; count is frozen during a burst (`ui.py:189-202`) | Fine while frozen; see Q5 for chrome changes that are dropped. |
| `shift_mm` memmoves rows of the mmap framebuffer (`:318-329`, `README.md:181-200`) | `Screen.scroll` → `cz_shift_buf(base,stride,x,y,w,h,dy,bpp)` (`display.py:354-366`, `native/czfast.c` diff) with `bpp=2` for `Fb`, 4 for `Drm`; falls back to a full-body send if the native symbol is absent (`ui.py:433-438`) | Equivalent; stride padding handled row by row. Native shift is the reason the strip can be sent at all. |

### The correct box set (prototype, body coordinates; **[F]** `scrollcopy/README.md:213-227`, `results.txt:8-17`)

```
cb = TOP + min(len(items), n)*rh ; rh=82, n=6, TOP=0, BOT=H=572 at 720p

List, content up (dy<0, "down" key):
  [(0, max(TOP, min(cb+dy, TOP+(n-1)*rh+dy)), W, cb)]
  dy=-82 -> (0,328,962,492)   # exposed strip (0,410,W,492) alone leaves 74257 px of old SEL
List, content down (dy>0, "up" key):
  [(0, TOP, W, min(cb, TOP+dy+rh))] + (cb<H ? [(0,cb,W,H)] : [])
  # second box restores the BG tail dragged by a downward shift

Entry, content up (dy<0):   strip extended to the row boundary it touches:
  (0, max(TOP, min(y for visible rows with y+h > BOT+dy)), W, BOT)
  dy=-52 -> (0,506,962,572) glyph path / (0,510,W,572) tiles path
Entry, content down (dy>0): (0, TOP, W, min(BOT, max(row bottoms crossed by TOP+dy)))
  dy=-234 (page up) -> (0,0,W,38) [mark band] + (0,316,W,572) [strip] + (958,0,W,572) [scrollbar]
Always for Entry with total>page: (W-4, TOP, W, BOT)  # W-4: thumb hit box starts there
Mark band when mark changed on a page step: union from (0,0,W,min(BOT,max(old/new mark bottom, crossed row bottoms)))
Pictures intersecting any box: paste back into body and frame after the strips, or fall back to full
```

**Measured correctness [F]:** `feed` 74 257 px wrong → 0; `feedpage` 74 245 → 0; `entry` 252 → 0
(scrollbar); `entrypage` 537 → 0 (mark band + scrollbar). PC time/bytes (`results.txt:88-95`, native
pack): feed 1 row **3.50 ms / 616 kB** vs full **6.54 / 1826**; entry 52 px **2.75 / 283** vs **7.26 /
2165**; feed 3 rows **5.41 / 1233** vs **6.53 / 1826**; entry 234 px **4.58 / 938** vs **7.76 / 2275**.
Component costs for feed 1 row (PC): draw 1.27, send 0.64, `shift_img` 0.73, `shift_mm` 0.68 ms — the
two shifts are the floor and barely shrink with other optimisations (`README.md:116-130, 162-171`).

### What the app's strip actually sends **[F]/[L]**

`tiles._scroll_shift` returns `dy` and one full-width strip; `ui.App.draw` converts it to a frame box
`q=(x0, y0+strip[1], x0+W, y0+strip[3])`, stores `st["force"]=q`, and `ui.damage()` returns `q`
instead of the op union. At 720p, down = `(0,328,W,572)` → `(286,412,1248,656)` = 244 px tall;
up = `(0,0,W,164)` → `(286,84,1248,248)`. `[L]` matches. This is the prototype's List fixed box for
a 1-row step, extended to include the 80 px BG tail; it is not an Entry/general solution.

## Q2 — Terminal scroll regions: which ideas transfer to a flat theme colour + antialiased text

### Takeaway
Take the **model** (scroll region = body box; move rect; damage coalescing; "only if some original content
remains"; full redraw when it doesn't), not the **cell machinery**. Flat BG makes copying composed pixels
exact; antialiasing makes *redrawing over existing pixels* the one operation to avoid.

### Applies
- **Scroll region = body only.** libvterm's `vterm_scroll_rect(rect,down,right,moverect,eraserect,user)`
  and screen-layer `moverect(dest,src)`/damage callbacks scroll a *rect*, leaving margins alone
  ([vterm.h](https://raw.githubusercontent.com/neovim/libvterm/master/include/vterm.h), fetched 2026-12-04:
  `VTermStateCallbacks.scrollrect/moverect`, `VTERM_DAMAGE_CELL/ROW/SCREEN/SCROLL`, `vterm_scroll_rect`).
  The app's `(286,84,962,572)` body box with head/side/foot untouched is exactly this.
- **Move, don't re-render.** `moverect` + damage rect = body image shift + `cz_shift_buf` + strip send.
  This is foot's first scroll-damage algorithm: move the last rendered pixmap with one `memmove`, then
  render only the newly exposed rows ([foot Performance](https://codeberg.org/dnkl/foot/wiki/Performance),
  fetched 2026-12-04 — "takes the pixmap of the last rendered frame, and moves the content using a single
  `memmove()`"; "only true as long as some of the original content remains"; "scroll a page or more …
  forced to re-render the entire grid").
- **Damage granularity should match the change.** `VTERM_DAMAGE_ROW`/`SCREEN`/`SCROLL` and notcurses'
  postpaint 2-D damage map (skip undamaged cells, order rasterize→writeout)
  ([notcurses HACKING.md](https://raw.githubusercontent.com/dankamongmen/notcurses/master/doc/HACKING.md),
  fetched 2026-12-04) justify a per-row dirty list for Cyberspace, but not a fixed cell grid: rows are
  variable height in Entry and `App.damage()` already returns an honest box **[F]** `ui.py:207-220`.
- **Flat BG makes a pixel copy exact.** Every row tile is BG-filled (`tiles.py:101-112`) and SEL is a
  solid fill (`tiles.py:90-98`); with no transparent/animated layer behind, shifting composed RGB is
  bit-for-bit a full render. This is why the earlier rain-mask concern (research note
  `text_glyph_terminals.md` §Q3) has disappeared.
- **Overlays are a later pass.** CRT's "background animates, text texture reused" and ZeroJ's
  "shape drawn over waiting text must resolve the text first" both map to: draw selection/mark/scrollbar
  *after* the moved content, in explicit redraw boxes.

### Does not apply
- **foot's 64-bit virtual-memory remap trick** (same wiki page): no lazy page-table mapping of a single
  DRM dumb buffer; rows are stride-padded, scanout needs real pixels, and the move is already ~1 ms [P].
- **Per-cell grids with cell background attributes** (`VTERM_DAMAGE_CELL`, notcurses cell map): Cyberspace's
  rows are pre-wrapped strings and variable-height Entry rows; a cell grid can only coarsen an honest box.
- **"Every cell changed, so re-render the grid"**: foot's axiom is about cells whose *contents* changed;
  here a pure translate leaves identical tile pixels, so the exception (memmove) is the common case.
- **Gamma-correct/subpixel-blend tuning from foot** ([foot.ini(5)](https://man.archlinux.org/man/foot.ini.5.en)):
  the app's 8-bit `paste(mask)` path is deliberately the conventional non-gamma-correct look; the
  idempotency trap is about *double* blending, not gamma.
- **`VTERM_COLOR_DEFAULT_BG` / transparency** semantics: Cyberspace's BG is always a concrete theme RGB;
  no "don't render background" case to preserve.

## Q3 — Damage-limited UX alternatives: expected ms and feel

*All ms here are **[E]** arithmetic from [P] (strip send 1.6, shift 1, draw ~9, panel 5–7, full-body
send ~5–7 derived from 21.6 = draw + full send + panel), not device measurements. The 12–17 ms in-page
number is [P].*

| Option | Full-body frames | Expected key-frame ms (HDMI / both) | Cost in feel / risk |
|---|---|---|---|
| Keep the selection fixed on screen (current) and shift only on a page boundary | Only on page boundary; in-page moves already 12–17 ms | in-page 12–17 [P]; first turn ~21.6 before strip, ~12/17 after wiring | Best continuity: highlighted row stays put; the list scrolls under a stable cursor. Requires the deselected-row repair (the prototype's 74k px trap). |
| **Selection in the middle (margin scroll)**: every key changes `top`, so every key is a page turn | ~0 full-body frames once wired — every key takes the strip path | ~11.6 / 16.6–18.6 for *every* key [E] — slightly **worse** than today's in-page 12–17 on the both-screen sum, but removes the 21.6 ms outlier | The highlighted row no longer stays anchored: it moves down/up the screen before the viewport follows; hard to keep your eye on a row while scanning. Needs prefetch on **both** sides (`list_prefetch` only builds the row below, `tiles.py:304-319`): up-moves would hit a ~7.7 ms cold tile build [F] `STATUS.md:34`. Also needs a strip for both directions that is correct on the first key, which Q5 shows is not currently true. |
| **Scroll 3 rows** (`left/right` already does, `cs.py:786`) | Today full-body (dy=±3 → `_scroll_shift` returns `None`); with a prototype-style 3-row strip, no full frame | Without shift ~9+5–7+5–7 = 19–23 [E]; with a 4–5-row strip ~9+1+3–4+5–7 = 18–21 [E] (prototype PC: feedpage 5.41 vs 6.53 ms, 1.5× fewer bytes [F]) | Jumps lose continuity (a third of the visible list vanishes per key); 3-row prefetch needed; strip grows to ~4–5 rows, erasing most of the byte win. Prototype's own verdict: page steps are where scroll-copy is worth least (`README.md:112-117,173-177`). |
| **Pan the viewport without moving content** (logical/virtual row offset, notcurses-style) | None by itself — the scanout still shows different pixels at each row, so you still need an output shift or a full-body send | Saves only the body-image shift (~1 ms [P]) if a taller backing image exists; otherwise same as full path (~19–23 [E]) | Needs a body-sized-bigger virtual buffer and a viewport model on a single-buffered dumb buffer (no fbdev pan on this board — `pi_graphics_zeros.md` Q1: `FBIOPAN` unreliable, DRM page flip optional). Selection moves relative to screen as in margin scroll; plus a large new state machine (`tops` per screen, layout rebuild on theme/size). Lowest value for highest complexity. |

**Which minimises full-body frames:** margin scroll (every key is a sub-page shift), then a 3-row shift
with a wider strip; panning alone does not. **Which is cheapest overall:** keeping the current anchored
selection, because 12–17 ms in-page moves are already inside budget — turning them into ~16–19 ms
page turns buys "zero full frames" at the cost of frame time *and* eye tracking. Recommendation [E]:
keep the current UX, make the page-boundary strip correct and first-frame-correct (Q5), and leave
3-row steps on the full path until measured.

## Q4 — Can the panel's 5–7 ms draw be cut with a per-screen dirty list and cached chrome?

### Takeaway
Partly, but **chrome caching is the bigger half**: on the panel the page draw already repaints only two
rows on a page step, while head/nav/version/footer are redrawn unconditionally.

### Findings
- **[F]** Panel path: `ui.App.draw` with `BIG=False` calls `cs.App.draw` (`ui.py:144-147`). `cs.App.draw`
  fills BG, calls `p.draw(d)` (which is `tiles.list_draw` and already shifts/repaints only `ks` rows), then
  unconditionally draws the version, up to 5 nav labels + active rectangle, separator, footer line and hint
  (`cs.py:1417-1449`). There is **no `part()` signature cache on the panel path** — that exists only in
  `ui.App.draw` for HDMI (`ui.py:132-141, 180-202`).
- **[F]** `ui.App.resize` creates `frame=None` for non-BIG screens (`ui.py:300-306`), so `ui.App.part`
  cannot be used on the panel as written; it would have to draw parts into `self.img` with `d.clip`.
- **[F]** `st["sigs"]`/`st["parts"]` exist for both sizes and `restyle()` clears them for both
  (`ui.py:290-295`) — the invalidation plumbing is already there.
- **[P]** Panel draw 5–7 ms, panel display ~small send (320x170 RGB565 ≤ ~110 kB). Both screens are
  drawn sequentially, so panel time adds directly to the both-screen total.

### Inference **[E]**
Caching head/side/foot into panel `part`s and invalidating on clock/unread/toast/theme removes roughly
6–8 `FastDraw.text` calls/frame; at the panel's small fonts that is ~1–3 ms of the 5–7 ms. A finer
per-row dirty list saves little on a page step (tiles already repaint 2 rows) but would help in-page
selection moves (currently 2 rows of op diff anyway). Expected panel 3–5 ms, both-screen total cut by the
same 1–3 ms. Risks: `frame=None` must be handled; the clock signature (`time.strftime("%H:%M")`),
toast and `count` freeze need to be mirrored from the HDMI path; a stale part would be visibly wrong
because the panel has no shadow/diff fallback when a box is supplied. Verify with `ok panel 114` plus a
full-vs-incremental pixel diff after a size/theme change and a clock minute rollover.

## Q5 — Sanity check: does body shift + output shift + 2-row send equal a full render?

### The invariant
Let `B_t` be the body image, `O_t` the scanout, `R_t` the full render of state t. After a key:

1. `B_{t+1} = shift(B_t,dy)` patched on a box set **S**;
2. `O' = shift(O_t,dy)` over the **same** body box, sign and magnitude;
3. for every pixel in **S**, write `R_{t+1}[p]`.

Then `O' = R_{t+1}` iff **S covers the entire symmetric difference** `shift(B_t) △ B_{t+1}` and the redraw
is opaque (no second alpha blend). The app's `S` is one two-row strip; it is exact only for a one-row List
step where the only non-translated pixels are the incoming row and the deselected row. Everything else in
the table below violates condition 1 or 2.

### Local reproductions **[L]** (PC harness, 1280x720, 20-row synthetic feed, prefetch enabled;
`Out.mm` emulates BGRX scanout, `cz_shift_buf` emulated with row slice memmoves; scratch scripts under
`%TEMP%\opencode\cy_check_*.py`, not in the repo)
- **First page turn is one frame late.** At `sel=6,top=1` (first dy=+1): `p.scrolled=(82,(0,328,W,572))`
  but `st["force"] is None` and `app.damage()=(285,83,1250,658)` = full body. From the *next* key on,
  `force=(286,412,1248,656)` = the 244 px strip. Cause: `ui.App.draw` reads `scrolled` **before**
  `body(p,d)` sets it (`ui.py:158-161` in the diff); `ui.show` reads it **after** (`ui.py:428-430`).
  So the frame paste and `force` are from the previous key. **[P]**'s 21.6 ms turn is therefore the first
  turn and the strip benefit starts one key later.
- **Chrome changes on a scroll frame are dropped.** `strip_ok`/`diff` is computed from **body ops only**
  (`ops = set(d.ops)`; `ui.py:161,168`), while the comment claims "nothing outside the body changed".
  After a page turn, setting a toast and drawing with no key gave `scrolled=None` but
  `damage=(286,412,1248,656)` — the stale forced strip: the toast/footer was never sent. Same hazard for
  the minute clock tick and an unread-count change landing on a scroll frame.
- **Direction reversal corrupts the scanout.** After a steady `down` burst, `up` steps: first up got a
  full-body box (safe), later ups sent the *stale bottom* strip while shifting the output **up**;
  pixel diff against a full render was **88 905 / 139 869 / 163 297 / 162 817 differing BGRX bytes**.
  The stale `force` box does not cover the newly exposed top rows.
- **The new `test.py` strip check is skipped on PC.** It is gated on `D.FAST is not None` and
  `cz_shift_buf` (`test.py` diff); `display.py:12` loads `libczfast.so`, absent here, so `FAST=None`.
  It also never asserts that `box` is a strip (only compares final `mm`), so a full-body send passes it.
  On a device where the gate passes, the first turn would still pass (full body is correct), so the test
  cannot catch the one-frame-late or wrong-box cases as written.

### Edge-case → break → test matrix

| Edge case | Breaks | Concrete test |
|---|---|---|
| **Pictures** on Entry (kind `"i"`) intersecting the strip | BG-filled strip erases them; `solid` boxes go stale | Prototype's own "paste back into body and frame" line is untested (mock entry has no pictures, `README.md:224-227`). Add an Entry with an image row at the strip boundary; compare `app.img`, `app.frame` and scanout with a full render. |
| **First frame / `old is None` / no `prev` record** | No source picture to shift; `_scroll_shift` returns `None` by design (`tiles.py:136-151`) | `scr.old=None`, app start, `restyle()`: assert full frame sent and `p.scrolled is None` on the next key. First turn currently sends full body **[L]** — assert *either* full body or a correct strip. |
| **>2 changed rows**: left/right (dy=±3), Entry `n/p` jump, `mark` change, picture load, items shrink | Two-row strip misses rows; mark band/scrollbar stale | `dy not in (1,-1)` currently falls back **[F]**; keep a regression that asserts full-body damage for left/right and that the framebuffer is not shifted. `test.py:462-475` only tests 8 `down` steps and only compares `app.img`. |
| **Theme/size change** | Stamp/id changes; tile cache and `tops` invalid; shifting old rows paints wrong-font rows | `asset stamp = cs.look()+(id(F),id(FB))` (`tiles.py:26-27`), `prev[3]!=rh` guard (`:141`). Add key sequence `Fn size → down` and `theme → down`, compare pixels to a fresh full render. |
| **Burst end / no-key redraw** | One-shot `scrolled`/`force` leaks into a frame with no shift; chrome change lost | `[L]` toast case above. Assert `p.scrolled is None` and no forced box after a no-key `draw()`, and that a toast drawn in that frame reaches the scanout. |
| **Direction reversal** | Previous strip pasted/shifts against new dy | `[L]` 89–163 kB mismatch. Add down×N then up×N with a full-render pixel diff each step and an assertion that the damage box is the *current* strip. |
| **Chrome changed in the same frame** | `force` overrides honest damage | Assert `damage()` equals `st["force"]` only if the union of *all* part diffs is inside that box; otherwise return the union of `force ∪ chrome`. |
| **Native shift unavailable** | No output shift; strip from stale frame would be wrong | `ui.show` already falls back to full body (`im.paste(app.img,…)`, `ui.py:435-438`); test with `FAST=None` (PC) and assert full-body box. |
| **`Screen.old` divergence** | Later `box=None` full send diffs against stale shadow | Safe but wasteful; test: after N strips force `scr.old=None`, send full, compare pixels (the `incremental == full` gate recommended in `60FPS.md:342-346` and `reports/Cyberspace 60 fps rendering.md:121`). |
| **`cb < H` tail / partial list** | Downward shift drags last row into BG tail | Prototype adds `(0,cb,W,H)` (`README.md:216-217`); current strip runs to BOT **[F]**. Test with 2–3 items visible. |
| **Shared page between screens** | Panel draw sets `p.scrolled`, HDMI `ui.App.draw` reads it stale | Both screens draw the same page object sequentially (`ui.py:513-515`); replicate the two-draw order in a test with `screens.all()` instead of a single `a.draw()`. |

### Minimal corrections implied by the evidence (research only, not applied)
1. Read `scrolled` **after** `body(p,d)`, or have `keys` set a one-shot scroll intent that `ui.show`
   consumes once, after all screens have drawn (prototype `take_scroll`, `README.md:257-259`).
2. Clear `st["force"]` whenever no shift occurred; union it with part/chrome diffs instead of replacing them.
3. Gate the strip on a full state signature: page id, items id, dy, mark, scroll, theme, size, toast,
   picture set — not just the body op diff.
4. Extend the box planner to the prototype's `plan_list`/`plan_entry` + picture re-paste before enabling
   any Entry strip; keep the opaque-tile discipline or use the clipped per-box picture for glyph draws.
5. Fix `test.py` to assert the *box* (height < body, correct y range) and run with a mocked native
   `cz_shift_buf` on PC so the check is not silently skipped.

## Sources
- Local: `cs.py` (App.draw/key, List.draw/key, Entry.draw/key), `ui.py` (`App.draw/damage/part`, `show`,
  `run`, `setup`), `tiles.py` (row cache, `_scroll_shift`, `list_draw`, `entry_draw`), `display.py`
  (`Screen.show/fast_pack/scroll`, native gate), `native/czfast.c` (`cz_shift_buf`), `test.py` (scroll-copy
  and new strip test), `60FPS.md` §§1–6, `STATUS.md` §60 fps work, `HANDOVER.md`,
  `reports/Cyberspace 60 fps rendering.md`, `research_notes/Cyberspace 60 fps rendering/*.md`.
- Prototypes: `perf/scrollcopy/README.md`, `results.txt`, `scrollcopy.py` (ClipDraw, plan_list/plan_entry,
  scroll_frame), `debug_draw.py`; `perf/lowres/REPORT.md`; `perf/upscale/czscale.c` (damage-box upscale
  property, not needed for this path); `perf/rowcache/README.md`.
- Web (fetched/read 2026-12-04): [libvterm vterm.h](https://raw.githubusercontent.com/neovim/libvterm/master/include/vterm.h),
  [foot Performance](https://codeberg.org/dnkl/foot/wiki/Performance),
  [notcurses HACKING.md](https://raw.githubusercontent.com/dankamongmen/notcurses/master/doc/HACKING.md);
  earlier cited sources in `text_glyph_terminals.md` (CRT pipeline, Alacritty, FreeType FAQ, foot.ini).
- **[P]** device timings and the strip-send wiring description came from the parent session's task text,
  not from a repo file; all device-side projections in this note are tagged **[E]**.
