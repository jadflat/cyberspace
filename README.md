# Cyberspace

A native client for [cyberspace.online](https://cyberspace.online) on the M5Stack
**Cardputer Zero**. Read the feed, follow topics and notices, open long entries,
reply, write, send C-Mail and chat in cIRC, on the built-in 320×170 screen and
on an HDMI screen at the same time.

<p align="center">
  <img src="screenshots/intro.gif" alt="The dial-up opening" width="480">
</p>

| On the Cardputer Zero | On HDMI |
|---|---|
| ![Browsing on the panel](screenshots/browse.gif) | ![Browsing on HDMI](screenshots/hdmi-browse.gif) |

## Features

- **The whole site, from the keyboard.** Feed, topics, notices, saved entries,
  forums, following, friends, watched threads, C-Mail, cIRC chat, guilds, notes,
  programs, profiles and search.
- **Two screens at once.** The panel keeps a compact layout. An HDMI screen gets
  a wide layout with a side menu, and each screen has its own text size.
- **Long entries read well.** Markdown, code blocks, quotes, lists and pictures.
  A picture viewer zooms and pans, and threaded replies are indented.
- **Media.** Songs and YouTube links play on the device. Videos play full screen
  on HDMI and start in about a second.
- **Your side menu.** Pick the eight sections you use most when you first log in,
  and change them any time. Keys `1`–`8` open them.
- **Sixteen themes**, from VT320 amber to C64 blue.
- **Rides out a dropped connection.** Recent pages are kept on disk, and unsent drafts are kept.

## Screenshots

| | |
|---|---|
| ![Feed](screenshots/feed.png) | ![Entry](screenshots/entry.png) |
| ![Sections](screenshots/more.png) | ![Chat](screenshots/chat.png) |
| ![Notices](screenshots/notices.png) | ![Writing an entry](screenshots/compose.png) |

![The feed on HDMI](screenshots/hdmi-feed.png)

![An entry on HDMI](screenshots/hdmi-entry.png)

<p align="center">
  <img src="screenshots/themes.gif" alt="Themes" width="320">
  <img src="screenshots/menupick.gif" alt="Picking the side menu" width="320">
</p>

## Install

Download the latest `.deb` from
[Releases](https://github.com/jadflat/cyberspace/releases/latest) and install it on
the Cardputer Zero:

```sh
sudo apt install ./cyberspace_<version>_arm64.deb
```

**Cyberspace** then appears in the launcher. The
[setup guide](docs/SETUP.md) covers the first start, logging in, HDMI, Bluetooth
audio and updating.

You need an account on [cyberspace.online](https://cyberspace.online); accounts
are made on the website.

## Keys

| Key | Action |
|---|---|
| Arrows (`Fn` + arrows, or `F` `X` `Z` `C`) | Move, scroll, page |
| `Enter` | Open |
| `Esc` | Back. At the top level, `Esc` twice quits |
| `Tab` | Next view. With HDMI: move into the side menu and back |
| `1`–`8` (side menu focused) | Open that side menu entry |
| `N` | Write an entry |
| `R` | Refresh |
| `P` | Profile |
| `M` | Menu |
| `/` | Filter the current list |
| `T` | Back to the top of the Feed |
| `S` | Save the entry you are reading. In a list: show or hide the HDMI side menu |
| `Del` | Remove from Saved |
| `W` | Watch the thread |
| `I` | Picture viewer |
| `V` | Play the entry's video or song |
| `J` / `M` | Stop / pause the playing song or video |
| `K` / `L` | Rewind / forward 10 s |
| `H` / `E` | Show / hide content-warned text |
| `Fn`+`1` / `Fn`+`2` | Panel text smaller / bigger |
| `Fn`+`3` / `Fn`+`4` | HDMI text smaller / bigger |
| `5` | Show or hide the HDMI side menu |
| `Home` / `End` | Top / bottom of a list |
| `6` / `7` | Volume down / up |
| `?` | Every shortcut, on the Help page |

While writing, `Enter` starts a new line, `Tab` sends and `Esc` cancels. The
printed arrow keys can be remapped in **Display > Arrow Keys**.

## Building from source

The app is Python 3 with Pillow, plus a small C helper for drawing. On the
Cardputer Zero (or any arm64 Debian):

```sh
cc -O3 -fPIC -shared -o native/libczfast.so native/czfast.c
sh tools/build-deb.sh            # writes dist/cyberspace_<version>_arm64.deb
```

Run the tests on a PC with Python 3 and Pillow:

```sh
python tests/test.py out hd       # the HDMI layout, against a mock API
python tests/test.py out panel    # the panel layout
python tests/test_resolver.py
python tests/test_media.py
python tests/test_avatar.py
python tests/test_paneljobs.py
python native/test_czfast.py
python3 tests/test_run.py         # Linux only
```

The tests use a mock of the API: no account and no network. `tools/shots.py`
renders the screenshots and GIFs in this README from invented demo data.

| Path | Contents |
|---|---|
| `cs.py` | API client, pages, text layout |
| `ui.py` | the two-screen loop, layout, keys |
| `more.py` | menus, settings, chat, C-Mail, themes |
| `display.py` | panel and HDMI output |
| `tiles.py` | the list row cache |
| `intro.py` | the opening |
| `native/` | the C drawing helper |
| `packaging/` | Debian package and store manifest |
| `tests/` | off-screen tests |
| `tools/` | package build, release and screenshot scripts |

## Licence

MIT. See [LICENSE](LICENSE) and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Cyberspace is an independent client, not made by cyberspace.online.
