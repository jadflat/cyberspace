#!/usr/bin/env python3
"""Cyberspace: a small reader for cyberspace.online on the Cardputer Zero (official API v1, your own account).
Tab = the side menu takes up/down (Tab again goes back across); while focused, 1-8 pick an entry.
1-2 / 3-4 change the panel / HDMI text size and 5 the side panel. The printed arrows (f x z c)
work without Fn except while typing. Hold an arrow to keep moving.
Enter opens, Esc goes back; at the top, Esc again quits.
Lists: up/down (left/right a page), R refresh, N new entry. Entry: up/down scroll, N/P next/previous reply,
the -/+ keys (Sym+R / Sym+T) change the text size; Fn+1/2 change the panel size and Fn+3/4 the HDMI size.
R reply (to the marked one), B save, U author,
I pictures, C show hidden, Enter = menu. More pages: more.py. Screens: ui.py.
Writing: type, Enter = new line, Tab = send, Esc = cancel. The password is never kept, only the login token
(~/.config/cardputerzero/cyberspace.json, readable by you only)."""
VERSION = "0.8.11"
import hashlib, html, http.client, io, json, os, queue, re, socket, ssl, subprocess, sys, threading, time
import urllib.request
from shutil import which as shutil_which
from collections import OrderedDict
from datetime import datetime, timezone
from urllib.parse import parse_qs, quote, urlencode, urlsplit
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
from PIL import Image, ImageDraw, ImageFont

W, H = 320, 170
PICW = W - 12
HOST = "api.cyberspace.online"
PIC_HOSTS = ("bunker.cyberspace.online", "pub-6d312fed03304cce937c1e39e10a3500.r2.dev",
             "i.ytimg.com")                  # a song's YouTube thumbnail
CONF = os.path.expanduser("~/.config/cyberspace/config.json")
UI = os.path.expanduser("~/.config/cyberspace/ui.json")
OLD_CONF = os.path.expanduser("~/.config/cardputerzero/cyberspace.json")
OLD_UI = os.path.expanduser("~/.config/cardputerzero/cyberspace-ui.json")
CACHE = os.path.expanduser("~/.config/cyberspace/cache")
READS = os.path.expanduser("~/.config/cyberspace/reads.json")


def adopt(new, old):
    """First run after the settings move: copy the legacy file (never move it), 0600.

    Returns the path to read: the new one, or the legacy one if it cannot be copied
    (then writes fall back to it too, so the login and sizes are never lost)."""
    if os.path.exists(new):
        # a write that fell back to the legacy file leaves it newer: use that one, or the
        # next run would read the stale copy and silently lose the settings
        if os.path.exists(old) and os.path.getmtime(old) > os.path.getmtime(new):
            return old
        return new
    if not os.path.exists(old):
        return new
    try:
        os.makedirs(os.path.dirname(new), exist_ok=True)
        with open(old, "rb") as src:
            data = src.read()
        fd = os.open(new + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as dst:
            dst.write(data)
        os.replace(new + ".tmp", new)
        return new
    except OSError:
        return old


def write_json(path, obj, mode=None):
    """Atomic write; raises OSError (the caller falls back to the legacy path)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    if mode is None:
        with open(tmp, "w") as f:
            json.dump(obj, f)
    else:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        os.chmod(tmp, mode)
        with os.fdopen(fd, "w") as f:
            json.dump(obj, f)
    os.replace(tmp, path)
TOP, BOT, EDGE = 17, H - 15, 10
# the website's twelve themes: background, text, dim text, lines, accent (its code colour)
THEMES = {
    "Dark": ("000000", "efe5c0", "a89984", "3a3a3a", "e0a044"),
    "Light": ("efe5c0", "000000", "3a3a3a", "a89984", "994411"),
    "LCD": ("eaeae4", "000000", "3a3a3a", "9aa49d", "58625e"),
    "C64": ("2a2ab8", "cacaed", "7f7fd4", "6a6acd", "aaccff"),
    "VT320": ("170800", "ff9a10", "ff9100", "552f00", "ffa920"),
    "Matrix": ("000000", "90ca3d", "507022", "405a1b", "a0e044"),
    "Poetry": ("fefaf8", "222222", "666666", "d4c5a9", "2a2a2a"),
    "Brutalist": ("080810", "c0d0e8", "99a9bf", "242937", "c0d0e8"),
    "GRiD": ("120900", "ff9810", "d07c0d", "543108", "ffa810"),
    "Crypt": ("100202", "ee1100", "cf0000", "580101", "ff0000"),
    "Bubblegum": ("ffe4f1", "6b1a4a", "b86b93", "f5b5d1", "c71585"),
    "Top8": ("ffffff", "000000", "666666", "6699cc", "003399"),
    # terminals of our own
    "VT320 Green": ("00140a", "4dff88", "35c066", "0f5a2c", "a8ffc4"),
    "VT220 Green": ("000a00", "33ff33", "22b822", "0c4d0c", "8cff66"),
    "VT220 Amber": ("0c0600", "ffb000", "c48700", "573b00", "ffd35c"),
    "High contrast": ("000000", "ffffff", "b8b8b8", "404040", "ffd400")}
SIZES = {"Tiny": 8, "Tiny+": 9, "Small-": 10, "Small": 11, "Small+": 12,
         "Small++": 12, "Small+++": 12, "Normal": 13,
         "Normal+": 14, "Large": 15, "Large+": 16, "Huge": 17, "Huge+": 18, "Max": 19,
         "Max+": 20}
# Extra line spacing for a size: a font size is whole pixels, so the only thing between
# two neighbours is a taller line (Small++ = Small+'s letters with one more pixel of gap).
GAP = {"Small++": 1, "Small+++": 2}
VIEWS = ["Feed", "Topics", "Notices", "Saved", "More"]
VIEW_KEYS = ["feed", "topics", "notices", "saved", "more"]
# What the side menu may list: the five views, then the More sections.
MENU_KEYS = tuple(VIEW_KEYS + ["forums", "following", "friends", "watching", "mail", "chat",
                               "guilds", "notes", "programs", "new", "me", "search", "display", "apps",
                               "settings", "side", "help"])
MENU_DEFAULT = ["feed", "topics", "notices", "new", "saved", "search", "help", "more"]  # eight out of the box
MENU_084 = list(VIEW_KEYS) + ["search", "new", "help"]       # the default up to 0.8.4
MENU_PREV = list(VIEW_KEYS) + ["mail", "chat", "notes"]      # the first 0.7.4 default
MENU_MAX = 8                              # the HDMI side panel fits eight entries
KEYS_DEFAULT = {"up": "f", "down": "x", "left": "z", "right": "c"}   # the printed arrow keys
PREF = {"theme": "VT320", "size": "Normal+", "size_hdmi": "Normal", "hdmi": "on",
        "side": "on", "line": "normal", "view": 0, "pos": {}, "keys": dict(KEYS_DEFAULT),
        "preview": 2, "menu": list(MENU_DEFAULT), "pics": "on", "avatars": "on",
        "videoHd": "on",                     # the persistent HDMI player
        "videoHdPick": "",                   # "1" once chosen in Settings: before 0.8.4 "off" was only the default
        "videoSkipBlack": "on",              # start a video after its all-black opening (up to 3 s)
        "videoScreen": "",                   # "" = HDMI when connected, else "hdmi"/"panel" (Display)
        "videoKeep": "on",                   # Esc leaves a playing video playing
        "audio": "auto",
        "menuPick": ""}                      # "1" once the side menu was picked after the first log in
SIZE_KEY = "size"                                   # which preference the current screen uses
RAIN_GAP = .2                                       # rain stays still while a key burst is active
WARM_ITEMS = 120                                    # feed items cached while the intro plays
MAXLEN = 32768
SHIFT = {"1": "!", "2": "@", "3": "#", "4": "$", "5": "%", "6": "^", "7": "&", "8": "*", "9": "(", "0": ")",
         "minus": "_", "equal": "+", "comma": "<", "dot": ">", "slash": "?", "semicolon": ":",
         "apostrophe": '"', "leftbrace": "{", "rightbrace": "}", "backslash": "|", "grave": "~"}
PLAIN = {"minus": "-", "equal": "=", "comma": ",", "dot": ".", "slash": "/", "semicolon": ";",
         "apostrophe": "'", "leftbrace": "[", "rightbrace": "]", "backslash": "\\", "grave": "`", "space": " "}
# The Cardputer Zero's printed blue symbols: the kernel swaps to its Sym keymap, so these names arrive
# only for the Sym layer. The table is /usr/share/keymaps/tca8418_keypad_m5stack_keymap.map.
SYM = {"leftbrace": "!", "rightbrace": "@", "semicolon": "#", "apostrophe": "$", "grave": "%",
       "backslash": "^", "comma": "&", "dot": "*", "slash": "(", "muhenkan": ")",
       "kpasterisk": "~", "numlock": "`", "scrolllock": "_",
       "kp7": "-", "kp8": "+", "kp9": "=",
       "kpminus": "[", "kp4": "]", "kp5": "{", "kp6": "}",
       "kp1": ";", "kp2": ":", "kp3": "'", "kp0": '"',
       "kpdot": "<", "zenkakuhankaku": ">",
       "102nd": "\\", "ro": "|",
       "katakana": ",", "hiragana": ".", "katakanahiragana": "/", "henkan": "?"}
PIC = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?[^)]*\)")
CUR = "\u2588"


def mix(a, b, k):
    return tuple(round(x + (y - x) * k) for x, y in zip(a, b))


def set_theme(name):
    global BG, FG, DIM, LINE, CODE, SEL, BAD, SONG, NOTE_FG
    name = name if name in THEMES else "VT320"
    PREF["theme"] = name
    BG, FG, DIM, LINE, CODE = [tuple(bytes.fromhex(x)) for x in THEMES[name]]
    SEL = mix(BG, FG, .17)
    BAD = (255, 120, 110) if sum(BG) < 380 else (190, 20, 20)
    SONG = CODE if CODE != FG else mix(FG, (255, 255, 255) if sum(BG) < 380 else (0, 0, 0), .5)
    # the music note: a warm accent, never the theme's own hue (a green theme stays green otherwise)
    NOTE_FG = (255, 176, 48) if sum(BG) < 380 else (146, 78, 0)


def set_size(name, key=None):
    """Sets one screen's text size. key=None means the screen being used now; the other
    screen only stores the name (ui.setup() applies it when that screen is drawn)."""
    global F, FB, LH, COLS, TOP, BOT
    key = key or SIZE_KEY
    name = name if name in SIZES else "Normal"
    PREF[key] = name
    if key != SIZE_KEY:
        return
    p = SIZES[name]
    gap = {"tight": max(1, p * 15 // 100), "normal": max(3, p * 27 // 100),
           "loose": max(4, p * 40 // 100)}.get(PREF.get("line", "normal"), max(3, p * 27 // 100))
    gap += GAP.get(name, 0)
    F, FB, LH = mono(False, p), mono(True, p), p + gap
    if H < 300:                          # the small panel: the heavier face reads better
        F = mono(True, p)
    COLS = int((W - EDGE) / F.getlength("M"))
    if H < 300:                          # the panel's bars: hint line + the 4-8 labels
        TOP = max(17, LH + 3)
        BOT = H - max(15, LH + 2)


def look():
    """What a wrapped layout depends on: two screens keep one layout each."""
    return (W, H, COLS, LH, PREF["theme"])


DRAFT = os.path.expanduser("~/.cache/cyberspace/drafts.json")
AUDIO_DIR = os.path.expanduser("~/.cache/cyberspace/audio")
PICS = os.path.expanduser("~/.cache/cyberspace/pics")


def _drafts():
    try:
        with open(DRAFT) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def draft_get(key):
    return str(_drafts().get(key) or "")


def draft_set(key, text):
    d = _drafts()
    if text.strip():
        d[key] = text
    else:
        d.pop(key, None)
    try:
        os.makedirs(os.path.dirname(DRAFT), exist_ok=True)
        write_json(DRAFT, d, 0o600)
    except OSError:
        pass


def draft_clear(key):
    d = _drafts()
    if key in d:
        d.pop(key)
        try:
            os.makedirs(os.path.dirname(DRAFT), exist_ok=True)
            write_json(DRAFT, d, 0o600)
        except OSError:
            pass


def draft_wipe():
    """Logging out: no unsent text stays for the next account."""
    try:
        os.remove(DRAFT)
    except OSError:
        pass


def side_on():
    """Whether the HDMI view shows its left tab panel."""
    return PREF.get("side", "on") != "off"


def set_side(on):
    PREF["side"] = "on" if on else "off"
    save_ui()


def pics_on():
    """Whether the HDMI feed reserves a thumbnail column for picture entries."""
    return PREF.get("pics", "on") != "off"


def set_pics(on):
    PREF["pics"] = "on" if on else "off"
    save_ui()


def avatars_on():
    """Whether profile pictures are drawn beside author names."""
    return PREF.get("avatars", "on") != "off"


def set_avatars(on):
    PREF["avatars"] = "on" if on else "off"
    save_ui()


# ---- audio out: pin the player's output so an HDMI modeset cannot move it
BT_MAC = "B8:D5:0B:D2:78:C4"            # the paired JBL speaker
AUDIO_NAMES = {"auto": "Auto (system default)",
               "bt-usb": "Bluetooth (USB radio)",
               "bt-int": "Bluetooth (Internal radio)",
               "hdmi": "HDMI",
               "builtin": "Built-in speaker"}
_AUDIO_T, _AUDIO_S = 0.0, None


def audio_name():
    return AUDIO_NAMES.get(PREF.get("audio", "auto"), AUDIO_NAMES["auto"])


def set_audio(v):
    PREF["audio"] = v if v in AUDIO_NAMES else "auto"
    save_ui()


def _sinks():
    """The PipeWire sink names (cached 5 s: the Display line and each player read them)."""
    global _AUDIO_T, _AUDIO_S
    now = time.time()
    if _AUDIO_S is not None and now - _AUDIO_T < 5:
        return _AUDIO_S
    out = []
    try:
        r = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True,
                           text=True, timeout=3)
        for line in (r.stdout or "").splitlines():
            f = line.split("\t")
            if len(f) > 1 and f[1]:
                out.append(f[1])
    except Exception:
        pass
    _AUDIO_T, _AUDIO_S = now, out
    return out


def _find_sink(v):
    sinks = _sinks()
    if v in ("bt-usb", "bt-int"):
        return next((s for s in sinks if "bluez_output" in s), "")
    if v == "hdmi":
        return next((s for s in sinks if "hdmi" in s), "")
    if v == "builtin":
        return (next((s for s in sinks if "stereo-fallback" in s), "")
                or next((s for s in sinks if "hdmi" not in s and "bluez" not in s), ""))
    return ""


def audio_device():
    """The mpv --audio-device string for the chosen output, or '' (follow the default)."""
    if PREF.get("audio", "auto") == "auto":
        return ""
    s = _find_sink(PREF["audio"])
    return ("pipewire/" + s) if s else ""


def _bt_connect(hci):
    """Connect the JBL through one radio (hci0 internal, hci1 USB)."""
    dev = "/org/bluez/%s/dev_%s" % (hci, BT_MAC.replace(":", "_"))
    try:
        subprocess.run(["busctl", "call", "org.bluez", dev, "org.bluez.Device1", "Connect"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6)
    except Exception:
        pass


def audio_apply():
    """Make the chosen output the system default (and connect the chosen BT radio)."""
    v = PREF.get("audio", "auto")
    if v == "auto":
        return True
    if v in ("bt-usb", "bt-int"):
        _bt_connect("hci1" if v == "bt-usb" else "hci0")
    global _AUDIO_T
    _AUDIO_T = 0.0                      # the sink list may have just changed
    s = _find_sink(v)
    if not s:
        return False
    try:
        subprocess.run(["pactl", "set-default-sink", s], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=3)
    except Exception:
        return False
    return True


VOL = None                              # the system sink volume percent (the header shows it)


def vol_read():
    """Read the default sink's volume into VOL (None when it cannot be read)."""
    global VOL
    try:
        r = subprocess.run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"],
                           capture_output=True, text=True, timeout=2)
        m = re.search(r"(\d+)%", r.stdout or "")
        VOL = int(m.group(1)) if m else None
    except Exception:
        VOL = None
    return VOL


def volume(delta):
    """6/7: the system sink volume (whatever the Audio Out is: JBL, HDMI, built-in)."""
    global VOL
    try:
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@",
                        ("+%d%%" if delta > 0 else "-%d%%") % abs(delta)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
    except Exception:
        return None
    return vol_read()


def keys_now():
    """The four arrow keys, cleaned: unique, each action with a key ('' = none)."""
    m = PREF.get("keys") if isinstance(PREF.get("keys"), dict) else {}
    out, used = {}, set()
    for a, d in KEYS_DEFAULT.items():
        v = m.get(a) if isinstance(m, dict) else None
        if not isinstance(v, str) or not v or v in used:
            v = d if d not in used else ""
        out[a] = v
        if v:
            used.add(v)
    return out


def keymap():
    """Physical key name -> direction, from the four choices in Settings > Display."""
    return {v: a for a, v in keys_now().items() if v}


def set_key(action, key):
    """Assign one physical key to a direction; the key's old owner takes the old key."""
    if action not in KEYS_DEFAULT or not isinstance(key, str) or not key:
        return
    m = keys_now()
    old = m.get(action, "")
    for a, v in list(m.items()):
        if a != action and v == key:
            m[a] = old
            break
    m[action] = key
    PREF["keys"] = m
    save_ui()


def menu_keys():
    """The side menu's entries in order: valid keys only, no duplicates, at most MENU_MAX."""
    m = PREF.get("menu")
    if not isinstance(m, list):
        return list(MENU_DEFAULT)
    out = []
    for k in m:
        if isinstance(k, str) and k in MENU_KEYS and k not in out and len(out) < MENU_MAX:
            out.append(k)
    return out


def set_menu(keys):
    """Save the side menu's entries and their order."""
    PREF["menu"] = [k for k in keys if k in MENU_KEYS][:MENU_MAX]
    save_ui()


def save_ui():
    for path in (UI, OLD_UI):                 # the legacy path is a fallback, not the default
        try:
            write_json(path, PREF)
            return
        except OSError:
            pass


def load_ui():
    try:
        with open(adopt(UI, OLD_UI)) as f:
            d = json.load(f)
        PREF.update({k: str(d[k]) for k in PREF if k in d and k not in ("keys", "pos", "menu")})
        if isinstance(d.get("keys"), dict):
            PREF["keys"] = d["keys"]
        if isinstance(d.get("pos"), dict):
            PREF["pos"] = d["pos"]
        if isinstance(d.get("menu"), list):
            PREF["menu"] = d["menu"]
            if PREF["menu"] in (VIEW_KEYS, MENU_PREV, MENU_084):  # the old defaults grow/update
                PREF["menu"] = list(MENU_DEFAULT)
                save_ui()
        PREF["keys"] = keys_now()                # drop missing/duplicate entries
        if not d.get("videoHdPick"):             # a saved "off" was the old default, not a choice
            PREF["videoHd"] = "on"
        if "size_hdmi" not in d:                 # first run after the split: inherit the panel's size
            PREF["size_hdmi"] = PREF["size"]
    except (OSError, ValueError, TypeError):
        pass
    set_theme(PREF["theme"])
    set_size(PREF[SIZE_KEY])


FONTS = {}


def mono(bold=False, px=11):
    """A font, kept: the two screens swap sizes often and building fonts is slow."""
    key = (bool(bold), int(px))
    f = FONTS.get(key)
    if f is None:
        n = "DejaVuSansMono-Bold.ttf" if bold else "DejaVuSansMono.ttf"
        for p in ("/usr/share/fonts/truetype/dejavu/" + n, n):
            try:
                f = ImageFont.truetype(p, px)
                break
            except OSError:
                pass
        FONTS[key] = f or ImageFont.load_default()
    return FONTS[key]


_GLYPHS = {}
_WORDS = {}
_MONO = {}


def _glyph(font, ch):
    """One glyph's L mask, its ink stencil and bearing, cached per font."""
    key = (id(font), ch)
    g = _GLYPHS.get(key)
    if g is None:
        core, off = font.getmask2(ch, mode="L")
        g = Image.Image()._new(core)
        adv = font.getlength("M")
        ink = g.point(lambda v: 255 if v else 0)      # where the glyph puts ink
        wide = off[0] < 0 or off[0] + g.width > adv    # may reach into a neighbour's cell
        _GLYPHS[key] = (g, ink, off[0], off[1], wide, font.getlength(ch))
        g = _GLYPHS[key]
        if len(_GLYPHS) > 4000:
            _GLYPHS.clear()
    return g


def _mono(font):
    ok = _MONO.get(id(font))
    if ok is None:
        adv = font.getlength("M")
        ok = _MONO[id(font)] = adv > 0 and font.getlength("i") == adv
    return ok


def _word(font, word, phase):
    """A word's mask for one pen phase: its glyphs at the same integer positions a full
    line would use.  Cached, so repeated words cost one paste, not FreeType."""
    key = (id(font), word, phase)
    w = _WORDS.get(key)
    if w is None:
        adv = font.getlength("M")
        a64 = int(round(adv * 64))
        asc, desc = font.getmetrics()
        m = Image.new("L", (int(len(word) * adv) + 16, asc + desc + 2), 0)
        base = (phase + 32) >> 6
        prev_wide = False
        for k, ch in enumerate(word):
            g, ink, dx, dy, wide, cw = _glyph(font, ch)
            if cw != adv:                            # a wide/emoji glyph: let Pillow place it
                return None
            pos = (((phase + k * a64 + 32) >> 6) - base) + dx
            if wide or prev_wide:
                m.paste(g, (pos, dy), ink)           # do not erase a neighbour's overhang
            else:
                m.paste(g, (pos, dy))
            prev_wide = wide
        w = _WORDS[key] = (m, m.point(lambda v: 255 if v else 0))
        if len(_WORDS) > 4000:
            _WORDS.clear()
    return w


_RULE = set(range(0x2500, 0x25A0)) | set(range(0x2550, 0x256D)) | set(range(0x2580, 0x25A0))


def _compose(font, text):
    """A line's L mask built from cached words, so a new string costs a few pastes.

    Only for monospaced fonts (the app's DejaVu Sans Mono); the pen is rounded like
    Pillow's own renderer. None means the caller uses Pillow's text instead.

    Box-drawing/block characters overlap their neighbours' cells; Pillow composites
    that ink and a replace-paste would drop a pixel at every join, so those strings
    go through Pillow. They are rules and separators, a handful per screen."""
    if not _mono(font):
        return None
    if any(ord(ch) in _RULE for ch in text):
        return None
    adv = font.getlength("M")
    a64 = int(round(adv * 64))
    asc, desc = font.getmetrics()
    w = int(font.getlength(text)) + 4
    if w <= 0:
        return None
    m = Image.new("L", (w, asc + desc + 2), 0)
    i, n = 0, len(text)
    while i < n:
        if text[i] == " ":
            i += 1
            continue
        j = i
        while j < n and text[j] != " ":
            j += 1
        got = _word(font, text[i:j], (i * a64) % 64)
        if got is None:
            return None
        m.paste(got[0], ((i * a64 + 32) >> 6, 0), got[1])
        i = j
    return m


class FastDraw(ImageDraw.ImageDraw):
    """Keeps the last lines of text as ready shapes, notes what each frame drew (the screen then
    compares only those boxes), and builds the rain mask from the same glyphs and shapes."""
    cache, MAX = OrderedDict(), 600
    lens = {}

    def __init__(self, im, mode=None, mask=None):
        super().__init__(im, mode)
        self.ops, self.off = [], (0, 0)
        self.mask = mask
        self.md = ImageDraw.Draw(mask) if mask is not None else None
        self.clip = None

    def _clipped(self, box):
        x0, y0, x1, y1 = box
        if self.clip is not None:
            c = self.clip
            x0, y0 = max(x0, c[0]), max(y0, c[1])
            x1, y1 = min(x1, c[2]), min(y1, c[3])
        return x0, y0, x1, y1

    def textlength(self, s, font=None, **k):
        key = (s, id(font))
        v = self.lens.get(key)
        if v is None:
            if len(self.lens) > 4000:
                self.lens.clear()
            v = self.lens[key] = font.getlength(s)
        return v

    def _hit(self, key, box):
        x0, y0, x1, y1 = (int(round(v)) for v in box)
        ox, oy = self.off
        self.ops.append((key, (x0 + ox, y0 + oy, x1 + ox, y1 + oy)))

    def touch(self, box, key=None):
        """A part drawn straight into the picture (a pasted picture), not through text/rectangle."""
        b = tuple(int(round(v)) for v in box)
        self._hit(key or ("p", b), b)
        if self.md is not None:
            ox, oy = self.off
            b = self._clipped((b[0] + ox, b[1] + oy, b[2] + ox, b[3] + oy))
            if b[2] > b[0] and b[3] > b[1]:
                self.md.rectangle((b[0], b[1], b[2] - 1, b[3] - 1), fill=255)

    def text(self, xy, text, fill=None, font=None, *a, **k):
        if not text.strip():
            return
        key = (text, font)
        m = self.cache.get(key)
        if m is None:
            m = _compose(font, text)
            if m is None:
                m = Image.new("L", (int(font.getlength(text)) + 4, sum(font.getmetrics()) + 2))
                ImageDraw.Draw(m).text((0, 0), text, font=font, fill=255)
            self.cache[key] = m
            if len(self.cache) > self.MAX:
                self.cache.popitem(last=False)
        else:
            self.cache.move_to_end(key)
        x, y = round(xy[0]), round(xy[1])
        self.bitmap((x, y), m, fill=fill)
        self._hit(("t", x, y, text, id(font), fill), (x, y, x + m.width, y + m.height))
        if self.mask is not None and fill is not None:
            ox, oy = self.off
            v = 255                            # text never lets the rain through, even BG-on-bar text
            x0, y0, x1, y1 = self._clipped((x + ox, y + oy, x + ox + m.width, y + oy + m.height))
            if x1 > x0 and y1 > y0:
                if (x0, y0, x1, y1) == (x + ox, y + oy, x + ox + m.width, y + oy + m.height):
                    self.mask.paste(v, (x + ox, y + oy), m)
                else:
                    self.mask.paste(v, (x0, y0), m.crop((x0 - x - ox, y0 - y - oy, x1 - x - ox, y1 - y - oy)))

    def rectangle(self, xy, fill=None, outline=None, width=1, **k):
        super().rectangle(xy, fill=fill, outline=outline, width=width, **k)
        b = _rect(xy)
        self._hit(("r", b, fill, outline, width), (b[0] - width, b[1] - width, b[2] + width + 1, b[3] + width + 1))
        if self.md is not None:
            ox, oy = self.off
            b = self._clipped((b[0] + ox, b[1] + oy, b[2] + ox, b[3] + oy))
            if b[2] > b[0] and b[3] > b[1]:
                self.md.rectangle((b[0], b[1], b[2] - 1, b[3] - 1), fill=_mval(fill), outline=_mval(outline), width=width)

    def line(self, xy, fill=None, width=1, **k):
        super().line(xy, fill=fill, width=width, **k)
        b = _seg(xy, width)
        self._hit(("l", b, fill, width), b)
        if self.md is not None:
            ox, oy = self.off
            b = self._clipped((b[0] + ox, b[1] + oy, b[2] + ox, b[3] + oy))
            if b[2] > b[0] and b[3] > b[1]:
                if isinstance(xy[0], (tuple, list)):
                    pts = [(p[0] + ox, p[1] + oy) for p in xy]
                else:
                    pts = [(xy[i] + ox, xy[i + 1] + oy) for i in range(0, len(xy), 2)]
                if self.clip is not None:
                    c = self.clip
                    pts = [(min(max(px, c[0]), c[2] - 1), min(max(py, c[1]), c[3] - 1)) for px, py in pts]
                self.md.line(pts, fill=_mval(fill), width=width)


def _mval(c):
    """The rain mask value for a fill: background lets the rain through, anything else hides it."""
    if c is None:
        return None
    try:
        return 0 if tuple(c) == BG else 255
    except TypeError:
        return 255



def _rect(xy):
    """(x0, y0, x1, y1) from ImageDraw's flat or two-point rectangle coordinates."""
    if len(xy) == 2 and isinstance(xy[0], (tuple, list)):
        (a, b), (c, d) = xy
    else:
        a, b, c, d = xy
    return (min(a, c), min(b, d), max(a, c), max(b, d))


def _seg(xy, width):
    """The box a line (or polyline) touches."""
    pts = xy if len(xy) and isinstance(xy[0], (tuple, list)) else [(xy[i], xy[i + 1]) for i in range(0, len(xy), 2)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs) - width, min(ys) - width, max(xs) + width + 1, max(ys) + width + 1)


UF, UFB, UCOLS = mono(), mono(True), 44      # the bars keep one size
load_ui()


class Err(Exception):
    def __init__(self, msg, status=0):
        super().__init__(msg)
        self.status = status


import cache                                    # after Err: cache imports it
import unread
import threads

_PIC, _PIC_LOCK = None, threading.Lock()


def picstore():
    """The one picture store (32 MB on disk), made for the PICS path in use."""
    global _PIC
    d = os.path.expanduser(str(PICS))
    with _PIC_LOCK:
        if _PIC is None or _PIC.dir != d:
            _PIC = cache.PicStore(d)
            _PIC.prune()                         # keep the directory small from the start
        return _PIC


class Api:
    """One kept connection, used only by the worker thread."""
    def __init__(self):
        self.tok, self.ref, self.con = None, None, None
        try:
            with open(adopt(CONF, OLD_CONF)) as f:
                d = json.load(f)
            self.tok, self.ref = d.get("idToken"), d.get("refreshToken")
        except (OSError, ValueError, AttributeError):
            pass

    def save(self):
        d = {"idToken": self.tok, "refreshToken": self.ref}
        for path in (CONF, OLD_CONF):          # legacy only if the new directory is unwritable
            try:
                write_json(path, d, 0o600)
                return
            except OSError:
                pass

    def logout(self):
        self.tok = self.ref = None
        for path in (CONF, OLD_CONF):             # the legacy copy would be adopted back
            try:
                os.remove(path)
            except OSError:
                pass

    def drop(self):
        if self.con:
            self.con.close()
        self.con = None

    def raw(self, method, path, body, auth):
        hd = {"Accept": "application/json", "User-Agent": "cardputer-cyberspace/" + VERSION}
        if body is not None:
            hd["Content-Type"] = "application/json"
        if auth:
            hd["Authorization"] = "Bearer " + (self.tok or "")
        data = None if body is None else json.dumps(body).encode()
        if method != "GET":
            self.drop()                  # a write goes once, on a fresh connection: never sent twice
        again = self.con is not None
        while True:
            try:
                if self.con is None:
                    self.con = http.client.HTTPSConnection(HOST, timeout=15, context=ssl.create_default_context())
                self.con.request(method, path, data, hd)
                r = self.con.getresponse()
                b = r.read()
                break
            except (OSError, http.client.HTTPException) as e:
                self.drop()
                if again:                # the kept connection had gone stale
                    again = False
                    continue
                if isinstance(e, socket.gaierror):
                    raise Err("No network")
                raise Err("No answer" + ("" if method == "GET" else " (it may have been sent)"))
        try:
            j = json.loads(b or b"{}")
        except ValueError:
            j = {}
        if not isinstance(j, dict):
            j = {}
        if r.status >= 400:
            e = j.get("error")
            m = e.get("message") if isinstance(e, dict) else None
            if r.status == 429:
                m = "Too many requests: wait a minute"
            raise Err(str(m or f"Error {r.status}"), r.status)
        return j

    def call(self, method, path, body=None, **q):
        p = "/v1" + path
        q = {k: v for k, v in q.items() if v is not None}
        if q:
            p += "?" + urlencode(q)
        try:
            return self.raw(method, p, body, True)
        except Err as e:
            if e.status != 401 or not self.ref:
                raise
        self.tok_refresh()
        return self.raw(method, p, body, True)

    def tok_refresh(self):
        try:
            d = self.raw("POST", "/v1/auth/refresh", {"refreshToken": self.ref}, False).get("data") or {}
        except Err as e:
            if e.status in (400, 401, 403):      # really refused; a network fault keeps the login
                self.logout()
                raise Err("Logged out: log in again", 401)
            raise
        self.tok, self.ref = d.get("idToken"), d.get("refreshToken") or self.ref
        self.save()

    def renew(self, old):
        """A new token if the one a stream used is still the current one."""
        if self.tok == old:
            self.tok_refresh()

    def login(self, email, pw):
        d = self.raw("POST", "/v1/auth/login", {"email": email, "password": pw}, False).get("data") or {}
        if not d.get("idToken"):
            raise Err("Login failed")
        self.tok, self.ref = d["idToken"], d.get("refreshToken")
        self.save()

    def picture(self, url, pw=0, ph=400):
        u = urlsplit(url)
        if u.scheme != "https" or u.hostname not in PIC_HOSTS:
            raise Err("picture is on another site")
        pw = pw or PICW
        store = picstore()
        gen = store.gen
        key = store.key(url, pw)
        hit = store.get(key)                   # offline and cached pictures still show
        if hit is not None:
            return hit
        c = http.client.HTTPSConnection(u.hostname, timeout=15, context=ssl.create_default_context())
        try:
            c.request("GET", u.path + ("?" + u.query if u.query else ""),
                      headers={"User-Agent": "cardputer-cyberspace/" + VERSION})
            r = c.getresponse()
            b = r.read(3_000_001)
            if r.status != 200:
                raise Err(f"picture: error {r.status}")
            im = Image.open(io.BytesIO(b))
            im.draft("RGB", (pw * 2, pw * 2))      # a JPEG decodes small
            if len(b) > 3_000_000 or im.width * im.height > 6_000_000:
                raise Err("picture too big")
            if im.width > pw or im.height > ph:
                im.thumbnail((pw, ph))
            im = im.convert("RGBA")
            out = Image.new("RGB", im.size, BG)
            out.paste(im, mask=im.getchannel("A"))
            store.put(key, out, gen)               # clear() drops a fetch that started before it
            return out
        except Err:
            raise
        except Exception:
            raise Err("picture can't be shown")
        finally:
            c.close()


DITHER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5]


def raster(im, opts, fg=None, bg=None):
    """As the website: dithered in the theme's two colours, unless imageColor is on.

    fg/bg: the theme pair to dither with, for a caller off the main thread (the globals
    may change under it); the defaults are the current theme."""
    if opts.get("imageColor"):
        return im
    fg = FG if fg is None else fg
    bg = BG if bg is None else bg
    k = {"rough": 4, "medium": 3, "sharp": 2, "crisp": 1}.get(opts.get("imagePixelSize"), 2)
    w, h = max(1, im.width // k), max(1, im.height // k)
    g = im.convert("L").resize((w, h))
    tile = Image.new("L", (4, 4))
    tile.putdata([x * 16 + 8 for x in DITHER])
    t = Image.new("L", (w, h))
    for y in range(0, h, 4):
        for x in range(0, w, 4):
            t.paste(tile, (x, y))
    from PIL import ImageChops
    m = ImageChops.subtract(g, t).point(lambda v: 255 if v else 0)
    hi, lo = (fg, bg) if sum(bg) < sum(fg) else (bg, fg)
    out = Image.new("RGB", (w, h), lo)
    out.paste(hi, (0, 0, w, h), m)
    return out.resize((w * k, h * k), 0)


_GLYPHS, _NOTDEF = {}, []


def _showable(ch):
    """Whether the text font has a glyph for ch: a missing one draws the same box as .notdef,
    which is how emoji became rows of blocks."""
    hit = _GLYPHS.get(ch)
    if hit is None:
        f = next((ImageFont.truetype(p, 13)
                  for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
                            "C:/Windows/Fonts/consola.ttf", "DejaVuSansMono.ttf")
                  if os.path.exists(p)), None)
        if f is None:
            return True

        def ink(c):
            im = Image.new("L", (32, 32), 0)
            ImageDraw.Draw(im).text((0, 0), c, font=f, fill=255)
            return im.tobytes()
        try:
            if not _NOTDEF:
                _NOTDEF.append(ink("\uffff"))
            hit = ink(ch) != _NOTDEF[0]
        except Exception:
            hit = True
        _GLYPHS[ch] = hit
    return hit


def audio_get(url, progress=None):
    """Download an audio attachment once (https only); its cached path.
    progress(got, total) is called while it arrives (total 0 when the server does not say)."""
    u = urlsplit(str(url))
    if u.scheme != "https" or not u.hostname:
        raise Err("audio is not https")
    os.makedirs(AUDIO_DIR, exist_ok=True)
    ext = os.path.splitext(u.path)[1][:5] or ".mp3"
    p = os.path.join(AUDIO_DIR, hashlib.sha1(str(url).encode()).hexdigest() + ext)
    if os.path.exists(p) and os.path.getsize(p):
        return p
    req = urllib.request.Request(str(url), headers={"User-Agent": "cardputer-cyberspace/" + VERSION})
    with urllib.request.urlopen(req, timeout=20, context=ssl.create_default_context()) as r:
        total = int(r.headers.get("Content-Length") or 0)
        got, buf = 0, []
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            got += len(chunk)
            if got > 20_000_000:
                raise Err("audio too big")
            buf.append(chunk)
            if progress:
                progress(got, total)
        data = b"".join(buf)
    tmp = p + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, p)
    return p


def is_yt(url):
    """A YouTube (or youtu.be) link: yt-dlp can give its audio stream."""
    h = (urlsplit(str(url)).hostname or "").lower()
    return h.endswith(("youtube.com", "youtu.be", "youtube-nocookie.com"))


def yt_id(url):
    """The video id of a YouTube link, or ""."""
    u = urlsplit(str(url))
    h = (u.hostname or "").lower()
    if h.endswith("youtu.be"):
        return u.path.strip("/").split("/")[0]
    if h.endswith(("youtube.com", "youtube-nocookie.com")):
        if u.path.rstrip("/") == "/watch":
            return parse_qs(u.query).get("v", [""])[0]
        seg = u.path.strip("/").split("/")
        if len(seg) > 1 and seg[0] in ("embed", "shorts", "live", "v"):
            return seg[1]
    return ""


def yt_thumb(url):
    """A YouTube link's preview picture, or "" (not a YouTube link)."""
    i = yt_id(url)
    return "https://i.ytimg.com/vi/%s/mqdefault.jpg" % i if i else ""


def is_song(e):
    """A post of a song: an audio attachment, or a YouTube link (the player plays both)."""
    a = e.get("attachments") if isinstance(e, dict) else None
    for x in a if isinstance(a, list) else ():
        if isinstance(x, dict) and x.get("type") == "audio" and x.get("src"):
            return True
    text = str(e.get("content") or "") if isinstance(e, dict) else ""
    return "youtu" in text.lower() and any(is_yt(u) for u in re.findall(r"https?://[^\s<>()\[\]]+", text))


def song_thumb(e):
    """A song's own preview picture: its YouTube thumbnail, or ""."""
    a = e.get("attachments") if isinstance(e, dict) else None
    for x in a if isinstance(a, list) else ():
        if isinstance(x, dict) and x.get("type") == "audio" and x.get("src"):
            t = yt_thumb(x["src"])
            if t:
                return t
    text = str(e.get("content") or "") if isinstance(e, dict) else ""
    if "youtu" in text.lower():
        for u in re.findall(r"https?://[^\s<>()\[\]]+", text):
            t = yt_thumb(u)
            if t:
                return t
    return ""


def yt_url(url):
    """The audio stream URL of a YouTube link, through yt-dlp (installed with the app)."""
    r = subprocess.run(["yt-dlp", "-f", "bestaudio", "-g", "--no-playlist", str(url)],
                       capture_output=True, text=True, timeout=60)
    lines = (r.stdout or "").strip().splitlines()
    if r.returncode != 0 or not lines:
        why = ((r.stderr or "").strip().splitlines() or ["yt-dlp failed"])[-1][:40]
        raise Err(why)
    return lines[0]


def clean(s):
    """Text that the font can show: entities decoded, no control characters or missing glyphs."""
    s = html.unescape(str(s or "")).replace("\r\n", "\n").replace("\t", "  ")
    s = re.sub("[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufe00-\ufe0f]", "", s)
    return "".join(c for c in s if c == "\n" or (ord(c) >= 32 and _showable(c)))


def wrap(s, n=0):
    n = n or COLS
    out = []
    for para in s.split("\n"):
        while len(para) > n:
            k = para.rfind(" ", 1, n + 1)
            if k < n // 3:
                out.append(para[:n])
                para = para[n:]
            else:
                out.append(para[:k])
                para = para[k + 1:]
        out.append(para)
    return out


def ago(t):
    try:
        s = (datetime.now(timezone.utc) - datetime.fromisoformat(str(t).replace("Z", "+00:00"))).total_seconds()
    except (ValueError, TypeError):
        return ""
    for n, u in ((86400 * 365, "y"), (86400, "d"), (3600, "h"), (60, "m")):
        if s >= n:
            return f"{int(s // n)}{u}"
    return "now"


def inline(s):
    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)[^)]*\)", lambda m: m[1] if m[1] == m[2] else f"{m[1]} <{m[2]}>", s)
    s = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"\1", s)
    return re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"\1", s)


def md(text):
    """Markdown to a list of ("t", text, colour, bold) and ("p", url, alt)."""
    out, code = [], False

    def words(ln):
        ln = ln.rstrip()
        if re.match(r"\s*#{1,6}\s", ln):
            out.extend(("t", x, FG, True) for x in wrap(inline(ln.lstrip(" #"))))
        elif ln.startswith(">"):
            out.extend(("t", "\u2502 " + x, DIM, False) for x in wrap(inline(re.sub(r"^[>\s]+", "", ln)), COLS - 2))
        elif re.match(r"\s*([-*_])(\s*\1){2,}\s*$", ln):
            out.append(("t", "\u2500" * COLS, LINE, False))
        else:
            ln = re.sub(r"^(\s*)[-*+] ", "\\1\u2022 ", ln)
            out.extend(("t", x, FG, False) for x in wrap(inline(ln)))

    for ln in clean(text).strip().split("\n"):
        if ln.lstrip().startswith("```"):
            code = not code
        elif code:
            out.extend(("t", ln[k:k + COLS], CODE, False) for k in range(0, max(1, len(ln)), COLS))
        else:
            pos = 0
            for m in PIC.finditer(ln):
                if ln[pos:m.start()].strip():
                    words(ln[pos:m.start()])
                out.append(("p", m[2], m[1]))
                pos = m.end()
            if pos == 0 or ln[pos:].strip():
                words(ln[pos:])
    return out


def pics(e):
    a = e.get("attachments")
    return [x["src"] for x in (a if isinstance(a, list) else [])
            if isinstance(x, dict) and x.get("type") == "image" and x.get("src")]


def hidden(e):
    return bool(e.get("contentWarning") or e.get("isNSFW"))


def warn(e):
    return "CW: " + clean(e["contentWarning"]) if e.get("contentWarning") else "NSFW"


def summary(e):
    if hidden(e):
        return warn(e)
    t = PIC.sub("[picture]", clean(e.get("content")))
    t = inline(re.sub(r"\s+", " ", t)).strip()
    a = e.get("attachments")
    for x in a if isinstance(a, list) else []:
        if isinstance(x, dict) and x.get("type") == "audio":
            who = clean(f"{x.get('artist') or ''} - {x.get('title') or ''}").strip(" -")
            if not who:
                who = os.path.basename(urlsplit(str(x.get("src") or "")).path) or "audio"
            t = ("\u266a " + who + ("  " + t if t else "")).strip()   # the preview is never blank for music
            break
    return t or ("[picture]" if pics(e) else "")


def rows_of(r):
    d = r.get("data")
    return [x for x in d if isinstance(x, dict) and not x.get("deleted")] if isinstance(d, list) else []


def cached_call(app, method, path, body=None, **q):
    """A fresh answer already on disk, or None: paging re-reads what it has (R stays fresh)."""
    c = getattr(app, "cache", None)
    if c is None:
        return None
    return c.get(c.key(method, path, q, body))


def new_entry(app):
    import more
    return more.new_entry(app)


class List:
    """A list from the API, 20 at a time. row(item) = (header, right, line 1, line 2)."""
    def __init__(self, app, title, path, row, open_, extra=None, page="cursor", keys=None, tip="", pick=None, fill=None, size=20):
        self.fill = fill                 # called for each row on the screen
        self.app, self.title, self.path, self.row, self.open = app, title, path, row, open_
        self.extra, self.pagekey, self.keys, self.tip, self.pick = extra or {}, page, keys or {}, tip, pick
        self.size = max(1, min(100, int(size)))   # items per request (the feed asks 50)
        self.fscroll = 0                 # Full post mode: the one scroll both screens show
        self.items, self.sel, self.top = [], 0, 0
        self.tops = {}
        self.rcache = {}
        self.cursor, self.busy, self.loaded, self.err, self.gen = None, False, False, "", 0

    def load(self, more=False):
        if self.busy or (more and not self.cursor):
            return
        self.busy, self.err = True, ""
        cur = self.cursor if more else None
        self.gen += 1
        g = self.gen
        if not more and hasattr(self.app, "thumbs"):
            self.app.thumbs.clear_failed()        # re-opening a list retries a failed picture
        q = dict(self.extra, limit=self.size)
        q[self.pagekey] = cur

        def done(r, err):
            if g != self.gen:
                return
            self.busy, self.loaded = False, True
            if err:
                self.err = err
                return
            self.app.learn(rows_of(r))
            new = [x for x in rows_of(r) if (self.pick or self.app.wanted)(x)]
            if more:
                self.items += [x for x in new if x not in self.items]
            else:
                self.items, self.sel, self.top = new, 0, 0
            if not more and self.path == "/posts" and getattr(self.app, "reads_fresh", False):
                self.app.reads.mark_all("feed", [str(x.get("postId") or x.get("id"))
                                                 for x in self.items])
                self.app.reads_fresh = False
            self.rcache.clear()
            self.tops.clear()
            if not more:                             # a fresh list drops tiles.py's geometry memo
                gc = getattr(self, "_gc", None)
                if gc is not None:
                    gc.clear()
            if not more:
                self.fscroll = 0         # a fresh list starts at the top
            new = r.get("cursor")
            self.cursor = new if new != cur else None    # the same page again: the end
        if more:                                     # a page seen before costs no request
            hit = cached_call(self.app, "GET", self.path, **q)
            if hit is not None:
                done(hit, None)
                return
        self.app.job(lambda a: a.call("GET", self.path, **q), done)

    def rowof(self, it):
        """The four display strings for an item, built once per width (the callback wraps)."""
        k = (id(it), COLS)
        r = self.rcache.get(k)
        if r is None:
            r = self.rcache[k] = self.row(it)
        return r

    def draw(self, d):
        if not self.loaded:
            self.load()
        if not self.items and self.cursor and not self.err:
            self.load(True)              # a page can come back empty
        if not self.items:
            self.app.center(d, "loading..." if self.busy else self.err or "nothing here", BAD if self.err else DIM)
            return
        pv = PREF.get("preview", 2)                              # Display > Feed Lines
        if pv == "full":
            pl = max(1, (BOT - TOP - 4) // LH - 1)
        else:
            try:
                pl = max(1, min(4, int(pv or 2)))
            except (TypeError, ValueError):
                pl = 2
        rh = (1 + pl) * LH + 4
        n = max(1, (BOT - TOP) // rh)
        key = look()
        top = max(min(self.tops.get(key, self.top), self.sel), self.sel - n + 1)
        self.tops[key] = top
        self.top = top
        for k, it in enumerate(self.items[top:top + n]):
            y = TOP + k * rh
            if top + k == self.sel:
                d.rectangle((0, y, W - 1, y + rh - 2), fill=SEL)
            if self.fill:
                self.fill(it)
            h, r, a, b = self.rowof(it)
            d.text((5, y + 1), h[:COLS - len(r) - 1], font=FB, fill=CODE)
            d.text((W - 5 - d.textlength(r, font=F), y + 1), r, font=F, fill=DIM)
            for j, ln in enumerate(([a] + wrap(b))[:pl]):
                d.text((5, y + 1 + (j + 1) * LH), ln[:COLS], font=F, fill=FG if j == 0 else DIM)
            d.line((0, y + rh - 1, W, y + rh - 1), fill=LINE)
        if self.sel >= len(self.items) - 4 and self.cursor and not self.err:
            self.load(True)

    def hint(self):
        n = self.count()
        return (n + "  " + self.hint_text()) if n else self.hint_text()

    def count(self):
        return f"{self.sel + 1}/{len(self.items)}{'+' if self.cursor else ''}" if self.items else ""

    def hint_text(self):
        if self.err:
            return self.err
        v = "J stop  " if getattr(self.app, "video", None) else ""
        if self.tip:
            return v + self.tip
        if self.path == "/notifications":
            return v + "Enter open  A all read  O only new  T feed  / filter"
        if self.path == "/bookmarks":
            return v + "Enter open  Del remove  T feed  / filter  R refresh"
        return v + "Enter open  N write  T feed  / filter  R refresh"

    def jump(self, k):
        self.sel = 0 if k == "home" else max(0, len(self.items) - 1)
        self.err = ""
        return True

    def key(self, k):
        n = len(self.items)
        step = {"up": -1, "down": 1, "left": -3, "right": 3}.get(k)
        if step:
            self.err = "" if n else self.err
            self.sel = max(0, min(n - 1, self.sel + step))
        elif k == "r":
            self.gen += 1                # an older answer no longer counts
            self.busy = False
            if hasattr(self.app, "thumbs"):
                self.app.thumbs.clear_failed()   # R retries a failed feed picture too
            self.load()
        elif k == "slash":
            import more
            self.app.push(more.FilterPage(self.app, self))
        elif k in self.keys:
            self.keys[k](self.items[self.sel] if n else None)
        elif k == "o" and self.path == "/notifications":
            self.extra = {} if self.extra else {"read": "false"}
            self.app.say("Only new ones" if self.extra else "All of them")
            self.gen += 1
            self.busy = False
            self.load()
        elif k == "t":                   # top: the device has no Home key
            self.jump("home")
        elif k == "enter" and n:
            self.open(self.items[self.sel])
        elif k == "n":
            self.app.push(new_entry(self.app))
        elif k == "u" and n:
            it = self.items[self.sel]
            self.app.user(it.get("authorUsername") or it.get("actorUsername"))
        elif k == "delete" and n and self.path == "/bookmarks":
            it = self.items[self.sel]
            i = it.get("id") or it.get("bookmarkId")

            def done(r, err):
                if not err and it in self.items:
                    self.items.remove(it)
                    self.rcache.clear()
                    self.sel = max(0, min(self.sel, len(self.items) - 1))
                self.app.say(err or "Removed")
            if i:
                self.app.job(lambda a: a.call("DELETE", "/bookmarks/" + quote(str(i), safe="")), done)
        elif k == "a" and self.path == "/notifications":
            def done2(r, err):
                for x in self.items if not err else ():
                    x["read"] = True
                self.rcache.clear()
                if not err and isinstance(r.get("data"), dict) and r["data"].get("hasMore"):
                    self.app.job(lambda a: a.call("POST", "/notifications/read-all"), done2)
                self.app.unread = 0 if not err else self.app.unread
                self.app.say(err or "All marked read")
            self.app.job(lambda a: a.call("POST", "/notifications/read-all"), done2)
        else:
            return False
        return True


class Thumbs:
    """Feed thumbnails in memory: url -> RGB, LRU within a byte cap, at most two fetches in
    flight, and a failed url is not retried for 60 s (R clears the failures)."""

    def __init__(self, app, cap=4 << 20, jobs=2):
        self.app, self.cap, self.jobs = app, cap, jobs
        self.imgs, self.pending, self.failed, self.bytes = OrderedDict(), set(), {}, 0
        self.fits = OrderedDict()                # (url, w, h) -> the copy fitted for a row
        self.gen = 0                             # bumped by clear(): an older answer is dropped

    def fitted(self, url, tw, th):
        """The thumbnail fitted inside a (tw, th) column, kept per size.

        The whole picture is shown (no crop, no zoom): the feed preview only has to
        hint at it. The two screens show the same url at different sizes, so a fitted
        copy is never written back over the fetched one: fitting a fit would lose a
        little more on every screen switch."""
        k = (url, tw, th)
        im = self.fits.get(k)
        if im is not None and self.get(url) is not None:   # the source must still be cached
            self.fits.move_to_end(k)
            return im
        self.fits.pop(k, None)
        src = self.get(url)
        if src is None:
            return None
        kk = min(tw / float(src.width), th / float(src.height))
        im = src.resize((max(1, int(round(src.width * kk))), max(1, int(round(src.height * kk)))),
                        Image.NEAREST)           # keeps the two theme colours, no blur
        self.fits[k] = im
        while len(self.fits) > 64:                # small copies: a short LRU is plenty
            self.fits.popitem(last=False)
        return im

    def get(self, url):
        im = self.imgs.get(url)
        if im is not None:
            self.imgs.move_to_end(url)
        return im

    def failed_recently(self, url):
        t = self.failed.get(url)
        return t is not None and time.time() - t < 60

    def put(self, url, im):
        old = self.imgs.pop(url, None)
        if old is not None:
            self.bytes -= old.width * old.height * 3
        for k in [k for k in self.fits if k[0] == url]:
            self.fits.pop(k, None)           # a new source: its fitted copies are stale
        self.imgs[url] = im
        self.bytes += im.width * im.height * 3
        while self.bytes > self.cap and len(self.imgs) > 1:
            _, o = self.imgs.popitem(last=False)
            self.bytes -= o.width * o.height * 3

    def want(self, url, w, h):
        """Queue one fetch for a visible row; never more than `jobs` at once."""
        if not url or url in self.pending or self.get(url) is not None or self.failed_recently(url):
            return
        if len(self.pending) >= self.jobs:
            return
        self.pending.add(url)

        opts = dict(self.app.opts, imageColor=False)
        fg, bg = FG, BG                   # the theme now: never a torn pair from a later switch

        def work(a):
            # the feed shows the pixel version; a thumbnail is an icon, so it keeps the
            # two-colour look even when full pictures keep their colours
            return raster(a.picture(url, w, h), opts, fg, bg)

        g = self.gen

        def done(r, err):
            self.pending.discard(url)
            if g != self.gen:                       # Clear Pictures meanwhile: the answer is old
                return
            if isinstance(r, Image.Image):
                self.put(url, r)
            else:
                now = time.time()
                self.failed[url] = now
                if len(self.failed) > 64:            # keep the failure map from growing forever
                    for k in [k for k, t in self.failed.items() if now - t >= 60]:
                        self.failed.pop(k, None)
            self.app.dirty = True
        self.app.job(work, done, low=True)

    def clear_failed(self):
        """R: the failed urls may be tried again (a cached image stays)."""
        self.failed.clear()

    def clear(self):
        """Clear Pictures: forget the pictures, and drop the answers already on their way."""
        self.gen += 1
        self.imgs.clear()
        self.fits.clear()
        self.bytes = 0
        self.pending.clear()
        self.failed.clear()


class Entry:
    """An entry and its replies, one long scroll."""
    title = "Entry"

    def __init__(self, app, pid, e=None):
        self.app, self.pid, self.e = app, pid, e
        app.keep = None
        self.replies, self.cursor, self.busy, self.err = [], None, False, ""
        self.scroll, self.mark, self.rows, self.starts, self.total = 0, 0, None, [], 0
        self.ys = {}                     # 0.7.12: one scroll position per screen layout
        self.layouts, self.shown = {}, set()
        self.imgs, self.pstate = OrderedDict(), {}   # url -> picture (LRU) and loading/error marks
        self.pix = {}                    # url -> the pixelated copy the rows draw
        self.ibytes, self.igen = 0, 0     # bytes held, and the generation that drops a late answer
        self.pic_at = []                 # (row y, url) of the pictures in the layout being drawn
        self.tail, self.goto_end = 0, False   # after sending: walk to the end where the reply is
        self.rgen = 0                    # a reload drops an older replies answer
        if e is None:
            def done(r, err):
                if err:
                    self.err = err
                elif isinstance(r.get("data"), dict):
                    self.e = r["data"]
                    self.layouts.clear()
            app.job(lambda a: a.call("GET", "/posts/" + quote(pid, safe="")), done)
        self.load()

    # ---- pictures: an 8 MB LRU in memory, loaded on demand (the viewer asks for what it shows)
    def refresh(self, walk=0):
        """Reload page one now (an answer in flight is dropped) and walk to the end with walk."""
        self.rgen += 1
        self.busy = False
        self.cursor = None
        self.tail = walk
        self.load()

    def pic(self, url):
        im = self.imgs.get(url)
        if im is not None:
            self.imgs.move_to_end(url)
        return im

    def put_pic(self, url, im):
        old = self.imgs.pop(url, None)
        if old is not None:
            self.ibytes -= old.width * old.height * 3
        self.imgs[url] = im
        self.ibytes += im.width * im.height * 3
        while self.ibytes > 8 << 20 and len(self.imgs) > 1:
            k, o = self.imgs.popitem(last=False)      # the oldest picture goes first
            self.ibytes -= o.width * o.height * 3
            self.pix.pop(k, None)

    def want_pic(self, url, w=0):
        """Load one picture once; an answer that lands after the entry was left is dropped."""
        if not url or self.pic(url) is not None or url in self.pstate:
            return
        self.pstate[url] = "loading"
        g = self.igen

        def work(a):
            im = a.picture(url, w or PICW)
            return im, raster(im, self.app.opts)      # the original and the pixelated copy

        def done(r, err):
            if g != self.igen:
                return
            self.pstate.pop(url, None)
            if isinstance(r, tuple) and len(r) == 2 and isinstance(r[0], Image.Image):
                self.put_pic(url, r[0])
                self.pix[url] = r[1]
            else:
                self.pstate[url] = err or "picture can't be shown"
            self.layouts.clear()
            self.app.dirty = True
        self.app.job(work, done, low=True)        # a page load goes first

    def load_visible(self, scroll=None):
        """Auto-load the pictures on the screen: opening a post loads its first pictures,
        scrolling loads the rest as they come into view (loaded ones cost nothing)."""
        scroll = self.scroll if scroll is None else scroll
        page = self._page()
        end = scroll + page
        for y, url in self.pic_at:
            if y >= end:
                break
            if y + LH >= scroll:
                self.want_pic(url)

    def drop_pics(self):
        """Leaving the entry: free its pictures and drop the answers still on their way."""
        self.igen += 1
        self.imgs.clear()
        self.pstate.clear()
        self.ibytes = 0

    def leave(self):
        self.drop_pics()
        self.layouts.clear()

    def load(self, more=False):
        if self.busy:
            return
        self.busy = True
        self.rgen += 1
        g = self.rgen
        c = self.cursor if more else None

        def done(r, err):
            if g != self.rgen:
                return
            self.busy = False
            self.layouts.clear()
            if err:
                self.err = err
                return
            self.replies = self.replies + rows_of(r) if more else rows_of(r)
            self.mark = min(self.mark, len(self.replies))
            new = r.get("cursor")
            self.cursor = new if new != c else None    # the same page again: the end
            if self.tail and self.cursor:
                self.tail -= 1
                self.load(True)               # walk to the end, where the sent reply is
            elif self.tail:
                self.tail = 0
                self.goto_end = True          # scroll to it on the next draw
        path = f"/posts/{quote(self.pid, safe='')}/replies"
        if more:
            hit = cached_call(self.app, "GET", path, limit=20, cursor=c)
            if hit is not None:
                done(hit, None)
                return
        self.app.job(lambda a: a.call("GET", path, limit=20, cursor=c), done)

    def layout(self):
        """Builds (or reuses) the rows for the screen that is drawing now."""
        k = look()
        got = self.layouts.get(k)
        if got is None:
            self.build()
            got = self.layouts[k] = (self.rows, self.starts, self.total, self.pic_at, self._page())
        self.rows, self.starts, self.total, self.pic_at = got[:4]

    def build(self):
        self.rows, self.starts, self.pic_at, y = [], [], [], 0

        def add(h, *r):
            nonlocal y
            self.rows.append((y, h) + r)
            y += h
        names = {r.get("replyId") or r.get("id"): clean(r.get("authorUsername")) for r in self.replies}
        pf = threads.prefixes(self.replies, id_key=("replyId", "id"))
        for n, e in enumerate([self.e] + self.replies):
            self.starts.append(y)
            to = names.get(e.get("parentReplyId")) if n else None
            pre = "" if n == 0 else pf.get(e.get("replyId") or e.get("id"), "")
            who = pre + "@" + clean(e.get("authorUsername") or "?") + "  " + ago(e.get("createdAt"))
            uid = str(e.get("authorId") or e.get("userId") or "")
            ah = LH
            av = getattr(self.app, "av", None)
            if uid and av is not None and avatars_on() and av.url(uid):
                import tiles
                ah = tiles._evh()          # room for a picture a little bigger than the feed's
            add(ah, "h", who + (f"  > @{to}" if to else ""), n, uid)
            if hidden(e) and n not in self.shown:
                add(LH, "t", warn(e)[:COLS - 12] + " (H shows it)", BAD, False)
            else:
                for x in wrap(clean(e["title"])) if e.get("title") else ():
                    add(LH, "t", x, FG, True)
                # the song's own picture first (a cover for the post), then its images
                _sp = song_thumb(e)
                for it in md(e.get("content")) + [("p", s, "") for s in ([_sp] if _sp else []) + pics(e)]:
                    if it[0] == "t":
                        add(LH, *it)
                        continue
                    self.pic_at.append((y, it[1]))
                    im = self.pic(it[1])
                    if isinstance(im, Image.Image):
                        px = self.pix.get(it[1])          # the pixelated copy, made once on the worker
                        if px is None:
                            px = raster(im, self.app.opts)
                        # one fetch serves both screens: fit this screen's copy to its body
                        room = (max(1, W - 10), max(LH, self._page()))
                        if px.width > room[0] or px.height > room[1]:
                            k = min(room[0] / float(px.width), room[1] / float(px.height))
                            px = px.resize((max(1, int(px.width * k)), max(1, int(px.height * k))),
                                           Image.NEAREST)
                        add(px.height + 4, "i", px)
                    else:
                        st = self.pstate.get(it[1])
                        if st:
                            add(LH, "t", ("[loading picture...]" if st == "loading" else f"[{st}]")[:COLS], DIM, False)
                        else:
                            add(LH, "t", f"[picture{': ' + it[2][:20] if it[2] else ''}]  I shows it", DIM, False)
                a = e.get("attachments")
                for x in a if isinstance(a, list) else []:
                    if isinstance(x, dict) and x.get("type") == "audio":
                        add(LH, "t", "\u266a " + clean(f"{x.get('artist', '')} - {x.get('title', '')}")[:COLS - 2], CODE, False)
                        for u in wrap(clean(x.get("src"))):
                            add(LH, "t", u, DIM, False)
            tp = e.get("topics")
            if not n and isinstance(tp, list) and tp:
                add(LH, "t", " ".join("#" + clean(t) for t in tp)[:COLS], DIM, False)
            add(6, "l")
        if not self.replies:
            add(LH, "t", "loading replies..." if self.busy else "no replies", DIM, False)
        self.total = y

    def _page(self):
        """The body height in whole text lines: the footer never cuts a line."""
        return max(LH, ((BOT - TOP) // LH) * LH)

    def _top_block(self, scroll=None):
        """The block at the top of the view: the last one that starts at or above it."""
        scroll = self.scroll if scroll is None else scroll
        return max([n for n, y in enumerate(self.starts) if y <= scroll] or [0])

    def _view(self):
        """(scroll, stops, last): the scroll stops - row starts, and the exact bottom.

        The exact bottom is total - page, so the last row reaches the bottom of the
        screen like the feed's last item does, not just the first position where the
        rest happens to fit."""
        starts = [r[0] for r in self.rows] or [0]
        page = self._page()
        end = max(0, self.total - page)
        stops = [s for s in starts if s <= end]
        if not stops or stops[-1] < end:
            stops.append(end)
        i = 0
        for j, s in enumerate(stops):
            if s <= self.scroll:
                i = j
            else:
                break
        return stops[i], stops, len(stops) - 1

    def _map(self, y, src, dst):
        """The place in dst for pixel y of src: the block, then the same part of it.

        Both layouts hold the same blocks (one entry, then its replies) in the same
        order; only the line height, and so each block's pixel height, differs."""
        s_st, d_st = src[1], dst[1]
        n = min(len(s_st), len(d_st))
        if not n:
            return 0
        b = 0
        for j in range(n):
            if s_st[j] <= y:
                b = j
            else:
                break
        a = s_st[b]
        h = (s_st[b + 1] if b + 1 < n else src[2]) - a
        f = 0.0 if h <= 0 else max(0.0, min(1.0, (y - a) / float(h)))
        d = d_st[b]
        dh = (d_st[b + 1] if b + 1 < n else dst[2]) - d
        return d + f * dh

    def _same_place(self, scroll, src, dst):
        """The same place in another layout, read from the top of the view.

        Mapping the top edge keeps the first visible line the same on both screens,
        which is what a reader follows; the destination clamps at its own end, and it
        reaches that end before the source does (its page is the taller one), so both
        screens always finish together."""
        d_end = max(0, dst[2] - dst[4])
        if scroll >= max(0, src[2] - src[4]):     # the source is at its end: so is the other
            return d_end
        return int(round(max(0, min(self._map(scroll, src, dst), d_end))))

    def sync_scroll(self, kd):
        """Gives every other screen the same place, each in its own line height."""
        src = self.layouts.get(kd)
        if src is None:
            return
        at = self.ys.get(kd, self.scroll)
        for k2, got in self.layouts.items():
            if k2 != kd:
                self.ys[k2] = self._same_place(at, src, got)

    def draw(self, d):
        if self.e is None:
            self.app.center(d, self.err or "loading...", BAD if self.err else DIM)
            return
        self.layout()
        kk = look()
        self.scroll = self.ys.get(kk, self.scroll)   # each screen keeps its own place
        page = self._page()
        end = TOP + page
        scroll, _, _ = self._view()
        if getattr(self, "goto_end", False):      # a just-sent reply: show the end of the thread
            self.goto_end = False
            self.mark = max(0, len(self.starts) - 1)
            scroll = max(0, self.total - self._page())
        self.scroll = self.ys[kk] = scroll
        self.load_visible()
        blk = 0
        for r in self.rows:
            while blk + 1 < len(self.starts) and self.starts[blk + 1] <= r[0]:
                blk += 1
            on = blk == self.mark
            y = TOP + r[0] - scroll
            if y + r[1] <= TOP:              # fully above the view: a partial row still draws
                continue
            if y >= end:
                break
            if r[1] <= page and y + r[1] > end:      # a text row must fit whole
                break
            if on:                          # the whole marked post/reply is highlighted
                d.rectangle((0, y, W - 1, y + r[1] - 1), fill=SEL)
                d.rectangle((0, y, 2, y + r[1] - 1), fill=CODE)
            if r[2] == "t":
                d.text((5, y), r[3], font=FB if r[5] else F, fill=r[4])
            elif r[2] == "h":
                d.text((5, y), r[3][:COLS], font=FB, fill=CODE)
            elif r[2] == "i":
                self.app.img.paste(r[3], (5, y))
                d.touch((5, y, 5 + r[3].width, y + r[3].height), ("i", id(r[3])))
                self.app.solid.append((5, max(TOP, y), 5 + r[3].width, min(BOT, y + r[3].height)))
            else:
                d.line((0, y + 3, W, y + 3), fill=LINE)
        if self.total > page:
            h = max(8, page * page // self.total)
            y = TOP + (page - h) * scroll // (self.total - page)
            d.rectangle((W - 3, y, W - 1, y + h), fill=DIM)
        if self.cursor and not self.busy and not self.err and self.scroll > self.total - 2 * page:
            self.load(True)

    def jump(self, k):
        if self.e is None:              # still loading: there is nothing to jump in yet
            return True
        self.layout()
        self.mark = 0 if k == "home" else (len(self.starts) - 1 if self.starts else 0)
        for k2, got in self.layouts.items():       # each screen to its own top or bottom
            self.ys[k2] = 0 if k == "home" else max(0, got[2] - got[4])
        self.scroll = self.ys.get(look(), 0)
        return True

    def audio_tracks(self):
        """[(kind, src, name)]: audio attachments (YouTube links too) and YouTube links in the text."""
        out, seen = [], set()
        a = self.e.get("attachments") if isinstance(self.e, dict) else None
        for x in a if isinstance(a, list) else []:
            if isinstance(x, dict) and x.get("type") == "audio" and x.get("src"):
                src = str(x["src"])
                out.append(("yt" if is_yt(src) else "file", src,
                            clean(f"{x.get('artist') or ''} - {x.get('title') or ''}").strip(" - ")))
                seen.add(src)
        text = str(self.e.get("content") or "") if isinstance(self.e, dict) else ""
        for u in re.findall(r"https?://[^\s<>()\[\]]+", text):
            if is_yt(u) and u not in seen:
                out.append(("yt", u, "YouTube"))
                seen.add(u)
        return out

    def audio_url(self, src):
        """The stream url for a YouTube link the resolver already holds, else None.

        The video prefetch fills the resolver's cache for the post on top, so a song's
        audio can start from that answer instead of paying a second yt-dlp run (5-9 s of
        CPU here, which starves mpv when V follows J)."""
        res = getattr(self.app, "resolver", None)
        if res is None:
            return None
        try:
            rep = res.urls(src)
        except Exception:
            return None
        if not rep:
            return None
        return rep.get("a") or rep.get("v") or None

    def audio_toggle(self):
        """J: play the entry's audio (attachments and YouTube links), again to stop; each J plays the next."""
        if getattr(self.app, "audio", None):
            self.app.audio_stop()
            return
        if getattr(self.app, "audio_dl", None):
            self.app.say("Audio is loading")
            return
        tracks = self.audio_tracks()
        if not tracks:
            self.app.say("No audio here")
            return
        kind, src, name = tracks[getattr(self, "track_i", 0) % len(tracks)]
        self.track_i = (getattr(self, "track_i", 0) + 1) % len(tracks)
        known = self.audio_url(src) if kind == "yt" else None

        def fetch(a):
            if kind != "yt":
                return audio_get(src, lambda got, total: self.app.audio_progress(got, total)), kind
            return (known or yt_url(src)), kind

        g = self.app.agen

        def done(r, err):
            self.app.audio_dl = None
            if g != self.app.agen:            # the video started meanwhile: never play over it
                return
            if err or not r:
                self.app.say(str(err or "Audio failed")[:40])
                return
            url, k2 = r
            self.app.audio_play(url, k2, name or os.path.basename(url))
        self.app.say("Loading audio\u2026")
        self.app.job(fetch, done)

    def hint(self):
        v = "J stop  " if getattr(self.app, "video", None) else ""
        return self.err or (v + "R reply  S save  W watch  I viewer  V video  E hidden  N/P next  T feed  Enter menu")

    def media_hint(self):
        """The header's short media legend: what plays here, so the footer keeps the page keys."""
        return "J audio" if self.audio_tracks() else ""

    def key(self, k):
        if self.e is None:
            return False
        self.tail, self.goto_end = 0, False   # any key stops the walk to the end
        if k == "j":                     # 0.7.14: audio attachments
            self.audio_toggle()
            return True
        self.layout()
        kk = look()
        self.scroll = self.ys.get(kk, self.scroll)   # this screen's own place and units
        was = self.scroll
        self.err = "" if k != "esc" else self.err
        step = {"up": -2, "down": 2, "left": -9, "right": 9, "space": 9}.get(k)
        if step:
            page = self._page()
            scroll, stops, last = self._view()
            i = 0
            for j, s in enumerate(stops):
                if s <= scroll:
                    i = j
                else:
                    break
            n = len(self.starts)
            top = self._top_block(scroll)
            lo = self.starts[self.mark] if self.mark < n else 0
            hi = self.starts[self.mark + 1] if self.mark + 1 < n else self.total
            # inside one reply a press moves half a page, so a long one passes in a few presses
            span = max(abs(step), (page // LH) // 2)
            if step > 0 and hi > scroll + page:
                # more of this reply below the fold: keep reading it
                self.scroll = stops[max(0, min(last, i + span))]
                self.mark = max(self.mark, min(self._top_block(self.scroll), self.mark + 1))
            elif step < 0 and self.mark > top:
                self.mark -= 1              # walk the highlight back before moving the view
            elif step < 0 and scroll > lo:
                self.scroll = stops[max(0, min(last, i - span))]
            elif step > 0 and self.mark < n - 1:
                # the reply is read: the next one, scrolling only when it is not on screen
                self.mark += 1
                s = self.starts[self.mark]
                h = (self.starts[self.mark + 1] if self.mark + 1 < n else self.total) - s
                if s + h > scroll + page:
                    self.scroll = min(max(0, self.total - page),
                                      max(scroll, s + h - page if h <= page else s))
            elif step < 0 and self.mark > 0:
                self.mark -= 1
                self.scroll = self.starts[self.mark]
            if self.scroll > was:             # a down step never jumps over a picture row
                for py, _ in self.pic_at:
                    if was < py < self.scroll:
                        self.scroll = py
                        break
            self.ys[kk] = self.scroll
            self.sync_scroll(kk)                 # every screen to the same place
            return True
        cur = ([self.e] + self.replies)[self.mark]
        rid = (cur.get("replyId") or cur.get("id")) if self.mark else None
        if k in ("n", "p"):
            self.mark = max(0, min(len(self.replies), self.mark + (1 if k == "n" else -1)))
            self.scroll = self.starts[self.mark]
        elif k == "r":
            if self.e.get("repliesDisabled"):
                self.app.say("Replies are off for this entry")
                return True
            body = {"postId": self.pid}
            if rid:
                body["parentReplyId"] = rid
            self.app.push(Compose(self.app, "Reply to @" + clean(cur.get("authorUsername")),
                                  lambda a, t: a.call("POST", "/replies", dict(body, content=t)),
                                  lambda: self.refresh(8)))
        elif k in ("b", "s"):
            body = {"replyId": rid, "type": "reply"} if rid else {"postId": self.pid, "type": "post"}
            self.app.job(lambda a: a.call("POST", "/bookmarks", body), lambda r, err: self.app.say(err or "Saved"))
        elif k == "w":                   # W watches the thread, again to stop
            on = not getattr(self, "watching", False)
            self.watching = on
            self.app.do("POST" if on else "DELETE", f"/posts/{quote(self.pid, safe='')}/watch",
                        msg="Watching" if on else "Not watching")
        elif k == "u":
            self.app.user(cur.get("authorUsername"))
        elif k == "enter":
            import more
            more.entry_menu(self, cur, rid)
        elif k == "t":                   # top: the device has no Home key
            self.jump("home")
        elif k in ("c", "h", "e"):        # E is the official key, H (and C) stay aliases
            self.shown ^= {self.mark}
            self.layouts.clear()
        elif k == "v":                   # V plays a YouTube link as video
            att = self.e.get("attachments") if isinstance(self.e, dict) else None
            song = any(isinstance(x, dict) and x.get("type") == "audio" and x.get("src")
                       for x in (att if isinstance(att, list) else ()))
            yt = [x for x in self.audio_tracks() if x[0] == "yt"]
            if not yt:
                self.app.say("No video here")
            elif song and not getattr(self, "song_here", False):
                # a song's video is usually a still picture: play it here first, its
                # picture is already shown; a second V always opens the video
                self.song_here = True
                if not getattr(self.app, "audio", None) and not getattr(self.app, "audio_dl", None):
                    self.audio_toggle()
                self.app.say("Song here - V again for video")
            else:
                self.song_here = False
                u, t = yt[0][1], yt[0][2] or "Video"
                if self.app.big_screen():         # both screens: ask where
                    import more
                    def where(scr):
                        def play():
                            self.app.want_video = (u, t, scr)
                        return play
                    self.app.push(more.Menu(self.app, "Play Video On",
                                            [("HDMI", where("hdmi")), ("Small Screen", where("panel"))]))
                else:
                    self.app.want_video = (u, t)
        elif k == "i":
            if hidden(cur) and self.mark not in self.shown:
                self.app.say("Hidden: H shows it")
                return True
            src = [x[1] for x in md(cur.get("content")) if x[0] == "p"]
            if song_thumb(cur):
                src.append(song_thumb(cur))
            src += pics(cur)
            if not src:
                self.app.say("No pictures here")
                return True
            for s in src[:4]:           # the first four load eagerly, as before
                self.want_pic(s)
            import viewer
            viewer.open_viewer(self.app, src, get=self.pic, want=self.want_pic)
        else:
            return False
        self.ys[kk] = self.scroll
        self.sync_scroll(kk)                 # every screen to the same place
        return True


class User(List):
    def count(self):
        return "" if self.info else super().count()

    def __init__(self, app, name):
        super().__init__(app, "@" + clean(name), f"/users/{quote(name, safe='')}/posts", app.post_row, app.open_post)
        self.p, self.info, self.name = None, False, name

        def done(r, err):
            if not err and isinstance(r.get("data"), dict):
                self.p = r["data"]
        app.job(lambda a: a.call("GET", "/users/" + quote(name, safe="")), done)

    def draw(self, d):
        if not self.info:
            return super().draw(d)
        p, y = self.p or {}, TOP + 2
        x, n = 5, 0
        av = getattr(self.app, "av", None)
        uid = str(p.get("userId") or p.get("id") or "")
        if av is not None and avatars_on():
            sz = 64 if W >= 640 else 44
            x = 5 + sz + 8
            n = max(12, int((W - x - 6) / F.getlength("M")))
            im = av.get(uid, sz) if uid else None
            if im is not None:
                d._image.paste(im, (5, y))
                d.touch((5, y, 5 + sz, y + sz), ("av", uid, id(im)))
                self.app.solid.append((5, y, 5 + sz, y + sz))
        joined = p.get("createdAt")
        for lab, v in (("", p.get("displayName")), ("", p.get("bio")), ("at ", p.get("locationName")), ("web ", p.get("websiteUrl")),
                       ("guild ", p.get("guildName")), ("joined ", joined[:10] if isinstance(joined, str) else "")):
            for t in wrap(lab + clean(v), n) if v else ():
                d.text((x, y), t, font=F, fill=FG)
                y += LH

    def hint(self):
        return "P entries  M menu" if self.info else self.err or "Enter open  P profile  M menu"

    def key(self, k):
        if k == "p":
            self.info = not self.info
        elif k in ("m", "f"):
            import more
            more.user_menu(self.app, self.name, self.p or {})
        elif self.info:
            return False
        else:
            return super().key(k)
        return True


class Compose:
    typing = True

    def __init__(self, app, title, send, after=None, text="", limit=MAXLEN, nxt=None):
        self.app, self.title, self.send, self.after, self.limit, self.nxt = app, title, send, after, limit, nxt
        me = getattr(app, "me", None)
        who = str((me or {}).get("userId") or (me or {}).get("username") or "") if isinstance(me, dict) else ""
        self.dkey = "compose:" + (who + ":" if who else "") + title   # never another account's draft
        self.draft = not text          # an edit of existing text keeps no draft
        if not text:
            text = draft_get(self.dkey)
            if text:
                app.say("Draft restored")
        self.text, self.start, self.pos, self.busy, self.ask, self.err = text, text, len(text), False, False, ""

    def draw(self, d):
        rows = wrap(self.text[:self.pos] + CUR + self.text[self.pos:])
        n = (BOT - TOP - 4) // LH
        at = next((k for k, x in enumerate(rows) if CUR in x), 0)
        top = max(0, min(at - n // 2, len(rows) - n))
        for k, x in enumerate(rows[top:top + n]):
            d.text((5, TOP + 3 + k * LH), x, font=F, fill=FG)

    def hint(self):
        if self.busy:
            return "sending..."
        return "Throw it away? Esc again = yes" if self.ask else self.err or \
            ("Tab next" if self.nxt else "Tab send") + "  Enter new line  Esc cancel"

    def _draft(self):
        """Keeps the draft on disk at most twice a second: the write per char is the cost."""
        if not self.draft:
            return
        now = time.time()
        if now - getattr(self, "draft_at", 0.0) >= .5:
            self.draft_at, self.draft_due = now, 0
            draft_set(self.dkey, self.text)
        else:
            self.draft_due = now + .5

    def tick(self, now):
        if getattr(self, "draft_due", 0) and now >= self.draft_due:
            self.draft_due, self.draft_at = 0, now
            draft_set(self.dkey, self.text)

    def char(self, c):
        if not self.busy and len(self.text) < self.limit:
            self.text = self.text[:self.pos] + c + self.text[self.pos:]
            self.pos += 1
            self.ask, self.err = False, ""
            self._draft()

    def key(self, k):
        if self.busy:
            return True
        if k == "enter":
            self.char("\n")
        elif k == "backspace" and self.pos:
            self.text, self.ask = self.text[:self.pos - 1] + self.text[self.pos:], False
            self.pos -= 1
            self._draft()
        elif k == "delete":
            self.text = self.text[:self.pos] + self.text[self.pos + 1:]
            self._draft()
        elif k in ("left", "right", "up", "down"):
            self.pos = max(0, min(len(self.text), self.pos + {"left": -1, "right": 1, "up": -COLS, "down": COLS}[k]))
        elif k == "tab" and self.text.strip():
            t = self.text.strip()
            if self.nxt:
                self.nxt(self, t)
                return True
            self.go(lambda a: self.send(a, t))
        elif k == "esc":
            if self.text != self.start and self.text.strip() and not self.ask:
                self.ask = True
            else:
                if self.ask and self.draft:
                    self.draft_due = 0
                    draft_clear(self.dkey)
                self.app.pop(self)
        return True

    def go(self, fn, form=None):
        self.busy, self.ask = True, False

        def done(r, err):
            self.busy = False
            if form:
                form.busy, form.err = False, err or ""
            if err:
                self.err = err
                return
            if form:
                self.app.pop(form)
            self.app.pop(self)
            if self.draft:
                draft_clear(self.dkey)
            self.app.say("Sent")
            if self.after:
                self.after()
        self.app.job(fn, done)


class Login:
    typing, title = True, "Log In"

    def __init__(self, app):
        self.app, self.v, self.f, self.busy, self.err = app, ["", ""], 0, False, ""

    def draw(self, d):
        d.text((5, TOP + 6), "cyberspace.online", font=FB, fill=CODE)
        d.text((5, TOP + 22), "Accounts are made on the website.", font=F, fill=DIM)
        for k, lab in enumerate(("Email", "Password")):
            y = TOP + 44 + k * 38
            d.text((5, y), lab, font=F, fill=DIM)
            d.rectangle((5, y + 15, W - 6, y + 32), outline=CODE if k == self.f else LINE)
            t = "*" * len(self.v[k]) if k else self.v[k]
            d.text((9, y + 17), (t + (CUR if k == self.f else ""))[-COLS:], font=F, fill=FG)

    def hint(self):
        return "logging in..." if self.busy else self.err or "Enter next / log in  Tab field  Esc quit"

    def char(self, c):
        if not self.busy and len(self.v[self.f]) < 200:
            self.v[self.f] += c
            self.err = ""

    def key(self, k):
        if k == "esc":
            return self.app.quit_key()
        if self.busy:
            return True
        if k in ("tab", "up", "down"):
            self.f ^= 1
        elif k == "backspace":
            self.v[self.f] = self.v[self.f][:-1]
        elif k == "enter" and self.f == 0:
            if "@" not in self.v[0].strip():
                self.err = "Type your email"
            else:
                self.f, self.err = 1, ""
        elif k == "enter":
            if not self.v[1]:
                self.err = "Type your password"
                return True
            self.busy, em, pw = True, self.v[0].strip(), self.v[1]

            def done(r, err):
                self.busy, self.v[1] = False, ""
                if err:
                    self.err = err
                else:
                    self.app.start()
                    if PREF.get("menuPick") != "1":      # the first log in: pick the side menu
                        import more
                        self.app.push(more.MenuSetup(self.app))
            self.app.job(lambda a: a.login(em, pw), done)
        return True


NOTE = {"reply": "replied to you", "thread_reply": "replied in a thread", "new_follower": "follows you",
        "bookmark": "saved your entry", "post_mention": "mentioned you", "reply_mention": "mentioned you",
        "new_post_following": "wrote an entry", "new_post_friend": "wrote an entry", "poke": "poked you",
        "dm_message": "sent you C-Mail", "chat_mention": "mentioned you in chat", "guild_new_thread": "new guild thread"}


class App:
    def __init__(self):
        self.api = Api()
        self.cache = cache.install(self.api, path=CACHE) if CACHE else None
        self.reads = unread.ReadStore(READS)
        self.reads_fresh = not os.path.exists(READS)
        self.todo, self.done = queue.PriorityQueue(), queue.Queue()
        self.pics = queue.PriorityQueue()         # background pictures: their own workers
        self._jobs = 0                            # keeps same-priority jobs in order
        self.stack, self.views, self.view, self.dirty, self.toast = [], None, 0, True, ("", 0)
        self.me, self.opts, self.unread, self.polled, self.last = {}, {}, 0, 0, time.time()
        self.multi = None                    # the czmulti client when two-app mode is on
        self.audio = None                    # the music player: keeps playing after a post is left
        self.audio_dl = None                 # (got, total) while a track downloads
        self.agen = 0                        # bumped when a video starts: an older audio answer is dropped
        self.video = None                    # the video left playing: {"proc","ipc","name","title"}
        self.want_video = None               # (url, title): ui.run hands a screen to mpv after the keys
        self.ask = 0                          # a second Esc before this time quits
        self.side_focus, self.side_sel = False, 0   # Tab: the HDMI side menu takes up/down
        self.pre, self._cap = {}, None            # side-menu pages preloaded by a hover
        self.names, self.solid = {}, []      # solid: boxes the rain stays out of
        self.ops, self.body_off = set(), (0, 0)   # what the last draw touched (see FastDraw)
        self.serials = {}                         # one draw counter per screen layout (tiles.py)
        self.mask = None                          # the rain mask for the screen being drawn
        self.mask_off = False                     # a key burst: no rain/mask work this frame
        self.thumbs = Thumbs(self)                 # the HDMI feed's picture thumbnails
        import avatar
        self.av = avatar.Avatars(self)              # profile pictures (Firestore url + dither)
        self.img = Image.new("RGB", (W, H))
        threading.Thread(target=self.work, daemon=True).start()
        for _ in range(2):                        # pictures wait on the network, so run them in parallel
            threading.Thread(target=self.work_pics, daemon=True).start()
        if self.api.ref:
            self.start()
        else:
            self.stack = [Login(self)]

    # ---- network jobs: API work one at a time, pictures on their own workers
    def job(self, fn, done, low=False):
        """Queue work for the worker. low: background pictures, which never delay a page."""
        self._jobs += 1
        (self.pics if low else self.todo).put((1 if low else 0, self._jobs, fn, done))

    def _job_run(self, fn):
        r, err, st = None, None, 0
        try:
            r = fn(self.api)
        except Err as e:
            err, st = str(e), e.status
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
        return r, err, st

    def work(self):
        while True:
            _, _, fn, done = self.todo.get()
            self.done.put((done,) + self._job_run(fn))

    def work_pics(self):
        while True:
            _, _, fn, done = self.pics.get()
            self.done.put((done,) + self._job_run(fn))

    def pump(self):
        while True:
            try:
                done, r, err, st = self.done.get_nowait()
            except queue.Empty:
                return
            self.dirty = True
            if isinstance(r, dict) and r.get("_offline"):
                self.say("Offline: showing cached")
            done(r, err)
            if st == 401 and not self.api.ref and self.views:
                self.clear()
                if getattr(self, "av", None):
                    self.av.clear()          # the next account must not see this one's pictures
                self.stack, self.views = [Login(self)], None
                self.stack[0].err = err
                if getattr(self, "cache", None):     # the next account must not see this one's cache
                    self.job(lambda a: self.cache.prune(0), lambda r, e: None)
                draft_wipe()

    # ---- pages
    def start(self):
        import more
        self.clear()
        self.view = 0
        self.views = [List(self, "Feed", "/posts", self.post_row, self.open_post, size=50),
                      List(self, "Topics", "/topics", self.topic_row, self.open_topic),
                      List(self, "Notices", "/notifications", self.note_row, self.open_note),
                      List(self, "Saved", "/bookmarks", self.saved_row, self.open_saved),
                      more.more_menu(self)]
        self.me, self.opts, self.unread = {}, {}, 0
        self.polled = 0
        pos = PREF.get("pos") if isinstance(PREF.get("pos"), dict) else {}
        for i, v in enumerate(self.views[:len(VIEWS)]):
            p = pos.get(str(i))
            if isinstance(p, list) and len(p) == 2:
                try:
                    v.sel, v.top = max(0, int(p[0])), max(0, int(p[1]))
                except (TypeError, ValueError):
                    pass
        try:
            self.view = max(0, min(len(self.views) - 1, int(PREF.get("view", 0))))
        except (TypeError, ValueError):
            self.view = 0

        def me(r, err):
            self.me = r["data"] if not err and isinstance(r.get("data"), dict) else {}

        def opts(r, err):
            self.opts = r["data"] if not err and isinstance(r.get("data"), dict) else {}
            self.restyle()
        self.job(lambda a: a.call("GET", "/users/me"), me)
        self.job(lambda a: a.call("GET", "/settings"), opts)
        import threading                     # enforce the Audio Out choice off the UI thread
        threading.Thread(target=audio_apply, daemon=True).start()

    def warm(self):
        """While the intro plays: fill the feed pages and their pictures in the background."""
        v = self.views[0] if self.views else None
        if not isinstance(v, List):
            return
        if v.cursor and not v.busy and len(v.items) < WARM_ITEMS:
            v.load(True)
        import tiles
        rh = tiles.row_h()
        sz = tiles._avh(rh)
        th = tiles._thumb_h(rh)
        for it in v.items:
            if not isinstance(it, dict):
                continue
            uid = str(it.get("authorId") or "")
            if uid:
                self.av.get(uid, sz)
            u, tw, _ = tiles._geo(v, it, rh)          # the geometry the draw uses
            if tw:
                self.thumbs.want(u, tw * 2, th * 2)   # the size _thumb fetches (dither halves it)

    def remember(self):
        """Save the five view positions for the next launch."""
        if not self.views:
            return
        PREF["pos"] = {str(i): [int(getattr(v, "sel", 0)), int(getattr(v, "top", 0))]
                       for i, v in enumerate(self.views)}
        PREF["view"] = self.view
        save_ui()

    def page(self):
        """The page on screen: the stack's top, the side menu's hovered section (preloaded,
        shown before Enter), or the current view."""
        if self.stack:
            return self.stack[-1]
        if self.side_focus and self.pre:
            mk = menu_keys()
            h = self.pre.get(mk[self.side_sel]) if 0 <= self.side_sel < len(mk) else None
            if h is not None:
                return h
        return self.views[self.view]

    def key_page(self):
        """The page keys go to: while the side menu has focus the menu owns them (the
        hovered section is only shown), so the view page, never the hovered one."""
        return self.views[self.view] if self.side_focus and not self.stack else self.page()

    def push(self, p):
        if self._cap is not None:        # a hover builds the page; Enter pushes it
            self._cap.append(p)
            return
        self.stack.append(p)

    def pop(self, p=None):
        p = p or (self.stack[-1] if self.stack else None)
        if p in self.stack:
            self.stack.remove(p)
            if hasattr(p, "leave"):
                p.leave()

    def clear(self):
        while self.stack:
            self.pop()
        self.pre.clear()                 # preloaded side-menu pages go with the stack

    def logout(self):
        if getattr(self, "audio", None):
            p = self.audio.get("player")
            if p is not None and p.poll() is None:
                p.terminate()
            self.audio = None
        self.job(lambda a: a.logout(), lambda r, err: None)
        if getattr(self, "cache", None):
            # after the calls already queued (a prune now would race their cache puts)
            self.job(lambda a: self.cache.prune(0), lambda r, err: None)
        draft_wipe()
        self.clear()
        if getattr(self, "av", None):
            self.av.clear()                  # pictures and urls of this account go too
        self.stack, self.views = [Login(self)], None

    def learn(self, rows):
        """The API lists follows by id only, so names are kept as they go by."""
        for x in rows:
            for i, n in (("authorId", "authorUsername"), ("userId", "username"), ("actorId", "actorUsername")):
                if x.get(i) and x.get(n):
                    self.names[str(x[i])] = str(x[n])

    def wanted(self, e):
        """The account's own filters, for entries."""
        if not isinstance(e, dict) or "postId" not in e or "authorUsername" not in e:
            return True
        if self.opts.get("filterNSFW") and e.get("isNSFW"):
            return False
        m, t = self.opts.get("mutedTopics"), e.get("topics")
        return not (isinstance(m, list) and isinstance(t, list) and set(map(str, m)) & set(map(str, t)))

    def do(self, method, path, body=None, msg="Done", after=None):
        def done(r, err):
            self.say(err or msg)
            if not err and after:
                after(r)
        self.job(lambda a: a.call(method, path, body), done)

    def tick(self, now):
        """From the main loop: the unread count every 2 minutes, and what open pages need."""
        for p in list(self.stack):
            if hasattr(p, "tick"):
                p.tick(now)
        if self.views and now - self.polled > 120 and now - self.last < 600:
            self.polled = now

            def done(r, err):
                d = r.get("data") if not err else None
                if isinstance(d, dict) and isinstance(d.get("count"), int):
                    self.unread = d["count"]
            self.job(lambda a: a.call("GET", "/notifications/unread-count"), done)

    def restyle(self):
        self.pre.clear()                 # a preloaded page was built for the old look
        for p in self.stack:
            if hasattr(p, "rows"):
                p.rows = None
            if hasattr(p, "layouts"):
                p.layouts.clear()
            if hasattr(p, "pix"):
                p.pix.clear()            # a new theme: the pixelated copies are stale
            if hasattr(p, "_rc"):
                p._rc.clear()            # tiles bake in the avatar column and the theme
            if hasattr(p, "rcache"):
                p.rcache.clear()
        for p in (self.views or []):
            if hasattr(p, "rcache"):
                p.rcache.clear()
        self.dirty = True

    def user(self, name):
        if name and name != "system":
            self.push(User(self, name))

    def say(self, t):
        self.toast = (t, time.time() + 3)
        self.dirty = True

    # ---- the music player: it belongs to the app, so it outlives the post and its controls
    # work from any page (M pause, K/L seek, J stop)
    @staticmethod
    def mmss(sec):
        s = int(max(0, sec))
        return f"{s // 60}:{s % 60:02d}"

    def audio_pos(self):
        s = getattr(self, "audio", None)
        if not s:
            return 0.0
        return s["off"] + (0 if s["paused"] else time.monotonic() - s["t0"])

    def audio_kill(self):
        s = getattr(self, "audio", None)
        if s:
            p = s.get("player")
            if p is not None and p.poll() is None:
                p.terminate()
            s["player"] = None

    def audio_play(self, url, kind, name, off=0.0):
        """Start (or restart, for a seek or resume) at off seconds."""
        self.audio_kill()
        cmd = (["ffplay", "-nodisp", "-autoexit", "-loglevel", "error"]
               if kind == "yt" or shutil_which("ffplay") else ["pw-play"])
        if off > 0.2 and cmd[0] == "ffplay":
            cmd += ["-ss", f"{off:.1f}"]
        try:
            p = subprocess.Popen(cmd + [url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            self.say("No player: " + str(exc)[:20])
            return False
        self.audio = {"url": url, "kind": kind, "name": name, "t0": time.monotonic(),
                      "off": off, "paused": False, "player": p}
        self.say("Playing " + name)     # the whole name: the footer fits it, no slice
        return True

    def audio_stop(self):
        if getattr(self, "audio", None):
            self.audio_kill()
            self.audio = None
            self.say("Audio stopped")

    def audio_pause(self):
        """M: pause where it is, again to carry on."""
        s = getattr(self, "audio", None)
        if not s:
            self.say("J plays the audio first")
            return
        if s["paused"]:
            if self.audio_play(s["url"], s["kind"], s["name"], s["off"]):
                self.say("Resumed at " + self.mmss(s["off"]))
        else:
            s["off"], s["paused"] = self.audio_pos(), True
            self.audio_kill()
            self.say("Paused at " + self.mmss(s["off"]) + "  M plays on")

    def audio_seek(self, delta):
        """,/. : rewind / fast forward 10 s."""
        s = getattr(self, "audio", None)
        if not s:
            self.say("J plays the audio first")
            return
        off = max(0.0, self.audio_pos() + delta)
        if s["paused"]:
            s["off"] = off
            self.say("At " + self.mmss(off) + "  M plays on")
            return
        self.audio_play(s["url"], s["kind"], s["name"], off)

    def audio_progress(self, got, total):
        self.audio_dl = (got, total)
        self.dirty = True

    def audio_tip(self):
        """The footer line while audio loads or plays ('' when neither)."""
        dl = getattr(self, "audio_dl", None)
        if dl:
            got, total = dl
            frac = (got / total) if total else 0.0
            n = int(frac * 10)
            return "Loading audio [" + "#" * n + "-" * (10 - n) + f"] {int(frac * 100)}%"
        s = getattr(self, "audio", None)
        if s:
            return ("M play  " if s["paused"] else "M pause  ") + "K/L seek  J stop  " + s["name"]
        return ""

    # ---- a video left playing after its post: mpv keeps the screen, the app keeps the controls
    def video_tip(self):
        v = getattr(self, "video", None)
        return "J stops the video  " + (v.get("title") or "Video") if v else ""

    def video_keys(self, k):
        """J stops a video left playing; every other key stays with the page (T = top)."""
        v = getattr(self, "video", None)
        if v and k == "j":
            self.video_stop()
            return True
        return False

    def video_stop(self):
        """J: stop the video left playing (its screen comes back when mpv has exited)."""
        v = getattr(self, "video", None)
        if not v:
            return
        if v.get("persistent"):             # the player stays: only the file stops
            try:
                v["ipc"].cmd("stop")
            except Exception:
                pass
            self.video = None
            if v.get("done"):
                v["done"]()                  # the app's page goes back on the TV
            self.say("Video stopped")
            return
        v["stopping"] = True
        p = v.get("proc")
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(2)
            except Exception:
                try:
                    p.kill()
                    p.wait(1)
                except Exception:
                    pass
        self.say("Video stopped")

    def video_tick(self, now):
        """The video left playing: take its screen back once mpv has exited."""
        v = getattr(self, "video", None)
        if not v:
            return
        if v.get("persistent"):             # the player lives on: stop only when the file ends
            try:
                gone = v["proc"] is None or v["proc"].poll() is not None
                if gone or v["ipc"].get("eof-reached", .3):   # a busy GL init must not freeze the app
                    if not gone:
                        v["ipc"].cmd("stop")
                    self.video = None
                    self.dirty = True
                    if v.get("done"):
                        v["done"]()
            except Exception:
                pass
            return
        if v["proc"].poll() is None:
            return
        if now < v.get("retry_at", 0):
            return
        try:
            v["proc"].wait(1)                # reap it: no zombie under the app
        except Exception:
            pass
        scr = getattr(self, "screens", None)
        ok = scr.reclaim_screen(v["name"], now) if scr is not None else False
        try:
            with open("/tmp/cz-video.log", "a") as f:
                f.write("\n[app] reclaim %s: %r (try %d)\n" % (v["name"], ok, v.get("tries", 0) + 1))
        except OSError:
            pass
        if not ok and v.get("tries", 0) < 15:  # the guest may still hold it: keep trying
            v["tries"] = v.get("tries", 0) + 1
            v["retry_at"] = now + 1.0
            return
        self.video = None
        try:
            v["ipc"].close()
        except Exception:
            pass
        self.say("Video ended" if ok else "Video ended - the screen is busy")
        self.dirty = True

    def post_row(self, e):
        w = wrap(summary(e))
        t = clean(e.get("title")) if e.get("title") and not hidden(e) else ""
        # b keeps the whole rest: the list wraps it into as many lines as Display > Feed Lines asks
        a, b = (t, " ".join(w)) if t else (w[0] if w else "", " ".join(w[1:]))
        n = e.get("repliesCount") or 0
        pid = e.get("postId") or e.get("id")
        pre = unread.prefix("feed", str(pid), self.reads) if pid else ""
        meta = (f"{n} repl{'y' if n == 1 else 'ies'}  " if n else "")
        h = pre + "@" + clean(e.get("authorUsername") or "?")
        tp = e.get("topics") if isinstance(e.get("topics"), list) else []
        if tp:                                   # the web card's topic tags, right-aligned with the time
            meta = "#" + " #".join(clean(x) for x in tp[:5 if W >= 640 else 2]) + "  " + meta
        if W >= 640:                              # HDMI has the room of the web card; the panel stays short
            bm = e.get("bookmarksCount") or 0
            if bm:
                meta = f"{bm} saved  " + meta
            if e.get("isNSFW"):
                meta = "NSFW  " + meta
        return h, meta + ago(e.get("createdAt")), a, b

    def open_post(self, e):
        pid = e.get("postId") or e.get("id")
        if pid:
            self.seen(pid)
            self.push(Entry(self, str(pid), e))

    def seen(self, pid):
        """Mark a post read and drop the cached row strings so its dot goes away now."""
        if not pid:
            return
        self.reads.mark("feed", str(pid))
        for v in (self.views or []):
            if hasattr(v, "rcache"):
                v.rcache.clear()

    def topic_row(self, t):
        n = next((t[k] for k in ("postsCount", "postCount", "count", "entriesCount") if isinstance(t.get(k), int)), None)
        return "#" + clean(t.get("slug") or t.get("name") or t.get("id")), "", \
            f"{n} entries" if n is not None else "", clean(t.get("description"))

    def open_topic(self, t):
        s = str(t.get("slug") or t.get("name") or t.get("id") or "")
        if s:
            self.push(List(self, "#" + clean(s), f"/topics/{quote(s.lower(), safe='')}/posts", self.post_row, self.open_post))

    def note_row(self, n):
        m = n.get("metadata") if isinstance(n.get("metadata"), dict) else {}
        t = m.get("replyContent") or m.get("postContent") or m.get("messageContent") or n.get("reason")
        return ("" if n.get("read") else "* ") + "@" + clean(n.get("actorUsername") or "system"), ago(n.get("createdAt")), \
            NOTE.get(n.get("type"), clean(n.get("type")).replace("_", " ")), re.sub(r"\s+", " ", clean(t))

    def open_note(self, n):
        i = n.get("id") or n.get("notificationId")
        if i and not n.get("read"):
            def done(r, err):
                if not err:
                    n["read"] = True
                    self.unread = max(0, self.unread - 1)
                    self.restyle()
            self.job(lambda a: a.call("PATCH", "/notifications/" + quote(str(i), safe="")), done)
        m = n.get("metadata") if isinstance(n.get("metadata"), dict) else {}
        tid = n.get("targetId")
        pid = m.get("postId") or m.get("threadId") or (tid if n.get("targetType") == "post" else None)
        # a reply notification's targetId is the POST; the reply is metadata.replyId
        rid = m.get("replyId") or (tid if n.get("targetType") == "reply" else None)
        import more
        if n.get("type") == "dm_message" and n.get("actorUsername"):
            more.cmail_to(self, n["actorUsername"])
        elif n.get("type") in ("chat_mention", "guild_chat_message") and (m.get("roomSlug") or m.get("roomId")):
            self.push(more.Chat(self, "circ", str(m.get("roomId") or m["roomSlug"]), clean(m.get("roomName") or m.get("roomSlug"))))
        elif n.get("type") in ("dm_message", "chat_mention", "guild_chat_message", "new_follower", "poke"):
            self.user(n.get("actorUsername"))
        elif pid:
            self.push(Entry(self, str(pid)))
        elif rid:
            self.open_reply(rid)
        else:
            self.user(n.get("actorUsername"))

    def open_reply(self, rid):
        def done(r, err):
            d = r.get("data") if r else None
            if isinstance(d, dict) and d.get("postId"):
                self.seen(d["postId"])
                self.push(Entry(self, str(d["postId"])))
            else:
                self.say(err or "Not found")
        self.job(lambda a: a.call("GET", "/replies/" + quote(str(rid), safe="")), done)

    def saved_row(self, b):
        e = b.get("post") or b.get("reply") or b
        if isinstance(e, dict) and (e.get("content") or e.get("title") or e.get("authorUsername")):
            return self.post_row(e)
        return "Saved " + clean(b.get("type") or "entry"), ago(b.get("createdAt")), "Enter opens it, Del removes it", ""

    def open_saved(self, b):
        if b.get("postId"):
            self.seen(b["postId"])
            self.push(Entry(self, str(b["postId"])))
        elif b.get("replyId"):
            self.open_reply(b["replyId"])

    # ---- screen and keys
    def center(self, d, t, c):
        ls = wrap(t)[:4]
        for k, x in enumerate(ls):
            d.text(((W - d.textlength(x, font=F)) / 2, 78 - len(ls) * 7 + k * LH), x, font=F, fill=c)

    def side_view(self):
        """The view the panel header lights: the side menu's entry while Tab focus is on it."""
        if not self.side_focus:
            return self.view
        mk = menu_keys()
        key = mk[self.side_sel] if 0 <= self.side_sel < len(mk) else ""
        return VIEW_KEYS.index(key) if key in VIEW_KEYS else self.view

    def side_entries(self):
        """The panel header: the five views; while Tab focuses the side menu, its entries
        (so the ones after More can scroll into view)."""
        if not self.side_focus:
            return [(v, j) for j, v in enumerate(VIEWS)]
        import more
        tab = more.menu_table()
        return [(tab.get(k, (k.title(), None))[0],
                 VIEW_KEYS.index(k) if k in VIEW_KEYS else None) for k in menu_keys()]

    def draw(self):
        self.mask_off = True            # no rain: never build a rain mask
        self.serials[look()] = self.serials.get(look(), 0) + 1
        d = FastDraw(self.img, mask=None if self.mask_off else getattr(self, "mask", None))
        self.body_off = (0, 0)
        p, self.solid = self.page(), []
        sig = getattr(self, "_psig", None)
        if sig is None:
            sig = self._psig = {}
        if not getattr(p, "covers_body", False):      # a list clears/paints the body itself
            d.rectangle((0, 0, W, H), fill=BG)
            sig.clear()                               # the fill wiped the bars
        p.draw(d)
        k = look()
        m = getattr(self, "multi", None)
        mf = bool(m and m.focused)
        hv = self.side_view() if not self.stack else self.view   # the side menu moves the header too
        ents = self.side_entries() if not self.stack else []
        sel = min(self.side_sel, len(ents) - 1) if self.side_focus and ents else hv
        ver = (("◉ " if mf else "○ ") + "v" + VERSION) if m else ("v" + VERSION)
        vw = UF.getlength(ver)
        # 0.8.7: the selected entry is always the first one shown, so every option
        # (New Entry, Help...) is visible and highlighted as the strip scrolls.
        start = sel if self.side_focus and ents else 0
        cnt = p.count() if hasattr(p, "count") else ""
        mh = p.media_hint() if hasattr(p, "media_hint") else ""
        head = (k, bool(self.stack), p.title if self.stack else None, self.view, self.unread,
                bool(m), mf, hv, tuple(lab for lab, _ in ents), sel, start, cnt, mh)
        if sig.get("head") != head:
            n0 = len(d.ops)
            d.rectangle((0, 0, W, TOP - 1), fill=BG)
            d.text((W - 5 - vw, 2), ver, font=UF, fill=CODE if mf else DIM)
            cw = int(d.textlength(cnt, font=UF)) if cnt else 0
            mw = int(d.textlength(mh, font=UF)) if mh else 0
            rx = W - 5 - vw
            if cnt:                                   # the page counter lives in the header now
                rx -= 8 + cw
                d.text((rx, 2), cnt, font=UF, fill=DIM)
            if mh:                                    # the media keys too: the footer keeps the page's
                rx -= 8 + mw
                d.text((rx, 2), mh, font=UF, fill=DIM)
            if self.stack:
                n = max(1, int((rx - 10) / UFB.getlength("M")))
                d.text((5, 1), clean(p.title)[:n], font=UFB, fill=FG)
            else:
                x = 5
                for j in range(start, len(ents)):
                    lab, vi = ents[j]
                    if vi == 2 and self.unread:
                        lab += " " + ("99+" if self.unread > 99 else str(self.unread))
                    w = d.textlength(lab, font=UFB)
                    if x > 5 and x + w > rx - 3:
                        break
                    if j == sel:
                        d.rectangle((x - 3, 0, x + w + 2, TOP - 3), fill=FG)
                    d.text((x, 1), lab, font=UFB, fill=BG if j == sel else DIM)
                    x += w + 10
            d.line((0, TOP - 2, W, TOP - 2), fill=LINE)
            sig["head"], sig["head_ops"] = head, d.ops[n0:]
        else:
            d.ops.extend(sig["head_ops"])             # still drawn, just not again
        t = self.toast[0] if self.toast[1] > time.time() else ""
        tip = p.hint_text() if hasattr(p, "hint_text") else p.hint()
        at = self.video_tip() or self.audio_tip()   # the player's controls or the download bar, on every page
        if at:
            tip = at
        foot = (k, t, bool(t), bool(getattr(p, "err", "")), tip, PREF["size"])
        if sig.get("foot") != foot:
            n0 = len(d.ops)
            d.rectangle((0, BOT, W, H), fill=BG)
            d.line((0, BOT, W, BOT), fill=LINE)
            n = max(8, int((W - 10) / UF.getlength("M")))
            s = t or tip
            if len(s) > n:                                    # drop whole items, never half of one
                segs = s.split("  ")
                while segs and len("  ".join(segs)) > n:
                    segs.pop()
                s = "  ".join(segs) if segs else s[:n - 1] + "\u2026"
            d.text((5, BOT + 1), s, font=UF,
                   fill=FG if t else BAD if getattr(p, "err", "") else DIM)
            sig["foot"], sig["foot_ops"] = foot, d.ops[n0:]
        else:
            d.ops.extend(sig["foot_ops"])
        self.ops = set(d.ops)
        return self.img

    def menu_number(self, n):
        """0.8.5: number n opens the n-th side-menu entry (the same table the side bar lists)."""
        mk = menu_keys()
        if not (1 <= n <= len(mk)):
            return False
        self.side_sel = n - 1
        import more
        more.menu_open(self, mk[n - 1])
        return True

    def big_screen(self):
        """Is the HDMI screen there? The side menu lives on it (W is only the body width)."""
        scr = getattr(self, "screens", None)
        return bool(getattr(scr, "big", None)) if scr is not None else W >= 640

    def side_key(self, k, shift=False):
        """Tab focuses the HDMI side menu: up/down move in it (the five views switch as they
        scroll), Enter opens the entry, Tab goes across. True when the key was used here."""
        if self.stack or not (self.big_screen() and side_on()):
            self.side_focus = False
            return False
        mk = list(menu_keys())
        if k == "tab":
            self.side_focus = not self.side_focus
            if self.side_focus:
                cur = VIEW_KEYS[self.view] if 0 <= self.view < len(VIEW_KEYS) else ""
                self.side_sel = mk.index(cur) if cur in mk else 0
                self.say("Side menu: up/down, Enter opens, Tab goes back")
            else:
                self.say("")
                self.pre.clear()
            return True
        if not self.side_focus:
            return False
        if k in ("up", "down") and mk:
            self.side_sel = ((self.side_sel - 1) if k == "up" else (self.side_sel + 1)) % len(mk)
            key = mk[min(self.side_sel, len(mk) - 1)]
            if key in VIEW_KEYS:        # a view switches as it scrolls
                import more
                more.menu_open(self, key)
            else:                       # a page is built ahead; Enter switches to it
                self.preload(key)
            return True
        if k in ("enter", "space", "right") and mk:
            key = mk[min(self.side_sel, len(mk) - 1)]
            self.side_focus = False
            p = self.pre.pop(key, None)
            self.pre.clear()
            if p is not None:
                self.push(p)
            else:
                import more
                more.menu_open(self, key)
            return True
        if k in ("esc", "left", "backspace"):
            self.side_focus = False
            self.pre.clear()
            return True
        self.side_focus = False          # any other key goes across to the page
        self.pre.clear()
        return False

    def preload(self, key):
        """Build a side-menu page ahead of Enter: nothing is shown and nothing is toggled.

        Only the entries more.PRELOAD lists are built: a pure page builder, no async push,
        no immediate side effect."""
        import more
        if key in self.pre or key not in more.PRELOAD:
            return False
        cap = self._cap = []
        try:
            more.menu_open(self, key)
        except Exception:
            pass                        # a hover must never crash the app
        finally:
            self._cap = None
        if cap:
            self.pre[key] = cap[0]
        while len(self.pre) > 3:         # a hover does not hoard pages
            self.pre.pop(next(iter(self.pre)))
        return bool(cap)

    def key(self, k, shift=False):
        """False = quit."""
        # a hovered side-menu section is only shown: keys go to the side menu, not into it
        p = self.key_page()
        self.dirty, self.last = True, time.time()
        if k != "esc":
            self.ask = 0
        if getattr(p, "typing", False):
            c = None
            if len(k) == 1 and k.isalnum():
                c = (k.upper() if k.isalpha() else SHIFT.get(k, k)) if shift else k
            elif k in SYM:
                c = SYM[k]
            elif k in PLAIN:
                c = SHIFT.get(k, PLAIN[k]) if shift else PLAIN[k]
            if c is not None:
                p.char(c)
                return True
            return p.key(k)
        if not getattr(p, "rawkeys", False):
            k = keymap().get(k, k)       # the configured arrow keys; typing keeps them as text
        if k == "esc" and getattr(p, "rawkeys", False):
            p.key(k)                     # a remap capture can cancel with Esc
            return True
        if not getattr(p, "typing", False) and getattr(self, "audio", None):
            if k == "m":                     # the player's controls work on any page
                self.audio_pause()
                return True
            if k in ("k", "l"):              # K rewinds, L fast-forwards 10 s
                self.audio_seek(-10 if k == "k" else 10)
                return True
            if k == "j":
                self.audio_stop()
                return True
        if not self.side_focus and not getattr(p, "rawkeys", False) and k in ("6", "7"):
            v = volume(-5 if k == "6" else 5)              # 6/7: system volume down/up
            self.say(("Volume %d%%" % v) if v is not None else
                     ("Volume down" if k == "6" else "Volume up"))
            return True
        if k in ("home", "end") and hasattr(p, "jump"):
            p.jump(k)
            return True
        fn = k in ("f1", "f2", "f3", "f4", "f5")   # Fn+ the number row
        if fn and not getattr(p, "typing", False) and not self.stack:
            k = k[1:]
        if not self.stack and len(k) == 1 and k.isdigit():
            i = int(k) - 1
            if not fn and self.side_focus:        # in the side menu 1-8 pick an entry (Tab leaves)
                if self.menu_number(int(k)):
                    return True
            elif 0 <= i < 4:                      # 1-2 (Fn+1-2) panel size, 3-4 HDMI size
                key = "size" if i < 2 else "size_hdmi"
                z = list(SIZES)
                cur = PREF[key] if PREF.get(key) in z else "Normal"
                n = max(0, min(len(z) - 1, z.index(cur) + (-1 if i in (0, 2) else 1)))
                set_size(z[n], key)
                save_ui()
                self.restyle()
                self.say("Text size: " + z[n])
                return True
            elif i == 4:                         # Fn+5: the HDMI side panel
                if self.big_screen() and hasattr(self, "toggle_side"):
                    self.toggle_side()
                elif self.big_screen():
                    set_side(not side_on())
                    b = getattr(self, "buf", None)
                    if b:
                        b.clear()
                    self.restyle()
                else:
                    self.say("The side panel is on the HDMI screen")
                return True
        if self.video and not getattr(p, "typing", False) and self.video_keys(k):
            return True                  # a video left playing keeps M/K/L/J
        if k == "esc" and not self.stack and time.time() < self.ask:
            return False                 # a second Esc within three seconds quits
        if self.side_key(k, shift):
            return True
        if k == "t" and not getattr(p, "typing", False):
            # T returns to the top of the Feed from anywhere; chat and writing keep T,
            # also when a menu is open over them (the whole stack counts, not just the top)
            import more
            pages = self.stack + ([self.views[self.view]] if self.views else [])
            if not any(isinstance(x, (more.Chat, Compose)) for x in pages):
                while self.stack:
                    self.pop()
                self.view = 0
                p = self.page()
                if hasattr(p, "jump"):
                    p.jump("home")
                return True
        if k == "tab" and not self.stack:
            self.view = (self.view + (-1 if shift else 1)) % len(VIEWS)
        elif k == "tab" and self.stack and isinstance(p, Entry):
            self.pop()                   # Tab leaves a post too (its views key does nothing there)
        elif k in ("esc", "backspace"):
            if self.stack:
                self.pop()
            elif k == "esc" and self.big_screen() and side_on() and not self.side_focus:
                # Esc moves from the page into the side panel and arms the quit ask:
                # a second Esc within three seconds quits, Tab goes back
                self.side_focus = True
                mk = list(menu_keys())
                cur = VIEW_KEYS[self.view] if 0 <= self.view < len(VIEW_KEYS) else ""
                self.side_sel = mk.index(cur) if cur in mk else 0
                self.ask = time.time() + 3
                self.say("Esc again quits, Tab goes back")
            elif k == "esc":
                return self.quit_key()
        else:
            p.key(k)
        return True

    def quit_key(self):
        """Esc at the top level: the first one asks, a second within three seconds quits."""
        if time.time() < self.ask:
            return False
        self.ask = time.time() + 3
        self.say("Press Esc again to quit")
        return True

import tiles  # installs the List/Entry row-tile cache (same folder)
