#!/usr/bin/env python3
"""PC tests for media.py: the saved songs and videos on a scratch disk.

Run: python -B test_media.py"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import media

TMP = tempfile.mkdtemp(prefix="czmedia-")
MEDIA_DIR = os.path.join(TMP, "media")          # the saved media stay out of the real home
media.MEDIA = MEDIA_DIR
TOTAL_CAP = media.TOTAL_CAP
PASSED = 0


def check(cond, what):
    global PASSED
    assert cond, what
    PASSED += 1


def fresh():
    """A scratch media folder per test."""
    d = os.path.join(TMP, "media")
    shutil.rmtree(d, ignore_errors=True)
    media.MEDIA = d
    return d


def test_path():
    check(media.path("../x") == "x", "path() strips the directory part")
    check(media.path("a/b.mp4") == "b.mp4", "path() keeps only the file name")
    check(media.path("song.mp3") == "song.mp3", "path() keeps a short name and its extension")
    for bad in ("", ".", ".."):
        try:
            media.path(bad)
            check(False, "path() rejects %r" % bad)
        except ValueError:
            check(True, "path() rejects %r" % bad)


def test_caps():
    d = fresh()
    media.TOTAL_CAP = 1 << 20
    try:
        check(media.room(1 << 20), "room() fits a file under the folder cap")
        media.add("a.mp3", b"a" * (1 << 20))
        check(not media.room(1), "room() is 0 once the folder is full")
        try:
            media.add("b.mp3", b"b" * (1 << 20))
            check(False, "a file over TOTAL_CAP is refused")
        except ValueError:
            check(True, "a file over TOTAL_CAP is refused")
    finally:
        media.TOTAL_CAP = TOTAL_CAP
    try:
        media.add("huge.mp4", b"h" * (301 << 20))      # one file over FILE_CAP
        check(False, "a file over FILE_CAP is refused")
    except ValueError:
        check(True, "a file over FILE_CAP is refused")
    check(not os.path.exists(os.path.join(d, "huge.mp4.part")), "a refused add leaves no .part")


def test_roundtrip():
    d = fresh()
    src = os.path.join(TMP, "song.mp3")
    with open(src, "wb") as f:
        f.write(b"abc")
    p = media.add_file("songs/song.mp3", src)
    check(p == os.path.join(d, "song.mp3"), "add_file saves under the safe name")
    check(media.total() == 3, "total() is the bytes saved")
    check(media.items() == [("song.mp3", 3)], "items() lists the saved file")
    check(media.remove("song.mp3"), "remove() deletes the saved file")
    check(not media.remove("song.mp3"), "remove() of a missing file is False")


def test_fetch():
    d = fresh()

    def fake_run(argv, stdout):
        check(argv[0] == "yt-dlp" and argv[1] == "-q", "a youtube fetch runs yt-dlp quietly")
        check(argv[2] == "-f", "the yt-dlp run picks a format")
        check(argv[5] == "-", "yt-dlp writes the file to stdout")
        check(argv[6] == "https://youtu.be/x1", "the yt-dlp run gets the url")
        return b"yt-bytes"

    p = media.fetch("https://youtu.be/x1", "song.mp4", run=fake_run)
    check(p == os.path.join(d, "song.mp4"), "fetch() saves the downloaded bytes")
    check(media.total() == len(b"yt-bytes"), "fetch() saved the downloaded bytes")


def test_fetch_fail():
    d = fresh()

    def bad_run(argv, stdout):
        raise OSError("no network")

    try:
        media.fetch("https://youtu.be/x1", "song.mp4", run=bad_run)
        check(False, "a failed fetch raises")
    except OSError:
        check(True, "a failed fetch raises")
    check(not os.path.exists(os.path.join(d, "song.mp4")), "a failed fetch leaves nothing behind")
    check(not os.path.exists(os.path.join(d, "song.mp4.part")), "a failed fetch leaves no .part")


def main():
    test_path()
    test_caps()
    test_roundtrip()
    test_fetch()
    test_fetch_fail()
    shutil.rmtree(TMP, ignore_errors=True)
    print("ok", PASSED)


if __name__ == "__main__":
    main()
