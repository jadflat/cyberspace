#!/usr/bin/env python3
"""PC tests for avatar.py: no network, a fake app and fake Firebase answers.

Run: python -B test_avatar.py"""
import hashlib
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image

import cache
import cs
import avatar

TOK = "test-token"
TMP = tempfile.mkdtemp(prefix="cz-avatar-")
cs.PICS = os.path.join(TMP, "pics")          # the saved caches stay out of the real home
P1 = "https://bunker.cyberspace.online/uploads/profile/u1/1-x.webp"
PFP = {"u1": True, "u2": True, "u9": True}
DOCS = {"u1": {"fields": {"profilePictureUrl": {"stringValue": P1}}},
        "u2": {"fields": {}}}
CALLS = []
PASSED = 0


def check(cond, what):
    global PASSED
    assert cond, what
    PASSED += 1


def is_index(url):
    return str(url).startswith(avatar.RTDB + "/pfp_users.json")


def fake_fetch(url, tok, timeout=15):
    CALLS.append(url)
    assert tok == TOK, "the token is passed through"
    if is_index(url):
        assert "auth=" in url, "RTDB gets the token in the query"
        return dict(PFP)
    for uid, doc in DOCS.items():
        if "/users/" + uid in url:
            assert "mask.fieldPaths=profilePictureUrl" in url, "the mask is asked for"
            return doc
    raise OSError("no answer")


class FakeApi:
    tok = TOK

    def picture(self, url, w, h):
        return Image.new("RGB", (w * 2, h), (128, 128, 128))   # wider: cover-crops


class FakeApp:
    def __init__(self, api=None):
        self.api = api or FakeApi()
        self.dirty = False

    def job(self, fn, done, low=False):
        r, err = None, None
        try:
            r = fn(self.api)
        except Exception as e:
            err = str(e)
        done(r, err)


class FakeResp:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_json():
    seen = {}
    real = avatar.urllib.request.urlopen

    def fake_urlopen(req, timeout=None, context=None):
        seen.update(url=req.full_url, auth=req.get_header("Authorization"),
                    ua=req.get_header("User-agent"), timeout=timeout, context=context)
        return FakeResp(b'{"a": 1}')
    avatar.urllib.request.urlopen = fake_urlopen
    try:
        j = avatar.fetch_json("https://example.invalid/x.json", TOK, timeout=7)
    finally:
        avatar.urllib.request.urlopen = real
    check(j == {"a": 1}, "fetch_json parses the body")
    check(seen["url"] == "https://example.invalid/x.json", "fetch_json GETs the url")
    check(seen["auth"] == "Bearer " + TOK, "fetch_json sends the bearer token")
    check(seen["ua"] == "cardputer-cyberspace/" + cs.VERSION, "fetch_json sends our user agent")
    check(seen["timeout"] == 7, "fetch_json passes the timeout")
    check(seen["context"] is not None, "fetch_json uses an ssl context")


def test_lookup():
    avatar.fetch_json = fake_fetch
    CALLS.clear()
    app = FakeApp()
    av = avatar.Avatars(app)
    check(av.url("u1") is None, "the first url() is a miss")
    check(av.url("u1") == P1, "the looked-up url is cached")
    check(sum(is_index(u) for u in CALLS) == 1, "the pfp index is fetched once")
    check(av.get("u1", 16) is None, "the first get() is a miss")
    av.get("u1", 16)                        # the 64 px source lands, then the dither
    im = av.get("u1", 16)
    check(im is not None and im.size == (16, 16) and im.mode == "RGB",
          "get() returns a 16x16 RGB avatar")
    check(app.dirty, "done() sets app.dirty")
    return av


def test_no_pfp(av):
    CALLS.clear()
    check(av.url("u2") is None, "a user with no picture url is None")
    check(av.urls["u2"][1] == "", "and is cached as empty")
    check(len(CALLS) == 1, "only the user document was asked (the index was cached)")
    CALLS.clear()
    av.url("u3")
    check(av.urls["u3"][1] == "", "a uid outside the index is empty")
    check(CALLS == [], "a uid outside the index is not asked in Firestore")


def test_ttl(av):
    CALLS.clear()
    av.urls["u1"] = (time.time() - avatar.TTL - 1, "https://stale.example/x")
    check(av.url("u1") == "https://stale.example/x", "a stale entry still answers")
    check(len(CALLS) == 1, "a stale entry is looked up again")
    check(av.urls["u1"][1] == P1, "and replaced by the fresh answer")
    CALLS.clear()
    av.pfp = (time.time() - avatar.TTL - 1, av.pfp[1])
    av.urls.pop("u2")
    av.url("u2")
    check(sum(is_index(u) for u in CALLS) == 1, "the pfp index expires too")


def test_failure(av):
    def down(url, tok, timeout=15):
        CALLS.append(url)
        raise OSError("offline")
    avatar.fetch_json = down
    try:
        CALLS.clear()
        av.url("u9")
        av.url("u9")
        check(len(CALLS) == 1, "a failure is not retried at once")
        check(("url", "u9") in av.fails, "the failure is remembered")
        check(av.busy == set(), "nothing is left in flight")
        av.fails[("url", "u9")] -= avatar.RETRY + 1
        av.url("u9")
        check(len(CALLS) == 2, "after the backoff it tries again")
    finally:
        avatar.fetch_json = fake_fetch

    class NoPic(FakeApi):
        tries = 0

        def picture(self, url, w, h):
            self.tries += 1
            raise OSError("picture down")
    api = NoPic()
    av2 = avatar.Avatars(FakeApp(api))
    P2 = "https://bunker.cyberspace.online/uploads/profile/u1/2-x.webp"
    av2.urls["u1"] = (time.time(), P2)          # never cached: the fetch itself is what fails
    check(av2.get("u1", 16) is None, "a picture miss is None")
    av2.get("u1", 16)
    check(api.tries == 1, "a picture failure is not retried at once")
    check(("src", P2) in av2.fails,
          "the picture failure is remembered under its url key")


def test_toggle(av):
    old = cs.PREF.get("avatars")
    cs.PREF["avatars"] = "off"
    try:
        CALLS.clear()
        check(av.get("u1", 32) is None, "avatars off: get() is None")
        av.url("u7")
        check(CALLS == [], "avatars off: nothing starts")
    finally:
        if old is None:
            cs.PREF.pop("avatars", None)
        else:
            cs.PREF["avatars"] = old


GOLDEN = "20250af90a54c931b46a2e831ffbf35e23a9dc84c1232e257c72960f92b1f241"


def test_dither():
    fg, bg = (255, 0, 0), (0, 0, 0)
    grey = Image.new("RGB", (8, 8), (128, 128, 128))
    out = avatar.dither(grey, px=8, fg=fg, bg=bg)
    check(out.size == (8, 8) and out.mode == "RGB", "dither gives an 8x8 RGB picture")
    cols = [c for _, c in out.getcolors(256)]
    allowed = {cs.mix(bg, fg, q / 3 * .25 + hi * .75) for q in range(4) for hi in (0, 1)}
    check(set(cols) <= allowed, "only fg/bg mixes appear")
    check(len(cols) == 2, "a solid grey gives exactly two shades")
    check(out.getpixel((0, 0)) == cs.mix(bg, fg, 2 / 3 * .25 + .75), "Bayer 0 is high")
    check(out.getpixel((1, 0)) == cs.mix(bg, fg, 2 / 3 * .25), "Bayer 32 is low")
    check(hashlib.sha256(out.tobytes()).hexdigest() == GOLDEN, "the golden bytes")
    check(avatar.dither(grey, px=8).tobytes() ==
          avatar.dither(grey, px=8, fg=cs.FG, bg=cs.BG).tobytes(),
          "fg/bg default to the theme")
    check(avatar.dither(Image.new("RGB", (100, 40), (90, 90, 90)), px=64).size == (64, 64),
          "a wide picture cover-crops to 64x64")


def test_clear(av):
    av.clear()
    check(av.urls == {} and av.imgs == {} and av.pfp is None
          and av.busy == set() and av.fails == {}, "clear() forgets everything")
    CALLS.clear()
    av.url("u1")
    check(av.urls["u1"][1] == P1, "a cleared avatar is looked up again")
    check(sum(is_index(u) for u in CALLS) == 1, "and so is the index")


class SlowApp(FakeApp):
    """Keeps each job: the test decides when the worker and its answer run."""

    def job(self, fn, done, low=False):
        self.pending = (fn, done)


def test_theme_key():
    """The theme is part of the picture key, and a queued job keeps its colours."""
    old = cs.PREF.get("theme")
    avatar.fetch_json = fake_fetch
    try:
        cs.set_theme("VT320")
        av = avatar.Avatars(FakeApp())
        av.urls["u1"] = (time.time(), P1)
        check(av.get("u1", 16) is None, "theme A: the first get is a miss")
        a = av.get("u1", 16)
        check(a is not None, "theme A: the picture landed")
        cs.set_theme("High contrast")
        b = av.get("u1", 16)              # the source is cached: only a local redither
        check(b is not None and b.tobytes() != a.tobytes(), "theme B gives its own colours")
        check(len([k for k in av.imgs if k[0] == P1]) == 2, "two themes, two images")
    finally:
        cs.set_theme(old or "VT320")


def test_prefetch():
    """A row's size lets the dither run as a job ahead of the draw; the draw only pastes."""
    avatar.fetch_json = fake_fetch
    av = avatar.Avatars(FakeApp())
    av.urls["u1"] = (time.time(), P1)
    check(av._src(P1) is not None, "prefetch: the 64 px source is here")
    n = len(av.imgs)
    av.prefetch("u1", 16)
    check(len(av.imgs) == n + 1 and av._img_key(P1, 16) in av.imgs,
          "prefetch(uid, size) dithers ahead of the draw")
    check(av.get("u1", 16) is not None, "and the draw then finds its picture")
    check(len(av.imgs) == n + 1, "without dithering a second time")


def test_caps():
    av = avatar.Avatars(FakeApp())
    av.URL_CAP, av.FAIL_CAP, av.IMG_MAX, av.IMG_CAP = 2, 2, 2, 1 << 20
    avatar.fetch_json = fake_fetch
    now = time.time()
    av.urls.update({"u1": (now - 30, P1), "u2": (now - 20, P1)})
    av.url("u3")                            # a third url lands
    check(len(av.urls) == 2, "the url cache is capped")
    check("u1" not in av.urls and "u3" in av.urls, "the oldest url is evicted")
    av.urls["u4"] = (time.time() - avatar.TTL - 1, P1)
    av._prune_urls()
    check("u4" not in av.urls, "an expired url is pruned")

    av.fails.update({"a": now - 30, "b": now - 20})

    def down(url, tok, timeout=15):
        raise OSError("offline")
    avatar.fetch_json = down
    try:
        av.url("u9")                        # a failure lands
    finally:
        avatar.fetch_json = fake_fetch
    check(len(av.fails) == 2, "the failure cache is capped")
    check("a" not in av.fails and ("url", "u9") in av.fails, "the oldest failure is evicted")
    av.fails["old"] = time.time() - avatar.RETRY - 1
    av._prune_fails()
    check("old" not in av.fails, "an expired failure is pruned")

    av.imgs.clear()
    av.ibytes = 0
    for i in range(3):
        av._put_img(("k", i), Image.new("RGB", (4, 4), (i, i, i)))
    check(len(av.imgs) == 2 and ("k", 0) not in av.imgs, "the image cache evicts the oldest")
    check(av.ibytes == 2 * 4 * 4 * 3, "the byte count follows the evictions")


def test_clear_inflight():
    avatar.fetch_json = fake_fetch
    app = SlowApp()
    av = avatar.Avatars(app)
    av.url("u1")                            # queued, not run
    fn, done = app.pending
    av.clear()                              # the Clear button
    r = fn(app.api)                         # the worker finishes after the Clear
    done(r, None)                           # and its answer comes back
    check(av.urls == {} and av.pfp is None and av.fails == {} and av.busy == set(),
          "a Clear during an in-flight lookup is not undone")


def test_picstore():
    d = tempfile.mkdtemp(prefix="czpic-")
    try:
        st = cache.PicStore(d, cap=1 << 20)
        k = st.key("https://example.invalid/p.png", 8)
        check(st.get(k) is None, "PicStore: a missing picture is a miss")
        st.put(k, Image.new("RGB", (8, 8), (10, 20, 30)))
        out = st.get(k)
        check(out is not None and out.size == (8, 8) and out.mode == "RGB",
              "PicStore: put/get round-trips")
        check(out.getpixel((0, 0)) == (10, 20, 30), "PicStore: the pixels survive")
        check(st.size() > 0, "PicStore: size() sees the file")
        p = os.path.join(d, k)
        with open(p, "wb") as f:
            f.write(b"not a png")
        check(st.get(k) is None and not os.path.exists(p),
              "PicStore: a broken file is a miss and is removed")
        blocked = os.path.join(d, "blocked")
        with open(blocked, "w") as f:
            f.write("x")
        st2 = cache.PicStore(blocked)
        st2.put(st2.key("u", 8), Image.new("RGB", (8, 8)))
        check(True, "PicStore: a makedirs failure is a silent no-op")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_persist():
    """The url map and the pfp index are written and read back on the next launch."""
    d = tempfile.mkdtemp(prefix="czav-")
    old = cs.PICS
    cs.PICS = os.path.join(d, "pics")
    avatar.fetch_json = fake_fetch
    try:
        av = avatar.Avatars(FakeApp())
        check(av.url("u1") is None, "persist: the first lookup is a miss")
        av2 = avatar.Avatars(FakeApp())       # a new launch reads the saved file
        check(av2.urls.get("u1", ("", ""))[1] == P1, "persist: the url survives a restart")
        check(av2.pfp is not None and "u1" in av2.pfp[1], "persist: the pfp index survives too")
        av.disk.put(av.disk.key(P1, avatar.SIZE), Image.new("RGB", (avatar.SIZE, avatar.SIZE), (7, 8, 9)))
        CALLS.clear()
        av3 = avatar.Avatars(FakeApp())
        check(av3._src(P1) is not None and not CALLS, "persist: the picture survives a restart")
    finally:
        cs.PICS = old
        shutil.rmtree(d, ignore_errors=True)


def main():
    test_fetch_json()
    av = test_lookup()
    test_no_pfp(av)
    test_ttl(av)
    test_failure(av)
    test_toggle(av)
    test_clear(av)
    test_dither()
    test_theme_key()
    test_prefetch()
    test_caps()
    test_clear_inflight()
    test_picstore()
    test_persist()
    shutil.rmtree(TMP, ignore_errors=True)
    print("ok", PASSED)


if __name__ == "__main__":
    main()
