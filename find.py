"""Find: a local, stdlib-only filter over one list of rows (the cs.List row shape: four strings).

    normalize(s)                  casefolded, whitespace collapsed
    matches(haystack, query)      every whitespace-separated token of the query, in any order
    filter_items(items, row_fn, query) -> (indices, items)   stable order; empty query = all
    snippets(row, query)          -> (before, hit, after)    one short fragment, hit = the match
    Filter                        query + indices + cursor: set / next / prev / select / count

No user text ever reaches a regex: the query is split on whitespace and looked for as plain
casefolded substrings. The / key's typing page (its own code, not this module) swaps a
cs.List's items for the view and puts the original back on Esc or on an emptied query."""
import re

WS = re.compile(r"\s+")


def normalize(s):
    """What matching runs on: str(s), every whitespace run to one space, trimmed, casefolded."""
    return WS.sub(" ", str(s)).strip().casefold()


def matches(haystack, query):
    """True when every token of the query is somewhere in the haystack; order never matters.
    An empty query matches everything."""
    q = normalize(query)
    if not q:
        return True
    h = normalize(haystack)
    return all(t in h for t in q.split())


def row_text(row):
    """A row as one string: the four strings of a list row joined with spaces, or the row itself."""
    if isinstance(row, str):
        return row
    if isinstance(row, (tuple, list)):
        return " ".join(str(x) for x in row)
    return str(row)


def filter_items(items, row_fn, query):
    """(indices, items): the rows whose row matches the query, in their original order, as fresh
    lists (the caller can hand the second one straight to p.items). Empty query returns
    everything without calling row_fn. A row whose row_fn raises is skipped: one bad item
    never takes the list down."""
    src = list(items)
    q = normalize(query)
    if not q:
        return list(range(len(src))), src
    idx, out = [], []
    for i, it in enumerate(src):
        try:
            ok = matches(row_text(row_fn(it)), q)
        except Exception:
            continue
        if ok:
            idx.append(i)
            out.append(it)
    return idx, out


def _fold(s):
    """s.casefold() with the map back: folded index -> index in s (a fold can grow one character,
    so the snippet must not slice the folded string)."""
    parts, mp = [], []
    for i, ch in enumerate(s):
        g = ch.casefold()
        parts.append(g)
        mp.extend([i] * len(g))
    return "".join(parts), mp


def snippets(row, query, width=40):
    """(before, hit, after): a short fragment of the row centred on the first match, no markup.

    before + hit + after is one contiguous piece of the row as written; hit keeps its own case,
    so the caller can draw it in another colour. Empty query or no match: (head, "", "")."""
    text = row_text(row).strip()
    cf, mp = _fold(text)
    hits = [(cf.find(t), len(t)) for t in normalize(query).split()]
    hits = [h for h in hits if h[0] >= 0]
    if not hits:
        return text[:width], "", ""
    at, n = min(hits, key=lambda h: h[0])       # the earliest token wins
    hs, he = mp[at], mp[at + n - 1] + 1         # the hit, in the row's own characters
    total = max(width, he - hs)
    a = max(0, hs - (total - (he - hs)) // 2)
    b = min(len(text), a + total)
    a = max(0, b - total)
    return text[a:hs], text[hs:he], text[he:b]


class Filter:
    """One query over one list: the matching items in order, and a cursor walking them.

    set() retypes the query (the cursor stays inside the view), next()/prev() move it,
    select() is the item Enter would open, count() is the footer's "3/7" ("" when nothing matches)."""
    def __init__(self, items=(), row_fn=str, query=""):
        self.items, self.row_fn = list(items), row_fn
        self.query, self.indices, self.view, self.cursor = "", [], [], 0
        self.set(query)                        # empty query = every index, as filter_items does

    def set(self, query):
        """Retype here: recompute indices and view, keep the cursor in range, return the view."""
        self.query = query
        self.indices, self.view = filter_items(self.items, self.row_fn, query)
        self.cursor = min(self.cursor, max(0, len(self.view) - 1))
        return self.view

    def clear(self):
        """The query is emptied: every item again."""
        return self.set("")

    def current(self):
        return self.view[self.cursor] if self.view else None

    def next(self):
        self.cursor = min(self.cursor + 1, max(0, len(self.view) - 1))
        return self.current()

    def prev(self):
        self.cursor = max(0, self.cursor - 1)
        return self.current()

    def select(self):
        """What Enter opens: the item under the cursor, None when nothing matches."""
        return self.current()

    def count(self):
        """The footer's "3/7"; "" when the view is empty, as cs.List.count does."""
        return f"{self.cursor + 1}/{len(self.view)}" if self.view else ""
