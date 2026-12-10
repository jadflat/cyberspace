# Setting up Cyberspace

This guide takes you from a fresh install to reading your feed on the Cardputer
Zero, with an optional HDMI screen and Bluetooth audio.

## 1. Before you start

- A Cardputer Zero with Wi-Fi or Ethernet connected.
- An account on [cyberspace.online](https://cyberspace.online). Accounts are made
  on the website. The app logs in to an account you already have.

## 2. Install

Open a terminal on the Cardputer Zero (or connect over SSH) and run:

```sh
wget https://github.com/jadflat/cyberspace/releases/download/v<version>/cyberspace_<version>_arm64.deb
sudo apt install ./cyberspace_<version>_arm64.deb
```

Put the version from the [Releases](https://github.com/jadflat/cyberspace/releases)
page in place of `<version>`. To update later, install the newer `.deb` the same
way. Your login and settings are kept.

## 3. First start

Pick **Cyberspace** in the launcher. A short dial-up opening plays while the app
gets ready. Press any key to skip it.

<p align="center"><img src="../screenshots/intro.gif" alt="The opening" width="480"></p>

## 4. Log in

Type the email and password of your cyberspace.online account. `Tab` or the
arrow keys move between the fields, and `Enter` logs in.

The app stores only the session token the site returns, never your password. It
keeps the token in `~/.config/cyberspace/config.json`, readable only by you.

## 5. Pick your side menu

After the first login, the app asks which eight sections go in your side menu.
This is the menu beside the feed on HDMI, and the first eight entries of the
`M` menu on the built-in screen.

<p align="center"><img src="../screenshots/menupick.gif" alt="Picking the side menu" width="480"></p>

- Move with the arrow keys and press `Enter` to tick or untick a section. The
  number shows its place in the menu.
- Up to eight can be ticked. Untick one to make room for another.
- Press `Tab`, or `Enter` on **Done**, to save.
- Press `Esc` to keep the standard eight: Feed, Topics, Notices, New Entry,
  Saved, Search, Help and More.

You can change the menu any time in **Menu > Display > Side Menu**.

## 6. Find your way around

| Key | Action |
|---|---|
| Arrow keys | Move and scroll |
| `Enter` | Open |
| `Esc` | Back. At the top level, press it twice to quit |
| `Tab` | Next view |
| `M` | The menu: every section, Display and Settings |
| `N` | Write an entry |
| `R` | Refresh |
| `?` | Help, with every shortcut |

The Cardputer Zero's arrows are `Fn` plus the printed arrow keys. The app also
takes the printed keys alone (`F` up, `X` down, `Z` left, `C` right). Change
which keys move in **Menu > Display > Arrow Keys**.

## 7. HDMI screen

Plug in an HDMI screen at any time. The app shows on both screens: a compact
layout on the built-in panel and a wide layout with the side menu on HDMI.
`Tab` moves between the side menu and the page, and `5` shows or hides the side
menu.

Each screen has its own text size: `Fn`+`1` / `Fn`+`2` make the panel text
smaller / bigger, and `Fn`+`3` / `Fn`+`4` do the same on HDMI. They are also in
**Menu > Display**.

For the sharpest picture on a 1080p screen, you can make the system start HDMI
at 1920×1080. Add this to the end of the single line in
`/boot/firmware/cmdline.txt`, then reboot:

```
video=HDMI-A-1:1920x1080@60
```

## 8. Sound

Songs and videos in entries play with `V`. Choose where the sound goes in
**Menu > Settings > Audio Out**:

| Choice | Plays on |
|---|---|
| Auto (system default) | Whatever the system uses now |
| Bluetooth (USB radio) | Bluetooth headphones or speaker on a USB Bluetooth adapter |
| Bluetooth (Internal radio) | Bluetooth headphones or speaker on the built-in radio |
| HDMI | The HDMI screen's speakers |
| Built-in speaker | The Cardputer Zero's speaker or headphone jack |

Pair and connect Bluetooth headphones in the system first, for example with
`bluetoothctl` (`scan on`, `pair <address>`, `trust <address>`,
`connect <address>`). Then pick the matching Bluetooth choice in the app.

`6` and `7` turn the volume down and up.

## 9. Make it yours

- **Themes:** sixteen of them, in **Menu > Display > Theme**.
- **Pictures:** turn feed pictures and avatars on or off in **Menu > Display**.
- **Text size:** per screen, see section 7.

<p align="center"><img src="../screenshots/themes.gif" alt="Themes" width="480"></p>

## 10. Log out

**Menu > Display > Log Out on This Device** removes the session from this
Cardputer Zero. Your account is not touched.

## 11. Where the app keeps things

| Path | Contents |
|---|---|
| `~/.config/cyberspace/config.json` | Session token |
| `~/.config/cyberspace/ui.json` | Theme, text sizes, side menu, keys, audio |
| `~/.config/cyberspace/cache/` | Recent pages, for when the network drops |
| `~/.cache/cyberspace/` | Drafts and downloaded pictures |

## 12. Uninstall

```sh
sudo apt remove cyberspace
rm -rf ~/.config/cyberspace ~/.cache/cyberspace     # optional: your login and settings
```
