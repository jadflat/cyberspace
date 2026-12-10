"""Row-tile cache for List and Entry: render each row's text once into an RGB tile, then
blit it per frame.  Built with cs.FastDraw itself with the same primitive calls, so the
pixels are what the plain draw writes.  Installed by cs.py.

Two things keep a scroll cheap:

* the cache key is the row's own text, never the selection.  The highlight is drawn as a
  rectangle and the selected row's tile is blitted through its mask, so moving the
  selection rebuilds nothing;
* a tile's rain mask is built only when the rain actually needs it (a key burst draws
  with `d.mask = None`), so a new row costs one text render, not two.

A one-row step moves the body image and builds only the row it exposes (the same tile a
full repaint would build), and what a draw asks of a row - its picture url and thumbnail
column, which parse the post's markdown - is answered once per item (see _geo).

Tiles are LRU-evicted within a byte budget per screen/theme/size stamp.  Old stamps are
kept (a size switch uses two), pruned to MAX_STAMPS.
"""
import cs
import display
from PIL import Image

MAX_BYTES = 4 << 20          # per Entry stamp
MAX_LIST = 10 << 20          # per List stamp: 20 feed rows x RGB is ~6.3 MB
MAX_TILES = 400
MAX_STAMPS = 4
AHEAD = 8                 # rows below the view kept requested while the user reads


def _stamp():
    return cs.look() + (id(cs.F), id(cs.FB))


def _tile(page, key, build):
    st = _stamp()
    book = getattr(page, "_rc", None)
    if book is None:
        book = page._rc = {}
    got = book.get(st)
    if got is None:
        got = book[st] = [{}, 0]
        while len(book) > MAX_STAMPS:
            book.pop(next(iter(book)))
    tiles, used = got
    t = tiles.get(key)
    if t is not None:
        tiles[key] = tiles.pop(key)      # keep the hot rows at the end for eviction
        return t
    img = build()
    b = img.width * img.height * 4
    cap = MAX_LIST if isinstance(page, cs.List) else MAX_BYTES
    while tiles and (used + b > cap or len(tiles) >= MAX_TILES):
        k = next(iter(tiles))            # oldest row first
        old = tiles.pop(k)[0]
        used -= old.width * old.height * 4
    t = [img, None]
    tiles[key] = t
    got[1] = used + b
    return t


def _mask_of(tile, build):
    """The tile's L mask, built on first use (the rain needs it, a key burst does not)."""
    m = tile[1]
    if m is None:
        m = tile[1] = build()
    return m


def _blit(d, tile, x, y, key, mask, over=False):
    """over: blit through the mask, so a highlight drawn under the row shows in the gaps."""
    img = tile[0]
    if over:
        d._image.paste(img, (x, y), _mask_of(tile, mask))
    else:
        d._image.paste(img, (x, y))
    d._hit(key, (x, y, x + img.width, y + img.height))
    if d.mask is not None:
        m = _mask_of(tile, mask)
        ox, oy = d.off
        x0, y0 = x + ox, y + oy
        x1, y1 = x0 + m.width, y0 + m.height
        if d.clip is not None:
            c = d.clip
            x0, y0 = max(x0, c[0]), max(y0, c[1])
            x1, y1 = min(x1, c[2]), min(y1, c[3])
        if x1 > x0 and y1 > y0:
            d.mask.paste(255, (x0, y0),
                         m.crop((x0 - x - ox, y0 - y - oy, x1 - x - ox, y1 - y - oy)))


# ------------------------------------------------------------------ List

def _plines():
    """Preview lines per row: Display > Feed Lines (1-4, or the whole post)."""
    v = cs.PREF.get("preview", 2)
    if v == "full":
        return max(1, (cs.BOT - cs.TOP - 4) // cs.LH - 1)   # a whole post fills the body
    try:
        return max(1, min(4, int(v or 2)))
    except (TypeError, ValueError):
        return 2


def _preview(a, b, cols=0, n=0):
    return ([a] + cs.wrap(b, cols or cs.COLS))[:(n or _plines())]


def _full():
    """Display > Feed Lines = Full post: a row is as tall as its post."""
    return cs.PREF.get("preview") == "full"


def _line_cap():
    """Lines a row may draw: what the 10 MB list tile budget holds at this width."""
    return max(1, (MAX_LIST // ((cs.W + 1) * 4)) // cs.LH - 1)


def _full_lines(self, it):
    """The wrapped lines of one post in full mode (cached).

    Counted at the width the row really draws at: the avatar and the thumbnail take
    their columns, so the preview wraps narrower than COLS and a post needs more
    lines (its tail was cut otherwise). The saturated height gives the columns'
    width - full rows are tall - and the cache key follows every input that can
    change it (an avatar arriving, a Display toggle, a new font)."""
    c = getattr(self, "_hc", None)
    if c is None:
        c = self._hc = {}
    tw, ax = _thumb_w(9999, it), _ax(self, it, 9999)
    cw = cs.F.getlength("M")
    k = (id(it), cs.COLS, tw, ax, cw)
    n = c.get(k)
    if n is None:
        row = self.rowof(it)
        n = min(_line_cap(), len([row[0]] + cs.wrap(row[3], _row_cols(tw, ax)[1])))
        c[k] = n
        if len(c) > 400:
            c.clear()
    return n


def _full_geom(self):
    """(heights, positions, total) of the rows in full mode."""
    hs = [(1 + _full_lines(self, it)) * cs.LH + 4 for it in self.items]
    pos = [0]
    for x in hs:
        pos.append(pos[-1] + x)
    return hs, pos, pos[-1]


def _pic_url(it):
    """The picture of a feed item: a song's YouTube thumbnail, an image attachment or a markdown image."""
    if not isinstance(it, dict):
        return ""
    t = cs.song_thumb(it)
    if t:
        return t
    a = it.get("attachments")
    for x in a if isinstance(a, list) else ():
        if isinstance(x, dict) and x.get("type") == "image" and x.get("src"):
            return str(x["src"])
    c = it.get("content")
    if c and "![" in str(c):
        for x in cs.md(c):
            if x[0] == "p":
                return x[1]
    return ""


def _thumb_w(rh, it, url=None):
    """The thumbnail column: picture rows only, and not when Display hides them.

    url: _pic_url(it) when the caller already has it (a draw asks for both)."""
    if not cs.pics_on() or not (_pic_url(it) if url is None else url):
        return 0
    if cs.W < 640:                                # the panel: a small one, as tall as the avatar
        return min(_avh(rh), cs.W // 4)
    rh = min(rh, 5 * cs.LH + 4)                    # a full-post row keeps a normal picture
    return min(4 * (rh - 6) // 3, cs.W // 4)


def _geo(self, it, rh):
    """(picture url, thumbnail width, song) of one row, cached per page and item.

    A draw asks these on every visible row, then again on the AHEAD window below it;
    _pic_url parses the post's markdown, which is the dearest part of a row scan.  A
    post does not change while it is listed (rowof's cache makes the same assumption),
    and the width/Display switches that do change the answer are part of the key."""
    c = getattr(self, "_gc", None)
    if c is None:
        c = self._gc = {}
    k = (id(it), rh, cs.look(), cs.pics_on())
    got = c.get(k)
    if got is None or got[0] is not it:          # a recycled id is not this row
        url = _pic_url(it)
        got = (it, url, _thumb_w(rh, it, url), cs.is_song(it))
        c[k] = got
        if len(c) > 600:                         # a long feed paged through: start over
            c.clear()
            c[k] = got
    return got[1], got[2], got[3]


def _thumb_h(rh):
    """The thumbnail's height: the avatar's on the panel, the row's inner height on the HDMI."""
    return _avh(rh) if cs.W < 640 else rh - 6


def row_h():
    """One list row: header + preview lines + the separator, grown to fill the body.

    The configured preview lines set the minimum; the leftover height would be a black
    strip under the last row, so the rows share it (and draw the extra lines it makes)."""
    rh = (1 + _plines()) * cs.LH + 4
    body = cs.BOT - cs.TOP
    n = max(1, body // rh)
    return max(rh, body // n)


def _avh(rh):
    """The avatar square in a list row: as tall as the post's preview block."""
    lines = max(1, min(4, (rh - 4) // cs.LH - 1))
    return max(cs.LH, min(rh - 6, lines * cs.LH))


def _ax(self, it, rh):
    """The preview indent: the avatar's width plus a gap, 0 while there is none to show."""
    av = getattr(self.app, "av", None)
    if av is None or not cs.avatars_on() or not isinstance(it, dict):
        return 0
    uid = str(it.get("authorId") or "")
    return _avh(rh) + 8 if uid and av.url(uid) else 0


def _row_cols(tw, ax):
    """(header cols, preview cols) of a row: the thumbnail and the avatar take their columns."""
    charw = max(1, int(cs.F.getlength("M")))
    ccols = cs.COLS - (int(tw // cs.F.getlength("M")) + 1 if tw else 0)
    return ccols, max(8, ccols - ax // charw)


def _paint_list(td, row, rh, sel=False, oy=0, tw=0, ax=0, song=False):
    h, r, a, b = row
    if sel:
        td.rectangle((0, oy, cs.W - 1, oy + rh - 2), fill=cs.SEL)
    ccols, pcols = _row_cols(tw, ax)
    while r.startswith("#") and ccols - len(r) - 1 < len(h):     # the name wins over the topic tags
        r = r.split(" ", 1)[1].lstrip() if " #" in r.split("  ", 1)[0] else r.split("  ", 1)[-1]
    lines = max(1, (rh - 4) // cs.LH - 1)        # as many as the row really holds
    xr = cs.W - 5 - tw - td.textlength(r, font=cs.F)
    td.text((5, oy + 1), h[:max(1, ccols - len(r) - 1)], font=cs.FB, fill=cs.CODE)
    td.text((xr, oy + 1), r, font=cs.F, fill=cs.DIM)
    for j, ln in enumerate(_preview(a, b, pcols, lines)):
        # a song's text is the theme's accent (brighter in the terminal themes), its first line bold
        fnt = cs.FB if song and j == 0 else cs.F
        fill = cs.SONG if song else cs.FG if j == 0 else cs.DIM
        x, y = 5 + ax, oy + 1 + (j + 1) * cs.LH
        if ln.startswith("\u266a"):            # the music note: a chip in its own colour
            nw = int(cs.F.getlength("\u266a"))
            td.rectangle((x, y, x + nw - 1, y + cs.LH - 1), fill=cs.NOTE_FG)
            td.text((x, y), "\u266a", font=fnt, fill=cs.BG)
            x += nw
            ln = ln[1:]
        td.text((x, y), ln[:pcols], font=fnt, fill=fill)
    td.line((0, oy + rh - 1, cs.W, oy + rh - 1), fill=cs.LINE)


def _avatar(self, d, it, y, rh, ax=None):
    """The author's picture at the left of a row's preview (a miss starts the fetch).

    ax: the indent _paint_row already measured (it asks the avatar store once a frame)."""
    av = getattr(self.app, "av", None)
    uid = str(it.get("authorId") or "") if isinstance(it, dict) else ""
    ax = _ax(self, it, rh) if ax is None else ax
    if av is None or not ax or not uid:
        return
    sz = _avh(rh)
    im = av.get(uid, sz)
    box = (5, y + 1 + cs.LH, 5 + sz, y + 1 + cs.LH + sz)
    if im is not None:
        d._image.paste(im, box[:2])
        d.touch(box, ("av", uid, id(im)))
        self.app.solid.append(box)
    else:
        d.touch(box, ("av", uid, "wait"))


def _list_tile(row, rh, tw=0, ax=0, song=False):
    """W+1: the separator line ends on the clip's right edge (x=W)."""
    img = Image.new("RGB", (cs.W + 1, rh), cs.BG)
    _paint_list(cs.FastDraw(img), row, rh, tw=tw, ax=ax, song=song)
    return img


def _list_mask(row, rh, tw=0, ax=0, song=False):
    msk = Image.new("L", (cs.W + 1, rh), 0)
    scratch = Image.new("RGB", (cs.W + 1, rh), cs.BG)
    _paint_list(cs.FastDraw(scratch, mask=msk), row, rh, tw=tw, ax=ax, song=song)
    return msk


def _thumb(self, d, it, y, rh, tw, url=None):
    """Pastes the row's thumbnail (or its placeholder) into the reserved column."""
    url = _pic_url(it) if url is None else url
    if not tw or not url:
        return
    th = _thumb_h(rh)
    thumbs = getattr(self.app, "thumbs", None)
    im = thumbs.fitted(url, tw, th) if thumbs is not None else None
    if im is not None:
        x = cs.W - 4 - im.width
        yy = y + max(2, (rh - im.height) // 2)
        d._image.paste(im, (x, yy))
        box = (x, yy, x + im.width, yy + im.height)
        d.touch(box, ("th", url, id(im)))
        self.app.solid.append(box)
        return
    st = "fail" if thumbs is not None and thumbs.failed_recently(url) else "wait"
    box = (cs.W - tw - 4, y + 3, cs.W - 4, y + rh - 4)
    d.text((box[0], box[1]), "[pic]"[:max(1, int(tw // cs.F.getlength("M")))], font=cs.F, fill=cs.DIM)
    d.touch(box, ("th", url, st))
    if thumbs is not None:
        thumbs.want(url, tw * 2, th * 2)   # the dither halves it again


def _thumb_hit(self, d, it, y, rh, tw, url=None):
    """A shifted row: the thumbnail moved with the image, so only its hit is registered."""
    url = _pic_url(it) if url is None else url
    if not tw or not url:
        return
    thumbs = getattr(self.app, "thumbs", None)
    th = _thumb_h(rh)
    im = thumbs.fitted(url, tw, th) if thumbs is not None else None
    if im is not None:                   # the same copy _thumb pasted
        x = cs.W - 4 - im.width
        yy = y + max(2, (rh - im.height) // 2)
        d._hit(("th", url, id(im)), (x, yy, x + im.width, yy + im.height))


def _paint_row(self, d, it, y, sel, rh):
    row = self.rowof(it)
    url, tw, song = _geo(self, it, rh)
    ax = _ax(self, it, rh)
    hit = ("rc", y, sel, row, tw, ax)
    if sel and not display.can_recolor():
        _paint_list(d, row, rh, sel=True, oy=y, tw=tw, ax=ax, song=song)    # no native recolour: draw it exactly
        _thumb(self, d, it, y, rh, tw, url)
        _avatar(self, d, it, y, rh, ax)
        d._hit(hit, (0, y, cs.W + 1, y + rh))
        return
    tile = _tile(self, (row, tw, ax, rh, song),
                 lambda row=row, rh=rh, tw=tw, ax=ax, song=song: _list_tile(row, rh, tw, ax, song))
    mask = lambda row=row, rh=rh, tw=tw, ax=ax, song=song: _list_mask(row, rh, tw, ax, song)
    _blit(d, tile, 0, y, hit, mask)               # paste (background is cs.BG)
    if sel and not display.recolor(d._image, (0, y, cs.W, y + rh), cs.BG, cs.SEL):
        _paint_list(d, row, rh, sel=True, oy=y, tw=tw, ax=ax, song=song)    # the helper failed at runtime
        d._hit(hit, (0, y, cs.W + 1, y + rh))
    _thumb(self, d, it, y, rh, tw, url)           # over the recolour: the picture keeps its colours
    _avatar(self, d, it, y, rh, ax)


def _scroll_shift(self, d, top, sel, n, rh):
    """A one-row page step: move the body image instead of re-blitting every tile.

    Only inside a key burst (no rain mask), and only when the previous draw of this
    screen layout was the immediately preceding one.  The incoming row's tile is built
    by the paint that follows when it is missing, which is no dearer than the full
    repaint this saves.  Returns the rows that must be painted, or None."""
    if n < 2 or not getattr(self.app, "mask_off", False):
        return None
    prevs = getattr(self, "_prevs", None)
    prev = prevs.get(cs.look()) if prevs else None
    now = getattr(self.app, "serials", {}).get(cs.look(), 0)
    if (not prev or prev[0] != id(self.items) or prev[3] != rh
            or prev[4] != now - 1):
        return None
    dy = top - prev[1]
    if dy not in (1, -1) or sel - prev[2] != dy:
        return None
    img = d._image
    w = img.width
    if img.height < cs.BOT or w < cs.W:
        return None
    whole = cs.TOP == 0 and cs.BOT == img.height
    if dy > 0:                                   # down: the content moves up one row
        if not display.rotate_rows(img, cs.TOP, cs.BOT - cs.TOP, rh):
            if whole:
                img.paste(img, (0, -rh))         # in place, 5x faster than crop/paste
            else:
                img.paste(img.crop((0, cs.TOP + rh, w, cs.BOT)), (0, cs.TOP))
        img.paste(cs.BG, (0, cs.BOT - rh, w, cs.BOT))
        ks = (n - 1, n - 2)                      # the new row, and the old highlight
        strip = (0, cs.TOP + (n - 2) * rh, w, cs.BOT)
    else:
        if not display.rotate_rows(img, cs.TOP, cs.BOT - cs.TOP, -rh):
            if whole:
                img.paste(img, (0, rh))
            else:
                img.paste(img.crop((0, cs.TOP, w, cs.BOT - rh)), (0, cs.TOP + rh))
        img.paste(cs.BG, (0, cs.TOP, w, cs.TOP + rh))
        ks = (0, 1)
        strip = (0, cs.TOP, w, cs.TOP + 2 * rh)
    y_old = cs.TOP + (prev[2] - prev[1] - dy) * rh
    img.paste(cs.BG, (0, y_old, 3, y_old + rh - 1))   # the old selection bar
    return dy * rh, ks, strip        # dy is in pixels for the output shift

def _full_draw(self, d):
    """Full post mode: every row is as tall as its post, a pixel scroll."""
    page = cs.BOT - cs.TOP
    hs, pos, total = _full_geom(self)
    end = max(0, total - page)
    top = max(0, min(int(getattr(self, "fscroll", 0) or 0), end))
    sy = pos[self.sel] if self.sel < len(pos) else 0
    sh = hs[self.sel] if self.sel < len(hs) else cs.LH
    if sy + sh <= top:                  # the selected post is entirely above: bring it back
        top = min(sy, end)
    elif sy >= top + page:              # entirely below: show it
        top = min(sy + sh - page if sh < page else sy, end)
    # otherwise it is at least partly visible: leave the scroll alone (a tall post is read)
    # display only: fscroll belongs to the keys, and the other screen clamps for its own page
    i = 0
    while i + 1 < len(pos) and pos[i + 1] <= top:
        i += 1
    self.top = i
    self.marker = (max(0, pos[self.sel] - top) if self.items else 0, sh)
    d.rectangle((0, cs.TOP, cs.W, cs.BOT - 1), fill=cs.BG)
    i0 = i
    while i < len(self.items) and pos[i] - top < page:
        _paint_row(self, d, self.items[i], cs.TOP + pos[i] - top, i == self.sel, hs[i])
        i += 1
    # A row taller than the body is painted whole; cut it at its last whole text line,
    # so no line is half shown above the footer (the entry page does the same).
    cut = None
    if i > i0 and pos[i - 1] + hs[i - 1] - top > page:
        y = cs.TOP + pos[i - 1] - top
        first = y + 1 + cs.LH                 # a list row's header is one line
        if first >= cs.BOT:
            cut = y
        else:
            cut = first + ((cs.BOT - first) // cs.LH) * cs.LH
        if cut < cs.BOT:
            d.rectangle((0, cut, cs.W, cs.BOT - 1), fill=cs.BG)
    if cut is not None and self.marker is not None:
        my, mh = self.marker                  # the bar ui.body draws after the page
        if mh > cut - cs.TOP - my:
            self.marker = (my, max(cs.LH, cut - cs.TOP - my))
    # A row taller than the strip paints above TOP (and below BOT); the header and the
    # footer are cached parts, so their own paint would not cover the leftover next
    # frame. Drop them once so the cached ops are repainted over it.
    sig = getattr(self.app, "_psig", None)
    if sig is not None:
        if i0 < len(pos) and pos[i0] - top < 0:
            sig.pop("head", None)
        if i > i0 and pos[i - 1] + hs[i - 1] - top > page:
            sig.pop("foot", None)
            sig.pop("count", None)
    if self.sel >= len(self.items) - 4 and self.cursor and not self.err:
        self.load(True)


_plain_key = cs.List.key


def list_key(self, k):
    """Full mode: a press reads inside a tall post (a few lines), then moves to the next one."""
    step = {"up": -1, "down": 1}.get(k)
    if not _full() or not step or not self.items:
        return _plain_key(self, k)
    page = cs.BOT - cs.TOP
    hs, pos, total = _full_geom(self)
    end = max(0, total - page)
    top = max(0, min(int(getattr(self, "fscroll", 0) or 0), end))
    sel = max(0, min(self.sel, len(hs) - 1))
    if step > 0 and pos[sel] + hs[sel] > top + page:
        self.fscroll = min(top + 2 * cs.LH, end)            # more of this post below: read on
    elif step < 0 and pos[sel] < top:
        self.fscroll = max(pos[sel], top - 2 * cs.LH)
    else:
        sel = max(0, min(len(hs) - 1, sel + step))
        self.sel = sel
        if step > 0 and pos[sel] + hs[sel] > top + page:
            self.fscroll = min(pos[sel] if hs[sel] >= page else max(0, pos[sel] + hs[sel] - page), end)
        elif step < 0:
            self.fscroll = max(0, min(top, pos[sel]))
    return True


_plain_jump = cs.List.jump


def list_jump(self, k):
    """Home/End in full mode: move the shared scroll too (the draw clamps it per screen)."""
    r = _plain_jump(self, k)
    if _full():
        self.fscroll = 0 if k == "home" else 1 << 30
    return r


cs.List.key = list_key
cs.List.jump = list_jump


def list_draw(self, d):
    big = hasattr(self.app, "buf")
    if not self.loaded:
        self.load()
    if not self.items and self.cursor and not self.err:
        self.load(True)
    if not self.items:
        d.rectangle((0, cs.TOP, cs.W, cs.BOT - 1), fill=cs.BG)   # not the footer line
        self.app.center(d, "loading..." if self.busy else self.err or "nothing here",
                        cs.BAD if self.err else cs.DIM)
        return
    if self.fill:                       # a per-row side-effecting callback: keep the plain draw
        d.rectangle((0, cs.TOP, cs.W, cs.BOT - 1), fill=cs.BG)   # not the footer line
        return _plain_list(self, d)
    self.marker = None
    if _full():                         # each post as tall as it is: another scroll model
        return _full_draw(self, d)
    rh = row_h()
    n = max(1, (cs.BOT - cs.TOP) // rh)
    key = cs.look()
    top = max(min(self.tops.get(key, self.top), self.sel), self.sel - n + 1)
    self.tops[key] = top
    self.top = top
    self.scrolled = None
    fresh = _scroll_shift(self, d, top, self.sel, n, rh)
    if fresh is None:
        d.rectangle((0, cs.TOP, cs.W, cs.BOT - 1), fill=cs.BG)   # not the footer line
        for k, it in enumerate(self.items[top:top + n]):
            _paint_row(self, d, it, cs.TOP + k * rh, top + k == self.sel, rh)
    else:
        dy, ks, strip = fresh
        self.scrolled = (dy, strip)
        for k in range(n):
            it = self.items[top + k]
            y, sel = cs.TOP + k * rh, top + k == self.sel
            if k in ks:
                _paint_row(self, d, it, y, sel, rh)
            else:                       # already on the image after the shift
                row = self.rowof(it)
                url, tw, _ = _geo(self, it, rh)
                d._hit(("rc", y, sel, row, tw, _ax(self, it, rh)), (0, y, cs.W + 1, y + rh))
                _thumb_hit(self, d, it, y, rh, tw, url)
    prevs = getattr(self, "_prevs", None)
    if prevs is None:
        prevs = self._prevs = {}
    prevs[key] = (id(self.items), top, self.sel, rh,
                  getattr(self.app, "serials", {}).get(key, 0))
    thumbs = getattr(self.app, "thumbs", None)     # the visible rows and the ones below them
    av = getattr(self.app, "av", None)
    sz = _avh(rh)
    for it in self.items[top:top + n + 1 + AHEAD]:
        if not isinstance(it, dict):
            continue
        url, tw, _ = _geo(self, it, rh)
        if tw and thumbs is not None:
            thumbs.want(url, tw * 2, _thumb_h(rh) * 2)   # the dither halves it again
        uid = str(it.get("authorId") or "")
        if uid and av is not None:
            av.prefetch(uid, sz)               # url + picture + dither, off the draw
    if self.sel >= len(self.items) - 4 and self.cursor and not self.err:
        self.load(True)


# ------------------------------------------------------------------ Entry

def _text_tile(r):
    img = Image.new("RGB", (cs.W, r[1]), cs.BG)
    _paint_text(cs.FastDraw(img), r)
    return img


def _text_mask(r):
    msk = Image.new("L", (cs.W, r[1]), 0)
    _paint_text(cs.FastDraw(Image.new("RGB", (cs.W, r[1]), cs.BG), mask=msk), r)
    return msk


def _paint_text(td, r):
    t, x, fnt = r[3], 5, cs.FB if r[5] else cs.F
    if t.startswith("\u266a"):               # the music note: a chip in its own colour
        nw = int(cs.F.getlength("\u266a"))
        td.rectangle((x, 0, x + nw - 1, r[1] - 1), fill=cs.NOTE_FG)
        td.text((x, 0), "\u266a", font=fnt, fill=cs.BG)
        x += nw
        t = t[1:]
    td.text((x, 0), t, font=fnt, fill=r[4])


def _sel_tile(tile, mask):
    """A row of the marked block: the tile with its background in the highlight colour."""
    img = tile[0].copy()
    if not display.recolor(img, (0, 0, img.width, img.height), cs.BG, cs.SEL):
        img = Image.new("RGB", tile[0].size, cs.SEL)     # no native helper: through the mask
        img.paste(tile[0], (0, 0), _mask_of(tile, mask))
    return img


def _head_tile(r):
    img = Image.new("RGB", (cs.W, r[1]), cs.BG)
    _paint_head(cs.FastDraw(img), r)
    return img


def _head_mask(r):
    msk = Image.new("L", (cs.W, r[1]), 0)
    _paint_head(cs.FastDraw(Image.new("RGB", (cs.W, r[1]), cs.BG), mask=msk), r)
    return msk


def _evh():
    """The avatar in an entry header: a little bigger than a feed row's."""
    return max(cs.LH, min(3 * cs.LH, _avh(row_h()) + cs.LH // 2))


def _avw():
    """The column reserved left of an entry header for the author's picture."""
    return _evh() + 6 if cs.avatars_on() else 0


def _paint_head(td, r):
    aw = (r[1] - 2 + 6) if r[1] > cs.LH else 0       # a grown header leaves room for the picture
    td.text((5 + aw, (r[1] - cs.LH) // 2), r[3][:cs.COLS - (aw // max(1, int(cs.F.getlength("M"))))],
            font=cs.FB, fill=cs.CODE)


def _head_avatar(self, d, uid, y, rh):
    """The author's picture left of the header (a miss starts the fetch)."""
    if rh <= cs.LH or not uid:
        return
    av = getattr(self.app, "av", None)
    if av is None:
        return
    sz = rh - 2
    im = av.get(uid, sz)
    box = (5, y, 5 + sz, y + sz)
    if im is not None:
        d._image.paste(im, (box[0], box[1]))
        d.touch(box, ("av", uid, id(im)))
        self.app.solid.append(box)
    else:
        d.touch(box, ("av", uid, "wait"))


def entry_draw(self, d):
    if self.e is None:
        self.app.center(d, self.err or "loading...", cs.BAD if self.err else cs.DIM)
        return
    self.layout()
    kk = cs.look()
    if kk not in self.ys:                     # a rebuilt layout: take the place from another
        src = None
        for k2, got in self.layouts.items():
            if k2 != kk and (src is None or got[4] < src[1][4]):
                src = (k2, got)               # the smallest page is the panel: the key screen
        if src is not None:
            self.ys[kk] = self._same_place(self.ys.get(src[0], self.scroll), src[1], self.layouts[kk])
    self.scroll = self.ys.get(kk, self.scroll)   # this screen's own place
    page = self._page()
    end = cs.TOP + page
    scroll, _, _ = self._view()
    if getattr(self, "goto_end", False):      # a just-sent reply: show the end of the thread
        self.goto_end = False
        self.mark = max(0, len(self.starts) - 1)
        for k2, got in self.layouts.items():  # each screen to its own end
            self.ys[k2] = max(0, got[2] - got[4])
        self.scroll = scroll = self.ys.get(cs.look(), max(0, self.total - self._page()))
    self.load_visible(scroll)
    # display only: the shared scroll is never clamped back by this screen's layout
    blk = 0
    for r in self.rows:
        while blk + 1 < len(self.starts) and self.starts[blk + 1] <= r[0]:
            blk += 1
        on = blk == self.mark                    # this row belongs to the marked post/reply
        y = cs.TOP + r[0] - scroll
        if y + r[1] <= cs.TOP:                    # fully above the view: a partial row still draws
            continue
        if y >= end:
            break
        if r[1] <= page and y + r[1] > end:      # a text row must fit whole
            break
        fast = on and r[2] in "th" and display.can_recolor()   # a cached highlighted tile
        if on and not fast:                      # the whole block is highlighted, not just its header
            d.rectangle((0, y, cs.W - 1, y + r[1] - 1), fill=cs.SEL)
            d.rectangle((0, y, 2, y + r[1] - 1), fill=cs.CODE)
        if r[2] in "th":
            if r[2] == "t":
                key = ("t", r[1], r[3], r[4], bool(r[5]))
                build, mask = (lambda r=r: _text_tile(r)), (lambda r=r: _text_mask(r))
            else:
                key = ("h", r[1], r[3], _avw())      # the avatar column is part of the tile
                build, mask = (lambda r=r: _head_tile(r)), (lambda r=r: _head_mask(r))
            tile = _tile(self, key, build)
            if fast:                             # a plain paste of the recoloured copy, then the bar
                tile = _tile(self, key + ("sel",), lambda t=tile, m=mask: _sel_tile(t, m))
                _blit(d, tile, 0, y, ("rc", y) + key + (on,), mask)
                d.rectangle((0, y, 2, y + r[1] - 1), fill=cs.CODE)
            else:
                _blit(d, tile, 0, y, ("rc", y) + key + (on,), mask, over=on)
            if r[2] == "h":
                _head_avatar(self, d, r[5] if len(r) > 5 else "", y, r[1])
        elif r[2] == "i":
            self.app.img.paste(r[3], (5, y))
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


_plain_list = cs.List.draw
cs.List.draw = list_draw
cs.List.covers_body = True          # list_draw fills/paints the HDMI body itself
cs.User.covers_body = False         # the profile page draws only text
cs.Entry.draw = entry_draw


WARM_BELOW, WARM_ABOVE = 3, 1   # idle-built rows: a held key then mostly hits the cache


def list_prefetch(self):
    """Build one missing tile near the view while idle (the rows below first, then above)."""
    if _full() or not self.items or not self.loaded or self.busy or self.err:
        return False
    rh = row_h()
    n = max(1, (cs.BOT - cs.TOP) // rh)
    top = self.tops.get(cs.look(), self.top)
    got = (getattr(self, "_rc", None) or {}).get(_stamp())
    order = list(range(top + n, top + n + WARM_BELOW)) + \
        list(range(top - 1, top - 1 - WARM_ABOVE, -1))
    for i in order:
        if not 0 <= i < len(self.items):
            continue
        it = self.items[i]
        row = self.rowof(it)
        _, tw, song = _geo(self, it, rh)
        ax = _ax(self, it, rh)
        k = (row, tw, ax, rh, song)
        if got is None or k not in got[0]:    # not built yet: build it now, off the key path
            _tile(self, k, lambda: _list_tile(row, rh, tw, ax, song))
            return True
    return False


cs.List.prefetch = list_prefetch
