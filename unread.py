#!/usr/bin/env python3
"""Persistent read/unread marks for Cyberspace: seen ids per kind, one small JSON file.

Kinds are short strings: "feed", "notices", "saved", "watched".  Ids are kept as strings
in newest-last order, at most `keep` (2000) per kind, so the file stays small.  Every save
is atomic (tmp + os.replace) with a best-effort 0600 mode, one lock guards the data and
the file, and a missing or broken file simply starts empty.

cs should hold the path as a cs-level constant in ~/.config/cyberspace (next to CONF/UI/
CACHE), so test.py can redirect it the way it redirects those; until then pass any path."""
import json, os, threading

UNSEEN = "\u2022 "                                    # the bullet on a row's first line


class ReadStore:
    """Seen ids per kind: kind -> {id: None} in insertion order (newest last)."""

    def __init__(self, path, keep=2000):
        self.path, self.keep = path, max(0, int(keep))
        self.lock = threading.Lock()
        self.data = {}
        self._load()

    # ---- the file: _load runs before the store is shared, _save under the lock
    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):        # missing, unreadable or broken JSON: empty
            self.data = {}
            return
        out = {}
        if isinstance(raw, dict):
            for kind, ids in raw.items():
                if isinstance(kind, str) and isinstance(ids, list):
                    d = {}
                    for i in ids:            # a repeated id keeps its newest slot
                        s = i if isinstance(i, str) else str(i)
                        d.pop(s, None)
                        d[s] = None
                    out[kind] = d
        self.data = out

    def _save(self):
        """Atomic tmp + replace, 0600 best-effort; an OSError leaves the old file alone."""
        tmp = self.path + ".tmp"
        folder = os.path.dirname(self.path)
        try:
            if folder:
                os.makedirs(folder, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({k: list(d) for k, d in self.data.items() if d}, f)
            try:
                os.chmod(tmp, 0o600)        # best effort: harmless where unsupported
            except OSError:
                pass
            os.replace(tmp, self.path)
        except OSError:
            pass                            # in-memory marks still count

    def _trim(self, d):
        while len(d) > self.keep:           # the oldest marks go first
            d.pop(next(iter(d)))

    # ---- marks
    def seen(self, kind, id):
        with self.lock:
            return str(id) in self.data.get(str(kind), {})

    def mark(self, kind, id):
        with self.lock:
            d = self.data.setdefault(str(kind), {})
            k = str(id)
            if k in d:
                return
            d[k] = None
            self._trim(d)
            self._save()

    def mark_all(self, kind, ids):
        with self.lock:
            d = self.data.setdefault(str(kind), {})
            for i in ids:
                k = str(i)
                d.pop(k, None)              # re-marking moves it to the newest end
                d[k] = None
            self._trim(d)
            self._save()

    def unseen(self, kind, ids):
        """The ids of `ids` never marked, in order, duplicates kept."""
        with self.lock:
            d = self.data.get(str(kind), {})
            return [i for i in ids if str(i) not in d]

    def first_unseen(self, kind, ids):
        """Index of the first unmarked position, -1 when all are marked (or ids is empty)."""
        with self.lock:
            d = self.data.get(str(kind), {})
            for n, i in enumerate(ids):
                if str(i) not in d:
                    return n
        return -1

    def prune(self, keep=None):
        """Drop the oldest marks past `keep` ids per kind (default: this store's keep)."""
        with self.lock:
            k = self.keep if keep is None else max(0, int(keep))
            for d in self.data.values():
                while len(d) > k:
                    d.pop(next(iter(d)))
            self._save()

    def clear(self, kind=None):
        """Forget one kind, or every kind when kind is None."""
        with self.lock:
            if kind is None:
                self.data = {}
            else:
                self.data.pop(str(kind), None)
            self._save()


# ---- helpers for rows and badges
def prefix(kind, id, store):
    """The UNSEEN bullet for a row's first line while this id is unseen, else ""."""
    return UNSEEN if not store.seen(kind, id) else ""


def count(kind, ids, store):
    """How many of `ids` are still unseen (a badge number)."""
    return len(store.unseen(kind, ids))


def new_divider(kind, ids, store):
    """Index of the first unseen item, so a "new" divider can go above it.

    Positions are counted as they come, so repeated ids each count once each;
    -1 means every id was already seen (or the list is empty)."""
    return store.first_unseen(kind, ids)
