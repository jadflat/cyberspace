# Cyberspace

A reader and writer for **cyberspace.online** on the M5Stack **Cardputer Zero**:
the feed, topics, notices, saved posts, long entries, replies, C-Mail and cIRC —
on the built-in **320×170** panel and a **1280×720** HDMI screen at the same time.

![Feed on the Cardputer Zero](screenshots/feed.png)

## Features

- Feed, topics, notices, saved posts, user profiles and long entries (markdown,
  code blocks, pictures).
- Reply, write a post, C-Mail and cIRC chat.
- Both screens live at once: the panel keeps the text UI, HDMI gets the wide
  layout with a side bar. Each screen has its own text size (seven steps).
- The **More** tab is a section grid (Discussions, Interests, Notices, Saved,
  Forums, Following, Friends, Watching, Mail, Chat, My guilds, Notes, Programs,
  New entry, Me, Search, Display, Settings) so the whole site is one key away.
- Remembers the account, the theme (15) and the text sizes.

## Install

The release ships as a Debian package (the Cardputer Zero store format):

```sh
sudo apt install ./cyberspace_0.7.4_arm64.deb
```

The app then appears as **Cyberspace** in APPLaunch. It needs `python3`,
`python3-pil` (Pillow) and `fonts-dejavu-core`, which the package declares.

Manual install without the package manager: copy the folder to
`/usr/share/cyberspace`, the wrapper to `/usr/bin/cyberspace`, and the
`.desktop` + icon into `/usr/share/APPLaunch/`.

## Controls

| Key | What |
|---|---|
| `Tab` / `Shift+Tab` | next / previous view (Feed, Topics, Notices, Saved, More) |
| arrows + `Enter` | move around the More section grid and open a section |
| `Up` `Down` `Left` `Right` | move, page, scroll |
| `Enter` | open / choose |
| `N` | write a post (in the Feed) |
| `R` | refresh |
| `P` | profile |
| `M` | menu |
| `Fn+1` / `Fn+2` | panel text size down / up |
| `Fn+3` / `Fn+4` | HDMI text size down / up |
| `Esc` | back; at the top level, `Esc` twice quits |

The HDMI screen is detected at start; plugging it in later switches to it
automatically. The panel always stays live.

## Build

The app is Python 3 + Pillow, with one small C helper for the key path.
On the device (or any aarch64 Debian host):

```sh
cc -O3 -fPIC -shared -o native/libczfast.so native/czfast.c
sh tools/build-deb.sh            # writes dist/cyberspace_<ver>_arm64.deb
```

The package depends on the distribution's Pillow; the C helper is built from
`native/czfast.c` and shipped as `libczfast.so`. On the PC the same file is
built as a DLL by `native/build-pc.sh` for the tests.

## Tests

```sh
python test.py /tmp/cztest hd        # ok hd 115
python test.py /tmp/cztest panel     # ok panel 114
python native/test_czfast.py         # 15/15 (PC DLL)
python perf/runloop/test_run.py      # headless ui.run smoke
```

`test.py` is an off-screen run against a mock API: it checks every page, the
difference between incremental and full frames, the rain masks, the tile cache,
the scroll shift and the per-screen view state.

## Repository layout

| Path | What |
|---|---|
| `cs.py` | API client, models, Lists/Entries/Compose, `FastDraw`, text composer |
| `ui.py` | the dual-screen loop, layout, keys, rain transitions |
| `more.py` | chat, C-Mail, menus, themes, settings |
| `display.py` | DRM/fbdev output, damage send, in-place packers |
| `tiles.py` | row-tile cache and the one-row scroll shift |
| `native/czfast.c` | compose / pack / copy / recolour helpers |
| `perf/` | prototypes and benchmarks (not imported by the app) |
| `reports/`, `research_notes/` | the 60 fps study |

## Licence

MIT — see `LICENSE`. Third-party components and their licences are listed in
`THIRD_PARTY_NOTICES.md`.
