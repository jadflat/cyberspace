"""czmultid — the broker behind czmulti.

Owns the keyboard once, routes key names to the focused app, holds the panel/HDMI
leases, launches guests with CZ_SCREEN set, and can hand the panel to the HDMI mirror
when a panel app has the controls.

    python3 -B czmultid.py [--socket PATH] [--state PATH] [--idle SECONDS]

It exits when the socket already has a live broker.  Alt+Tab moves the controls;
apps draw czmulti.badge() so the user can see which one has them.

Run under the user session (DBUS/XDG set) so `systemctl --user` works for the mirror.
"""
import argparse, json, os, selectors, shlex, shutil, signal, socket, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import czmulti as M

DESKTOP_DIRS = ("/usr/share/APPLaunch/applications", "/usr/share/applications",
                os.path.expanduser("~/.local/share/applications"))
MIRROR = "cz-hdmi-mirror"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def parse_hotkey(spec):
    """'leftalt+tab' -> ('leftalt', 'tab'); the second name is the tapped key."""
    parts = [p.strip() for p in (spec or "").split("+") if p.strip()]
    return (parts[0], parts[1]) if len(parts) == 2 else M.HOTKEY


def desktop_apps(dirs=DESKTOP_DIRS):
    """{Name: (Exec argv, desktop path, multi)} from the launcher's .desktop files."""
    out = {}
    for d in dirs:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".desktop"):
                continue
            path = os.path.join(d, n)
            name = exec_ = None
            nodisplay = multi = False
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("Name=") and name is None:
                            name = line[5:].strip()
                        elif line.startswith("Exec=") and exec_ is None:
                            exec_ = line[5:].strip()
                        elif line.startswith("NoDisplay=true"):
                            nodisplay = True
                        elif line.startswith("X-CzMulti=true"):
                            multi = True
            except OSError:
                continue
            if not name or not exec_ or nodisplay:
                continue
            argv = [a for a in shlex.split(exec_) if not a.startswith("%")]
            if argv:
                out.setdefault(name, (argv, path, multi))
    return out


class Keys:
    """The real keyboard: cz.Keys grabbing the tca8418 (volume keys still work)."""
    def __init__(self):
        import cz
        self.k = cz.Keys(volume=True)
        self.k.no_repeat = set()          # the broker forwards repeats itself
        self._on_up = None

    @property
    def fd(self):
        return getattr(self.k.dev, "fd", None)

    @property
    def on_up(self):
        return self._on_up

    @on_up.setter
    def on_up(self, fn):
        self._on_up = fn
        self.k.on_up = fn

    def poll(self, timeout):
        return list(self.k.poll(timeout))

    def grab(self):
        self.k.grab()

    def ungrab(self):
        self.k.ungrab()

    def held(self):
        return self.k.held()

    def close(self):
        self.k.close()


class Broker:
    def __init__(self, keys=None, path=None, state=None, hotkey=M.HOTKEY, swap_key=("leftalt", "delete"),
                 spawn=None, systemctl=None, idle=0.0, apps_dirs=DESKTOP_DIRS):
        self.path = path or M.sock_path()
        self.state_path = state or M.state_path()
        self.hotkey = hotkey
        self.swap_key = swap_key
        self.keys = keys
        self.spawn = spawn or self._spawn
        self.systemctl = systemctl or self._systemctl
        self.apps_dirs = apps_dirs
        self.idle = idle
        self.clients = {}                 # fd -> dict(sock, app, pid, want, buf)
        self.order = []                   # fds, registration order
        self.focus = None                 # fd
        self.owners = {s: None for s in M.SCREENS}   # screen -> (app, pid)
        self.guests = {}                  # pid -> dict(app, screen, proc)
        self.mirror = False
        self._keys_on = True              # a guest running a game can take the keyboard
        self._keys_client = None          # the client that took it
        self._game_client = None          # whose game holds the keys, across focus moves
        self._held = set()
        self._tab = False
        self._swaptab = False
        self._down = set()               # keys sent as pressed, for release events
        self._stop = False
        self._last = time.time()
        if keys is not None:
            try:
                keys.on_up = self._release   # cz.Keys reports releases -> value 0
                keys.ungrab()                # no clients yet: the launcher owns the keys
            except AttributeError:
                pass
        self.kfd = getattr(keys, "fd", None) if keys is not None else None
        self.sel = selectors.DefaultSelector()
        self.srv = self._listen()
        self.sel.register(self.srv, selectors.EVENT_READ)
        if self.kfd is not None:
            try:
                self.sel.register(self.kfd, selectors.EVENT_READ)
            except (KeyError, ValueError, OSError):
                self.kfd = None

    # ---- setup
    def _listen(self):
        try:
            if self._alive():
                raise SystemExit("czmultid is already running")
        except OSError:
            pass
        if M.UNIX:
            try:
                os.unlink(self.path)
            except OSError:
                pass
        return M.open_server(self.path)

    def _alive(self):
        try:
            c = M.connect_socket(self.path, .2)
            c.sendall(b'{"t":"who"}\n')
            ok = bool(c.recv(1))
            c.close()
            return ok
        except OSError:
            return False

    # ---- client bookkeeping
    def _accept(self):
        try:
            c, _ = self.srv.accept()
        except OSError:
            return
        c.setblocking(False)
        fd = c.fileno()
        self.clients[fd] = {"sock": c, "app": "?", "pid": 0, "want": None, "buf": b"",
                            "out": b"", "fd": fd}
        self.order.append(fd)
        self.sel.register(c, selectors.EVENT_READ)
        log("connect", fd)

    def _drop(self, fd, tell=True, why=""):
        c = self.clients.pop(fd, None)
        if not c:
            return
        log("drop", c["app"], "pid", c["pid"], why)
        if self._game_client == fd:
            self._game_client = None
            if not self._keys_on:
                self._keys(fd, True)             # its game died with the keys handed off
        if not self._keys_on and self._keys_client == fd and c["pid"]:
            self._keys_client, self._keys_on = None, True
            if self.keys is not None:
                try:
                    self.keys.grab()
                except (OSError, AttributeError):
                    pass
            log("keys back to the broker")
        try:
            self.sel.unregister(c["sock"])
        except (KeyError, ValueError):
            pass
        try:
            c["sock"].close()
        except OSError:
            pass
        if fd in self.order:
            self.order.remove(fd)
        for s, own in self.owners.items():
            if own and own[1] == c["pid"] and own[0] == c["app"]:
                self.owners[s] = None
        g = self.guests.pop(c["pid"], None)
        if g:                        # a guest whose connection died: tell the apps
            self._broadcast({"t": "guest", "name": g["app"], "pid": c["pid"],
                             "screen": g["screen"], "exit": True})
        if self.focus == fd:
            self.focus = next((x for x in self.order if x in self.clients), None)
            if self.focus is not None:
                self._send(self.focus, {"t": "focus", "on": True})
                self._follow_focus()
        if not self.clients and not self.guests:
            self._clear_panel()
            self._launcher(False)               # nobody left: the launcher takes the panel back
            try:
                self.keys.ungrab()              # and its keys: a deaf launcher never redraws
            except (OSError, AttributeError):
                pass
        self._push()

    def _send(self, fd, d):
        c = self.clients.get(fd)
        if not c:
            return False
        data = (json.dumps(d, separators=(",", ":")) + "\n").encode()
        return self._flush(c, data)

    def _flush(self, c, data=None):
        """Send `data` and anything queued.  An app that is not reading right now
        (a guest waiting on its game) gets a queue instead of a drop; only a
        genuinely stuck (queue over a quarter megabyte) or dead socket is dropped."""
        buf = c["out"] + data if data else c["out"]
        c["out"] = b""
        try:
            while buf:
                buf = buf[c["sock"].send(buf):]
            return True
        except (BlockingIOError, InterruptedError):
            c["out"] = buf
            if len(buf) > 262144:
                c["out"] = b""
                self._drop(c["fd"], why="queue full")
                return False
            return True
        except OSError as e:
            self._drop(c["fd"], why=f"send: {e}")
            return False

    def _broadcast(self, d, skip=None):
        for fd in list(self.order):
            if fd != skip:
                self._send(fd, d)

    def _read(self, fd):
        c = self.clients[fd]
        try:
            chunk = c["sock"].recv(4096)
        except (BlockingIOError, OSError):
            return
        if not chunk:
            self._drop(fd, why="eof")
            return
        c["buf"] += chunk
        while b"\n" in c["buf"]:
            line, c["buf"] = c["buf"].split(b"\n", 1)
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            self._message(fd, msg)

    def _clear_panel(self):
        """The launcher draws over what is on the panel, not under it: wipe the guest's
        last frame so its art does not ghost through the menu."""
        try:
            with open("/dev/fb1", "r+b") as f:
                f.seek(0)
                f.write(b"\0" * (320 * 170 * 2))
        except OSError:
            pass

    def _launcher(self, stop):
        """Pause/resume the M5 launcher.  The broker owns it for the whole two-app
        session, so orphaned app wrappers cannot leave it stopped (2026-12-04 freeze)."""
        try:
            out = subprocess.run(
                ["pgrep", "-f", "^/usr/share/APPLaunch/bin/M5CardputerZero-APPLaunch$"],
                capture_output=True, text=True, timeout=2).stdout.split()
        except (OSError, ValueError):
            return
        for pid in out:
            try:
                os.kill(int(pid), signal.SIGSTOP if stop else signal.SIGCONT)
            except (OSError, ValueError):
                pass

    def _message(self, fd, m):
        c = self.clients.get(fd)
        if not c:
            return
        t = m.get("t")
        if t == "hello":
            c["app"] = str(m.get("app") or "?")
            c["pid"] = int(m.get("pid") or 0)
            c["want"] = m.get("want")
            first = self.focus is None
            if first:
                self.focus = fd
            lease = self.owners.get(c["want"])
            if c["want"] in self.owners and lease is None:
                self.owners[c["want"]] = (c["app"], c["pid"])
            self._send(fd, {"t": "welcome", "focus": first,
                            "screen": c["want"] if self.owners.get(c["want"], (0,))[0] == c["app"] else None})
            if first:
                self._broadcast({"t": "focus", "on": True}, skip=fd)
            if len(self.clients) == 1:
                self._launcher(True)            # the first app in: the launcher yields the panel
                try:
                    self.keys.grab()            # keys come to the broker until the last app leaves
                except (OSError, AttributeError):
                    pass
            self._push()
            log("hello", c["app"], "focus" if first else "waiting")
        elif t == "who":
            self._send(fd, {"t": "hello", "app": "czmultid", "pid": os.getpid()})
        elif t == "focus":
            self._set_focus(fd)
        elif t == "claim":
            s = m.get("screen")
            ok = s in self.owners and (self.owners[s] is None or self.owners[s] == (c["app"], c["pid"]))
            if ok:
                self.owners[s] = (c["app"], c["pid"])
            self._send(fd, {"t": "lease", "screen": s, "ok": ok})
            self._push()
        elif t == "release":
            s = m.get("screen")
            if s in self.owners and self.owners[s] == (c["app"], c["pid"]):
                self.owners[s] = None
                self._push()
        elif t == "launch":
            self._launch(fd, m)
        elif t == "apps":
            table = desktop_apps(self.apps_dirs)
            self._send(fd, {"t": "apps",
                            "items": sorted(n for n, a in table.items() if a[2])})
        elif t == "mirror":
            self._mirror(bool(m.get("on")))
        elif t == "keys":
            self._keys(fd, bool(m.get("on", True)))
        elif t == "bye":
            self._drop(fd, why="bye")

    def _keys(self, fd, on, end_game=True):
        """Let a guest take the real keyboard (grab/ungrab) and stop routing it here.
        `end_game` is False when the focus moved away from a running game: the broker
        holds the keys for the new app, but remembers the game is still running."""
        if on == self._keys_on:
            return
        self._keys_on = on
        who = (self.clients.get(fd) or {}).get("app", "?")
        log("keys", "to" if not on else "from", who)
        self._keys_client = None if on else fd
        if not on:
            self._game_client = fd
        elif end_game:
            self._game_client = None
        if self.keys is None:
            return
        try:
            (self.keys.grab if on else self.keys.ungrab)()
        except (OSError, AttributeError):
            pass

    def _follow_focus(self):
        """The keyboard follows focus: when a game's app loses the controls the broker
        takes the keyboard for the new app; when the game's app is focused again the
        keys go back to it (its game is still running)."""
        if self._game_client is None:
            return
        if self.focus != self._game_client and not self._keys_on:
            self._keys(self.focus, True, end_game=False)
        elif self.focus == self._game_client and self._keys_on:
            self._keys(self._game_client, False)

    def _set_focus(self, fd):
        if fd not in self.clients:
            return
        if self.focus == fd:
            self._send(fd, {"t": "focus", "on": True})
            return
        if self.focus is not None:
            self._send(self.focus, {"t": "focus", "on": False})
        self.focus = fd
        self._send(fd, {"t": "focus", "on": True})
        self._follow_focus()
        self._push()
        log("focus", self.clients[fd]["app"])

    # ---- keys
    def _key(self, events):
        held = set()
        try:
            held = set(self.keys.held())
        except (AttributeError, OSError):
            pass
        mod, tap = self.hotkey
        combo = mod in held
        swap_mod, swap_tap = self.swap_key
        swaps = (swap_tap, "backspace") if swap_tap == "delete" else (swap_tap,)
        # the Cardputer Zero's printed del emits backspace, so it swaps too
        swap_combo = swap_mod in held
        route = self._keys_on               # during a game the guest owns the keys; ours are the hotkeys
        for k in events:
            if k in swaps and swap_combo:
                if not self._swaptab:
                    self._swap()
                self._swaptab = True
                continue                        # Alt+Delete is ours
            if k in swaps:
                self._swaptab = False
            if k == tap:
                if combo:
                    if not self._tab:          # once per press, not on auto-repeat
                        self._cycle()
                    self._tab = True
                    continue                    # Alt+Tab is ours
                self._tab = False
            if route and self.focus is not None:
                val = 2 if k in self._down else 1
                self._down.add(k)
                self._send(self.focus, {"t": "key", "name": k, "value": val,
                                        "shift": bool({"leftshift", "rightshift"} & held)})
        if tap not in held:
            self._tab = False
        if swap_tap not in held and "backspace" not in held:
            self._swaptab = False
        self._held = held


    def _release(self, k):
        """A key went up: forward value 0 so apps that track held keys can release them."""
        self._down.discard(k)
        if not self._keys_on or self.focus is None:
            return
        try:
            held = set(self.keys.held()) if self.keys else set()
        except OSError:
            held = set()
        self._send(self.focus, {"t": "key", "name": k, "value": 0,
                                "shift": bool({"leftshift", "rightshift"} & held)})

    def _swap(self):
        owners = self.owners
        owners["panel"], owners["hdmi"] = owners.get("hdmi"), owners.get("panel")
        self._broadcast({"t": "swap"})
        self._push()
        log("screens swapped")

    def _cycle(self):
        alive = [fd for fd in self.order if fd in self.clients]
        if not alive:
            self.focus = None
            return
        i = alive.index(self.focus) if self.focus in alive else -1
        nxt = alive[(i + 1) % len(alive)]
        if self.focus is not None and self.focus != nxt:
            self._send(self.focus, {"t": "focus", "on": False})
        self.focus = nxt
        self._send(nxt, {"t": "focus", "on": True})
        self._follow_focus()
        self._push()
        log("focus ->", self.clients[nxt]["app"], "via hotkey")

    # ---- launching and the mirror
    def _launch(self, fd, m):
        c = self.clients.get(fd)
        screen = m.get("screen")
        if screen not in (None,) + M.SCREENS:
            self._send(fd, {"t": "error", "msg": "screen must be panel or hdmi"})
            return
        if screen and self.owners.get(screen) and self.owners[screen][1] != (c or {}).get("pid"):
            self._send(fd, {"t": "error", "msg": f"{screen} is still owned by {self.owners[screen][0]}"})
            return
        cmd, name = m.get("cmd"), m.get("name")
        if not cmd:
            app = desktop_apps(self.apps_dirs).get(name)
            if not app:
                self._send(fd, {"t": "error", "msg": f"no app named {name!r}"})
                return
            cmd = app[0]
        env = dict(os.environ)
        if screen:
            env["CZ_SCREEN"] = screen
        env["CZ_MULTI"] = "1"
        try:
            proc = self.spawn([str(x) for x in cmd], env)
        except OSError as e:
            self._send(fd, {"t": "error", "msg": f"cannot start {cmd[0]}: {e}"})
            return
        label = name or os.path.basename(str(cmd[0]))
        if screen:
            self.owners[screen] = (label, proc.pid)
            self._mirror(False)      # a guest owns a screen; don't also mirror over it
        self.guests[proc.pid] = {"app": label, "screen": screen, "proc": proc}
        self._broadcast({"t": "guest", "name": label, "pid": proc.pid, "screen": screen})
        self._push()
        log("launch", label, "on", screen or "both", "pid", proc.pid)

    @staticmethod
    def _spawn(cmd, env):
        return subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)

    @staticmethod
    def _systemctl(action):
        subprocess.call(["systemctl", "--user", action, MIRROR],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _mirror(self, on):
        if on and self.owners["hdmi"]:
            self._broadcast({"t": "error",
                             "msg": f"hdmi is used by {self.owners['hdmi'][0]}; the mirror needs it free"})
            return
        try:
            self.systemctl("start" if on else "stop")
            self.mirror = on
        except OSError:
            pass
        self._push()

    def _reap(self):
        for pid, g in list(self.guests.items()):
            if g["proc"].poll() is not None:
                for s, own in self.owners.items():
                    if own and own[1] == pid:
                        self.owners[s] = None
                self.guests.pop(pid, None)
                self._broadcast({"t": "guest", "name": g["app"], "pid": pid,
                                 "screen": g["screen"], "exit": True})
                self._push()

    # ---- housekeeping
    def _push(self):
        apps = [{"app": c["app"], "pid": c["pid"], "focused": fd == self.focus}
                for fd, c in self.clients.items()]
        d = {"pid": os.getpid(), "focus": (self.clients.get(self.focus) or {}).get("app"),
             "apps": apps, "owners": {s: (o[0] if o else None) for s, o in self.owners.items()},
             "mirror": self.mirror, "hotkey": "+".join(self.hotkey), "swap_key": "+".join(self.swap_key),
             "updated": time.time()}
        try:
            os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
            tmp = self.state_path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(d, f)
            for _ in range(25):          # Windows: a reader may hold the target; retry
                try:
                    os.replace(tmp, self.state_path)
                    break
                except OSError:
                    time.sleep(.004)
        except OSError:
            pass

    def stop(self):
        self._stop = True

    def run(self):
        self._push()
        log("listening", self.path)
        idle_from = time.time()
        while not self._stop:
            timeout = .05
            try:
                events = self.keys.poll(timeout) if self.keys else []
            except OSError:
                events = []
            if events:
                self._key(events)
            elif self._tab and self.keys:
                try:
                    if self.hotkey[1] not in set(self.keys.held()):
                        self._tab = False          # the tap was released
                except OSError:
                    pass
            for sk, _ in self.sel.select(0):
                if sk.fileobj is self.srv:
                    self._accept()
                elif sk.fileobj == self.kfd:
                    try:                    # keys that landed between poll() and select()
                        evs = self.keys.poll(0) if self.keys else []
                    except OSError:
                        evs = []
                    if evs:
                        self._key(evs)
                else:
                    self._read(sk.fileobj.fileno())
            for fd in list(self.clients):        # retry queued output to busy apps
                c = self.clients.get(fd)
                if c and c["out"]:
                    self._flush(c)
            self._reap()
            if not self.clients:
                if idle_from is None:
                    idle_from = time.time()
                elif self.idle and time.time() - idle_from > self.idle:
                    break
            else:
                idle_from = None
        self.close()

    def close(self):
        self._clear_panel()
        self._launcher(False)               # the broker is leaving: the launcher takes over
        for fd in list(self.clients):
            self._send(fd, {"t": "bye"})
            self._drop(fd)
        try:
            self.sel.unregister(self.srv)
        except (KeyError, ValueError):
            pass
        try:
            self.srv.close()
        except OSError:
            pass
        if M.UNIX:
            try:
                os.unlink(self.path)
            except OSError:
                pass
        if self.mirror:
            try:
                self.systemctl("stop")
            except OSError:
                pass
        if self.keys:
            try:
                self.keys.close()
            except OSError:
                pass
        log("stopped")


def main(argv=None):
    ap = argparse.ArgumentParser(description="czmulti broker")
    ap.add_argument("--socket", default=None)
    ap.add_argument("--state", default=None)
    ap.add_argument("--hotkey", default=os.environ.get("CZ_MULTI_HOTKEY", "leftalt+tab"))
    ap.add_argument("--swapkey", default=os.environ.get("CZ_MULTI_SWAPKEY", "leftalt+delete"))
    ap.add_argument("--idle", type=float, default=0.0, help="exit after this many idle seconds")
    ap.add_argument("--keys", choices=("real", "none"), default="real")
    a = ap.parse_args(argv)
    keys = Keys() if a.keys == "real" else None
    b = Broker(keys=keys, path=a.socket, state=a.state, hotkey=parse_hotkey(a.hotkey),
               swap_key=parse_hotkey(a.swapkey), idle=a.idle)
    signal.signal(signal.SIGTERM, lambda *_: b.stop())
    signal.signal(signal.SIGINT, lambda *_: b.stop())
    b.run()


if __name__ == "__main__":
    main()
