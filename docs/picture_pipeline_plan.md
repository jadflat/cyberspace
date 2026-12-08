# Picture pipeline plan

Goal: feed thumbnails on HDMI, a picture cache on disk, and a viewer for every picture in an entry.
Plan only: no app code changes.

## 1. Feed thumbnails (HDMI only)
Options:
- (a) a fixed right-hand thumbnail column, row height unchanged, text wraps narrower. Recommended.
- (b) a taller row for picture posts. Rejected: `row_h()`, `(BOT-TOP)//rh`, `List.tops` and `_scroll_shift` assume one row height per layout stamp; per-row heights ripple through `ui.body`.
- (c) one big preview for the selected row. Rejected: every move fetches and repaints; tile keys churn.
- (d) a full-width picture between rows, as Entry does. Rejected: 962 px wide is ~300 px tall.

Layout:
- `tiles._thumb_w(e, rh)`: 0 unless `cs.W >= 640` (post_row's own test), the post has a picture (`pics(e)` or a `("p", url, alt)` row from `md()`) and Display > Hide Pictures in Feed is off; else `min(4 * (rh - 6) // 3, cs.W // 4)`.
- Reserve it whether or not the picture arrived: layout depends on "has a picture", never on the fetch state, so text never reflows when the image appears.
- `_preview(a, b, cols)` wraps at `cols = COLS - thumb_w // F.getlength("M") - 1`; header and right meta truncate to the same width. Feed Lines still sets the text lines and `rh`.
- Paste the thumb after the row tile and before the selection recolour, and add its box to `app.solid`. `d.touch(box, ("th", url, state))`: placeholder and image differ, so the damage diff is just the thumb box.
- `_scroll_shift` re-registers `("th", ...)` for rows it does not repaint, or the shifted thumbs look gone to the next diff.

Fetching:
- `cs.Thumbs`, owned by App (`app.thumbs`): OrderedDict url -> RGB thumb, 4 MB cap, `pending` and `failed` sets, at most 2 jobs in flight. `list_draw` asks for the visible rows plus one below, once per draw, never per tile build.
- `Thumbs.want(url)` calls `app.job(lambda a: a.picture(url, w, h), done)`: the worker fetches and decodes, `done` runs on the main thread in `pump()`, stores the image and sets `dirty`. The UI thread only pastes.
- The panel pass keeps `thumb_w = 0`: its text rows are unchanged, byte for byte.

Failure: a failed url shows a dim `[pic]` and is not retried for 60 s (network) or until R / re-open (bad image, 404). `Api.picture` keeps its 3 MB read and 6 MP caps; a thumb asks for a small box, so a JPEG drafts down.

## 2. Persistent picture cache
Options:
- (a) keep the downloaded bytes, one file per url, decode for every use. Smallest disk use, but a 6 MP PNG is 24 MB RGBA before it can be thumbnailed.
- (b) keep the processed RGB picture as PNG, keyed by url and target width. Recommended: decode once, later uses are a file read plus a small PNG decode.

Design (`cache.PicStore`, reached through `cs.picstore()`):
- `PICS = ~/.cache/cyberspace/pics` in cs.py next to AUDIO_DIR; test.py points it at its temp dir.
- Name `sha256(url + "|" + str(w)).hexdigest() + ".png"`, so a thumb and a viewer copy of one url are two files. Directory 0700, files 0600.
- `get()`: a broken file is a miss and is removed. `put()`: tmp + `os.replace` under the store's one lock, the shape of `Cache.put`; a full disk is silently a no-op.
- Cap 32 MB: prune oldest mtime after every 25 puts (the `PUTS_PER_PRUNE` idea) and at startup.
- Display > `Pictures: 12.3 MB` (a None item) and `Clear Pictures` behind `sure()`; `clear()` empties the directory under the lock and bumps a generation, so a fetch in flight cannot put it back.
- `Api.picture` checks https + PIC_HOSTS first, then `get()` before the socket and `put()` after the thumbnail: offline and cached pictures still show.

## 3. The viewer beyond four pictures
Options:
- (a) load every picture on I: simple, but an entry can hold 30 and memory is unbounded.
- (b) the viewer keeps urls and loads on demand. Recommended.
- (c) press I again for four more: the viewer still only holds the images it was handed.

Design:
- `Entry.imgs` becomes an OrderedDict url -> RGB image with a byte cap (8 MB) and LRU eviction; loading/error markers move to a separate `Entry.pstate`.
- `Entry.want_pic(url)` queues one `app.job` if the url is neither loaded nor pending, and drops the answer if the entry was left (the stale-guard style of `List.load`'s generation).
- `I` opens `viewer.open_viewer(app, srcs, get=entry.pic, want=entry.want_pic)` with every url (the hidden-entry gate stays). The first four load eagerly, as today.
- `Viewer.draw` shows `images[i]` or `loading...` and calls `want` on i and i +/- 1. It keeps its own reference to the picture on screen, so an LRU eviction never blanks the page.
- `ui.App.key`'s `len(p.imgs) > 2: p.imgs.clear()` goes: it would empty the cache just before the viewer opens.

## 4. Data flow
1. Feed draw (HDMI): `tiles.list_draw` -> `_paint_list` -> `app.thumbs.get(url)`.
2. Hit: paste and `d.touch`. Miss: placeholder plus `thumbs.want(url)`.
3. `App.job` -> worker `Api.picture`: `PicStore.get`; a miss does the HTTPS GET (host check, 3 MB / 6 MP caps, draft, thumbnail), then `PicStore.put`, and returns an RGB image.
4. `pump()` runs `done` on the main thread: `thumbs.imgs[url] = image`, `app.dirty = True`.
5. The next draw pastes it; the damage diff is the thumbnail box.
6. Entry: `I` -> `want_pic` -> the same `Api.picture` (wider) -> `Entry.imgs` LRU -> viewer.

## 5. Files and functions
| file | change |
|---|---|
| cs.py | `PICS`, `picstore()`, `Api.picture` read-through, `Thumbs`, `App.thumbs`, `Entry.imgs` LRU and `want_pic`, `Entry.key("i")` |
| cache.py | `PicStore` (get/put/prune/size/clear), the tmp + replace shape of `Cache.put` |
| tiles.py | `_thumb_w`, `_preview(a, b, cols)`, width through `_paint_list`/`_list_tile`/`_list_mask`, thumb and hit in `_paint_row`, `want` and shift hits in `list_draw` |
| viewer.py | `Viewer` takes srcs and get/want; `open_viewer(app, srcs, get, want)` |
| more.py | Display: the picture size line and Clear Pictures |
| ui.py | drop the `imgs.clear()` in `App.key`; `push` keeps clearing other entries |
| test.py | temp PICS, a picture post in the feed mock, the new assertions |

## 6. Budgets
Memory: a feed thumb is at most 160x120 RGB = 57 KB, cache 4 MB (~70); an entry picture is 370 KB on the panel and 864 KB on HDMI (720x400), cache 8 MB (~9 HDMI). One decode runs at a time on the worker, so the peak is 3 MB of bytes plus the decoded source (a JPEG drafts down; a PNG may not).
Disk: 32 MB cap; a thumb PNG is 10-40 KB, a viewer PNG 0.1-1 MB; the store prunes itself.

## 7. Failure handling
- No network: marker, fetch pause for 60 s, cache files still serve.
- Bad image, 404, wrong host: marker for the session; R or re-entering the post retries.
- Huge picture: the 3 MB read and 6 MP checks stay; thumbs ask for a small box.
- Disk full or read-only: `put()` does nothing; the app keeps running.
- HDMI unplugged mid-fetch: the answer still lands in memory and on disk; the panel never asks.
- Clear while a fetch runs: the generation check drops the late put.

## 8. Test plan
test.py (mock, both `hd` and `panel` runs):
- the feed mock gains a picture post; the panel run asserts `Api.picture` is never called, the HDMI run exactly once per url and not again on the next draw.
- a patched picture that raises: one call, a marker, no retry; clearing the failure retries.
- the existing scroll-copy loop (`shifted == full repaint`) runs with picture rows on screen.
- `PicStore` in a temp dir: put/get, a corrupt file is a miss, prune keeps the newest under the cap, `clear()` empties it and drops a late put, an old .tmp is removed.
- viewer: 8 pictures, `I` opens 8, navigating wants on demand, `imgs` stays under the cap, the shown picture survives eviction.
- Display: the size line reads MB; Clear Pictures asks and empties.

Device: HDMI on/off, fast scroll over a picture feed, network off/on, a 6 MP picture, a broken url, RSS before and after, Clear Pictures and the size line.

## 9. Milestones
1. `PicStore` + `Api.picture` read-through (no UI): a second fetch of one url makes no request.
2. Display size line + Clear Pictures.
3. HDMI thumb layout and placeholder from the memory cache only: panel snapshots unchanged, scroll-copy still equal.
4. Async fetch, throttle, dedupe and failure markers.
5. Viewer beyond four + Entry LRU; remove the ui.py clear.
6. Prune at startup, README/CHANGELOG/HANDOVER, device run.
