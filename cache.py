"""Disk response cache and offline fallback for the Cyberspace API (stdlib only).

Cache: sha256-named JSON files in one directory, written atomically (tmp + os.replace),
every disk touch behind a single lock. Offline: wraps an Api-like .call. A GET that fails
with a network-ish error is retried a few times with short backoff; when that gives up,
the last answer on disk is returned with {"_offline": True} on it - that is the point of
the class: reading goes on without a network. Successful GETs are cached. Writes
(POST/PATCH/DELETE) are never cached and never retried: Api.raw sends a write once,
never twice. install(api) wraps api.call in place; fetch(cache, api, ...) is the same
one call for callers that keep their own reference. /auth/* is never cached: those
answers carry tokens. read_through=True serves a fresh answer from disk without asking
the network - leave it off unless a caller needs that (it makes R refresh re-serve
cached data for ttl seconds)."""
import hashlib
import json
import os
import threading
import time

try:                                   # the app: cs.py imports this module after class Err
    from cs import Err
except Exception:                      # standalone (the unit test): cs.Err's shape
    class Err(Exception):
        def __init__(self, msg, status=0):
            super().__init__(msg)
            self.status = status

DEFAULT = os.path.expanduser("~/.config/cyberspace/cache")
NEVER = ("/auth",)                     # GET paths whose answer must never touch the disk
TMP_AGE = 60                           # a leftover .tmp older than this is a crashed put
PUTS_PER_PRUNE = 25                    # prune opportunistically, so the directory stays small


def _net(e):
    """A network-ish failure: OSError, or an Err with no status or a server error (>=500)."""
    if isinstance(e, OSError):
        return True
    if not isinstance(e, Err) and not hasattr(e, "status"):
        return False                   # a refusal (401/403/404/429) is not retried
    st = getattr(e, "status", 0)
    return st is None or (isinstance(st, int) and (not st or st >= 500))


class Cache:
    """JSON answers on disk: key() names them, get() honours the ttl, stale() ignores it."""

    def __init__(self, path, ttl=600, keep=200):
        self.dir = os.path.expanduser(str(path))
        self.ttl, self.keep = ttl, keep
        self.lock = threading.Lock()        # the one lock: every disk touch takes it
        self._puts = 0

    def key(self, method, path, params=None, body=None):
        """The file name of one request: sha256 over the JSON of its four parts.

        Stable across param order; None params are dropped, as Api.call drops them
        from the URL, so "cursor=None" and no cursor are the same key."""
        if params is None:                  # no params and {} are the same request
            params = {}
        q = {k: v for k, v in params.items() if v is not None} if isinstance(params, dict) else params
        parts = [str(method).upper(), str(path), q, body]
        try:
            blob = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
        except TypeError:                   # odd keys: the given order still makes one key
            blob = json.dumps(parts, separators=(",", ":"), default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest() + ".json"

    def _file(self, key):
        name = os.path.basename(str(key or ""))
        return os.path.join(self.dir, name) if name else None

    def _read(self, key, fresh):
        p = self._file(key)
        if p is None:
            return None
        with self.lock:
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
            except (OSError, ValueError):
                return None                 # a broken file is a miss, never a crash
            if not isinstance(d, dict) or not isinstance(d.get("t"), (int, float)):
                return None
            if fresh and time.time() - d["t"] > self.ttl:
                return None
            return d.get("v")

    def get(self, key):
        """The cached answer, or None when it is missing, broken or older than the ttl."""
        return self._read(key, True)

    def stale(self, key):
        """The cached answer even if it has expired: what an offline call falls back to."""
        return self._read(key, False)

    def put(self, key, value):
        """Write one answer atomically (tmp + os.replace), 0600; a full disk never raises."""
        p = self._file(key)
        if p is None:
            return
        try:
            blob = json.dumps({"t": time.time(), "v": value})
        except (TypeError, ValueError):
            return
        with self.lock:
            try:
                os.makedirs(self.dir, mode=0o700, exist_ok=True)
                tmp = p + ".tmp"
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(blob)
                os.chmod(tmp, 0o600)
                os.replace(tmp, p)          # atomic: a reader sees the old file or the new one
            except OSError:
                return
            self._puts += 1
            due = self._puts % PUTS_PER_PRUNE == 0
        if due:
            self.prune()

    def prune(self, keep=None):
        """Keep the newest `keep` answers (default: this cache's); drop the rest and old .tmp."""
        keep = self.keep if keep is None else max(0, int(keep))
        with self.lock:
            try:
                names = os.listdir(self.dir)
            except OSError:
                return 0
            files, junk = [], []
            for n in names:
                p = os.path.join(self.dir, n)
                try:
                    m = os.path.getmtime(p)
                except OSError:
                    continue
                if n.endswith(".json"):
                    files.append((m, p))
                elif n.endswith(".tmp") and time.time() - m > TMP_AGE:
                    junk.append(p)
            files.sort()                    # oldest first
            dropped = 0
            for p in junk + [p for _, p in files[:max(0, len(files) - keep)]]:
                try:
                    os.remove(p)
                    dropped += 1
                except OSError:
                    pass
            return dropped


class Offline:
    """api.call with retries, GETs on disk, and the last answer when the network is down."""

    def __init__(self, api, cache, tries=3, delay=0.25, read_through=False):
        cur = getattr(api, "call", None)
        if not callable(cur):
            raise TypeError("api has no callable call()")
        base = getattr(cur, "__self__", None)
        self.call0 = base.call0 if isinstance(base, Offline) else cur  # never wrap a wrapper
        self.api, self.cache = api, cache
        self.tries, self.delay = max(1, int(tries)), delay
        self.read_through = read_through    # False: always ask the network first

    def call(self, method, path, body=None, **params):
        m = str(method).upper()
        get = m == "GET"
        key = None
        if get and not str(path).startswith(NEVER):
            key = self.cache.key(m, path, params, body)
            if self.read_through:
                hit = self.cache.get(key)
                if hit is not None:
                    return hit
        err = None
        for i in range(self.tries if get else 1):   # a write goes once: never sent twice
            if i:
                time.sleep(self.delay * (2 ** (i - 1)))
            try:
                r = self.call0(m, path, body, **params)
            except Exception as e:
                if not _net(e):
                    raise                   # a refusal keeps its status: 401 still logs out
                err = e
                continue
            if key is not None:
                self.cache.put(key, r)
            return r
        if key is not None:                 # the network gave up: the last answer, marked
            old = self.cache.stale(key)
            if old is not None:
                if isinstance(old, dict):
                    old = dict(old)
                    old["_offline"] = True
                return old
        raise err


def install(api, path=None, ttl=600, keep=200, tries=3, delay=0.25, read_through=False):
    """Wrap api.call in place (retries + disk cache + offline fallback); return the Cache.

    Idempotent: an api already wrapped by us keeps its cache and gets it back."""
    off = getattr(getattr(api, "call", None), "__self__", None)
    if isinstance(off, Offline):
        return off.cache
    cache = path if isinstance(path, Cache) else Cache(path or DEFAULT, ttl=ttl, keep=keep)
    api.call = Offline(api, cache, tries=tries, delay=delay, read_through=read_through).call
    return cache


def fetch(cache, api, method, path, body=None, **params):
    """One cached/retried call for callers that did not install() on their api."""
    return Offline(api, cache).call(method, path, body, **params)
