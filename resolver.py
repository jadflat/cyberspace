"""The long-lived yt-dlp resolver: one import of yt-dlp, then one resolve per video.

yt-dlp takes 5-7 s just to import on the board (1043 modules), and the old way paid that
on every video. Here a small child python process imports yt-dlp once and then answers
requests over pipes, so later resolves cost only the network.

Wiring: ui.play_video keeps one Resolver for the app's life, calls ask(url, fmt) when the
user picks a video, polls it in the key loop (None while it works, then {"v", "a"}), and
close()s it at shutdown. A cancelled request keeps the child busy, and its reply is
discarded by id, so the next ask never receives the old answer.

Only one request is in flight at a time and poll() reads the child's stdout itself, so a
Resolver belongs to one thread (the ui loop)."""
import json
import os
import select
import subprocess
import sys

CHILD = '''\
import json
import os
import sys

try:
    import yt_dlp   # prewarm: paid once at child start
except Exception:
    pass


def _proto():
    """The pipe to the parent; fd 1 goes to /dev/null so nothing yt-dlp prints corrupts it."""
    try:
        w = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\\n", buffering=1)
        sink = os.open(os.devnull, os.O_WRONLY)
        os.dup2(sink, 1)
        os.close(sink)
        return w
    except OSError:
        return sys.stdout


def _short(e):
    """A one-line error the parent can put on the screen."""
    lines = str(e).strip().splitlines()
    return (lines[0][:160] if lines else "") or e.__class__.__name__


_BOT = ("sign in to confirm", "not a bot", "bot", "cookies")


def _is_bot(err):
    s = str(err).lower()
    return any(b in s for b in _BOT)


def _resolve(msg):
    """The stream urls for one request: (video, audio) or (single url, "")."""
    fmt = msg.get("fmt") or "bv*+ba/b"
    import yt_dlp                          # the expensive import: paid once, then cached
    url = msg.get("url") or ""
    clients = [None, ["tv_simply"]]
    last_err = None
    for ci, client in enumerate(clients):
        opts = {"quiet": True, "no_warnings": True, "noplaylist": True,
                "skip_download": True, "format": fmt,
                "socket_timeout": 8, "retries": 1}
        if client is not None:
            opts["extractor_args"] = {"youtube": {"player_client": client}}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False) or {}
            parts = info.get("requested_formats") or []
            if parts:
                v = parts[0].get("url") or ""
                a = (parts[1].get("url") or "") if len(parts) > 1 else ""
            else:
                v, a = info.get("url") or "", ""
            if v:
                return {"v": v, "a": a}
            last_err = "no url"
        except Exception as e:
            last_err = e
            if not _is_bot(e) or ci == len(clients) - 1:
                break
            continue
    if isinstance(last_err, Exception):
        raise last_err
    raise Exception(str(last_err))


def main():
    out = _proto()
    try:
        import yt_dlp                          # prewarm: the 5-7 s import runs while the app starts
    except Exception:
        pass                                   # _resolve imports it again and reports the error
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            continue
        rid = msg.get("id")
        try:
            rep = {"id": rid}
            rep.update(_resolve(msg))
        except Exception as e:             # one bad url must never end the child
            rep = {"id": rid, "err": _short(e)}
        out.write(json.dumps(rep) + "\\n")
        out.flush()                        # the parent waits on this line


main()
'''


class Resolver:
    """One yt-dlp child process, asked for stream urls one request at a time."""

    def __init__(self, python=None):
        self.python = python or sys.executable
        self._proc = None
        self._buf = b""
        self._id = 0                       # the last id handed out
        self._want = 0                     # the id being waited for; 0 = nothing
        self._eof_seen = False

    def start(self):
        """Spawn the child; True when it runs. Idempotent, and restarts a dead one."""
        if self._running():
            return True
        self._drop()
        try:
            self._proc = subprocess.Popen(
                [self.python, "-B", "-c", CHILD],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=0)
        except (OSError, ValueError):
            self._drop()
            return False
        self._buf = b""
        self._eof_seen = False
        try:
            os.set_blocking(self._proc.stdout.fileno(), False)
        except (OSError, ValueError, AttributeError):
            pass                           # a blocking read still works, it just waits
        return True

    def ask(self, url, fmt):
        """Send one request; False when the child cannot take it (never raises)."""
        if not self.start():
            return False
        self._id += 1
        self._want = self._id
        req = {"id": self._id, "url": str(url), "fmt": str(fmt or "")}
        try:
            self._proc.stdin.write((json.dumps(req) + "\n").encode("utf-8"))
            self._proc.stdin.flush()
        except (OSError, ValueError, AttributeError):
            self._drop()                   # the child is gone: the next ask starts a new one
            return False
        return True

    def poll(self):
        """The reply to the request being waited for: {"v", "a"} or {"err"}, else None.

        None means still working (or nothing asked). A dead child or an unreadable reply
        comes back as {"err": ...} once; replies to older, cancelled ids are discarded."""
        if self._proc is None or not self._want:
            return None
        self._read()
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line.decode("utf-8", "replace"))
                rid = msg.get("id")
            except (ValueError, AttributeError):
                self._buf = b""
                self._want = 0
                return {"err": "bad reply"}
            if rid != self._want:
                continue                   # a cancelled request's answer: drop it
            self._want = 0
            if "err" in msg:
                return {"err": str(msg.get("err") or "failed")}
            return {"v": str(msg.get("v") or ""), "a": str(msg.get("a") or "")}
        if self._eof_seen or not self._running():
            self._want = 0
            self._drop()
            return {"err": "resolver stopped"}
        return None

    def close(self):
        """Stop the child; safe twice and when it was never started."""
        p, self._proc = self._proc, None
        self._want = 0
        self._buf = b""
        if p is None:
            return
        try:
            if p.stdin is not None:
                p.stdin.close()            # EOF: the child ends its loop and exits by itself
        except OSError:
            pass
        try:
            p.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            pass
        if p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass
            try:
                p.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                try:
                    p.kill()
                except OSError:
                    pass
                try:
                    p.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    pass
        try:
            if p.stdout is not None:
                p.stdout.close()
        except OSError:
            pass

    def _running(self):
        """Whether the child is alive and has its pipes."""
        p = self._proc
        return (p is not None and p.stdin is not None and p.stdout is not None
                and p.poll() is None)

    def _ready(self):
        """Whether the stdout fd has bytes. A pipe that Windows cannot select() is tried anyway."""
        try:
            return bool(select.select([self._proc.stdout.fileno()], [], [], 0)[0])
        except (OSError, ValueError, AttributeError):
            return True

    def _read(self):
        """Drain what the child has written into the buffer, without waiting."""
        if not self._ready():
            return
        try:
            fd = self._proc.stdout.fileno()
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    self._eof_seen = True
                    break
                self._buf += chunk
        except BlockingIOError:
            pass
        except (OSError, ValueError, AttributeError):
            self._eof_seen = True

    def _drop(self):
        """Forget a dead child's pipes and reap it."""
        p, self._proc = self._proc, None
        self._want = 0
        self._buf = b""
        if p is None:
            return
        for s in (p.stdin, p.stdout):
            try:
                if s is not None:
                    s.close()
            except OSError:
                pass
        try:
            p.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            try:
                p.kill()
            except OSError:
                pass
