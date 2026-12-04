"""Reply-thread helpers: depth, indent prefix, parent-before-child order.

Stdlib only, no imports needed.  Keys tolerate cs.py's habits: id_key /
parent_key may be one key or a tuple tried in order ("replyId" with an "id"
fallback), blanks and orphans count as depth 0, and a cycle can never spin
because depth stops growing at CAP levels (2*CAP columns of indent at most).
"""

CAP = 6                      # deepest nesting we draw: 6 * 2 spaces = 12 columns


def _key(r, k):
    """r.get(k), or the first non-blank of a tuple of keys."""
    if not isinstance(r, dict):
        return None
    if isinstance(k, (tuple, list)):
        for x in k:
            if r.get(x) is not None:
                return r[x]
        return None
    return r.get(k)


def depths(replies, id_key="replyId", parent_key="parentReplyId", cap=CAP):
    """{id: depth}: roots/orphans 0, a child one more than its parent, capped."""
    parent = {}                                   # first id wins, id-less skipped
    for r in replies:
        i = _key(r, id_key)
        if i is not None and i not in parent:
            parent[i] = _key(r, parent_key)
    depth = {}
    for i in parent:
        if i in depth:
            continue
        path, seen, cur, d = [], set(), i, None   # walk up until known/root/cycle
        while d is None:
            if cur in depth:
                d = depth[cur]
            elif cur is None or cur in seen:      # root/orphan/cycle: no parent to sit on
                d = -1                            # unwind starts at 0, then +1 per level
            else:
                seen.add(cur)
                path.append(cur)
                cur = parent.get(cur)
                if cur is not None and cur not in parent:
                    cur = None                    # parent reply is not in the list
        for n in reversed(path):                  # unwind: every step +1, capped
            d = min(d + 1, cap)
            depth[n] = d
    return depth


def prefixes(replies, id_key="replyId", parent_key="parentReplyId", cap=CAP):
    """{id: indent}: two ASCII spaces per level, "" for a root."""
    return {i: "  " * d for i, d in depths(replies, id_key, parent_key, cap).items()}


def order(replies, id_key="replyId", parent_key="parentReplyId", cap=CAP):
    """[(reply, depth)] parent before child, sibling order kept, orphans at depth 0.
    Duplicated ids both appear (children attach to the first copy); anything a
    cycle hides comes last in reply order."""
    dep = depths(replies, id_key, parent_key, cap)
    roots, kids = [], {}
    for r in replies:
        i, p = _key(r, id_key), _key(r, parent_key)
        if i is not None and p is not None and p in dep and p != i:
            kids.setdefault(p, []).append(r)
        else:
            roots.append(r)
    out, put, grown, stack = [], set(), set(), roots[::-1]
    while stack:
        r = stack.pop()
        if id(r) in put:
            continue
        put.add(id(r))
        i = _key(r, id_key)
        out.append((r, dep.get(i, 0)))
        if i is not None and i not in grown:      # duplicated id: expand once
            grown.add(i)
            stack.extend(reversed(kids.get(i, ())))
    for r in replies:                             # cycle leftovers, reply order
        if id(r) not in put:
            put.add(id(r))
            out.append((r, dep.get(_key(r, id_key), 0)))
    return out
