"""The rest of Cyberspace: menus, forms, themes, settings, live chat (cIRC) and C-Mail, guilds, notes, search, programs."""
import base64, http.client, json, re, socket, ssl, threading, time
from datetime import datetime
from urllib.parse import quote, urlencode, urlsplit
import cs
import find
import help as helpmod
from cs import Compose, Entry, List, User, ago, clean, md, rows_of, wrap

RTDB = "cyberspace-cyberspace-default-rtdb.europe-west1.firebasedatabase.app"
Q = lambda s: quote(str(s), safe="")
flat = lambda s: re.sub(r"\s+", " ", clean(s)).strip()


def tags(s):
    return [x.lstrip("#").lower() for x in re.split(r"[\s,]+", s) if x.lstrip("#")]


# ---- building blocks
class Menu:
    """items: (label, function or None); a function may return nothing. keep: stays open after a pick."""
    def __init__(self, app, title, items, keep=False, tip=""):
        self.app, self.title, self.items, self.keep, self.tip, self.sel = app, title, items, keep, tip, 0

    def draw(self, d):
        rh = cs.LH + 2
        n = (cs.BOT - cs.TOP) // rh
        top = max(0, min(self.sel - n // 2, len(self.items) - n))
        for k, it in enumerate(self.items[top:top + n]):
            y = cs.TOP + k * rh
            if top + k == self.sel:
                d.rectangle((0, y, cs.W - 1, y + rh - 1), fill=cs.SEL)
            d.text((7, y + 1), it[0][:cs.COLS - 1], font=cs.F, fill=cs.CODE if top + k == self.sel else cs.FG)

    def hint(self):
        return self.tip or "Enter picks  Esc back"

    def key(self, k):
        n = len(self.items)
        if k in ("up", "down", "left", "right"):
            self.sel = (self.sel + {"up": -1, "down": 1, "left": -5, "right": 5}[k]) % n if k in ("up", "down") else \
                max(0, min(n - 1, self.sel + (5 if k == "right" else -5)))
        elif k == "enter":
            fn = self.items[self.sel][1]
            if not self.keep:
                self.app.pop(self)
            if fn:
                fn()
        else:
            return False
        return True


def sure(app, q, fn):
    app.push(Menu(app, q, [("No", None), ("Yes", fn)]))


class Form:
    """fields: [key, label, kind, value]; kind: int = text of that length, "b" = on/off, a list = choices."""
    typing = True

    def __init__(self, app, title, fields, done, tip="Tab sends"):
        self.app, self.title, self.f, self.done_, self.tip = app, title, fields, done, tip
        self.sel, self.busy, self.err = 0, False, ""

    def values(self):
        return {f[0]: f[3].strip() if isinstance(f[2], int) else f[3] for f in self.f}

    def draw(self, d):
        rh = cs.LH + 3
        n = (cs.BOT - cs.TOP) // rh
        top = max(0, min(self.sel - n // 2, len(self.f) - n))
        for k, f in enumerate(self.f[top:top + n]):
            y, on = cs.TOP + k * rh, top + k == self.sel
            if on:
                d.rectangle((0, y, cs.W - 1, y + rh - 1), fill=cs.SEL)
            v = f[3] + (cs.CUR if on else "") if isinstance(f[2], int) else ("on" if f[3] else "off") if f[2] == "b" else str(f[3])
            room = cs.COLS - len(f[1]) - 2
            d.text((5, y + 1), f[1], font=cs.F, fill=cs.CODE if on else cs.DIM)
            d.text((5 + d.textlength(f[1] + "  ", font=cs.F), y + 1), v[-room:] if on else v[:room], font=cs.F, fill=cs.FG)

    def hint(self):
        if self.busy:
            return "sending..."
        return self.err or self.tip + "  Up/Down field  Esc back"

    def char(self, c):
        f = self.f[self.sel]
        if self.busy:
            return
        if isinstance(f[2], int):
            if len(f[3]) < f[2]:
                f[3] += c
        elif c == " ":
            self.flip(1)
        else:
            # a field that takes no text still moves with the printed arrow keys (f x z c)
            k = cs.keymap().get(c.lower(), "")
            if k in ("up", "down", "left", "right"):
                self.key(k)
        self.err = ""

    def flip(self, by):
        f = self.f[self.sel]
        if f[2] == "b":
            f[3] = not f[3]
        elif isinstance(f[2], list):
            k = f[2].index(f[3]) if f[3] in f[2] else 0
            f[3] = f[2][(k + by) % len(f[2])]

    def key(self, k):
        if k == "esc" and not self.busy:
            self.app.pop(self)
        elif self.busy:
            pass
        elif k in ("up", "down"):
            self.sel = (self.sel + (1 if k == "down" else -1)) % len(self.f)
        elif k in ("left", "right"):
            self.flip(1 if k == "right" else -1)
        elif k == "backspace" and isinstance(self.f[self.sel][2], int):
            self.f[self.sel][3] = self.f[self.sel][3][:-1]
        elif k == "enter" and not isinstance(self.f[self.sel][2], int):
            self.flip(1)
        elif k == "tab" or (k == "enter" and len(self.f) == 1):
            self.done_(self)
        elif k == "enter":
            self.sel = (self.sel + 1) % len(self.f)
        return True

    def send(self, method, path, body, msg="Saved", after=None):
        self.busy = True

        def done(r, err):
            self.busy, self.err = False, err or ""
            if not err:
                self.app.pop(self)
                self.app.say(msg)
                if after:
                    after(r)
        self.app.job(lambda a: a.call(method, path, body), done)


def fit_lines(top, bottom, gap=0):
    """Whole text lines that fit between top and bottom, leaving gap pixels."""
    return max(1, (bottom - top - gap) // cs.LH)


class Text:
    """A page of text (or markdown), loaded by get(api) -> text."""
    def __init__(self, app, title, get, plain=False, keys=None, tip="Up/Down scroll  Esc back"):
        self.app, self.title, self.plain, self.keys, self.tip = app, title, plain, keys or {}, tip
        self.text, self.err, self.rows, self.y = None, "", None, 0
        self.layouts, self.ys, self.view_y = {}, {}, 0

        def done(r, err):
            self.text, self.err = r, err or ""
            self.layouts.clear()
            self.ys.clear()
        if callable(get):
            app.job(get, done)
        else:
            self.text = get

    def layout(self):
        k = cs.look()
        got = self.layouts.get(k)
        if got is None:
            got = [("t", x, cs.FG, False) for x in wrap(clean(self.text))] if self.plain else md(self.text)
            self.layouts[k] = got
        self.rows = got

    def draw(self, d):
        if self.text is None:
            self.app.center(d, self.err or "loading...", cs.BAD if self.err else cs.DIM)
            return
        self.layout()
        n = fit_lines(cs.TOP, cs.BOT, 1)          # keep the 1 px top margin, fit the last line
        key = cs.look()
        y = max(0, min(self.ys.get(key, self.y), len(self.rows) - n))
        self.ys[key] = y
        self.view_y = y
        for k, r in enumerate(self.rows[y:y + n]):
            t = r if r[0] == "t" else ("t", "[picture]", cs.DIM, False)
            d.text((5, cs.TOP + 1 + k * cs.LH), t[1], font=cs.FB if t[3] else cs.F, fill=t[2])

    def hint(self):
        return self.err or self.tip

    def jump(self, k):
        self.layout()
        n = fit_lines(cs.TOP, cs.BOT, 1)
        kk = cs.look()
        self.y = self.ys[kk] = 0 if k == "home" else max(0, len(self.rows) - n)
        return True

    def key(self, k):
        step = {"up": -2, "down": 2, "left": -9, "right": 9, "space": 9}.get(k)
        if step:
            kk = cs.look()
            self.y = self.ys[kk] = max(0, self.ys.get(kk, self.y) + step)
        elif k in self.keys and self.text is not None:
            self.keys[k]()
        else:
            return False
        return True


# ---- themes
class Themes(Menu):
    def __init__(self, app):
        self.old = cs.PREF["theme"]
        super().__init__(app, "Theme", [(t, None) for t in cs.THEMES], tip="Up/Down shows it  Enter keeps  Esc cancels")
        self.sel = list(cs.THEMES).index(self.old)

    def draw(self, d):
        super().draw(d)
        x = cs.W // 2
        self.app.solid.append((x, cs.TOP, cs.W, cs.BOT))
        d.rectangle((x, cs.TOP, cs.W - 1, cs.BOT - 1), fill=cs.BG, outline=cs.LINE)
        for k, (t, c, f) in enumerate((("@someone", cs.CODE, cs.FB), ("Text of an entry", cs.FG, cs.F),
                                       ("│ a quote", cs.DIM, cs.F), ("code()", cs.CODE, cs.F), ("error", cs.BAD, cs.F))):
            d.text((x + 8, cs.TOP + 6 + k * (cs.LH + 4)), t, font=f, fill=c)

    def key(self, k):
        if k == "enter":
            self.old = cs.PREF["theme"]
            cs.save_ui()
            self.app.pop(self)
            return True
        r = super().key(k)
        cs.set_theme(self.items[self.sel][0])
        self.app.restyle()
        return r

    def leave(self):
        cs.set_theme(self.old)
        self.app.restyle()


def sizes(app, key="size"):
    def pick(s):
        cs.set_size(s, key)
        cs.save_ui()
        app.restyle()
    cur = cs.PREF.get(key, "Normal")
    label = "Text Size (" + ("HDMI" if key == "size_hdmi" else "Panel") + ")"
    app.push(Menu(app, label, [(s + (" *" if s == cur else ""), lambda s=s: pick(s)) for s in cs.SIZES],
                  tip="Fn+1/2 panel  Fn+3/4 HDMI"))


def choice(app, title, key, items, after=None):
    def pick(v):
        cs.PREF[key] = v
        if after:
            after(v)
        cs.save_ui()
    app.push(Menu(app, title, [(lab + (" *" if cs.PREF.get(key) == v else ""), lambda v=v: pick(v)) for lab, v in items]))


# ---- entries, replies, users
def new_entry(app, guild=None):
    path = f"/guilds/{Q(guild)}/posts" if guild else "/posts"

    def nxt(comp, text):
        fields = [["title", "Title", 100, ""], ["topics", "Topics (3)", 120, ""]]
        if not guild:
            o = app.opts
            fields += [["contentWarning", "Warning", 60, ""], ["isPublic", "Public", "b", bool(o.get("defaultPublicPost"))],
                       ["isNSFW", "NSFW", "b", False], ["repliesDisabled", "No Replies", "b", False],
                       ["src", "Song: YouTube URL", 200, ""], ["artist", "Song Artist", 100, ""],
                       ["stitle", "Song Title", 150, ""], ["genre", "Song Genre", 50, ""]]

        def go(form):
            v = form.values()
            b = {"content": text}
            song = {k: v.pop(k, "") for k in ("src", "artist", "stitle", "genre")}
            v["topics"] = tags(v["topics"])
            if len(v["topics"]) > 3:
                form.err = "Three topics at most"
                return
            b.update({k: x for k, x in v.items() if x})
            if "isPublic" in v:
                b["isPublic"] = v["isPublic"]
            if any(song.values()):
                if not all(song.values()):
                    form.err = "A song needs all four fields"
                    return
                b["attachments"] = [{"type": "audio", "origin": "youtube", "src": song["src"], "artist": song["artist"],
                                     "title": song["stitle"], "genre": song["genre"].lower()}]
            form.busy = True
            comp.go(lambda a: a.call("POST", path, b), form)
        app.push(Form(app, "Entry Options", fields, go, "Tab posts it"))
    return Compose(app, "New Thread" if guild else "New Entry", None, nxt=nxt)


def flag(app, path):
    def go(form):
        r = form.values()["reason"]
        form.send("POST", path, {"reason": r} if r else {}, "Reported")
    app.push(Form(app, "Report to the Moderators", [["reason", "Why", 500, ""]], go))


def entry_menu(pg, cur, rid):
    app = pg.app
    path = f"/replies/{Q(rid)}" if rid else f"/posts/{Q(pg.pid)}"
    who = cur.get("authorUsername")
    mine = who and who == app.me.get("username")
    it = [("Reply", lambda: pg.key("r")), ("Save (Bookmark)", lambda: pg.key("b")), (f"@{clean(who)}", lambda: app.user(who)),
          ("Pictures", lambda: pg.key("i")), ("Show / Hide Warned Text", lambda: pg.key("h")),
          ("Watch This Thread", lambda: app.do("POST", f"/posts/{Q(pg.pid)}/watch", msg="Watching")),
          ("Stop Watching", lambda: app.do("DELETE", f"/posts/{Q(pg.pid)}/watch", msg="Not watching")),
          ("Links", lambda: links(app, cur)), ("Refresh", lambda: reload_(pg))]
    if mine:
        def edit_reply():
            app.push(Compose(app, "Edit Reply", lambda a, t: a.call("PATCH", path, {"content": t}), lambda: reload_(pg), text=cur.get("content") or ""))

        def edit_entry():
            f = [["title", "Title", 100, cur.get("title") or ""], ["topics", "Topics (3)", 120, " ".join(cur.get("topics") or [])],
                 ["contentWarning", "Warning", 60, cur.get("contentWarning") or ""],
                 ["isPublic", "Public", "b", bool(cur.get("isPublic"))], ["isNSFW", "NSFW", "b", bool(cur.get("isNSFW"))]]
            was = {x[0]: x[3] for x in f}

            def nxt(comp, text):
                def go(form):
                    v = {k: x for k, x in form.values().items() if x != was[k]}
                    if "topics" in v:
                        v["topics"] = tags(v["topics"])
                    form.busy = True
                    comp.go(lambda a: a.call("PATCH", path, dict(v, content=text)), form)
                app.push(Form(app, "Edit Options", [list(x) for x in f], go, "Tab saves it"))
            app.push(Compose(app, "Edit Entry", None, lambda: reload_(pg), text=cur.get("content") or "", nxt=nxt))

        def gone(r):
            if rid:
                reload_(pg)
            else:
                app.pop(pg)
        it += [("Edit (Supporters, 5 Minutes)", edit_reply if rid else edit_entry),
               ("Delete", lambda: sure(app, "Delete it for good?", lambda: app.do("DELETE", path, msg="Deleted", after=gone)))]
        if not rid:
            it.append(("Pin to My Profile", lambda: app.do("PATCH", "/users/me", {"pinnedPostId": pg.pid}, "Pinned")))
    else:
        it.append(("Report", lambda: flag(app, path + "/flag")))
    app.push(Menu(app, f"@{clean(who)}", it))


def reload_(pg):
    def done(r, err):
        if not err and isinstance(r.get("data"), dict):
            pg.e = r["data"]
            pg.layouts.clear()
    pg.app.job(lambda a: a.call("GET", "/posts/" + Q(pg.pid)), done)
    pg.busy, pg.cursor = False, None
    pg.load()


def links(app, e):
    u = list(dict.fromkeys(re.findall(r"https?://[^\s)>\]\"]+", str(e.get("content") or ""))))
    app.push(Text(app, "Links", "\n".join(u) or "no links", True))


def unfollow(app, uid):
    def find(a):
        cur = None
        for _ in range(10):
            r = a.call("GET", "/follows", type="following", limit=50, cursor=cur)
            for f in rows_of(r):
                if uid in (f.get("followedId"), f.get("followingId"), f.get("userId")):
                    return a.call("DELETE", "/follows/" + Q(f.get("id") or f.get("followId")))
            cur = r.get("cursor")
            if not cur:
                break
        raise cs.Err("You don't follow them")
    app.job(find, lambda r, err: app.say(err or "Unfollowed"))


def follow_row(f):
    u = f.get("user") if isinstance(f.get("user"), dict) else f
    n = u.get("username") or f.get("followerUsername") or f.get("followedUsername") or ""
    return "@" + clean(n or "?"), ago(f.get("createdAt")), clean(u.get("displayName")), flat(u.get("bio"))


def follow_name(app, f):
    """The username of a follow record, from whichever side it names."""
    u = f.get("user") if isinstance(f.get("user"), dict) else f
    return (f.get("followerUsername") or f.get("followedUsername") or u.get("username")
            or app.names.get(f.get("followerId")) or app.names.get(f.get("followedId")) or "")


def follow_open(app):
    def op(f):
        n = follow_name(app, f)
        if n:
            app.user(n)
        else:
            app.say("The site's API gives no name for this one")
    return op


def follows(app, kind, uid=None, name=""):
    key = "followerUsername" if kind == "followers" else "followedUsername"

    def row(f):
        idk = "followerId" if kind == "followers" else "followedId"
        return follow_row(dict(f, username=f.get(key) or f.get("username") or app.names.get(f.get(idk)) or "(name not known yet)"))

    def heard(r, err):
        if not err:
            app.learn(rows_of(r))
    if not uid and kind == "followers":
        app.job(lambda a: a.call("GET", "/notifications", type="new_follower", limit=50), heard)
    app.push(List(app, f"{kind.title()} {name}", "/follows", row, follow_open(app), {"type": kind, "userId": uid}, tip="Enter opens the profile"))


def friends(app):
    """Friends: the people you follow who follow you back (both lists, intersected)."""
    def all_of(a, kind):
        out, cur = [], None
        for _ in range(10):
            r = a.call("GET", "/follows", type=kind, limit=50, cursor=cur)
            if not isinstance(r, dict):
                break
            out += rows_of(r)
            cur = r.get("cursor")
            if not cur:
                break
        return out

    def done(r, err):
        if err:
            app.say(err)
            return
        mine, back = r
        ids = {str(f.get("followerId") or f.get("userId") or ""): f for f in mine}
        out = [f for f in back if str(f.get("followedId") or f.get("userId") or "") in ids]
        lst = List(app, "Friends", "/follows", follow_row, follow_open(app),
                   {"type": "friends"}, tip="Enter opens the profile")
        lst.items, lst.loaded, lst.cursor = out, True, None    # already the whole answer
        app.push(lst)
    app.job(lambda a: (all_of(a, "followers"), all_of(a, "following")), done)


def reply_row(app):
    def row(r):
        h = app.post_row(r)
        return h[0], h[1].split("  ")[-1], h[2], h[3]
    return row


def replies_of(app, name):
    app.push(List(app, f"Replies by @{clean(name)}", f"/users/{Q(name)}/replies", reply_row(app),
                  lambda r: r.get("postId") and app.push(Entry(app, str(r["postId"]))), tip="Enter opens the entry"))


def user_menu(app, name, p):
    uid = p.get("userId") or p.get("id")
    it = [("Follow", lambda: app.do("POST", "/follows", {"followedId": uid}, "Following", lambda r: app.names.update({uid: name}))),
          ("Unfollow", lambda: unfollow(app, uid))] if uid else []
    it += [("Send C-Mail", lambda: cmail_to(app, name)),
           ("Poke", lambda: app.do("POST", f"/users/{Q(name)}/poke", msg="Poked")),
           ("Replies", lambda: replies_of(app, name))]
    if uid:
        it += [("Followers", lambda: follows(app, "followers", uid, "of @" + clean(name))),
               ("Following", lambda: follows(app, "following", uid, "of @" + clean(name)))]
    it.append(("Guilds", lambda: user_guilds(app, name)))
    if p.get("pinnedPostId"):
        it.append(("Pinned Entry", lambda: app.push(Entry(app, str(p["pinnedPostId"])))))
    app.push(Menu(app, "@" + clean(name), it))


def profile(app):
    p = app.me
    if not p:
        app.say("Profile not loaded yet")
        return
    f = [["displayName", "Name", 64, p.get("displayName") or ""], ["bio", "Bio", 640, p.get("bio") or ""],
         ["websiteUrl", "Website", 2048, p.get("websiteUrl") or ""], ["websiteName", "Website Name", 64, p.get("websiteName") or ""],
         ["locationName", "Location", 64, p.get("locationName") or ""]]
    was = {x[0]: x[3] for x in f}

    def go(form):
        v = {k: x or None for k, x in form.values().items() if x != was[k]}
        if not v:
            app.pop(form)
            return
        form.send("PATCH", "/users/me", v, "Saved", lambda r: app.me.update(v))
    app.push(Form(app, "My Profile", f, go, "Tab saves"))


# ---- settings
BOOLS = [("filterNSFW", "Hide NSFW Entries", False), ("imageColor", "Pictures in Colour", False),
         ("hideImagesInFeed", "Hide Pictures in Feed", False), ("hideAudioInFeed", "Hide Songs in Feed", False),
         ("showFollowerCount", "Show Follower Count", False), ("autoWatchOnReply", "Watch Threads I Reply To", True),
         ("defaultPublicPost", "Entries Public by Default", False), ("showGuildPostsInFeed", "Guild Threads in Feed", True),
         ("colorNicknames", "Coloured Names in Chat", False)]


AUDIO_ORDER = ("auto", "bt-usb", "bt-int", "hdmi", "builtin")


def audio_field():
    """Settings' first row: where video and song audio goes (kept on this device, not the site)."""
    return ["_audio", "Audio Out", [cs.AUDIO_NAMES[v] for v in AUDIO_ORDER], cs.audio_name()]


def audio_pick(app, name):
    """Apply an Audio Out choice from Settings (the name as the row shows it)."""
    v = next((k for k in AUDIO_ORDER if cs.AUDIO_NAMES[k] == name), "auto")
    cs.set_audio(v)
    ok = cs.audio_apply()
    app.say("Audio: " + cs.audio_name() + ("" if ok or v == "auto" else " (not found)"))


def settings(app):
    def loaded(r, err):
        o = r.get("data") if not err else None
        if not isinstance(o, dict):            # offline: the device's own row still works
            def local(form):
                a = form.values()["_audio"]
                if a != cs.audio_name():
                    audio_pick(app, a)
                app.pop(form)
            form = Form(app, "Settings", [audio_field()], local, "Tab saves")
            form.err = (err or "Site settings not loaded") + "  Tab saves"
            app.push(form)
            return
        app.opts = o
        f = [[k, lab, "b", bool(o.get(k, d))] for k, lab, d in BOOLS]
        f.insert(2, ["imagePixelSize", "Picture Detail", ["rough", "medium", "sharp", "crisp"], o.get("imagePixelSize") or "sharp"])
        f.insert(0, audio_field())
        for k, lab in (("followedTopics", "Followed Topics"), ("mutedTopics", "Muted Topics")):
            v = o.get(k)
            if v is None or (isinstance(v, list) and all(isinstance(x, str) for x in v)):
                f.append([k, lab, 400, " ".join(v or [])])
        nt = o.get("notifications")
        for k, v in (nt.items() if isinstance(nt, dict) else ()):
            if isinstance(v, bool):
                f.append(["n:" + k, "Notify: " + k.replace("_", " ").title(), "b", v])
        was = {x[0]: x[3] for x in f}

        def go(form):
            v = {k: x for k, x in form.values().items() if x != was[k]}
            if "_audio" in v:
                audio_pick(app, v.pop("_audio"))
            for k in ("followedTopics", "mutedTopics"):
                if k in v:
                    v[k] = tags(v[k])
            n = {k[2:]: v.pop(k) for k in list(v) if k.startswith("n:")}
            if n:
                v["notifications"] = dict(nt, **n)
            if not v:
                app.pop(form)
                return

            def after(r):
                app.opts.update(v)
                app.restyle()
            form.send("PATCH", "/settings", v, "Saved", after)
        app.push(Form(app, "Settings", f, go, "Tab saves"))
    app.job(lambda a: a.call("GET", "/settings"), loaded)


# ---- live chat
class Stream:
    """Server-sent events from the site's realtime database; on_event runs on the main thread."""
    def __init__(self, app, path, on_event):
        self.app, self.path, self.on_event, self.off, self.sock = app, path, on_event, False, None
        self.wake = threading.Event()          # stop() ends the backoff sleep at once
        threading.Thread(target=self.run, daemon=True).start()

    def stop(self):
        self.off = True
        self.wake.set()
        try:
            if self.sock:
                self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def post(self, ev, data):
        def fn(r, err):
            if not self.off:
                self.on_event(ev, data)
        self.app.done.put((fn, None, None, 0))

    def run(self):
        wait = 5
        while not self.off:
            tok, t0, expired = self.app.api.tok, time.time(), False
            con = None
            try:
                host, p = RTDB, f"/{self.path}.json?" + urlencode({"auth": tok or "", "orderBy": '"timestamp"', "limitToLast": 50})
                for _ in range(3):
                    con = http.client.HTTPSConnection(host, timeout=75, context=ssl.create_default_context())
                    con.request("GET", p, headers={"Accept": "text/event-stream"})
                    self.sock = con.sock
                    r = con.getresponse()
                    u = urlsplit(r.getheader("Location") or "")
                    if r.status in (301, 302, 307, 308) and u.scheme == "https" and (u.hostname or "").endswith(".firebasedatabase.app"):
                        con.close()
                        host, p = u.hostname, u.path + "?" + u.query
                        continue
                    break
                expired = r.status == 401
                ev = ""
                while r.status == 200 and not self.off:
                    ln = r.readline(2_000_000)
                    if not ln:
                        break
                    ln = ln.decode("utf8", "replace").strip()
                    if ln.startswith("event:"):
                        ev = ln[6:].strip()
                    elif ln.startswith("data:"):
                        if ev in ("put", "patch"):
                            wait = 5
                            self.post(ev, json.loads(ln[5:]))
                        elif ev in ("auth_revoked", "cancel"):
                            expired = True
                            break
            except (OSError, ValueError, http.client.HTTPException):
                pass
            finally:
                if con:
                    con.close()
            if self.off:
                return
            if expired or time.time() - t0 > 3000:
                self.app.job(lambda a, t=tok: a.renew(t), lambda r, err: None)
            self.wake.wait(wait)               # a closed chat does not keep this thread for 2 min
            wait = min(120, wait * 2)


def hue(name):
    h = 0x811C9DC5
    for b in name.lower().encode():
        h = (h ^ b) * 0x01000193 & 0xFFFFFFFF
    import colorsys
    return tuple(round(x * 255) for x in colorsys.hls_to_rgb(h % 360 / 360, .65 if sum(cs.BG) < 380 else .33, .6))


class Chat:
    """A cIRC room (kind "circ") or a C-Mail conversation ("cmail")."""
    typing = True

    def __init__(self, app, kind, rid, name):
        self.app, self.kind, self.rid, self.title = app, kind, rid, ("#" if kind == "circ" else "@") + name
        self.base = f"/{kind}/{Q(rid)}"
        self.msgs, self.cursor, self.text, self.err, self.busy, self.up, self.rows = {}, None, "", "", True, 0, None
        self.layouts, self.ups, self.view_up = {}, {}, 0
        self.beat, self.every, self.live, self.seen = 0, 30, None, 0
        app.job(lambda a: a.call("GET", self.base, limit=50), self.got)
        self.mark_read()

    def mark_read(self):
        self.seen = time.time()
        self.app.job(lambda a: a.call("POST", self.base + "/read"), lambda r, err: None)

    def got(self, r, err):
        self.busy, self.err = False, err or ""
        if err:
            return
        for m in rows_all(r):
            self.msgs.setdefault(str(m.get("id")), m)
        self.cursor = r.get("cursor")
        self.layouts.clear()
        if not self.live and self in self.app.stack:
            self.live = Stream(self.app, ("chat_messages/" if self.kind == "circ" else "dm_messages/") + Q(self.rid), self.event)

    def event(self, ev, d):
        if not isinstance(d, dict):
            return
        p, v = [x for x in str(d.get("path") or "").split("/") if x], d.get("data")
        if not p:
            for k, m in (v.items() if isinstance(v, dict) else ()):
                self.msgs[k] = m if ev == "put" else dict(self.msgs.get(k) or {}, **(m or {}))
        elif len(p) == 1:
            if v is None:
                self.msgs.pop(p[0], None)
            elif isinstance(v, dict):
                self.msgs[p[0]] = v if ev == "put" else dict(self.msgs.get(p[0]) or {}, **v)
        elif p[0] in self.msgs:
            self.msgs[p[0]] = dict(self.msgs[p[0]], **({p[1]: v} if len(p) == 2 else {}))
        self.layouts.clear()
        if time.time() - self.seen > 10 and time.time() - self.app.last < 600:
            self.mark_read()

    def tick(self, now):
        if self.kind == "circ" and now - self.beat > self.every:
            self.beat = now

            def done(r, err):
                d = r.get("data") if not err else None
                if isinstance(d, dict) and isinstance(d.get("heartbeatMs"), (int, float)):
                    self.every = max(10, d["heartbeatMs"] / 1000)
            t = int(self.app.last * 1000)
            self.app.job(lambda a: a.call("POST", self.base + "/presence", {"lastActivity": t}), done)

    def leave(self):
        if self.live:
            self.live.stop()
        if self.kind == "circ":
            self.app.job(lambda a: a.call("DELETE", self.base + "/presence"), lambda r, err: None)

    def order(self):
        ts = lambda m: m.get("timestamp") if isinstance(m.get("timestamp"), (int, float)) else 0
        return sorted(((k, m) for k, m in self.msgs.items() if isinstance(m, dict)), key=lambda x: ts(x[1]))

    def build(self):
        self.rows, day = [], None
        for k, m in self.order():
            stamp = m.get("timestamp")
            stamp = stamp if isinstance(stamp, (int, float)) else 0     # never trust the server
            t = datetime.fromtimestamp(min(max(0, stamp), 4e12) / 1000)
            if t.date() != day:
                day = t.date()
                self.rows.append([("── " + t.strftime("%a %d %b %Y"), cs.DIM)])
            who = clean(m.get("username") or m.get("senderUsername") or "?")
            c, st = m.get("content") or "", m.get("style")
            if m.get("deleted"):
                c = "[deleted]"
            elif st == "art" or (isinstance(st, list) and "art" in st):
                try:
                    c = base64.b64decode(c).decode("utf8", "replace")
                except (ValueError, TypeError):     # not str/bytes, or not base64
                    c = "[art]"
            for key, lab in (("imageUrl", "[picture]"), ("gifUrl", "[gif]")):
                if m.get(key):
                    c = ("" if c == m[key] else c + " ") + lab
            s = m.get("audioAttachment")
            if isinstance(s, dict):
                c += " ♪ " + f"{s.get('artist', '')} - {s.get('title', '')}"
            col = hue(who) if self.app.opts.get("colorNicknames") else cs.CODE
            head = t.strftime("%H:%M ") + ("* " + who + " " if m.get("isAction") else who + ": ")
            ls = wrap(head + clean(c))
            first = [(head, col), (ls[0][len(head):], cs.FG)] if ls[0].startswith(head) else [(ls[0], col)]
            self.rows.append(first)
            self.rows += [[("  " + x, cs.FG)] for y in ls[1:] for x in wrap(y, cs.COLS - 2)]

    def layout(self):
        k = cs.look()
        got = self.layouts.get(k)
        if got is None:
            self.build()
            got = self.layouts[k] = self.rows
        self.rows = got

    def draw(self, d):
        self.layout()
        bot = cs.BOT - cs.LH - 3
        n = fit_lines(cs.TOP, bot)
        key = cs.look()
        up = max(0, min(self.ups.get(key, self.up), len(self.rows) - n))
        self.ups[key] = up
        self.view_up = up
        end = len(self.rows) - up
        for k, r in enumerate(self.rows[max(0, end - n):end]):
            x = 5
            for t, c in r:
                d.text((x, cs.TOP + k * cs.LH), t, font=cs.F, fill=c)
                x += d.textlength(t, font=cs.F)
        if not self.rows:
            self.app.center(d, "loading..." if self.busy else self.err or "nothing here", cs.DIM)
        d.line((0, bot, cs.W, bot), fill=cs.LINE)
        d.text((5, bot + 1), ("> " + self.text.replace("\n", "↵") + cs.CUR)[-cs.COLS:], font=cs.F, fill=cs.FG)

    def jump(self, k):
        self.layout()
        n = fit_lines(cs.TOP, cs.BOT - cs.LH - 3)
        kk = cs.look()
        self.up = self.ups[kk] = max(0, len(self.rows) - n) if k == "home" else 0
        return True

    def hint(self):
        return self.err or "Enter send  Up/Down scroll  Tab menu  Esc leave"

    def char(self, c):
        if len(self.text) < 2048:
            self.text += c
            self.err = ""

    def key(self, k):
        self.layout()
        if k == "esc":
            self.app.pop(self)
        elif k == "backspace":
            self.text = self.text[:-1]
        elif k in ("up", "down", "left", "right"):
            n = fit_lines(cs.TOP, cs.BOT - cs.LH - 3)
            kk = cs.look()
            up = self.ups.get(kk, self.up)
            if k in ("up", "left") and self.rows is not None and up >= len(self.rows) - n and self.cursor and not self.busy:
                self.busy, c = True, self.cursor
                self.app.job(lambda a: a.call("GET", self.base, limit=50, before=c), self.got)
            self.up = self.ups[kk] = max(0, up + {"up": 2, "down": -2, "left": 8, "right": -8}[k])
        elif k == "enter" and self.text.strip():
            t, self.text, self.up = self.text.strip(), "", 0
            self.ups.clear()

            def done(r, err):
                if err:
                    self.err = err
                    self.text = self.text or t
            self.app.job(lambda a: a.call("POST", self.base, {"content": t}), done)
        elif k == "tab":
            it = [("New Line in the Message", lambda: self.char("\n")), ("Commands", lambda: self.app.push(Text(self.app, "Commands", CMDS, True)))]
            if self.kind == "circ":
                it = [("Who Is Here", lambda: self.app.push(List(self.app, "In " + self.title, self.base + "/users", who_row,
                                                                 lambda u: self.app.user(u.get("username")), tip="Enter opens the profile")))] + it
            it += [("Messages: Author, Delete, Report", self.choose)]
            self.app.push(Menu(self.app, self.title, it))
        return True

    def choose(self):
        me, it = self.app.me.get("username"), []
        for k, m in self.order()[::-1][:60]:
            if m.get("deleted"):
                continue
            who = m.get("username") or m.get("senderUsername")
            it.append((f"{clean(who)}: {flat(m.get('content'))}", lambda k=k, w=who: self.act(k, w, me)))
        if it:
            self.app.push(Menu(self.app, "Pick a Message", it))

    def act(self, k, who, me):
        app, p = self.app, f"{self.base}/messages/{Q(k)}"
        it = [("@" + clean(who), lambda: app.user(who))]
        if self.kind == "circ":
            it.append(("Delete It", lambda: sure(app, "Delete the message?", lambda: app.do("DELETE", p, msg="Deleted"))) if who == me
                      else ("Report It", lambda: flag(app, p + "/flag")))
        app.push(Menu(app, clean(who), it))


CMDS = """/me waves
/poke /hug /hi5 /slap @user
/dice  /dice:20  4d6kh3
/coin  /spin  /8ball question
/fortune  /tarot question
/gif https url
/song youtube url | artist | title
/art ascii art (rooms only)
Text styles, before a message:
/blink /l33t /comic /cursive /times /rainbow /flip /quiet /slow /glitch /spoiler /wave"""


def rows_all(r):
    d = r.get("data")
    if isinstance(d, dict):
        d = d.get("messages")
    return [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []


def ms(t):
    return ago(datetime.fromtimestamp(t / 1000).astimezone().isoformat()) if isinstance(t, (int, float)) and 0 < t < 4e12 else ""


def who_row(u):
    idle = isinstance(u.get("lastActivity"), (int, float)) and time.time() * 1000 - u["lastActivity"] > 600000
    return "@" + clean(u.get("username")), ms(u.get("lastSeen")), "idle" if idle else "active", "chat admin" if u.get("isChatAdmin") else ""


def rooms(app):
    app.push(List(app, "Chat Rooms (cIRC)", "/circ", lambda r: ("#" + clean(r.get("name") or r.get("slug")), ms(r.get("lastMessageAt")),
                  f"{r.get('onlineCount') or 0} here now", ""),
                  lambda r: app.push(Chat(app, "circ", str(r.get("id") or r.get("slug")), clean(r.get("name") or r.get("slug")))),
                  tip="Enter joins  R refresh"))


def cmail(app):
    def other(c):
        return c["otherUser"] if isinstance(c.get("otherUser"), dict) else {}

    def row(c):
        n = c.get("unreadCount") or 0
        last = c.get("lastMessage")
        last = last.get("content") if isinstance(last, dict) else last
        return ("* " if n else "") + "@" + clean(other(c).get("username") or "?"), ms(c.get("lastMessageAt")), flat(last), f"{n} unread" if n else ""

    def new(_):
        def go(form):
            n = form.values()["u"].lstrip("@")
            if n:
                app.pop(form)
                cmail_to(app, n)
        app.push(Form(app, "New C-Mail", [["u", "Username", 64, ""]], go, "Enter opens"))
    app.push(List(app, "C-Mail", "/cmail", row, lambda c: app.push(Chat(app, "cmail", str(c.get("conversationId")), clean(other(c).get("username")))),
                  keys={"n": new}, tip="Enter opens  N write to someone  R refresh"))


def cmail_to(app, name):
    def done(r, err):
        d = r.get("data") if not err else None
        if isinstance(d, dict) and d.get("conversationId"):
            app.push(Chat(app, "cmail", str(d["conversationId"]), clean(name)))
        else:
            app.say(err or "Not opened")
    app.job(lambda a: a.call("POST", "/cmail", {"recipientUsername": name}), done)


# ---- guilds
def guild_row(g):
    if g.get("role"):
        return clean(g.get("name")), clean(g.get("role")), "", ""
    n = (g.get("memberCount") or 0) + (g.get("apprenticeCount") or 0)
    return clean(g.get("name")), f"{n} in it", flat(g.get("bio")), ""


def guilds(app, path="/guilds", title="Guilds"):
    app.push(List(app, title, path, guild_row, lambda g: app.push(guild(app, g)), tip="Enter opens  R refresh"))


def user_guilds(app, name):
    guilds(app, f"/users/{Q(name)}/guilds", "Guilds of " + ("me" if name == "me" else "@" + clean(name)))


def guild(app, g):
    s = str(g.get("slug"))
    p = "/guilds/" + Q(s)

    def about(a):
        d = a.call("GET", p).get("data") or {}
        return "\n".join(x for x in (f"# {d.get('name')}", d.get("bio"), f"Founder: @{d.get('founderUsername')}",
                                     f"{d.get('memberCount') or 0} members, {d.get('apprenticeCount') or 0} apprentices",
                                     f"You: {d.get('role') or 'not in it'}", d.get("linkText"), d.get("link")) if x)

    def menu(_=None):
        def members():
            app.push(List(app, "Members", p + "/members", lambda m: ("@" + clean(m.get("username")), ago(m.get("joinedAt")), clean(m.get("role")),
                          clean(m.get("displayName"))), lambda m: app.user(m.get("username")), tip="Enter opens the profile"))
        app.push(Menu(app, clean(g.get("name")), [
            ("About", lambda: app.push(Text(app, clean(g.get("name")), about))), ("Members", members),
            ("New Thread", lambda: app.push(new_entry(app, s))),
            ("Join", lambda: sure(app, "Join this guild?", lambda: app.do("POST", p + "/join", msg="Joined"))),
            ("Make It My Badge", lambda: sure(app, "Make it your guild badge?", lambda: app.do("POST", p + "/promote", msg="Done"))),
            ("Leave", lambda: sure(app, "Leave this guild?", lambda: app.do("POST", p + "/leave", msg="Left")))]))
    return List(app, clean(g.get("name")), p + "/posts", app.post_row, app.open_post,
                keys={"m": menu, "n": lambda _: app.push(new_entry(app, s))}, tip="Enter open  N new thread  M guild menu")


# ---- notes, watched, search, programs
def notes(app):
    nid = lambda n: str(n.get("noteId") or n.get("id"))
    lst = None

    def fresh(*_):
        lst.gen += 1
        lst.busy = False
        lst.load()

    def write(n=None):
        def nxt(comp, text):
            def go(form):
                t = tags(form.values()["topics"])
                if len(t) > 3:
                    form.err = "Three topics at most"
                    return
                form.busy = True
                comp.go(lambda a: a.call("PATCH" if n else "POST", "/notes" + ("/" + Q(nid(n)) if n else ""), {"content": text, "topics": t}), form)
            app.push(Form(app, "Note Topics", [["topics", "Topics (3)", 120, " ".join((n or {}).get("topics") or [])]], go, "Tab saves it"))
        app.push(Compose(app, "Edit Note" if n else "New Note", None, fresh, text=(n or {}).get("content") or "", nxt=nxt))

    def open_(n):
        def menu():
            pg = app.page()
            app.push(Menu(app, "Note", [("Edit", lambda: (app.pop(pg), write(n))), ("Older Versions", lambda: app.push(
                List(app, "Versions", f"/notes/{Q(nid(n))}/revisions", row, lambda v: app.push(Text(app, "Version", v.get("content") or "")), tip="Enter opens"))),
                ("Delete", lambda: sure(app, "Delete the note?", lambda: app.do("DELETE", "/notes/" + Q(nid(n)), msg="Deleted", after=lambda r: (app.pop(pg), fresh()))))]))
        app.push(Text(app, "Note", n.get("content") or "", keys={"m": menu, "enter": menu}, tip="Enter menu  Esc back"))

    def row(n):
        w = wrap(flat(n.get("content")))
        t = n.get("topics")
        return " ".join("#" + clean(x) for x in t) if isinstance(t, list) and t else "note", ago(n.get("updatedAt") or n.get("createdAt")), w[0], w[1] if len(w) > 1 else ""
    lst = List(app, "Notes (Private)", "/notes", row, open_, keys={"n": lambda _: write()}, tip="Enter open  N new note  R refresh")
    app.push(lst)


def watched(app):
    got = {}
    lst = [None]

    def fill(w):
        i = str(w.get("postId"))
        if i not in got:
            got[i] = {}

            def done(r, err):
                if not err and isinstance(r.get("data"), dict):
                    got[i] = r["data"]
                    if lst[0] is not None:
                        lst[0].rcache.clear()      # the placeholder row was cached
            app.job(lambda a: a.call("GET", "/posts/" + Q(i)), done)

    def row(w):
        e = got.get(str(w.get("postId")))
        return app.post_row(e) if e else ("Thread", ago(w.get("createdAt")), "", "")
    lst[0] = List(app, "Watched Threads", "/watches", row,
                  lambda w: app.push(Entry(app, str(w.get("postId")))),
                  keys={"delete": lambda w: w and app.do("DELETE", f"/posts/{Q(w.get('postId'))}/watch", msg="Not watching")},
                  tip="Enter open  Del stop watching", fill=fill)
    # A row here is only {postId}: the post itself is fetched for the row, so the video
    # prefetch can resolve the highlighted thread's YouTube link (ui._prefetch_tick).
    lst[0].post_of = lambda w: got.get(str(w.get("postId")))
    app.push(lst[0])


def search(app):
    def go(form):
        v = form.values()
        if not v["q"]:
            return

        def row(x):
            if x.get("type") == "user":
                return "@" + clean(x.get("username")), "", clean(x.get("displayName")), flat(x.get("bio"))
            return app.post_row(x)

        def op(x):
            if x.get("type") == "user":
                app.user(x.get("username"))
            elif x.get("postId"):
                app.push(Entry(app, str(x["postId"])))
        app.push(List(app, f"{v['type']}: {v['q']}", "/search", row, op, {"q": v["q"], "type": v["type"]}, page="page", tip="Enter opens"))
    app.push(Form(app, "Search", [["q", "For", 512, ""], ["type", "In", ["posts", "replies", "users"], "posts"]], go, "Tab searches"))


def programs(app):
    def op(p):
        def src(a):
            d = a.call("GET", f"/programs/{Q(p.get('id'))}/source").get("data") or {}
            return "(a binary program)" if d.get("encoding") == "base64" else str(d.get("source") or "")
        app.push(Text(app, clean(p.get("name")), src, True))
    app.push(List(app, "Programs", "/programs", lambda p: (clean(p.get("name")), clean(p.get("runtime") or "web") + " " + ms(p.get("publishedAt")),
                  flat(p.get("description")), "by @" + clean(p.get("ownerUsername"))), op, page="before",
                  tip="Enter reads the source  U author", keys={"u": lambda p: p and app.user(p.get("ownerUsername"))}))


class Grid:
    """A page of section buttons (3 columns): arrows move, Enter opens.  Keeps the main
    sections on one screen instead of a long menu."""
    def __init__(self, app, title, items, tip=""):
        self.app, self.title, self.items, self.tip, self.sel = app, title, items, tip, 0

    def _cells(self):
        n = len(self.items)
        cols = 3
        rows = max(1, (n + cols - 1) // cols)
        return cols, rows, cs.W // cols, max(1, (cs.BOT - cs.TOP) // rows)

    def draw(self, d):
        cols, rows, w, h = self._cells()
        for i, (label, _) in enumerate(self.items):
            r, c = divmod(i, cols)
            x, y = c * w, cs.TOP + r * h
            if i == self.sel:
                d.rectangle((x, y, x + w - 1, y + h - 1), fill=cs.SEL)
            t = label
            while t and cs.F.getlength(t + "…") > w - 10:
                t = t[:-1]
            if t != label:
                t += "…"
            d.text((x + max(3, (w - d.textlength(t, font=cs.F)) // 2), y + (h - cs.LH) // 2),
                   t, font=cs.F, fill=cs.CODE if i == self.sel else cs.FG)

    def hint(self):
        return self.tip or "Enter opens  Arrows move  Tab view  Esc quit"

    def key(self, k):
        cols, rows, _, _ = self._cells()
        n = len(self.items)
        step = {"left": -1, "right": 1, "up": -cols, "down": cols}.get(k)
        if step is not None:
            self.sel = max(0, min(n - 1, self.sel + step))
        elif k == "enter":
            fn = self.items[self.sel][1]
            if fn:
                fn()
        else:
            return False
        return True


ARROWS = (("up", "Up"), ("down", "Down"), ("left", "Left"), ("right", "Right"))


def key_name(k):
    return {"up": "\u2191", "down": "\u2193", "left": "\u2190", "right": "\u2192",
            "space": "Space", "delete": "Del", "backspace": "Back",
            "tab": "Tab", "enter": "Enter"}.get(k, k.upper() if len(k) == 1 else k.title()) if k else "(none)"


class KeyMap:
    """Display > Arrow keys: pick a direction, then press the key that should move it."""
    def __init__(self, app):
        self.app, self.sel, self.wait = app, 0, None

    @property
    def title(self):
        return "Arrow Keys"

    @property
    def rawkeys(self):
        return self.wait is not None

    def draw(self, d):
        cur = cs.keys_now()
        rh = cs.LH + 3
        for i, (a, lab) in enumerate(ARROWS):
            y = cs.TOP + i * rh
            if i == self.sel:
                d.rectangle((0, y, cs.W - 1, y + rh - 1), fill=cs.SEL)
            d.text((7, y + 1), lab, font=cs.F, fill=cs.CODE if i == self.sel else cs.FG)
            t = "press..." if self.wait == i else key_name(cur.get(a, ""))
            d.text((cs.W - 7 - d.textlength(t, font=cs.F), y + 1), t, font=cs.F,
                   fill=cs.CODE if i == self.sel else cs.DIM)
        d.text((7, cs.TOP + len(ARROWS) * rh + 5), "Fn arrows still work.",
               font=cs.F, fill=cs.DIM)

    def hint(self):
        return "Press the new key  Esc cancels" if self.wait is not None else "Enter change  Esc back"

    def key(self, k):
        if self.wait is not None:
            if k == "esc":
                self.wait = None
            elif k in ("enter", "tab"):
                self.app.say("Pick another key")
            else:
                a, lab = ARROWS[self.wait]
                cs.set_key(a, k)
                self.app.say(f"{lab}: {key_name(k)}")
                self.wait = None
            return True
        if k in ("up", "down", "left", "right"):
            self.sel = (self.sel + {"up": -1, "down": 1, "left": -1, "right": 1}[k]) % len(ARROWS)
        elif k == "enter":
            self.wait = self.sel
        else:
            return False
        return True


class SideMenu(Menu):
    """Display > Side menu: the HDMI side panel's entries and their order.

    Up/Down picks an entry, Left/Right moves it, Enter removes it, A adds one from
    the views and More sections, R restores the default five views. The menu is
    also the 1-8 shortcut list, in the same order."""
    def __init__(self, app):
        super().__init__(app, "Side Menu", [],
                         tip="\u2191\u2193 pick  \u2190\u2192 order  Enter remove  A add  R reset")
        self.refresh()

    def refresh(self):
        tab = menu_table()
        self.keys = cs.menu_keys()
        self.title = f"Side Menu {len(self.keys)}/{cs.MENU_MAX}"
        self.items = [(tab[k][0] if k in tab else k, None) for k in self.keys]
        if len(self.keys) < cs.MENU_MAX:
            self.items.append(("+ Add an app", None))
        self.sel = max(0, min(self.sel, len(self.items) - 1))
        self.app.restyle()

    def draw(self, d):
        if not self.items:                  # the Add row is still there when the menu is empty
            self.app.center(d, "Empty: A adds an app", cs.DIM)
            return
        super().draw(d)

    def key(self, k):
        n, m = len(self.items), len(self.keys)
        if k in ("up", "down") and n:
            self.sel = (self.sel + (-1 if k == "up" else 1)) % n
            return True
        if k in ("left", "right") and self.sel < m:
            j = self.sel + (-1 if k == "left" else 1)
            if 0 <= j < m:
                ks = list(self.keys)
                ks[self.sel], ks[j] = ks[j], ks[self.sel]
                self.sel = j
                cs.set_menu(ks)
                self.refresh()
            return True
        if k == "enter" and n:
            if self.sel >= m:                      # the Add row
                self.app.push(SideMenuAdd(self.app, self))
                return True
            ks = list(self.keys)
            ks.pop(self.sel)
            cs.set_menu(ks)
            self.refresh()
            return True
        if k == "a":
            self.app.push(SideMenuAdd(self.app, self))
            return True
        if k == "r":
            cs.set_menu(cs.MENU_DEFAULT)
            self.sel = 0
            self.refresh()
            self.app.say("Side menu reset")
            return True
        return super().key(k)


class SideMenuAdd(Menu):
    """The entries not on the side menu yet; Enter appends one and keeps the list open."""
    def __init__(self, app, parent):
        self.parent = parent
        super().__init__(app, "Add to Side Menu", [], keep=True, tip="Enter adds  Esc done")
        self.fill()

    def fill(self):
        tab, have = menu_table(), set(cs.menu_keys())
        self.keys = [k for k in cs.MENU_KEYS if k not in have and k in tab]
        self.items = [(tab[k][0], (lambda k=k: self.take(k))) for k in self.keys]
        self.sel = max(0, min(self.sel, len(self.items) - 1))

    def take(self, k):
        if len(cs.menu_keys()) >= cs.MENU_MAX:
            self.app.say(f"Up to {cs.MENU_MAX} entries")
            return
        cs.set_menu(cs.menu_keys() + [k])
        self.parent.refresh()
        self.fill()
        if not self.items:
            self.app.pop(self)
            self.app.say("Side menu full" if len(cs.menu_keys()) >= cs.MENU_MAX else "No more apps")


class MenuSetup(Menu):
    """After the first log in: tick the eight side-menu entries, in the order they are ticked.

    Enter ticks or unticks; Tab (or the Done row) saves; Esc keeps the default eight.
    The order can be changed later in Display > Side Menu."""
    def __init__(self, app):
        super().__init__(app, "", [], keep=True)
        tab = menu_table()
        self.keys = [k for k in cs.MENU_KEYS if k in tab]
        self.labels = {k: tab[k][0] for k in self.keys}
        self.pick = [k for k in cs.MENU_DEFAULT if k in tab]
        self.fill()

    def fill(self):
        rows = []
        for k in self.keys:
            n = self.pick.index(k) + 1 if k in self.pick else 0
            rows.append((("%d " % n if n else "  ") + self.labels[k], None))
        rows.append(("Done", None))
        self.items = rows
        self.title = f"Pick your side menu {len(self.pick)}/{cs.MENU_MAX}"
        cs.PREF["menu"] = list(self.pick)      # the HDMI side panel shows the picks as they change
        self.app.restyle()
        self.app.dirty = True

    def hint(self):
        return "Enter tick/untick  Tab done  Esc default"

    def finish(self, keys):
        cs.set_menu(keys)
        cs.PREF["menuPick"] = "1"
        cs.save_ui()
        self.app.pop(self)
        self.app.restyle()
        self.app.say("Side menu saved  Display > Side Menu changes it")

    def key(self, k):
        if k == "tab" or (k == "enter" and self.sel == len(self.keys)):
            if not self.pick:
                self.app.say("Pick at least one")
                return True
            self.finish(self.pick)
            return True
        if k == "esc":
            self.finish(cs.MENU_DEFAULT)
            return True
        if k == "enter":
            key = self.keys[self.sel]
            if key in self.pick:
                self.pick.remove(key)
            elif len(self.pick) >= cs.MENU_MAX:
                self.app.say(f"Up to {cs.MENU_MAX}: untick one first")
                return True
            else:
                self.pick.append(key)
            self.fill()
            return True
        return super().key(k)


class FilterPage:
    """The / filter over the current list; Esc clears, then closes and restores."""
    typing = True

    def __init__(self, app, lst):
        self.app, self.p = app, lst
        self.saved = lst.items
        self.saved_sel, self.saved_top, self.saved_cursor = lst.sel, lst.top, lst.cursor
        self.q, self.title = "", "Filter"
        self.f = find.Filter(self.saved, lst.rowof, "")
        lst.cursor = None

    def draw(self, d):
        self.p.draw(d)

    def hint(self):
        return "Type to filter  Enter open  Esc clears/back" + ("  /" + self.q if self.q else "")

    def count(self):
        return self.f.count()

    def char(self, c):
        self.q += c
        self.apply()

    def apply(self):
        self.p.items = self.f.set(self.q)
        self.p.sel = self.p.top = 0
        self.p.tops.clear()
        self.p.rcache.clear()
        self.app.dirty = True

    def key(self, k):
        if k == "esc":
            if self.q:
                self.q = ""
                self.apply()
            else:
                self.app.pop(self)
            return True
        if k == "backspace":
            if self.q:
                self.q = self.q[:-1]
                self.apply()
            return True
        if k in ("up", "down", "left", "right", "enter"):
            self.p.key(k)
            return True
        return False

    def leave(self):
        self.p.items = self.saved
        self.p.sel, self.p.top, self.p.cursor = self.saved_sel, self.saved_top, self.saved_cursor
        self.p.tops.clear()
        self.p.rcache.clear()


class AppsPage(Menu):
    """The broker's launchable apps; Enter picks the screen for the guest."""
    def __init__(self, app):
        self.multi = app.multi
        super().__init__(app, "Apps", [("Loading...", None)], keep=True,
                         tip="Enter launches  Esc back")
        self.filled = False
        self.multi.apps()

    def tick(self, now):
        if not self.filled and self.multi.app_list is not None:
            self.filled = True
            names = self.multi.app_list or []
            self.items = [(n, (lambda n=n: self.pick(n))) for n in names] or [("No apps found", None)]
            self.sel = min(self.sel, len(self.items) - 1)
            self.app.dirty = True

    def pick(self, name):
        self.app.push(Menu(self.app, name, [
            ("On the Panel", lambda: self.launch(name, "panel")),
            ("On HDMI", lambda: self.launch(name, "hdmi"))],
            tip="Enter chooses  Esc back"))

    def launch(self, name, screen):
        fn = getattr(self.app, "launch_guest", None)
        if fn is None:
            self.app.say("Two-app mode is off")
        else:
            fn(name, screen)


def apps(app):
    if getattr(app, "multi", None) is None:
        app.push(Text(app, "Two-App Mode",
                      "Run czmultid, then open Apps again. "
                      "Alt+Tab moves the keyboard; the dot beside the version "
                      "shows who has it.", True))
        return
    app.push(AppsPage(app))


def line_menu(app):
    def pick(v):
        def go():
            cs.PREF["line"] = v
            cs.save_ui()
            app.restyle()
            app.say("Line spacing: " + v.title())
        return go
    return Menu(app, "Line Spacing", [(v.title(), pick(v)) for v in ("tight", "normal", "loose")],
                keep=True, tip="Enter picks  Esc back")


def feed_lines(app):
    """How many lines of a post the list previews (1-4, or the whole post; the row height follows)."""
    def pick(v):
        def go():
            cs.PREF["preview"] = v
            cs.save_ui()
            for x in app.views or []:
                if hasattr(x, "rcache"):
                    x.rcache.clear()          # the cached row strings were cut for the old count
                if hasattr(x, "tops"):
                    x.tops.clear()            # an index in one mode, pixels in the other
                if hasattr(x, "fscroll"):
                    x.fscroll = 0
                if hasattr(x, "_hc"):
                    x._hc.clear()
            app.restyle()
            app.say("Feed preview: full post" if v == "full"
                    else f"Feed preview: {v} line" + ("s" if v > 1 else ""))
        return go
    cur = cs.PREF.get("preview", 2)
    out = []
    for v in (1, 2, 3, 4, "full"):
        lab = "Full post" if v == "full" else f"{v} line" + ("s" if v > 1 else "")
        out.append((lab + ("  *" if str(v) == str(cur) else ""), pick(v)))
    return Menu(app, "Feed Lines", out, keep=True, tip="Enter picks  Esc back")


def toggle_side(app):
    fn = getattr(app, "toggle_side", None)
    if fn is not None:
        fn()
        return
    cs.set_side(not cs.side_on())
    app.buf.clear()
    app.restyle()
    app.dirty = True
    app.say("Side panel " + ("on" if cs.side_on() else "off"))


def pics_mb():
    """The picture store's size in MB (the Display line)."""
    return cs.picstore().size() / 1048576.0


def toggle_pictures(app):
    cs.set_pics(not cs.pics_on())
    app.restyle()
    app.say("Feed pictures " + ("on" if cs.pics_on() else "off"))


def toggle_avatars(app):
    cs.set_avatars(not cs.avatars_on())
    av = getattr(app, "av", None)
    if av is not None:
        av.clear()
    app.restyle()
    app.say("Avatars " + ("on" if cs.avatars_on() else "off"))


class DisplayMenu(Menu):
    """Display: the picture cache line follows the store, Clear empties it."""

    def __init__(self, app):
        super().__init__(app, "Display", [], keep=True)
        self.items = self.build()

    def build(self):
        app = self.app

        def clear():
            cs.picstore().clear()
            th = getattr(app, "thumbs", None)
            if th is not None:                  # the in-memory copies go too
                th.clear()
            av = getattr(app, "av", None)
            if av is not None:
                av.clear()
            for pg in (app.stack or ()):
                if isinstance(pg, cs.Entry):
                    pg.drop_pics()
                    pg.layouts.clear()
            app.say("Pictures cleared")
        return [
            ("Theme", lambda: app.push(Themes(app))),
            ("Text Size (Panel)", lambda: sizes(app, "size")),
            ("Text Size (HDMI)", lambda: sizes(app, "size_hdmi")),
            ("Line Spacing", lambda: app.push(line_menu(app))),
            ("Feed Lines", lambda: app.push(feed_lines(app))),
            ("Feed Pictures: " + ("on" if cs.pics_on() else "off"), lambda: toggle_pictures(app)),
            ("Avatars: " + ("on" if cs.avatars_on() else "off"), lambda: toggle_avatars(app)),
            (f"Pictures: {pics_mb():.1f} MB", None),
            ("Clear Pictures", lambda: sure(app, "Clear Pictures?", clear)),
            ("Side Panel", lambda: toggle_side(app)),
            ("Apps", lambda: apps(app)),
            ("Side Menu", lambda: app.push(SideMenu(app))),
            ("Arrow Keys", lambda: app.push(KeyMap(app))),
            ("Help", lambda: helpmod.open_help(app)),
            ("HDMI Screen", lambda: choice(app, "HDMI Screen", "hdmi",
                                          [("Used When Connected", "on"), ("Always the Small Screen", "off")])),
            ("Video Screen", lambda: choice(app, "Video Screen", "videoScreen",
                                           [("HDMI When Connected", "hdmi"), ("Small Screen", "panel")])),
            ("Keep Video Playing", lambda: choice(app, "Keep Video Playing", "videoKeep",
                                                 [("On: Esc leaves it playing", "on"),
                                                  ("Off: Esc stops it", "off")])),
            ("HDMI Video Start", lambda: choice(app, "HDMI Video Start", "videoHd",
                                               [("Instant: a player waits (more memory)", "on"),
                                                ("Slower: a new player each time", "off")],
                                               after=lambda v: cs.PREF.update(videoHdPick="1"))),
            ("Skip Black Opening", lambda: choice(app, "Skip Black Opening", "videoSkipBlack",
                                                 [("On: start at the first picture", "on"),
                                                  ("Off: play from 0:00", "off")])),
            ("Edit My Profile", lambda: profile(app)),
            ("Log Out on This Device", lambda: sure(app, "Log Out on This Device?", app.logout)),
            (f"Cyberspace {cs.VERSION}", None)]

    def draw(self, d):
        self.items = self.build()               # the size line stays in step with the store
        super().draw(d)


def display_menu(app):
    """App options (not site sections): theme, text size, pictures, HDMI, side panel, keys, profile, log out."""
    return DisplayMenu(app)


def me_menu(app):
    def mine(fn):
        def go():
            n = app.me.get("username")
            if n:
                fn(n)
            else:
                app.say("Profile not loaded yet")
        return go
    return Menu(app, "Me", [
        ("Profile", mine(app.user)), ("My Entries", mine(app.user)),
        ("My Replies", mine(lambda n: replies_of(app, n))),
        ("Followers", lambda: follows(app, "followers")),
        ("Following", lambda: follows(app, "following")),
        ("Edit My Profile", lambda: profile(app))], tip="Enter picks  Esc back")


def _view(i):
    return lambda app: setattr(app, "view", i)


# The five views and the More sections, in one table: the More grid, the side menu and
# the numeric shortcuts all read it, so a section exists once.
# Side-menu entries a hover may build ahead (Enter still opens the rest): pure page
# builders only - no toggle, no toast, no fetch that pushes its page later.
PRELOAD = frozenset({"forums", "following", "watching", "mail", "chat", "guilds",
                     "notes", "programs", "new", "me", "search", "display", "help"})
VIEW_ITEMS = [("feed", "Feed", _view(0)), ("topics", "Topics", _view(1)),
              ("notices", "Notices", _view(2)), ("saved", "Saved", _view(3)),
              ("more", "More", _view(4))]
SECTIONS = [
    ("forums", "Forums", lambda app: guilds(app)),
    ("following", "Following", lambda app: follows(app, "following")),
    ("friends", "Friends", lambda app: friends(app)),
    ("watching", "Watching", lambda app: watched(app)),
    ("mail", "Mail", lambda app: cmail(app)),
    ("chat", "Chat", lambda app: rooms(app)),
    ("guilds", "My Guilds", lambda app: user_guilds(app, "me")),
    ("notes", "Notes", lambda app: notes(app)),
    ("programs", "Programs", lambda app: programs(app)),
    ("new", "New Entry", lambda app: app.push(new_entry(app))),
    ("me", "Me", lambda app: app.push(me_menu(app))),
    ("search", "Search", lambda app: search(app)),
    ("display", "Display", lambda app: app.push(display_menu(app))),
    ("settings", "Settings", lambda app: settings(app)),
    ("apps", "Apps", lambda app: apps(app)),
    ("side", "Side Panel", lambda app: toggle_side(app)),
    ("help", "Help", lambda app: helpmod.open_help(app))]


def menu_table():
    """key -> (label, function that opens it)."""
    return {k: (lab, fn) for k, lab, fn in VIEW_ITEMS + SECTIONS}


def menu_open(app, key):
    """Opens one side-menu entry; False for an unknown key."""
    it = menu_table().get(key)
    if it is None:
        return False
    it[1](app)
    return True


def more_menu(app):
    items = [(lab, (lambda i=i: setattr(app, "view", i)))
             for i, (k, lab, fn) in enumerate(VIEW_ITEMS[:4])]
    items += [(lab, (lambda fn=fn: fn(app))) for k, lab, fn in SECTIONS]
    return Grid(app, "Sections", items, tip="Enter opens  Arrows move  Tab view")
