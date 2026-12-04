"""Device re-baseline: both real screens, key frames per page.

Run ON the Cardputer Zero from /home/pi/czapps/cyberspace:
    python3 -B /path/to/rebaseline.py
It opens the panel (KMS) and HDMI, measures a feed move, a feed page step, an
entry scroll and typing in Compose, then closes both outputs (the panel CRTC is
restored). It does not start or stop the app; run it with the app stopped.

Set APP below if the app lives somewhere else. Values are milliseconds.
"""
import statistics, sys, time

APP = "/home/pi/czapps/cyberspace"
sys.path.insert(0, APP)
import cs as C
import ui as U
import more as M
import display as D

C.PREF.update(theme="VT320", size="Normal", size_hdmi="Normal")


def post(n):
    return dict(postId=f"p{n}", authorUsername=f"user{n}",
                content=f"Entry {n} with **bold** text and a [link](https://example.com). " * 4,
                title="A test title", topics=["test"], repliesCount=3,
                createdAt="2026-12-01T10:00:00Z")


U.setup(1280, 720)
app = U.App(1280, 720)
app.job = lambda fn, done: None
app.clear()


def feed():
    app.views, app.view, app.stack = [], 0, []
    app.unread, app.me = 120, {"username": "me"}
    ls = C.List(app, "Feed", "/posts", app.post_row, app.open_post)
    ls.items = [post(n) for n in range(20)]
    ls.loaded, ls.busy = True, False
    app.views = [ls] + [C.List(app, v, "/x", app.post_row, app.open_post) for v in C.VIEWS[1:]]
    return ls


panel = D.Screen(D.panel())
big = D.Screen(*D.hdmi())


def frame():
    U.setup(1280, 720, reload=False); app.resize(1280, 720)
    im = app.draw()
    big.show(im, app.solid, app.damage(), app.mask, rain_ok=False)
    U.setup(320, 170, reload=False); app.resize(320, 170)
    im = app.draw()
    panel.show(im, app.solid, app.damage(), app.mask, rain_ok=False)


def run(label, setup, key, n=12):
    setup()
    frame(); frame(); frame()
    ts = []
    for _ in range(n):
        t0 = time.perf_counter()
        app.key(key)
        frame()
        ts.append((time.perf_counter() - t0) * 1000)
    print("%-16s n=%2d mean %6.1f  median %6.1f  min %6.1f  max %6.1f" %
          (label, len(ts), statistics.mean(ts), statistics.median(ts), min(ts), max(ts)))


run("feed move", feed, "down")
run("feed page", feed, "right")


def entry():
    app.stack = [C.Entry(app, "p1", post(1))]


run("entry scroll", entry, "down")


def compose():
    app.stack = [C.Compose(app, "Post", None)]


run("compose type", compose, "x")

panel.close()
big.close()
print("done")
