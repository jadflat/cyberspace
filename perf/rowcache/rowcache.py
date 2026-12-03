"""Prototype: a row-tile cache for cs.List and cs.Entry (bench only - the app never imports this).

patch() swaps cs.List.draw / cs.Entry.draw for versions that render each row's text ONCE into
an RGB tile + a matching rain-mask tile, then blit those per frame. Tiles are built with
cs.FastDraw itself, calling exactly the primitives the current draw calls, so a tile's pixels
(and its mask half) are bit-for-bit what the current draw would have written. The selection
highlight is not baked into every row: a row exists in its SEL flavour only once it has been
selected (one extra tile, built on demand).

Invalidation:
  * theme / size / width / text size -> every key starts with cs.look() (W, H, COLS, LH,
    theme) + the font ids; a change swaps in a fresh dict on the next draw;
  * row data -> the row's own strings ARE the key, so changed text simply misses;
  * selection / mark -> part of the key for the one row it affects.

Per-frame cost after the warm-up: one dict lookup + one image paste + one mask paste per
row, instead of four d.text calls (each: glyph-cache lookup, bitmap blit, mask blit, op
record). That is fewer calls but MORE pixels for wide rows - see the numbers in README.md.
"""
import cs
from PIL import Image

CAP = 400                                  # tiles per page: a long scroll cannot grow past this
STATS = {"hit": 0, "miss": 0, "blits": 0, "px": 0}


def reset_stats():
    STATS.update(hit=0, miss=0, blits=0, px=0)


def clear_caches(*pages):
    for p in pages:
        if hasattr(p, "_rc"):
            del p._rc


def _stamp():
    """What every tile key starts with: a theme/size/width/text-size change misses it."""
    return cs.look() + (id(cs.F), id(cs.FB))


def _tile(page, key, build):
    st = _stamp()
    got = getattr(page, "_rc", None)
    if got is None or got[0] != st:
        got = page._rc = (st, {})
    tiles = got[1]
    t = tiles.get(key)
    if t is None:
        STATS["miss"] += 1
        if len(tiles) >= CAP:
            tiles.clear()
        t = tiles[key] = build()
    else:
        STATS["hit"] += 1
    return t


def _blit(d, tile, x, y, key):
    """Paste one row tile where the current draw would have drawn its text."""
    img, msk = tile
    d._image.paste(img, (x, y))
    STATS["blits"] += 1
    STATS["px"] += img.width * img.height
    d._hit(key, (x, y, x + img.width, y + img.height))
    if d.mask is not None:
        # FastDraw crops TEXT mask writes to d.clip, but md.line/md.rectangle only gate on the
        # clip box and then draw to their full extent: the list's separator line ends exactly ON
        # the clip's right edge (x=W -> clip[2]) and is inclusive there, so x gets one pixel more.
        ox, oy = d.off
        x0, y0, x1, y1 = x + ox, y + oy, x + ox + msk.width, y + oy + msk.height
        if d.clip is not None:
            c = d.clip
            x0, y0, x1, y1 = max(x0, c[0]), max(y0, c[1]), min(x1, c[2] + 1), min(y1, c[3])
        if x1 > x0 and y1 > y0:
            d.mask.paste(255, (x0, y0),
                         msk.crop((x0 - x - ox, y0 - y - oy, x1 - x - ox, y1 - y - oy)))


# ---------------------------------------------------------------- cs.List

def _list_tile(row, rh, sel):
    """One list row: separator line, the SEL bar when selected, then the four strings.
    W+1 wide: the separator line ends at x=W, one pixel past the body, and the rain mask
    is screen-absolute, so that pixel has to exist in the tile too (the frame clips it)."""
    h, r, a, b = row
    img = Image.new("RGB", (cs.W + 1, rh), cs.BG)
    msk = Image.new("L", (cs.W + 1, rh), 0)
    td = cs.FastDraw(img, mask=msk)
    if sel:
        td.rectangle((0, 0, cs.W - 1, rh - 2), fill=cs.SEL)
    td.text((5, 1), h[:cs.COLS - len(r) - 1], font=cs.FB, fill=cs.CODE)
    td.text((cs.W - 5 - td.textlength(r, font=cs.F), 1), r, font=cs.F, fill=cs.DIM)
    td.text((5, 1 + cs.LH), a[:cs.COLS], font=cs.F, fill=cs.FG)
    td.text((5, 1 + 2 * cs.LH), b[:cs.COLS], font=cs.F, fill=cs.DIM)
    td.line((0, rh - 1, cs.W, rh - 1), fill=cs.LINE)
    return img, msk


_orig_list_draw = cs.List.draw


def list_draw(self, d):
    if not self.loaded:
        self.load()
    if not self.items and self.cursor and not self.err:
        self.load(True)
    if not self.items:
        self.app.center(d, "loading..." if self.busy else self.err or "nothing here", cs.BAD if self.err else cs.DIM)
        return
    if self.fill:                       # a per-row callback with side effects: keep the plain draw
        return _orig_list_draw(self, d)
    rh = 3 * cs.LH + 4
    n = max(1, (cs.BOT - cs.TOP) // rh)
    key = cs.look()                    # the current draw keeps one top per screen size
    top = max(min(self.tops.get(key, self.top), self.sel), self.sel - n + 1)
    self.tops[key] = top
    self.top = top
    for k, it in enumerate(self.items[top:top + n]):
        y, sel = cs.TOP + k * rh, top + k == self.sel
        row = self.rowof(it)            # same cached row strings as the current draw
        tile = _tile(self, (row, sel), lambda row=row, sel=sel, rh=rh: _list_tile(row, rh, sel))
        _blit(d, tile, 0, y, ("rc", y, sel, row))
    if self.sel >= len(self.items) - 4 and self.cursor and not self.err:
        self.load(True)


# ---------------------------------------------------------------- cs.Entry

def _text_tile(r):
    img = Image.new("RGB", (cs.W, r[1]), cs.BG)
    msk = Image.new("L", (cs.W, r[1]), 0)
    td = cs.FastDraw(img, mask=msk)
    td.text((5, 0), r[3], font=cs.FB if r[5] else cs.F, fill=r[4])
    return img, msk


def _head_tile(r, on):
    """A reply header: BG behind it, and the SEL bar only over the marked one (the current
    draw's rectangle stops at W-5, so the tile must not paint past it either)."""
    img = Image.new("RGB", (cs.W, r[1]), cs.BG)
    msk = Image.new("L", (cs.W, r[1]), 0)
    td = cs.FastDraw(img, mask=msk)
    if on:
        td.rectangle((0, 0, cs.W - 5, r[1] - 1), fill=cs.SEL)
    td.text((5, 0), r[3][:cs.COLS], font=cs.FB, fill=cs.CODE)
    return img, msk


_orig_entry_draw = cs.Entry.draw


def entry_draw(self, d):
    if self.e is None:
        self.app.center(d, self.err or "loading...", cs.BAD if self.err else cs.DIM)
        return
    self.layout()
    page = cs.BOT - cs.TOP
    scroll = max(0, min(self.scroll, self.total - page))     # a local, as the current draw does
    for r in self.rows:
        y = cs.TOP + r[0] - scroll
        if y + r[1] <= cs.TOP:
            continue
        if y >= cs.BOT:
            break
        if r[2] == "t":
            key = ("t", r[1], r[3], r[4], bool(r[5]))
            tile = _tile(self, key, lambda r=r: _text_tile(r))
            _blit(d, tile, 0, y, ("rc", y) + key)
        elif r[2] == "h":
            on = r[4] == self.mark
            key = ("h", r[1], r[3], on)
            tile = _tile(self, key, lambda r=r, on=on: _head_tile(r, on))
            _blit(d, tile, 0, y, ("rc", y) + key)
        elif r[2] == "i":
            self.app.img.paste(r[3], (5, y))       # already a blit: no tile needed
            d.touch((5, y, 5 + r[3].width, y + r[3].height), ("i", id(r[3])))
            self.app.solid.append((5, max(cs.TOP, y), 5 + r[3].width, min(cs.BOT, y + r[3].height)))
        else:
            d.line((0, y + 3, cs.W, y + 3), fill=cs.LINE)
    if self.total > page:
        h = max(8, page * page // self.total)
        y = cs.TOP + (page - h) * scroll // (self.total - page)
        d.rectangle((cs.W - 3, y, cs.W - 1, y + h), fill=cs.DIM)
    if self.cursor and not self.busy and not self.err and self.scroll > self.total - 2 * page:
        self.load(True)


def patch():
    cs.List.draw = list_draw
    cs.Entry.draw = entry_draw


def unpatch():
    cs.List.draw = _orig_list_draw
    cs.Entry.draw = _orig_entry_draw
