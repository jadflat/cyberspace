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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import resolver

REAL = resolver.CHILD

# The fake child: one JSON line in, one JSON line out, 0.15 s later (so poll() sees "busy").
FAKE = "\n".join([
    "import json, sys, time",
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
    "    time.sleep(0.15)",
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


def main():
    test_reply()
    test_stale()
    test_errors()
    test_dead()
    test_child()
    test_close()
    print("ok", PASSED)


if __name__ == "__main__":
    main()
