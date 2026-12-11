"""Profile pictures beside author names, drawn as the website draws them.

The url of a user's picture lives in Firestore (users/<uid>.profilePictureUrl);
RTDB's pfp_users is a cheap uid -> true index of who has one. Both are read
with the app's existing Firebase token, cached here, and the picture is dithered
to the theme's two colours in the website's 64 px look. Read-only: nothing in
this module writes to Firebase, and the token or a Firestore url is never logged.

Wiring: Avatars(app) needs app.job(fn, done), app.dirty and app.api
(.tok, .picture(url, w, h))."""
from collections import OrderedDict
import json
import os
import ssl
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from PIL import Image, ImageChops

import cache
import cs

RTDB = "https://cyberspace-cyberspace-default-rtdb.europe-west1.firebasedatabase.app"
FS = "https://firestore.googleapis.com/v1/projects/cyberspace-cyberspace/databases/(default)/documents"
TTL = 600          # seconds a looked-up url / the pfp index stays fresh
KEEP = 7 * 86400   # a saved url is still shown this long (it refreshes in the background)
RETRY = 60         # seconds a failed key waits before it is tried again
SIZE = 64          # the website renders 64 px


def fetch_json(url, tok, timeout=15):
    """A GET with the Firebase token as a bearer, the JSON body back.

    The url is never shown: a Firestore url names the user. Raises like urlopen."""
    req = urllib.request.Request(str(url), headers={
        "Authorization": "Bearer " + str(tok or ""),
        "User-Agent": "cardputer-cyberspace/" + cs.VERSION})
    with urllib.request.urlopen(req, timeout=timeout,
                                context=ssl.create_default_context()) as r:
        body = r.read()
    return json.loads(body.decode("utf-8") or "null")


def pfp_uids(tok):
    """The uids the pfp_users index says have a picture; None when it can't be read."""
    try:                                  # RTDB wants the token in the query, not a Bearer
        d = fetch_json(RTDB + "/pfp_users.json?auth=" + quote(str(tok or ""), safe=""), tok)
    except Exception:
        return None
    return set(d) if isinstance(d, dict) else None


def lookup_url(uid, tok, pfp=None):
    """The user's profile picture url, "" when there is none.

    pfp: the uid set from pfp_uids - a uid outside it is not asked in Firestore.
    A missing user document is "", not an error; a network refusal raises."""
    if pfp is not None and uid not in pfp:
        return ""
    url = FS + "/users/" + quote(str(uid), safe="") + "?mask.fieldPaths=profilePictureUrl"
    try:
        d = fetch_json(url, tok)
    except urllib.error.HTTPError as e:
        if getattr(e, "code", 0) == 404:      # no such user document: no picture
            return ""
        raise
    f = d.get("fields") if isinstance(d, dict) else None
    v = f.get("profilePictureUrl") if isinstance(f, dict) else None
    s = v.get("stringValue") if isinstance(v, dict) else None
    return s if isinstance(s, str) else ""


BAYER8 = (                                   # the 8x8 ordered-dither matrix, 0..63
     0, 32,  8, 40,  2, 34, 10, 42,
    48, 16, 56, 24, 50, 18, 58, 26,
    12, 44,  4, 36, 14, 46,  6, 38,
    60, 28, 52, 20, 62, 30, 54, 22,
     3, 35, 11, 43,  1, 33,  9, 41,
    51, 19, 59, 27, 49, 17, 57, 25,
    15, 47,  7, 39, 13, 45,  5, 37,
    63, 31, 55, 23, 61, 29, 53, 21)
AMOUNT = .75       # ditherAmount
LEVELS = 3         # bitDepth 2: four levels, 0..3
_THRESH = {}       # px -> the threshold image, kept


def _square(im, px):
    """Cover-crop to a square, then px x px in luminance."""
    w, h = im.size
    s = min(w, h)
    x, y = (w - s) // 2, (h - s) // 2
    im = im.crop((x, y, x + s, y + s)).convert("L")
    return im if im.size == (px, px) else im.resize((px, px), Image.LANCZOS)


def _threshold(px):
    """The px x px Bayer threshold image (0..255), tiled from 8x8 and kept."""
    t = _THRESH.get(px)
    if t is None:
        tile = Image.new("L", (8, 8))
        tile.putdata([int(round((0.5 + (v / 63 - 0.5) * AMOUNT) * 255)) for v in BAYER8])
        t = Image.new("L", (px, px))
        for y in range(0, px, 8):
            for x in range(0, px, 8):
                t.paste(tile, (x, y))
        _THRESH[px] = t
    return t


def dither(im, px=SIZE, fg=None, bg=None):
    """A picture in the website's look: cover-cropped, 2-bit quantized, 8x8 Bayer
    dithered by AMOUNT and mixed between bg and fg (the theme's pair by default)."""
    fg = cs.FG if fg is None else fg
    bg = cs.BG if bg is None else bg
    g = _square(im, px)
    q = g.point(lambda v: (v * LEVELS + 127) // 255)        # nearest of 0..3
    # lum >= threshold: subtract with offset 1 keeps equality (plain subtract loses it)
    hi = ImageChops.subtract(g, _threshold(px), offset=1).point(lambda v: 4 if v else 0)
    idx = ImageChops.add(q, hi)                              # 0..7 = level + 4*high
    pal = [0] * 768
    for i in range(8):
        c = cs.mix(bg, fg, (i % 4) / LEVELS * (1 - AMOUNT) + (i // 4) * AMOUNT)
        pal[i * 3:i * 3 + 3] = c
    out = Image.frombytes("P", (px, px), idx.tobytes())
    out.putpalette(pal)
    return out.convert("RGB")


class Avatars:
    """The url and the dithered picture of each author, fetched on the app's worker.

    app.job(fn, done) runs fn(api) off the main thread and done(result, err) back
    on it; done sets app.dirty so the screen redraws. Entries live TTL seconds and
    a failure is not retried for RETRY, so a flaky network cannot be hammered.
    The caches are capped: urls and fails lose their expired then oldest entries,
    imgs is an LRU within IMG_CAP bytes / IMG_MAX entries (the newest is kept).
    """

    URL_CAP = 512         # uid -> url entries kept
    FAIL_CAP = 128        # failure marks kept
    SRC_MAX = 256        # 64 px avatar sources kept (one download per url)
    IMG_CAP = 4 << 20     # bytes of dithered pictures kept
    IMG_MAX = 256        # ...and at most this many
    MAX_JOBS = 3         # jobs in flight at once (the worker also serves the feed)

    def __init__(self, app):
        self.app = app
        self.urls = {}        # uid -> (when, url or "")
        self.srcs = OrderedDict()   # url -> the 64 px source, LRU
        self.imgs = OrderedDict()   # (url, size, theme) -> picture, LRU
        self.ibytes = 0       # bytes held by imgs
        self.pfp = None       # (when, uids) the has-a-pfp index
        self.busy = set()     # keys with a job in flight
        self.fails = {}       # key -> when it last failed
        self.gen = 0          # clear() drops answers from work started before it
        self.path = os.path.join(os.path.dirname(os.path.expanduser(str(cs.PICS))), "avatars.json")
        # the 64 px pictures themselves, kept between launches: a known author shows at once
        self.disk = cache.PicStore(os.path.join(os.path.dirname(self.path), "avatar-pics"),
                                   cap=16 << 20)
        self.disk.prune()
        self.saved = 0.0
        self._load()

    def _load(self):
        """The url map and the index saved last time (old ones still show, then refresh)."""
        try:
            with open(self.path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            return
        if not isinstance(d, dict):                 # a damaged file: start empty
            return
        now = time.time()
        for k, v in (d.get("urls") or {}).items() if isinstance(d.get("urls"), dict) else ():
            try:
                if isinstance(v, list) and len(v) == 2 and now - float(v[0]) < KEEP:
                    self.urls[str(k)] = (float(v[0]), str(v[1]))
            except (TypeError, ValueError):
                pass
        p = d.get("pfp")
        try:
            if isinstance(p, list) and len(p) == 2 and now - float(p[0]) < KEEP:
                self.pfp = (float(p[0]), set(map(str, p[1] or [])))
        except (TypeError, ValueError):
            pass

    def _save(self):
        """Write the caches for the next launch (atomic, 0600), at most every 5 s."""
        now = time.time()
        if now - self.saved < 5:
            return
        self.saved = now
        d = {"urls": {k: [v[0], v[1]] for k, v in self.urls.items() if now - v[0] < KEEP}}
        if self.pfp:
            d["pfp"] = [self.pfp[0], sorted(self.pfp[1])]
        try:
            cs.write_json(self.path, d, 0o600)
        except OSError:
            pass

    def _prune_urls(self):
        """Drop expired urls, then the oldest until URL_CAP remain (the newest stays)."""
        now = time.time()
        for k, (t, _) in list(self.urls.items()):
            if now - t >= TTL:
                del self.urls[k]
        while len(self.urls) > self.URL_CAP and len(self.urls) > 1:
            del self.urls[min(self.urls, key=lambda k: self.urls[k][0])]

    def _prune_fails(self):
        """Drop failures old enough to retry, then the oldest over FAIL_CAP."""
        now = time.time()
        for k, t in list(self.fails.items()):
            if now - t >= RETRY:
                del self.fails[k]
        while len(self.fails) > self.FAIL_CAP and len(self.fails) > 1:
            del self.fails[min(self.fails, key=self.fails.get)]

    def _put_img(self, key, im):
        """Keep one picture, LRU: evict the oldest while over the byte/entry budget."""
        old = self.imgs.pop(key, None)
        if old is not None:
            self.ibytes -= old.width * old.height * 3
        self.imgs[key] = im
        self.ibytes += im.width * im.height * 3
        while (self.ibytes > self.IMG_CAP or len(self.imgs) > self.IMG_MAX) and len(self.imgs) > 1:
            _, o = self.imgs.popitem(last=False)      # the oldest picture goes first
            self.ibytes -= o.width * o.height * 3

    @staticmethod
    def _img_key(url, size):
        """A picture is per url, size and theme: a theme switch redithers it."""
        return (url, size, cs.PREF.get("theme", ""))

    def _job(self, key, fn, done):
        """Start fn(api) once for key, unless it is in flight or just failed."""
        now = time.time()
        if key in self.busy or now - self.fails.get(key, 0) < RETRY:
            return False
        if len(self.busy) >= self.MAX_JOBS:
            return False                 # the worker also serves the feed: never flood it
        self.busy.add(key)
        gen = self.gen

        def finish(r, err):
            if gen != self.gen:              # cleared meanwhile: the answer is old
                return
            self.busy.discard(key)
            if err:
                self.fails[key] = time.time()
                self._prune_fails()
            else:
                done(r)
            self.app.dirty = True
        self.app.job(fn, finish, low=True)   # pictures never delay a page load
        return True

    def _pfp_lookup(self, tok):
        """On the worker: the pfp index to use and what to record for it.

        Never writes the shared index or failures: done() (main thread, after the
        generation check) records them, so a Clear cannot be undone by a lookup."""
        now = time.time()
        if self.pfp and now - self.pfp[0] < TTL:
            return self.pfp[1], None
        if now - self.fails.get("pfp", 0) < RETRY:
            return (self.pfp[1] if self.pfp else None), None
        try:
            s = pfp_uids(tok)
        except Exception:
            s = None
        if s is None:
            return (self.pfp[1] if self.pfp else None), ("fail", now)
        return s, ("ok", now, s)

    def url(self, uid):
        """The picture url, or None; a miss starts a lookup in the background."""
        hit = self.urls.get(uid)
        if hit is None or time.time() - hit[0] >= TTL:
            self._want(uid)
        return (hit[1] or None) if hit else None

    def _want(self, uid):
        if not cs.avatars_on():
            return
        tok = self.app.api.tok           # the token this row was asked with (a refresh may follow)

        def work(api):
            pfp, note = self._pfp_lookup(tok)
            return lookup_url(uid, tok, pfp), note

        def done(r):
            url, note = r
            if note is not None:          # the index answer is recorded here, on the main
                if note[0] == "ok":       # thread, after _job's generation check
                    self.pfp = (note[1], note[2])
                else:
                    self.fails["pfp"] = note[1]
                    self._prune_fails()
            self.urls[uid] = (time.time(), url or "")
            self._prune_urls()
            self._save()                 # next launch shows them without asking again
        self._job(("url", uid), work, done)

    def get(self, uid, size):
        """The dithered avatar, or None; a miss starts the fetch in the background."""
        if not cs.avatars_on():
            return None
        u = self.url(uid)
        if not u:
            return None
        k = self._img_key(u, size)
        im = self.imgs.get(k)
        if im is not None:
            self.imgs.move_to_end(k)      # a shown picture is the last to be evicted
            return im
        src = self._src(u)                # one download per url, then local dithers
        if src is None:
            return None
        im = dither(src, size, cs.FG, cs.BG)
        self._put_img(k, im)
        return im

    def _src(self, url):
        """The 64 px source of one url, or None (a miss starts the one fetch)."""
        im = self.srcs.get(url)
        if im is not None:
            self.srcs.move_to_end(url)
            return im
        im = self.disk.get(self.disk.key(url, SIZE))   # kept from the last launch
        if im is not None:
            self.srcs[url] = im
            while len(self.srcs) > self.SRC_MAX:
                self.srcs.popitem(last=False)
            return im
        self._want_src(url)
        return None

    def _want_src(self, url):
        def work(api):
            return api.picture(url, SIZE, SIZE)

        def done(r):
            self.srcs[url] = r
            self.disk.put(self.disk.key(url, SIZE), r)
            while len(self.srcs) > self.SRC_MAX:
                self.srcs.popitem(last=False)
        self._job(("src", url), work, done)

    def prefetch(self, uid, size=0):
        """Starts a row's lookups without drawing it: the url, the 64 px picture and, when
        the row's size is known, its dithered copy - so the draw only pastes it.

        The dither is a picture job (never the UI thread): a row scrolling into view then
        costs one paste, not a redither.  The job caps in _job keep the visible rows
        (asked first) in front, and a failed key waits RETRY before it is asked again."""
        if not cs.avatars_on():
            return
        u = self.url(uid)
        if not u:
            return
        if self._src(u) is None:
            return                   # the download is on its way: the next prefetch dithers
        if size:
            self._want_img(u, size)

    def _want_img(self, url, size):
        """Dither a source already in memory off the UI thread (the draw would pay it)."""
        k = self._img_key(url, size)
        if k in self.imgs:
            return
        fg, bg = cs.FG, cs.BG        # the theme now: never a torn pair from a later switch

        def work(api):
            src = self.srcs.get(url)
            return dither(src, size, fg, bg) if src is not None else None

        def done(im):
            if im is None:
                self.fails[("dither",) + k] = time.time()      # do not ask again and again
                self._prune_fails()
            else:
                self._put_img(k, im)
        self._job(("dither",) + k, work, done)

    def clear(self):
        """Forget everything: urls, pictures, the index and any failure."""
        self.gen += 1
        self.urls.clear()
        self.srcs.clear()
        self.imgs.clear()
        self.ibytes = 0
        self.pfp = None
        self.busy.clear()
        self.fails.clear()
        self.disk.clear()
        try:
            os.remove(self.path)          # nothing of the last account survives a logout
        except OSError:
            pass
        self.saved = 0.0
