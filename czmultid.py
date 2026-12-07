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
DEFAULT_CONF = os.path.expanduser("~/.config/cardputerzero/czmulti.json")
DEFAULT_PICKER = ["/usr/bin/python3", "-B", os.path.expanduser("~/czapps/czapps.py")]
SPEEDS = {"Full": None}              # preset -> background fps (None: no limit, 0: frozen)
SPEEDS.update({"%d fps" % n: n for n in range(0, 61, 5)})
SPEED_ALIASES = {"Normal": "5 fps", "Low": "0 fps"}   # older config files
SPEED_DEFAULT = "5 fps"
# Windows has no SIGSTOP/SIGCONT; the test seams still need the signal numbers.
SIGSTOP = getattr(signal, "SIGSTOP", 19)
SIGCONT = getattr(signal, "SIGCONT", 18)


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
                 spawn=None, systemctl=None, idle=0.0, apps_dirs=DESKTOP_DIRS,
                 conf=None, apps_key=None, picker=None,
                 kill=None, tree_of=None, proc_start=None):
        self.path = path or M.sock_path()
        self.state_path = state or M.state_path()
        self.conf = conf or os.environ.get("CZ_MULTI_CONF") or DEFAULT_CONF
        self.hotkey = hotkey
        self.swap_key = swap_key
        self.apps_key = apps_key or parse_hotkey(
            os.environ.get("CZ_MULTI_APPSKEY") or "leftalt+enter")
        spec = picker if picker is not None else os.environ.get("CZ_MULTI_PICKER")
        self.picker_cmd = (list(spec) if isinstance(spec, (list, tuple))
                           else shlex.split(spec or ""))
        if not self.picker_cmd:
            self.picker_cmd = list(DEFAULT_PICKER)
        self.keys = keys
        self.spawn = spawn or self._spawn
        self.systemctl = systemctl or self._systemctl
        self.apps_dirs = apps_dirs
        self.idle = idle
        self.clients = {}                 # fd -> dict(sock, app, pid, want, buf)
        self.order = []                   # fds, registration order
        self.focus = None                 # fd
        self.picker = None                # fd of the app picker client
        self.prev_focus = None            # fd that had the controls before the picker
        self.lent = {}                    # screen -> fd of the app that lent it
        self.speed = {"preset": SPEED_DEFAULT, "bg_fps": SPEEDS[SPEED_DEFAULT]}
        self._load_speed()
        self._borrow_state = None         # an in-flight {"fd", "queue", "asked", "deadline"}
        self._paused = None               # {"fd", "tree"} of an app paused under the picker
        self._picker_screen = None        # the screen the picker shows on while it borrows
        self._closed = False
        self._kill = kill or os.kill
        self._tree_of = tree_of or self._tree_of
        self._proc_start = proc_start or self._proc_start
        self._fallback_ok = os.name == "posix" or any(
            x is not None for x in (kill, tree_of, proc_start))
        if self._fallback_ok:             # a broker killed under the picker left apps stopped
            try:
                old = json.load(open(self.state_path)).get("paused") or []
            except (OSError, ValueError, AttributeError):
                old = []
            for e in old:
                try:
                    pid, started = int(e["pid"]), int(e["start"])
                except (KeyError, TypeError, ValueError):
                    continue
                if self._proc_start(pid) == started:
                    try:
                        self._kill(pid, SIGCONT)
                    except OSError:
                        pass
        self._stops = []                  # in-flight stop requests
        self._apps_tab = False
        self._fps_tab = False
        self.owners = {s: None for s in M.SCREENS}   # screen -> (app, pid)
        self.guests = {}                  # pid -> dict(app, screen, proc)
        self.mirror = False
        self._keys_on = True              # a guest running a game can take the keyboard
        self._keys_client = None          # the client that took it
        self._game_client = None          # whose game holds the keys, across focus moves
        self._held = set()
        self._rep = {}                   # key -> next repeat time (the keyboard has no EV_REP)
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
        if self.picker == fd:
            self.picker = None
            for s in list(self.lent):
                lender = self.lent.pop(s)
                if lender in self.clients:
                    self._send(lender, {"t": "unyield", "screen": s})
            self._resume_paused()
            back = self.prev_focus
            self.prev_focus = None
            if back in self.clients:
                self.focus = back
                self._send(back, {"t": "focus", "on": True})
                self._follow_focus()
        if self._paused and self._paused["fd"] == fd:
            if self.picker in self.clients:
                self._paused["fd"] = None      # picker still owns the screen: resume on its close
            else:
                self._resume_paused()
        for s in list(self.lent):
            if self.lent[s] == fd:
                self.lent.pop(s, None)
        if self._borrow_state:
            st = self._borrow_state
            if st["fd"] == fd:
                self._borrow_state = None
            elif st["asked"] == fd:
                st["asked"] = None
                self._ask_next()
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
            if own and own[1] == c["pid"]:      # by pid: a launched guest's lease carries its launch label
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
        c = self.clients.get(fd)
        if c is None:                     # a stale selector event: the fd was dropped above
            return
        try:
            chunk = c["sock"].recv(4096)
        except BlockingIOError:
            return
        except OSError:                           # reset under us: the app is gone
            self._drop(fd, why="reset")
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
            if not isinstance(msg, dict):         # a client can send anything: never kill the broker
                continue
            try:
                self._message(fd, msg)
            except Exception as e:               # a bad field must cost that client only
                self._send(fd, {"t": "error", "why": f"{type(e).__name__}: {str(e)[:60]}"})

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
                os.kill(int(pid), SIGSTOP if stop else SIGCONT)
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
            picker = m.get("role") == "picker"
            if picker:
                self.prev_focus = self.focus
                self.picker = fd
                if self.focus is not None and self.focus != fd:
                    self._send(self.focus, {"t": "focus", "on": False})
                self.focus = fd
                self._follow_focus()        # take the keyboard back from a running game
                self._send(fd, {"t": "welcome", "focus": True, "screen": None,
                                "speed": self.speed})
            else:
                if first:
                    self.focus = fd
                lease = self.owners.get(c["want"])
                if c["want"] in self.owners and lease is None:
                    self.owners[c["want"]] = (c["app"], c["pid"])
                self._send(fd, {"t": "welcome", "focus": first,
                                "screen": c["want"] if self.owners.get(c["want"], (0,))[0] == c["app"] else None,
                                "speed": self.speed})
            if first and not picker:
                self._broadcast({"t": "focus", "on": True}, skip=fd)
            if len(self.clients) == 1:
                self._launcher(True)            # the first app in: the launcher yields the panel
                try:
                    self.keys.grab()            # keys come to the broker until the last app leaves
                except (OSError, AttributeError):
                    pass
            self._push()
            log("hello", c["app"], "focus" if (first or picker) else "waiting")
        elif t == "who":
            self._send(fd, {"t": "hello", "app": "czmultid", "pid": os.getpid()})
        elif t == "focus":
            self._set_focus(fd)
        elif t == "focus_pid":
            self._focus_pid(fd, m)
        elif t == "assign":
            self._assign(fd, m)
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
            running = [{"app": c2["app"], "pid": c2["pid"], "focused": f2 == self.focus,
                        "screens": self._screens_of(c2)}
                       for f2, c2 in self.clients.items() if f2 != self.picker]
            self._send(fd, {"t": "apps",
                            "items": sorted(n for n, a in table.items() if a[2]),
                            "running": running})
        elif t == "stop":
            self._stop_app(fd, m)
        elif t == "speed":
            name = m.get("preset")
            if name not in SPEEDS:
                self._send(fd, {"t": "error", "msg": "unknown speed preset"})
                return
            self.speed = {"preset": name, "bg_fps": SPEEDS[name]}
            self._save_speed()
            self._broadcast({"t": "speed", "preset": name, "bg_fps": SPEEDS[name]})
            self._push()
        elif t == "borrow":
            self._borrow(fd)
        elif t == "yielded":
            self._yielded(fd, m)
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

    def _focus_pid(self, fd, m):
        """The picker gives the keyboard to a chosen app, not just to itself."""
        if fd != self.picker:
            self._send(fd, {"t": "error", "msg": "focus_pid is for the picker"})
            return
        try:
            pid = int(m.get("pid"))
        except (TypeError, ValueError):
            pid = None
        target = next((f for f in self.order if f in self.clients
                       and self.clients[f]["pid"] == pid), None)
        if target is None:
            self._send(fd, {"t": "error", "msg": "not a running app"})
            return
        self.prev_focus = None          # the picker's close must not take it back
        self._set_focus(target)

    def _assign(self, fd, m):
        """The picker moves running apps between screens.  A moved app gets a `swap`
        event, which is what its picture-follow code listens for (ma.other(screen))."""
        if fd != self.picker:
            self._send(fd, {"t": "error", "msg": "assign is for the picker"})
            return
        wants = {}
        for slot in m.get("slots") or []:
            try:
                pid = int(slot.get("pid"))
            except (TypeError, ValueError):
                pid = None
            screen = slot.get("screen")
            target = next((f for f in self.order if f in self.clients
                           and self.clients[f]["pid"] == pid), None)
            if target is None or screen not in self.owners:
                self._send(fd, {"t": "error", "msg": "assign: not a running app or screen"})
                return
            wants[target] = screen
        owners = dict(self.owners)
        pids = {self.clients[t]["pid"] for t in wants}
        old = {t: next((s for s, o in owners.items() if o and o[1] == self.clients[t]["pid"]), None)
               for t in wants}
        for s in owners:
            if owners[s] and owners[s][1] in pids:
                owners[s] = None                 # they all start from nowhere
        for t, s in wants.items():
            c = self.clients[t]
            owners[s] = (c["app"], c["pid"])
        self.owners.clear()
        self.owners.update(owners)
        for t, s in wants.items():
            if old[t] and old[t] != s:
                self._send(t, {"t": "swap"})      # its picture moves to the other screen
        self._send(fd, {"t": "assigned", "ok": True})
        self._push()
        log("assign", {self.clients[t]["app"]: s for t, s in wants.items()})

    # ---- picker, borrowing screens, speed, stopping apps
    def _start_picker(self):
        if self.picker is not None and self.picker in self.clients:
            self._set_focus(self.picker)             # one picker at a time
            return
        env = dict(os.environ)
        env["CZ_MULTI"] = "1"
        try:
            self.spawn([str(x) for x in self.picker_cmd], env)
        except OSError as e:
            log("picker failed", e)

    def _borrow(self, fd):
        if fd != self.picker:
            self._send(fd, {"t": "error", "msg": "borrow is for the picker"})
            return
        others = [f for f in self.order if f in self.clients and f != fd]
        if not others:
            self._send(fd, {"t": "lease", "screen": "panel", "ok": True, "lender": None})
            return
        free = next((s for s in M.SCREENS if self.owners.get(s) is None), None)
        if free is not None:                 # nobody has to lend: take the free screen
            self._send(fd, {"t": "lease", "screen": free, "ok": True, "lender": None})
            return
        queue = []
        if self.prev_focus in others:
            queue.append(self.prev_focus)            # the app that lost the controls first
        queue += [f for f in others if f not in queue]
        self._borrow_state = {"fd": fd, "queue": queue, "asked": None,
                              "deadline": time.time() + .7}
        self._ask_next()

    def _ask_next(self):
        st = self._borrow_state
        if not st:
            return
        while st["queue"]:
            f = st["queue"].pop(0)
            if f in self.clients and f != st["fd"]:
                st["asked"] = f
                st["deadline"] = time.time() + .7
                self._send(f, {"t": "yield"})
                return
        self._borrow_state = None
        self._borrow_fallback(st["fd"])

    @staticmethod
    def _proc_start(pid):
        try:
            return int(open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[19])
        except (OSError, IndexError, ValueError):
            return None

    @staticmethod
    def _proc_state(pid):
        try:
            return open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[0]
        except (OSError, IndexError):
            return "?"

    def _picker_target(self):
        """The app whose screen the picker gets when nobody lends: one that owns one."""
        for fd in (self.prev_focus, self._game_client):
            c = self.clients.get(fd)
            if not c:
                continue
            s = next((x for x, o in self.owners.items() if o and o[1] == c["pid"]), None)
            if s:
                return fd, s
        for s in M.SCREENS:                       # any owner, panel first
            o = self.owners.get(s)
            if o:
                fd = next((f for f, c in self.clients.items() if c["pid"] == o[1]), None)
                if fd is not None:
                    return fd, s
        return None, None

    def _borrow_fallback(self, picker_fd):
        """No app would lend a screen: show the picker on an owner's screen and pause
        that app until the picker closes, so every app can open the picker."""
        fd, scr = self._picker_target()
        if fd is None or not self._fallback_ok:
            self._send(picker_fd, {"t": "lease", "screen": None, "ok": False, "lender": None})
            return
        if self._paused:                    # one parked app only: let the old one go first
            self._resume_paused()
        pid = self.clients[fd]["pid"]
        started = self._proc_start(pid)
        try:
            if started is None:
                raise OSError("gone")
            self._kill(pid, SIGSTOP)         # the root first: it cannot fork while stopped
            time.sleep(.02)
            if os.name == "posix" and self._proc_state(pid) != "T":
                raise OSError("not stopped")
        except OSError:
            self._send(picker_fd, {"t": "lease", "screen": None, "ok": False, "lender": None})
            return
        tree = [(pid, started)]
        for p, st in self._tree_of(pid):     # re-read now that the root is frozen
            if p == pid or self._proc_start(p) != st:
                continue                    # a reused pid is not ours
            try:
                self._kill(p, SIGSTOP)
                tree.append((p, st))
            except OSError:
                log("picker pause incomplete", p)
        self._paused = {"fd": fd, "tree": tree}
        self._picker_screen = scr
        self._send(picker_fd, {"t": "lease", "screen": scr, "ok": True,
                               "lender": self.clients[fd]["app"]})
        self._push()
        log("picker over", self.clients[fd]["app"], "on", scr, "(paused %d)" % len(tree))

    def _resume_paused(self):
        """Let an app paused under the picker run again (its pids checked for reuse)."""
        st, self._paused = self._paused, None
        self._picker_screen = None
        if not st:
            return
        for pid, started in st["tree"]:
            if self._proc_start(pid) != started:
                continue
            try:
                self._kill(pid, SIGCONT)
            except OSError:
                pass
        self._push()
        log("picker closed: app resumed")

    def _yielded(self, fd, m):
        st = self._borrow_state
        if not st or st["asked"] != fd:
            return
        if m.get("ok"):
            s = m.get("screen")
            c = self.clients.get(fd)
            own = self.owners.get(s)
            if c is None or own is None or own[1] != c["pid"]:
                st["asked"] = None          # it cannot lend what it does not own
                self._ask_next()
                return
            self.lent[s] = fd
            self._borrow_state = None
            self._send(st["fd"], {"t": "lease", "screen": s, "ok": True,
                                  "lender": (self.clients.get(fd) or {}).get("app")})
        else:
            st["asked"] = None
            self._ask_next()

    def _stop_app(self, fd, m):
        try:
            pid = int(m.get("pid"))
        except (TypeError, ValueError):
            pid = None
        target = next((f for f in self.order if f in self.clients
                       and self.clients[f]["pid"] == pid), None)
        if target is None and pid not in self.guests:
            self._send(fd, {"t": "error", "msg": "not a running app"})
            return
        if any(st["pid"] == pid for st in self._stops):
            return
        self._stops.append({"fd": fd, "pid": pid, "target": target,
                            "t0": time.time(), "term": False, "kill": False,
                            "tree": self._tree_of(pid)})
        if target is not None:
            self._send(target, {"t": "quit"})

    @staticmethod
    def _tree_of(pid):
        """(pid, start time) of the app, its session and all its descendants.  A game can
        put itself in a new session, so the session alone does not cover it."""
        if os.name != "posix":
            return []
        info = {}
        for p in os.listdir("/proc"):
            if not p.isdigit():
                continue
            try:
                f = open("/proc/%s/stat" % p).read().rsplit(")", 1)[1].split()
                info[int(p)] = (int(f[1]), int(f[3]), int(f[19]))   # ppid, session, start
            except (OSError, IndexError, ValueError):
                pass
        root = info.get(pid)
        if root is None:
            return []
        pids = {pid}
        if root[1] == pid:                 # it leads its own session (the broker started it)
            pids |= {p for p, v in info.items() if v[1] == pid}
        changed = True
        while changed:
            changed = False
            for p, v in info.items():
                if p not in pids and v[0] in pids:
                    pids.add(p)
                    changed = True
        return [(p, info[p][2]) for p in pids]

    def _end_tree(self, st):
        """Kill what is left of the app's tree after it went (the game it left behind)."""
        if os.name != "posix":
            return
        left = []
        for p, started in st.get("tree") or ():
            if self._proc_start(p) != started:   # the pid was reused: not ours any more
                continue
            left.append(p)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if not left:
                return
            for p in left:
                try:
                    os.kill(p, sig)
                except OSError:
                    pass
            t0 = time.time()
            while time.time() - t0 < .3:
                left = [p for p in left if os.path.exists("/proc/%d" % p)]
                if not left:
                    return
                time.sleep(.02)
        if left:
            log("tree left", left)

    def _screens_of(self, c):
        mine = [s for s in M.SCREENS
                if self.owners.get(s) and self.owners[s][1] == c["pid"]]
        if mine:
            return mine
        return [s for s in M.SCREENS if self.owners.get(s) is None]

    def _load_speed(self):
        try:
            with open(self.conf, encoding="utf-8") as f:
                name = json.load(f).get("preset")
        except (OSError, ValueError, AttributeError):
            name = None
        name = SPEED_ALIASES.get(name, name)
        if name not in SPEEDS:
            name = SPEED_DEFAULT
        self.speed = {"preset": name, "bg_fps": SPEEDS[name]}

    def _save_speed(self):
        try:
            d = os.path.dirname(self.conf)
            if d:
                os.makedirs(d, exist_ok=True)
            tmp = self.conf + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"preset": self.speed["preset"]}, f)
            os.replace(tmp, self.conf)
        except OSError:
            pass

    def _tick(self):
        """Non-blocking housekeeping: stop timers and the borrow timeout."""
        now = time.time()
        for st in list(self._stops):
            target = st["target"]
            if target is not None:
                gone = target not in self.clients
            else:
                g = self.guests.get(st["pid"])
                gone = g is None or g["proc"].poll() is not None
            if gone:
                self._end_tree(st)
                self._stops.remove(st)
                self._send(st["fd"], {"t": "stopped", "pid": st["pid"]})
                continue
            if os.name != "posix":
                continue
            el = now - st["t0"]
            if el >= 4 and not st["kill"]:
                st["kill"] = True
                try:
                    os.kill(st["pid"], signal.SIGKILL)
                except OSError:
                    pass
            elif el >= 2 and not st["term"]:
                st["term"] = True
                try:
                    os.kill(st["pid"], signal.SIGTERM)
                except OSError:
                    pass
        st = self._borrow_state
        if st and st["asked"] is not None and now >= st["deadline"]:
            self._ask_next()

    # ---- keys
    REP_DELAY = .4                       # hold this long before a key repeats
    REP_RATE = .08                       # then this often
    REP_KEYS = {"tab", "enter", "kpenter", "delete", "backspace", "esc",
                "leftalt", "rightalt", "leftshift", "rightshift", "leftctrl", "rightctrl"}

    def _repeat(self):
        """Auto-repeat for held keys: the tca8418 has no EV_REP, so the broker makes them."""
        if not self._keys_on or self.focus is None or self.keys is None:
            self._rep.clear()
            return
        try:
            held = set(self.keys.held())
        except Exception:                # evdev can raise SystemError around a grab change
            held = set()
        now = time.time()
        for k in list(self._rep):
            if k not in held:
                del self._rep[k]
        for k in held:
            if k in self.REP_KEYS:
                continue
            due = self._rep.get(k)
            if due is None:
                self._rep[k] = now + self.REP_DELAY
            elif now >= due:
                self._send(self.focus, {"t": "key", "name": k, "value": 2,
                                        "shift": bool({"leftshift", "rightshift"} & held)})
                self._rep[k] = now + self.REP_RATE

    def _key(self, events):
        held = set()
        try:
            held = set(self.keys.held())
        except Exception:                # evdev can raise SystemError around a grab change
            pass
        mod, tap = self.hotkey
        combo = mod in held
        app_mod, app_tap = self.apps_key
        apps_combo = app_mod in held
        swap_mod, swap_tap = self.swap_key
        swaps = ((swap_tap, "backspace", "space") if swap_tap == "delete"
                 else (swap_tap, "space"))
        # Del prints on the key that emits backspace, and Alt+Space swaps too.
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
            if k == app_tap:
                if apps_combo:
                    if not self._apps_tab:      # once per press, like Alt+Tab
                        self._start_picker()
                    self._apps_tab = True
                    continue                    # Alt+Enter is ours
                self._apps_tab = False
            if k == "f":
                if combo:                   # Alt+F: cycle the fps indicator's settings
                    if not self._fps_tab and self.focus is not None:
                        self._send(self.focus, {"t": "action", "name": "fps"})
                    self._fps_tab = True
                    continue
                self._fps_tab = False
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
        if app_tap not in held:
            self._apps_tab = False
        if not any(k in held for k in swaps):
            self._swaptab = False
        self._held = held


    def _release(self, k):
        """A key went up: forward value 0 so apps that track held keys can release them."""
        self._down.discard(k)
        if not self._keys_on or self.focus is None:
            return
        try:
            held = set(self.keys.held()) if self.keys else set()
        except Exception:                # evdev can raise SystemError around a grab change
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
             "speed": self.speed, "updated": time.time(),
             "picker_screen": self._picker_screen,
             "paused": [{"pid": p, "start": st} for p, st in (self._paused or {}).get("tree", [])]}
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
        try:
            self._run()
        finally:
            self.close()

    def _keys_gone(self):
        """True when the grabbed keyboard node was removed out from under us."""
        if self.keys is None:
            return True
        fd = getattr(self.keys, "fd", None)
        if not isinstance(fd, int):
            return False
        try:
            return os.readlink("/proc/self/fd/%d" % fd).endswith("(deleted)")
        except OSError:
            return True

    def _reopen_keys(self):
        now = time.time()
        if now < getattr(self, "_reopen_at", 0):
            return
        self._reopen_at = now + 1.0
        if self.kfd is not None:
            try:
                self.sel.unregister(self.kfd)
            except (KeyError, ValueError, OSError):
                pass
            self.kfd = None
        if self.keys:
            try:
                self.keys.close()
            except Exception:
                pass
            self.keys = None
        try:
            self.keys = Keys()
            try:
                self.keys.on_up = self._release
            except AttributeError:
                pass
            if not (self.clients and self._keys_on):
                try:
                    self.keys.ungrab()
                except (OSError, AttributeError):
                    pass
            self.kfd = getattr(self.keys, "fd", None)
            if self.kfd is not None:
                self.sel.register(self.kfd, selectors.EVENT_READ)
            log("keyboard reopened")
        except (Exception, SystemExit) as e:
            self.keys = None
            self.kfd = None
            log("keyboard reopen failed", e)

    def _ensure_keys(self):
        if self.keys is not None and not self._keys_gone():
            return
        self._reopen_keys()

    def _run(self):
        self._push()
        log("listening", self.path)
        idle_from = time.time()
        while not self._stop:
            self._ensure_keys()
            timeout = .05
            if self.keys:
                try:
                    events = self.keys.poll(timeout)
                except OSError:
                    events = []
                    self._reopen_at = 0
                    self._reopen_keys()
            else:
                events = []
                time.sleep(timeout)
            if events:
                self._key(events)
            elif self._tab and self.keys:
                try:
                    if self.hotkey[1] not in set(self.keys.held()):
                        self._tab = False          # the tap was released
                except OSError:
                    pass
            self._repeat()
            for sk, _ in self.sel.select(0):
                if sk.fileobj is self.srv:
                    self._accept()
                elif sk.fileobj == self.kfd:
                    try:                    # keys that landed between poll() and select()
                        evs = self.keys.poll(0) if self.keys else []
                    except OSError:
                        evs = []
                        self._reopen_at = 0
                        self._reopen_keys()
                    if evs:
                        self._key(evs)
                else:
                    self._read(sk.fileobj.fileno())
            for fd in list(self.clients):        # retry queued output to busy apps
                c = self.clients.get(fd)
                if c and c["out"]:
                    self._flush(c)
            self._reap()
            self._tick()
            if not self.clients:
                if idle_from is None:
                    idle_from = time.time()
                elif self.idle and time.time() - idle_from > self.idle:
                    break
            else:
                idle_from = None
        self.close()

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._resume_paused()              # never leave an app stopped under a dead broker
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
    ap.add_argument("--appskey", default=os.environ.get("CZ_MULTI_APPSKEY", "leftalt+enter"))
    ap.add_argument("--idle", type=float, default=0.0, help="exit after this many idle seconds")
    ap.add_argument("--keys", choices=("real", "none"), default="real")
    a = ap.parse_args(argv)
    keys = Keys() if a.keys == "real" else None
    b = Broker(keys=keys, path=a.socket, state=a.state, hotkey=parse_hotkey(a.hotkey),
               swap_key=parse_hotkey(a.swapkey), apps_key=parse_hotkey(a.appskey),
               idle=a.idle)
    signal.signal(signal.SIGTERM, lambda *_: b.stop())
    signal.signal(signal.SIGINT, lambda *_: b.stop())
    b.run()


if __name__ == "__main__":
    main()
