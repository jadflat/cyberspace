# Cyberspace

A reader and writer for **cyberspace.online** on the M5Stack **Cardputer Zero**:
the feed, topics, notices, saved posts, long entries, replies, C-Mail and cIRC —
on the built-in **320×170** panel and a **1280×720** HDMI screen at the same time.

![The opening](screenshots/intro.gif)

![Feed on the Cardputer Zero](screenshots/feed.png)

On HDMI (1280×720), the wide layout with the side bar:

![Feed on HDMI](screenshots/hdmi-feed.png)

## Features

- Feed, topics, notices, saved posts, user profiles and long entries (markdown,
  code blocks, pictures, a picture viewer). Both feeds show a thumbnail for
  picture and song posts (a song's is its YouTube picture), a post's pictures
  load as it opens, and pictures are cached on disk (Display shows the size and
  can clear it).
- Profile pictures are read from Firebase with your own token and dithered in the
  theme's two colours beside entry author names and on profiles (Display > Avatars).
- Reply, write a post, C-Mail and cIRC chat; replies are threaded, unread feed
  posts get a dot, and `/` filters any list.
- Works offline for ten minutes on the last answers, and autosaves drafts.
- Two-app mode: with the `czmulti` broker running, another app can share the
  two screens; `Alt+Tab` moves the keyboard and the version dot shows who has
  it. Without the broker nothing changes.
- Both screens live at once: the panel keeps the text UI, HDMI gets the wide
  layout with a side bar. Each screen has its own text size (fifteen steps on
  the panel, ten on the HDMI, up to 34 px there).
- The **More** tab is a section grid (Discussions, Interests, Notices, Saved,
  Forums, Following, Friends, Watching, Mail, Chat, My guilds, Notes, Programs,
  New entry, Me, Search, Display, Settings) so the whole site is one key away.
- Remembers the account, the theme (16), the text sizes, the last view and the
  arrow-key remap.

## Install

The release ships as a Debian package (the Cardputer Zero store format):

```sh
sudo apt install ./cyberspace_0.8.0_arm64.deb
```

The app then appears as **Cyberspace** in APPLaunch. It needs `python3`,
`python3-pil` (Pillow) and `fonts-dejavu-core`, which the package declares.

Manual install without the package manager: copy the folder to
`/usr/share/cyberspace`, the wrapper to `/usr/bin/cyberspace`, and the
`.desktop` + icon into `/usr/share/APPLaunch/`.

## Controls

| Key | What |
|---|---|
| `Tab` | the side menu takes up/down (the five views switch as it scrolls); `Tab` again goes back across |
| `1`–`2` / `3`–`4` | panel / HDMI text size down-up |
| `5` | hide / show the HDMI side panel; the view then uses the full width (also `S`) |
| `6` / `7` | system volume down / up (JBL, HDMI or built-in, as Audio Out says) |
| `1`–`8` while the side menu is focused | open that entry, in the order the side bar lists it |
| `S` | show / hide the HDMI side panel in a list (also Display → Side Panel); in an entry it saves the thread |
| `B` / `S` | save (bookmark) in an entry |
| `W` | watch / stop watching the thread |
| `H` / `E` | show / hide warned or NSFW text |
| `J` / `M` | play-stop / pause (audio; while a video player is up, `M` pauses it and `J` stops it) |
| `K` / `L` | rewind / forward 10 s (audio; video while the player is up) |
| `V` | play the entry's video (a song plays its audio first; `V` again opens the video) |
| `Esc` while a video plays | leave it playing and keep reading; `J` stops it |
| `Home` / `End` | jump to the top / bottom of the current list, entry, text or help page (the device has no Home key: `T` returns to the top of the Feed from anywhere, except while typing or in chat) |
| `?` | Help: every shortcut and the current arrow-key remap (also Display → Help) |
| `/` | filter the current list by any words in its rows (Esc clears, then closes) |
| `I` | open the picture viewer over every picture in the entry (arrows, ± zoom); they load on demand |
| arrows + `Enter` | move around the More section grid and open a section |
| `Up` `Down` `Left` `Right` | move, page, scroll; hold to repeat |
| `F` `X` `Z` `C` | the printed arrow keys, without Fn, hold to repeat; they type normally while writing |
| `Enter` | open / choose |
| `N` | write a post (in the Feed) |
| `R` | refresh |
| `P` | profile |
| `M` | menu |
| `Fn+1` / `Fn+2` | panel text size down / up |
| `Fn+3` / `Fn+4` | HDMI text size down / up |
| `Fn+5` | hide / show the HDMI side panel; the view then uses the full width (also `S`) |
| `Alt+Tab` | switch the keyboard between the two apps (two-app mode) |
| `Alt+Delete` | swap screens between the two apps (two-app mode) |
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
python test.py /tmp/cztest hd        # ok hd 119
python test.py /tmp/cztest panel     # ok panel 118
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
| `more.py` | chat, C-Mail, menus, themes, settings, `/` filter, arrow-key remap |
| `display.py` | DRM/fbdev output (KMS panel + HDMI), damage send, in-place packers |
| `tiles.py` | row-tile cache and the one-row scroll shift |
| `cache.py` | 10-minute GET cache + offline stale fallback |
| `unread.py` | read store behind the feed dots |
| `threads.py` | reply indentation |
| `viewer.py` | the picture viewer |
| `find.py` | the local list filter |
| `help.py` | the `?` shortcut page |
| `native/czfast.c` | compose / pack / copy / recolour helpers |
| `perf/` | prototypes and benchmarks (not imported by the app) |
| `reports/`, `research_notes/` | the 60 fps study |

## Licence

MIT — see `LICENSE`. Third-party components and their licences are listed in
`THIRD_PARTY_NOTICES.md`.
