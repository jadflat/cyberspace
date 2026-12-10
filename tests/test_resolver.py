#!/usr/bin/env python3
"""PC tests for resolver.py: the long-lived yt-dlp child, without yt-dlp or the network.

The real child program is swapped for a tiny fake one that speaks the same JSON lines, so
what is tested is the plumbing: ids, stale replies, a dead child, the restart, close().

Run: python -B test_resolver.py"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import resolver

REAL = resolver.CHILD

# The fake child: one JSON line in, one JSON line out, 0.15 s later (so poll() sees "busy").
# Every request it receives is appended to $CZRES_LOG when that is set, so a test can count
# the child's round-trips.
FAKE = "\n".join([
    "import json, os, sys, time",
    "for raw in sys.stdin:",
    "    raw = raw.strip()",
    "    if not raw:",
    "        continue",
    "    try:",
    "        msg = json.loads(raw)",
    "    except ValueError:",
    "        continue",
    "    rid = msg.get('id')",
    "    url = msg.get('url') or ''",
    "    fmt = msg.get('fmt') or ''",
    "    try:",
    "        with open(os.environ['CZRES_LOG'], 'a') as f:",
    "            f.write(url + '\\n')",
    "    except (KeyError, OSError):",
    "        pass",
    "    time.sleep(0.6 if url == 'slow' else 0.15)",
    "    if url == 'die':",
    "        break",
    "    if url == 'junk':",
    "        print('not json at all', flush=True)",
    "        continue",
    "    if url == 'boom':",
    "        print(json.dumps({'id': rid, 'err': 'boom'}), flush=True)",
    "        continue",
    "    print(json.dumps({'id': rid, 'v': 'v:' + url, 'a': 'a:' + fmt}), flush=True)",
    "",
])
resolver.CHILD = FAKE
PASSED = 0

# A stand-in yt_dlp for the real child program: it checks the options and the format it was
# given, prints to stdout (the child must keep that off the protocol pipe) and fails noisily.
STUB = "\n".join([
    "class YoutubeDL:",
    "    def __init__(self, opts):",
    "        self.opts = opts",
    "    def __enter__(self):",
    "        return self",
    "    def __exit__(self, *a):",
    "        return False",
    "    def extract_info(self, url, download=False):",
    "        print('WARNING: noise on stdout')",
    "        if download is not False:",
    "            raise RuntimeError('bad download flag')",
    "        want = {'quiet': True, 'no_warnings': True, 'noplaylist': True,",
    "                'skip_download': True, 'format': 'want'}",
    "        for k, v in want.items():",
    "            if self.opts.get(k) != v:",
    "                raise RuntimeError('bad option ' + k)",
    "        if 'split' in url:",
    "            return {'requested_formats': [{'url': 'https://v'}, {'url': 'https://a'}]}",
    "        if 'single' in url:",
    "            return {'url': 'https://single'}",
    "        raise RuntimeError('no video found\\nmore detail')",
    "",
])


def check(cond, what):
    global PASSED
    assert cond, what
    PASSED += 1


def wait(r, timeout=15.0):
    """Poll until a reply comes back (the fake child answers in 0.15 s)."""
    end = time.time() + timeout
    while time.time() < end:
        rep = r.poll()
        if rep is not None:
            return rep
        time.sleep(0.02)
    return None


def test_reply():
    r = resolver.Resolver()
    try:
        check(r.poll() is None, "poll() before ask() is None")
        check(r.ask("one", "fmt1") is True, "ask() sends the first request")
        check(r.poll() is None, "poll() while the request runs is None")
        rep = wait(r)
        check(rep == {"v": "v:one", "a": "a:fmt1"}, "poll() returns the request's stream urls")
        check(r.ask("two", "fmt2") is True, "ask() sends on the same child")
        check(wait(r) == {"v": "v:two", "a": "a:fmt2"}, "the second reply is the second request's")
    finally:
        r.close()


def test_stale():
    r = resolver.Resolver()
    try:
        check(r.ask("one", "") is True, "ask() sends a request that will be cancelled")
        check(r.ask("two", "") is True, "ask() sends the next request over the running one")
        check(wait(r) == {"v": "v:two", "a": "a:"}, "the cancelled request's reply is discarded")
    finally:
        r.close()


def test_errors():
    r = resolver.Resolver()
    try:
        check(r.ask("boom", "") is True, "ask() sends the failure request")
        check(wait(r) == {"err": "boom"}, "a failed resolve is an err reply, not a death")
        check(r.ask("junk", "") is True, "ask() sends after an err reply")
        check(wait(r) == {"err": "bad reply"}, "an unreadable reply line is an err")
        check(r.ask("three", "") is True, "ask() still works after a bad reply")
        check(wait(r) == {"v": "v:three", "a": "a:"}, "the child kept going after both errors")
    finally:
        r.close()


def test_dead():
    r = resolver.Resolver()
    try:
        check(r.ask("die", "") is True, "ask() sends the request that ends the child")
        check(wait(r) == {"err": "resolver stopped"}, "a dead child is reported as an err")
        check(r.ask("again", "") is True, "ask() restarts a dead child")
        check(wait(r) == {"v": "v:again", "a": "a:"}, "the restarted child answers")
    finally:
        r.close()


def _asks(path):
    """The urls the fake child has seen so far, in order."""
    try:
        with open(path, encoding="utf-8") as f:
            return [x for x in f.read().splitlines() if x]
    except OSError:
        return []


def test_cache():
    """Two identical asks are one child round-trip; a failure is never remembered."""
    d = tempfile.mkdtemp(prefix="czcache-")
    log = os.path.join(d, "asks")
    os.environ["CZRES_LOG"] = log
    r = resolver.Resolver()
    try:
        check(r.ask("one", "f") is True, "the first ask is sent to the child")
        check(wait(r) == {"v": "v:one", "a": "a:f"}, "the first reply is the child's")
        t0 = time.time()
        check(r.ask("one", "f") is True, "the same ask is accepted again")
        check(r.poll() == {"v": "v:one", "a": "a:f"}, "the second ask answers at once")
        check(time.time() - t0 < 0.1, "a cached ask costs no round-trip")
        check(_asks(log) == ["one"], "the child saw one request for two identical asks")
        check(r.poll() is None, "a cached reply is returned once, not twice")
        check(r.ask("one", "f") is True, "the cache is not consumed by that answer")
        check(r.poll() == {"v": "v:one", "a": "a:f"}, "the cached reply is still there")
        check(r.ask("one", "g") is True, "a different format is a different request")
        check(wait(r) == {"v": "v:one", "a": "a:g"}, "a different format asks the child")
        check(_asks(log) == ["one", "one"], "the other format was a round-trip")
        check(r.ask("boom", "") is True, "a failing url is sent")
        check(wait(r) == {"err": "boom"}, "the failure comes back")
        check(r.ask("boom", "") is True, "the failing url is sent again")
        check(wait(r) == {"err": "boom"}, "a failure is not answered from the cache")
        check(_asks(log) == ["one", "one", "boom", "boom"], "the child saw both attempts")
        check(r.ask("one", "f") is True, "a good reply survives later errors")
        check(r.poll() == {"v": "v:one", "a": "a:f"}, "and it is still the cached urls")
    finally:
        r.close()
        os.environ.pop("CZRES_LOG", None)
        shutil.rmtree(d, ignore_errors=True)


def test_cache_scrollback():
    """A request abandoned by scrolling still lands in the cache: scrolling back is instant."""
    d = tempfile.mkdtemp(prefix="czscroll-")
    log = os.path.join(d, "asks")
    os.environ["CZRES_LOG"] = log
    r = resolver.Resolver()
    try:
        check(r.ask("a", "f") is True, "the first row is asked")
        check(r.ask("b", "f") is True, "scrolling on asks the next row over it")
        check(wait(r) == {"v": "v:b", "a": "a:f"}, "the row on screen gets its own reply")
        check(_asks(log) == ["a", "b"], "the child resolved both rows")
        check(r.ask("a", "f") is True, "scrolling back to the first row is accepted")
        check(r.poll() == {"v": "v:a", "a": "a:f"}, "and answered from the abandoned reply")
        check(_asks(log) == ["a", "b"], "scrolling back cost no round-trip")
        # the reply may not have arrived at the moment the ui asks again: ask() drains it
        check(r.ask("slow", "") is True, "a slow row is asked")
        check(r.ask("fast", "") is True, "the next row is asked over it")
        check(wait(r) == {"v": "v:fast", "a": "a:"}, "the row on screen answers first")
        time.sleep(0.8)                    # the abandoned reply is now waiting, unread
        check(r.ask("slow", "") is True, "scrolling back to the slow row is accepted")
        check(r.poll() == {"v": "v:slow", "a": "a:"}, "the waiting reply is read and cached")
        check(_asks(log) == ["a", "b", "slow", "fast"], "and that cost no round-trip")
    finally:
        r.close()
        os.environ.pop("CZRES_LOG", None)
        shutil.rmtree(d, ignore_errors=True)


def test_cache_expiry():
    """A reply older than the TTL is asked again, so a stale googlevideo url is never reused."""
    d = tempfile.mkdtemp(prefix="czexp-")
    log = os.path.join(d, "asks")
    os.environ["CZRES_LOG"] = log
    r = resolver.Resolver()
    r.TTL = 0.2
    try:
        check(r.ask("old", "") is True, "the first ask is sent")
        check(wait(r) == {"v": "v:old", "a": "a:"}, "the first reply arrives")
        check(r.ask("old", "") is True, "a fresh cached ask is accepted")
        check(r.poll() == {"v": "v:old", "a": "a:"}, "and answered from the cache")
        time.sleep(0.25)
        check(r.ask("old", "") is True, "the same ask after the TTL is accepted")
        check(r.poll() is None, "an expired reply is not reused")
        check(wait(r) == {"v": "v:old", "a": "a:"}, "the child answers it again")
        check(_asks(log) == ["old", "old"], "the TTL decided the second round-trip")
    finally:
        r.close()
        os.environ.pop("CZRES_LOG", None)
        shutil.rmtree(d, ignore_errors=True)


def test_busy_cached():
    """busy()/cached(): what the row prefetch uses to keep the resolver free for V."""
    r = resolver.Resolver()
    try:
        check(r.busy() is False, "no request is in flight at start")
        check(r.cached("one", "f") is False, "nothing is cached at start")
        check(r.urls("one") is None, "urls() is None before the reply")
        check(r.ask("one", "f") is True, "ask() sends")
        check(r.busy() is True, "busy() sees the request in flight")
        check(wait(r) == {"v": "v:one", "a": "a:f"}, "the reply arrives")
        check(r.busy() is False, "busy() is false once it is answered")
        check(r.cached("one", "f") is True, "the reply is cached for that (url, fmt)")
        check(r.cached("one", "g") is False, "not for another format")
        check(r.cached("two", "f") is False, "not for another url")
        check(r.ask("one", "f") is True, "a cached ask is accepted")
        check(r.busy() is False, "a cache hit leaves nothing in flight")
        check(r.urls("one") == {"v": "v:one", "a": "a:f"}, "urls() returns the cached pair")
        u = r.urls("one")
        u["v"] = "changed"
        check(r.urls("one") == {"v": "v:one", "a": "a:f"}, "urls() hands out a copy")
        check(r.urls("other") is None, "urls() is None for an unknown link")
    finally:
        r.close()


def test_child():
    """The real child program, against a stub yt_dlp (no yt-dlp, no network)."""
    d = tempfile.mkdtemp(prefix="czres-")
    with open(os.path.join(d, "yt_dlp.py"), "w", encoding="utf-8", newline="\n") as f:
        f.write(STUB)
    old = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = d + (os.pathsep + old if old else "")
    resolver.CHILD = REAL
    r = resolver.Resolver()
    try:
        check(r.ask("https://x/split", "want") is True, "the real child takes a split request")
        check(wait(r) == {"v": "https://v", "a": "https://a"},
              "requested_formats gives the video and the audio url")
        check(r.ask("https://x/single", "want") is True, "the real child takes a single url")
        check(wait(r) == {"v": "https://single", "a": ""},
              "a plain info url is the video with no audio")
        check(r.ask("https://x/none", "want") is True, "the real child takes a failing request")
        rep = wait(r)
        check(rep == {"err": "no video found"}, "a yt-dlp error is one short line")
        check(r.ask("https://x/split", "want") is True, "the real child kept going after the error")
        check(wait(r) == {"v": "https://v", "a": "https://a"},
              "noise on stdout never reached the protocol")
    finally:
        r.close()
        resolver.CHILD = FAKE
        if old is None:
            os.environ.pop("PYTHONPATH", None)
        else:
            os.environ["PYTHONPATH"] = old
        shutil.rmtree(d, ignore_errors=True)


def test_close():
    r = resolver.Resolver()
    r.close()
    check(True, "close() before start() is safe")
    r.close()
    check(True, "close() twice before start() is safe")
    try:
        check(r.ask("one", "") is True, "ask() starts after an early close()")
        check(wait(r) == {"v": "v:one", "a": "a:"}, "the child started after close() answers")
    finally:
        r.close()
    r.close()
    check(r.poll() is None, "poll() after close() is None")
    try:
        check(r.ask("two", "") is True, "ask() starts again after a real close()")
        check(wait(r) == {"v": "v:two", "a": "a:"}, "the restarted child answers after close()")
    finally:
        r.close()


def test_forget():
    r = resolver.Resolver()
    t = resolver.time.time() + 600
    r._cache[("u", "f1")] = (t, {"v": "1", "a": ""})
    r._cache[("u", "f2")] = (t, {"v": "2", "a": ""})
    r._cache[("w", "f1")] = (t, {"v": "3", "a": ""})
    r.forget("u")
    check(not r.cached("u", "f1") and not r.cached("u", "f2"), "forget() drops every format")
    check(r.cached("w", "f1"), "forget() keeps other urls")
    check(r.urls("u") is None, "a forgotten url has no streams")


def main():
    test_reply()
    test_stale()
    test_errors()
    test_dead()
    test_cache()
    test_cache_scrollback()
    test_cache_expiry()
    test_busy_cached()
    test_child()
    test_close()
    test_forget()
    print("ok", PASSED)


if __name__ == "__main__":
    main()
