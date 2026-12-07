"""czmulti — two Cardputer Zero apps at once, one screen each, one keyboard between them.

A small broker (`czmultid.py`) owns the keyboard and the screen leases; apps talk to it
over a Unix socket.  An app that does not use this module keeps working exactly as
before (the broker is optional).

For an app
----------
    import czmulti
    c = czmulti.Client("cyberspace")          # None when no broker is running
    if c:
        for k in c.poll():                    # key names, same as cz.Keys
            app.key(k)
        focused = c.focused                  # draw the indicator
        c.launch("ZeroJ", screen="panel")     # ask the broker to start another app
        c.request_focus()                     # optional: the Alt+Tab hotkey does this

The broker sends key events only to the focused app and tracks which app owns the panel
and which owns HDMI.  The Alt+Tab hotkey (configurable) moves focus and every app gets
a `focus` event so it can show "◉ <name>" while it has the controls.

Protocol: one JSON object per line over SOCK_STREAM.
    app -> broker   hello {app, pid, screens, want} | key? no | focus | focus_pid {pid} |
                    assign {slots: [{pid, screen}]} | launch {name|cmd, screen} |
                    claim {screen} | release {screen} | mirror {on} | bye
    broker -> app   welcome {focus, screen} | key {name} | focus {on} | lease {screen, ok}
                    | guest {name, pid, screen} | apps {items} | assigned {ok}
                    | error {msg} | bye
"""
import json, os, socket, threading, time

SOCK_ENV = "CZ_MULTI_SOCK"
STATE_ENV = "CZ_MULTI_STATE"
DEFAULT_SOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/run/user/1000"), "czmulti.sock")
DEFAULT_STATE = os.path.expanduser("~/.cache/czmulti/state.json")
HOTKEY = ("leftalt", "tab")                  # hold alt, tap Tab: move the controls
SCREENS = ("panel", "hdmi")
UNIX = hasattr(socket, "AF_UNIX")


def open_server(path):
    """A listening socket for `path`: a Unix socket, or tcp:host:port for tests on Windows."""
    if UNIX:
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, mode=0o700, exist_ok=True)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(path)
        os.chmod(path, 0o600)
    else:
        _, host, port = path.split(":")
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, int(port)))
    s.listen(8)
    s.setblocking(False)
    return s


def connect_socket(path, timeout=2.0):
    """The client end of open_server()."""
    if UNIX:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(path)
    else:
        _, host, port = path.split(":")
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((host, int(port)))
    return s


def sock_path():
    return os.environ.get(SOCK_ENV) or DEFAULT_SOCK


def state_path():
    return os.environ.get(STATE_ENV) or DEFAULT_STATE


def read_state():
    """The last status the broker wrote, or {}."""
    for _ in range(4):                   # Windows: the broker may be replacing it; retry
        try:
            with open(state_path()) as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except OSError:
            time.sleep(.003)
        except ValueError:
            return {}
    return {}


def badge(name, focused):
    """One-line indicator every app can draw: dim when another app has the controls."""
    return ("\u25c9 " if focused else "\u25cb ") + name


class Client:
    """The app end of the broker.  Thread-safe enough for one reader (the app loop)."""
    def __init__(self, app, screens=SCREENS, want=None, timeout=2.0, role=None):
        self.app, self.focused, self.screen = app, False, None
        self.pid = os.getpid()
        self.shift_down = False
        self.lease_ok = None
        self.assigned = None             # the picker's assign answer
        self.app_list = None
        self.guest = None
        self.swapped = 0                 # bumps on every t=='swap' broadcast
        self.speed = {"preset": "5 fps", "bg_fps": 5}
        self.quit = False
        self.yield_req = False
        self.unyield_req = None
        self.running = []                # the apps the broker lists as running
        self.stopped = []                # pids the broker has confirmed stopped
        self.lender = None               # who lent us the screen on a lease
        self.actions = []                # one-shot actions from the broker (Alt+F: "fps")
        self._keys = []
        self.screens, self.error, self._buf = tuple(screens), "", b""
        self.socks = []
        try:
            self.sock = connect_socket(sock_path(), timeout)
        except OSError as e:
            raise NotAvailable(str(e)) from e
        self.sock.settimeout(None)
        self.socks = [self.sock]
        hello = {"t": "hello", "app": app, "pid": os.getpid(),
                 "screens": list(self.screens), "want": want}
        if role is not None:
            hello["role"] = role
        self._send(hello)
        self.sock.settimeout(timeout)
        for ev in self._events(need="welcome"):
            pass
        self.sock.settimeout(0)

    # -- wire
    def _send(self, d):
        try:
            self.sock.sendall((json.dumps(d, separators=(",", ":")) + "\n").encode())
            return True
        except OSError:
            return False

    def _events(self, need=None, limit=200):
        """Yields decoded events; returns early after `need` arrives."""
        out = []
        for _ in range(limit):
            try:
                chunk = self.sock.recv(4096)
            except (BlockingIOError, socket.timeout):
                break
            except OSError:
                self.error = "broker gone"
                break
            if not chunk:
                self.error = "broker gone"
                break
            self._buf += chunk
            while b"\n" in self._buf:
                line, self._buf = self._buf.split(b"\n", 1)
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                self._take(ev)
                out.append(ev)
                if need and ev.get("t") == need:
                    return out
        return out

    def _take(self, ev):
        t = ev.get("t")
        if t == "key":
            if "shift" in ev:
                self.shift_down = bool(ev.get("shift"))
            self._keys.append((str(ev.get("name")), int(ev.get("value", 1))))
        if t == "focus":
            self.focused = bool(ev.get("on"))
        elif t == "lease":
            self.lease_ok = bool(ev.get("ok"))
            self.lender = ev.get("lender")
            if ev.get("ok"):
                self.screen = ev.get("screen")
        elif t == "assigned":
            self.assigned = bool(ev.get("ok"))
        elif t == "apps":
            self.app_list = [str(x) for x in (ev.get("items") or [])]
            self.running = ev.get("running") or []
        elif t == "guest":
            self.guest = ev
        elif t == "swap":
            self.swapped = int(self.swapped or 0) + 1
        elif t == "welcome":
            self.focused = bool(ev.get("focus"))
            self.screen = ev.get("screen")
            if "speed" in ev:
                self.speed = ev["speed"]
        elif t == "speed":
            self.speed = {"preset": ev.get("preset"), "bg_fps": ev.get("bg_fps")}
        elif t == "quit":
            self.quit = True
        elif t == "yield":
            self.yield_req = True
        elif t == "unyield":
            self.unyield_req = ev.get("screen")
        elif t == "stopped":
            self.stopped.append(int(ev.get("pid")))
        elif t == "action":
            self.actions.append(str(ev.get("name")))
        elif t == "error":
            self.error = str(ev.get("msg") or "error")

    # -- app API
    def _drain(self):
        self._events()
        out, self._keys = self._keys, []
        return out

    def poll(self):
        """Key names for this app (presses and repeats); releases are dropped."""
        return [n for n, v in self._drain() if v]

    def poll_events(self):
        """(name, value) with value 1 press, 2 repeat, 0 release: for apps that track key-up."""
        return self._drain()

    def send(self, **d):
        return self._send(d)

    def shift(self):
        """Whether Shift is held, as the broker last reported it (for typing through the broker)."""
        return self.shift_down

    def request_focus(self):
        return self._send({"t": "focus"})

    def focus_pid(self, pid):
        """Picker only: give the keyboard to the app with this pid."""
        return self._send({"t": "focus_pid", "pid": int(pid)})

    def assign(self, slots):
        """Picker only: put running apps on screens: [{"pid": p, "screen": s}, ...].
        A moved app gets a `swap` event so it can reopen its picture on the other screen."""
        return self._send({"t": "assign",
                           "slots": [{"pid": int(s["pid"]), "screen": s["screen"]} for s in slots]})

    def keyboard(self, on):
        """Release the real keyboard to a child (e.g. a game) or take it back."""
        return self._send({"t": "keys", "on": bool(on)})

    def claim(self, screen):
        if screen not in SCREENS:
            return False
        return self._send({"t": "claim", "screen": screen})

    def release(self, screen):
        return self._send({"t": "release", "screen": screen})

    def launch(self, name=None, cmd=None, screen=None):
        d = {"t": "launch"}
        if name:
            d["name"] = name
        if cmd:
            d["cmd"] = list(cmd)
        if screen:
            d["screen"] = screen
        return self._send(d)

    def apps(self):
        return self._send({"t": "apps"})

    def stop(self, pid):
        """Stop another app by pid; the broker confirms with a `stopped` event."""
        return self._send({"t": "stop", "pid": int(pid)})

    def borrow(self):
        """The picker asks for a screen; the answer arrives as `lease`."""
        return self._send({"t": "borrow"})

    def set_speed(self, preset):
        return self._send({"t": "speed", "preset": str(preset)})

    def yielded(self, screen, ok):
        return self._send({"t": "yielded", "screen": screen, "ok": bool(ok)})

    def mirror(self, on=True):
        return self._send({"t": "mirror", "on": bool(on)})

    def close(self):
        self._send({"t": "bye"})
        try:
            self.sock.close()
        except OSError:
            pass


class NotAvailable(Exception):
    """No broker is running (apps then use cz.Keys as before)."""


def connect(app, **kw):
    """Client or None: the one call an app needs at startup."""
    try:
        return Client(app, **kw)
    except NotAvailable:
        return None


class Indicator:
    """Remembers the last badge string so a page redraws only when focus changes."""
    def __init__(self, client, name=None):
        self.c, self.name, self.last = client, name or (client.app if client else ""), None

    def text(self):
        if self.c is None:
            return ""
        t = badge(self.name, self.c.focused)
        self.last = t
        return t
