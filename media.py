"""Saved media on the device: the songs and videos the user kept.

One directory, ~/.local/share/cyberspace/media, one file per saved song or video. A file
is written atomically (tmp + os.replace), 0600, and never over the caps: one file under
FILE_CAP, everything under TOTAL_CAP. A fetch checks room() before writing and saves
through add(), so a refused download leaves nothing behind.

Wiring: fetch(url, name, run, progress) - `run` is the downloader as a callable
(argv, stdout) -> bytes, the default a subprocess wrapper, so the network is never
touched when a caller passes its own."""
import os
import subprocess
import threading
import urllib.request
from urllib.parse import urlsplit

MEDIA = os.path.expanduser("~/.local/share/cyberspace/media")
FILE_CAP = 300 << 20                        # one song or video: 300 MB
TOTAL_CAP = 2 << 30                        # all the saved media together: 2 GB
YT_FMT = "bv[vcodec^=avc1][height<=720]+ba/b[height<=720]/b"   # H.264 only: AV1 freezes here
LOCK = threading.RLock()                   # the one lock: every disk touch takes it


def path(name):
    """The safe file name inside MEDIA: directories stripped, not empty or dot-only."""
    n = os.path.basename(str(name or "")).strip()
    if n in ("", ".", ".."):
        raise ValueError("not a safe media file name")
    base, ext = os.path.splitext(n)
    if len(base) > 32:                      # short names: an artist is not a file name
        base = base[:32]
    return base + ext


def items():
    """The saved media [(name, size)], newest first; [] when the folder is missing."""
    with LOCK:
        try:
            names = os.listdir(MEDIA)
        except OSError:
            return []
        found = []
        for n in names:
            if n.endswith(".part"):
                continue
            p = os.path.join(MEDIA, n)
            if not os.path.isfile(p):
                continue
            try:
                st = os.stat(p)
            except OSError:
                continue
            found.append((st.st_mtime, n, st.st_size))
        found.sort(key=lambda t: t[0], reverse=True)   # newest first
        return [(n, s) for _, n, s in found]


def total():
    """The bytes saved under MEDIA."""
    return sum(s for _, s in items())


def room(size):
    """Whether `size` more bytes fit: under the one-file cap and the folder cap."""
    n = int(size or 0)
    return n <= FILE_CAP and total() + n <= TOTAL_CAP


def add(name, data):
    """Save one media file (its bytes); atomic, 0600, under the caps. The final path."""
    p = os.path.join(MEDIA, path(name))
    if len(data) > FILE_CAP or total() + len(data) > TOTAL_CAP:
        raise ValueError("media is full")
    tmp = p + ".part"
    with LOCK:
        try:
            os.makedirs(MEDIA, mode=0o700, exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o600)
            os.replace(tmp, p)              # atomic: a reader sees the old file or the new one
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    return p


def add_file(name, src):
    """Save the file at `src` under `name`; the bytes, through add(). The final path."""
    with open(src, "rb") as f:
        return add(name, f.read())


def remove(name):
    """Delete one saved file; False when it is not there."""
    p = os.path.join(MEDIA, path(name))
    with LOCK:
        try:
            os.remove(p)
            return True
        except OSError:
            return False


def _is_youtube(url):
    """A YouTube (or youtu.be) link: yt-dlp can give its stream."""
    h = (urlsplit(str(url)).hostname or "").lower()
    return h.endswith(("youtube.com", "youtu.be", "youtube-nocookie.com"))


def _run(argv, stdout=None):
    """The default fetcher: one subprocess, its stdout is the bytes."""
    r = subprocess.run(list(argv), capture_output=True, check=False, timeout=600)
    if r.returncode != 0:
        raise OSError("media download failed")
    return r.stdout or b""


def _dl(url, progress=None):
    """A plain https file: one GET, the body as bytes. progress(got, total) while it arrives."""
    if urlsplit(str(url)).scheme.lower() not in ("http", "https"):
        raise ValueError("not a web link")         # a post's link must not read local files
    req = urllib.request.Request(str(url), headers={"User-Agent": "cardputer-cyberspace/0.8.1"})
    with urllib.request.urlopen(req, timeout=60) as r:
        try:
            total_len = int(r.headers.get("Content-Length") or 0)
        except ValueError:
            total_len = 0
        if total_len > FILE_CAP:
            raise ValueError("media is full")
        got, buf = 0, []
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            got += len(chunk)
            if got > FILE_CAP:                     # never hold more than one file's cap in memory
                raise ValueError("media is full")
            if progress:
                progress(got, total_len)
            buf.append(chunk)
        return b"".join(buf)


def fetch(url, name, run=None, progress=None):
    """Download one song or video and save it; the final path.

    url: a YouTube link (yt-dlp: an H.264 video cap, else best audio) or a plain https file.
    run: the downloader as (argv, stdout) -> bytes, the default a subprocess wrapper - a
    caller passes its own to keep the network out of it."""
    url = str(url)
    if run is None:
        run = _run
    if _is_youtube(url):
        data = run(["yt-dlp", "-q", "-f", YT_FMT, "-o", "-", url], None)
    else:
        data = _dl(url, progress)
    if not room(len(data)):
        raise ValueError("media is full")
    return add(name, data)
