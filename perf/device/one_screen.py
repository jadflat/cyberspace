"""One-screen key-frame timing: the perf a host app has in two-app mode.

    python3 -B one_screen.py panel
    python3 -B one_screen.py hdmi
Run with the app stopped; the launcher CRTC is restored on exit.
"""
import statistics, sys, time

APP = "/home/pi/czapps/cyberspace"
sys.path.insert(0, APP)
import cs as C
import ui as U
import display as D

which = (sys.argv[1] if len(sys.argv) > 1 else "panel").lower()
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


scr = D.Screen(D.panel()) if which == "panel" else D.Screen(*D.hdmi())


def frame():
    U.setup(scr.w, scr.h, reload=False); app.resize(scr.w, scr.h)
    im = app.draw()
    scr.show(im, app.solid, app.damage(), app.mask, rain_ok=False)


def run(label, setup, key, n=12):
    setup()
    frame(); frame(); frame()
    ts = []
    for _ in range(n):
        t0 = time.perf_counter()
        app.key(key)
        frame()
        ts.append((time.perf_counter() - t0) * 1000)
    print("%-12s %-12s mean %6.1f  median %6.1f  max %6.1f" %
          (which, label, statistics.mean(ts), statistics.median(ts), max(ts)))


run("feed move", feed, "down")
run("feed page", feed, "right")


def entry():
    app.stack = [C.Entry(app, "p1", post(1))]


run("entry", entry, "down")


def compose():
    app.stack = [C.Compose(app, "Post", None)]


run("compose", compose, "x")
scr.close()
print("done")
