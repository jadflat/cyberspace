"""MultiKeys.wait: the host wakes on the czmulti socket instead of a 20 ms blind sleep.

Two parts, all on the PC, no board:
  1. unit checks of ui.MultiKeys.wait against a real socketpair (wakes early,
     honours the timeout, never blocks on a dead client, never on timeout<=0);
  2. an end-to-end measure through a real czmultid.Broker (fed by a fake key
     source with a wakeable fd) and a real czmulti.Client wrapped by MultiKeys:
     100 keys, key->poll-with-wait vs key->poll-after-a-20 ms-sleep (the old loop),
     median and p95 in ms.

Run:  python -B perf/multi/test_wake.py
"""
import contextlib, io, os, select, socket, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, APP)

import czmulti as M
import czmultid
import ui


def pct(vals, q):
    v = sorted(vals)
    return v[min(len(v) - 1, int(round(q / 100.0 * (len(v) - 1))))]


# ---------------------------------------------------------------- unit checks
class FakeClient:
    """Just the parts MultiKeys touches: a socket and the error flag. poll() drains
    the socket the way Client.poll does, so a later wait() only sees new data."""
    def __init__(self, sock):
        sock.setblocking(False)
        self.sock, self.error, self._keys = sock, "", []

    def poll(self):
        try:
            while self.sock.recv(4096):
                pass
        except (BlockingIOError, OSError):
            pass
        return self._keys.pop(0) if self._keys else []

    def close(self):
        pass


def unit_checks():
    a, b = socket.socketpair()
    try:
        mk = ui.MultiKeys(FakeClient(a))

        # data already pending -> wait returns True at once
        t = time.perf_counter()
        b.sendall(b'{"t":"key","name":"down","value":1}\n')
        assert mk.wait(1.0), "wait missed pending data"
        assert time.perf_counter() - t < 0.05, "wait did not wake early"
        assert mk.poll(0) == []                  # drains the socket: nothing pending now

        # nothing pending -> wait blocks about timeout and says False
        t = time.perf_counter()
        assert not mk.wait(0.05)
        got = time.perf_counter() - t
        assert 0.04 <= got <= 0.4, f"wait ignored the timeout ({got:.3f}s)"

        # timeout <= 0 -> return immediately
        t = time.perf_counter()
        assert not mk.wait(0) and not mk.wait(-1)
        assert time.perf_counter() - t < 0.01

        # dead or errored client -> never block, so the loop can fall back to cz.Keys
        mk.dead = True
        t = time.perf_counter()
        assert not mk.wait(1.0)
        assert time.perf_counter() - t < 0.01
        mk.dead = False
        mk.c.error = "broker gone"
        assert not mk.wait(1.0)
        mk.c.error = ""

        # closed socket -> no raise, just no wake
        b.close()
        a.close()
        assert not mk.wait(0.2)
    finally:
        for s in (a, b):
            try:
                s.close()
            except OSError:
                pass

    # the broker went away mid-loop: wait must not hang on the closed socket
    a, b = socket.socketpair()
    mk = ui.MultiKeys(FakeClient(a))
    b.close()                       # EOF: readable, but no keys
    assert mk.wait(1.0), "wait missed the socket's EOF"
    a.close()
    print("ok unit  wait wakes early, honours the timeout, never blocks on a dead client")


# ------------------------------------------------------------- end-to-end measure
class PipeKeys:
    """A czmultid key source with no board: feed(name) makes keys.poll return at
    once, the way the real evdev fd does. Deliberately no `fd` attribute: the
    broker's run() crashes on selector events for the registered keyboard fd
    (czmultid.py:451 does sk.fileobj.fileno() on an int), so registering one only
    breaks the broker under fast keys. That is the broker workstream's bug to fix;
    without the registration czmultid wakes inside keys.poll, which is what the
    host-side measurement here needs."""
    def __init__(self):
        self.r, self.w = socket.socketpair()
        self.r.setblocking(False)
        self.q, self.on_up = [], None

    def feed(self, name):
        self.q.append(name)
        self.w.sendall(b"k")

    def poll(self, timeout):
        if select.select([self.r], [], [], timeout)[0]:
            try:
                self.r.recv(4096)
            except OSError:
                pass
        out, self.q = self.q, []
        return out

    def held(self):
        return set()

    def close(self):
        self.r.close()
        self.w.close()


def measure(n=100):
    tmp = tempfile.mkdtemp(prefix="cz-wake-")
    if M.UNIX:
        path = os.path.join(tmp, "czmulti.sock")
    else:                                   # Windows: the module's tcp test transport
        path = "tcp:127.0.0.1:47813"
    os.environ[M.SOCK_ENV] = path
    keys = PipeKeys()
    broker = czmultid.Broker(keys=keys, path=path, state=os.path.join(tmp, "state.json"))
    quiet = contextlib.redirect_stdout(io.StringIO())      # the broker logs each event
    with quiet:
        th = threading.Thread(target=broker.run, daemon=True)
        th.start()
        client = M.connect("WakeTest")                     # the first client gets focus
    assert client is not None, "client could not reach the broker"
    assert client.focused, "client did not get focus"
    mk = ui.MultiKeys(client)

    def one_wait(i):
        t0 = time.perf_counter()
        keys.feed(f"k{i}")
        mk.wait(.02)                                       # what run() does when idle
        evs = mk.poll(0)
        return time.perf_counter() - t0, evs

    def one_sleep(i):
        t0 = time.perf_counter()
        keys.feed(f"k{i}")
        time.sleep(.02)                                    # what the old loop did
        evs = mk.poll(0)
        return time.perf_counter() - t0, evs

    def batch(fn, label):
        lat, seen = [], 0
        for i in range(n):
            dt, evs = fn(label + str(i))
            seen += len(evs)
            lat.append(dt * 1000.0)
        assert seen >= n - 5, f"{label}: broker lost keys ({seen}/{n})"
        return lat

    with quiet:
        lat_old = batch(one_sleep, "s")                    # sleep arm first, broker warm
        time.sleep(.1)
        lat_new = batch(one_wait, "w")

    broker.stop()
    th.join(timeout=2)
    keys.close()

    for label, lat in (("key -> poll after a 20 ms sleep (old)", lat_old),
                       ("key -> poll with socket wait (new)   ", lat_new)):
        print(f"{label}:  median {pct(lat, 50):6.2f} ms   p95 {pct(lat, 95):6.2f} ms")
    med_old, med_new = pct(lat_old, 50), pct(lat_new, 50)
    assert med_new < med_old / 2, f"no improvement: {med_new:.2f} vs {med_old:.2f} ms"
    assert pct(lat_new, 95) < 20, f"new p95 {pct(lat_new, 95):.2f} ms is not a win"
    print(f"ok measure  median {med_old:.1f} -> {med_new:.2f} ms "
          f"({med_old / med_new:.0f}x), p95 {pct(lat_old, 95):.1f} -> {pct(lat_new, 95):.2f} ms")


if __name__ == "__main__":
    unit_checks()
    measure()
    print("PASS")
