"""Off-screen test against an invented mock of the API: no account, no network. test.py <folder for pictures> [hd|panel]"""
import os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cs as C
import more as M
T = tempfile.mkdtemp()
C.CONF, C.UI = os.path.join(T, "c.json"), os.path.join(T, "ui.json")
C.OLD_CONF, C.OLD_UI = os.path.join(T, "c-old.json"), os.path.join(T, "ui-old.json")
C.DRAFT = os.path.join(T, "drafts.json")
C.CACHE = None
C.PICS = os.path.join(T, "pics")
C.READS = os.path.join(T, "reads.json")
import ui as U, display as D
OUT, HD = sys.argv[1], sys.argv[2:] != ["panel"]
os.makedirs(OUT, exist_ok=True)
SKEY = "size_hdmi" if HD else "size"
TS = "Text Size (HDMI)" if HD else "Text Size (Panel)"
C.PREF.update(theme="VT320", size="Normal", size_hdmi="Normal", videoHd="off")
SIZE = (1280, 720) if HD else (320, 170)
U.setup(*SIZE)
log, state = [], {"exp": False, "down": False}
LONG = ("# Head\n> quoted words here\n- one\n- two\n```\ncode()\n```\n![cat](https://bunker.cyberspace.online/x.png)\n"
        "end \U0001F600\U0001F600 of it\n" + "long words " * 60)


def post(n, **k):
    return dict(postId=f"p{n}", authorId=f"u{n}", authorUsername=f"user{n}", content=f"Entry {n} with **bold** text and a [link](https://example.com). " * 3,
                topics=["test"], repliesCount=n, createdAt="2026-12-01T10:00:00Z", **k)


def raw(self, m, p, body, auth):
    log.append((m, p, body))
    b = p.split("?")[0]
    if state["down"]:
        raise C.Err("No network")
    if b == "/v1/auth/login":
        if body["password"] != "Pw_1":
            raise C.Err("Invalid email or password", 401)
        return {"data": {"idToken": "a", "refreshToken": "r"}}
    if b == "/v1/auth/refresh":
        if state["exp"] == "dead":
            raise C.Err("bad", 401)
        state["exp"] = False
        return {"data": {"idToken": "b"}}
    if state["exp"]:
        raise C.Err("expired", 401)
    if b == "/v1/posts" and m == "GET":
        s = 20 if "cursor" in p else 0
        r = [post(n) for n in range(s, s + 20)]
        if not s:
            r[0].update(title="A test title", content=LONG)
            r[1]["contentWarning"] = "spiders"
            r[2].update(content=None, title=None, attachments=None, topics=None)
            r[3]["attachments"] = [{"type": "image", "src": "https://bunker.cyberspace.online/feed.png"}]
        return {"data": r, "cursor": None if s else "x"}
    if b.endswith("/replies") and m == "GET":
        if "/posts/p2/" in b:                # a long thread, 20 replies a page
            s = 20 if "cursor" in p else 0
            return {"data": [dict(replyId=f"rr{n}", authorUsername=f"u{n}", content="reply %d " % n * 6,
                                  createdAt="2026-12-02T10:00:00Z", parentReplyId="rr0" if n else None)
                             for n in range(s, s + 20)], "cursor": None if s else "c2"}
        return {"data": [dict(replyId=f"r{n}", authorId=f"r{n}", authorUsername=f"rep{n}", content="A reply. " * 9, createdAt="2026-12-02T10:00:00Z",
                              parentReplyId="r0" if n else None) for n in range(3)], "cursor": None}
    if b == "/v1/topics":
        return {"data": [{"slug": "music", "postCount": 12}, {"name": "linux"}]}
    if b == "/v1/notifications":
        return {"data": [dict(id="n1", type="reply", actorUsername="bob", targetId="p1", targetType="post", read=False,
                              createdAt="2026-12-02T10:00:00Z", metadata={"replyContent": "hi"}),
                         dict(id="n2", type="system_ban_lifted", read=True)]}
    if b == "/v1/bookmarks" and m == "GET":
        return {"data": [dict(id="b1", type="post", postId="p1")], "cursor": None}
    if b.startswith("/v1/posts/"):
        return {"data": post(1)}
    if b.endswith("/posts") and m == "GET":
        return {"data": [post(5)], "cursor": None}
    X = {"/v1/circ": [dict(id="lobby", slug="lobby", name="Lobby", onlineCount=3, lastMessageAt=1764700000000)],
         "/v1/circ/lobby/users": [dict(username="bob", lastSeen=1764700000000, lastActivity=1764700000000)],
         "/v1/circ/lobby": [dict(id="m%d" % n, username="bob", content="hello there " * n, timestamp=1764700000000 + n * 60000) for n in range(1, 9)],
         "/v1/cmail": [dict(conversationId="c1", otherUser={"username": "bob"}, lastMessage={"content": "hi"}, unreadCount=2, lastMessageAt=1764700000000)],
         "/v1/guilds": [dict(id="g", slug="cats", name="Cats", bio="We like cats", memberCount=4)],
         "/v1/users/me/guilds": [dict(slug="cats", name="Cats", role="member")],
         "/v1/guilds/cats/members": [dict(username="bob", role="founder")],
         "/v1/notes": [dict(noteId="n1", content="A private note", topics=["todo"])],
         "/v1/notes/n1/revisions": [dict(content="older")],
         "/v1/watches": [dict(id="w", postId="p1", createdAt="2026-12-01T10:00:00Z")],
         "/v1/follows": [dict(id="f1", followedId="u", followedUsername="bob", followerUsername="al")],
         "/v1/search": [dict(type="user", username="bob", bio="x")] if "type=users" in p else [post(7, type="post")],
         "/v1/programs": [dict(id="pr", name="Clock", ownerUsername="bob", description="tells time", publishedAt=1764700000000)]}
    if m == "GET" and b == "/v1/follows":
        if "type=followers" in p:            # who follows me, for the mutual friends list
            return {"data": [dict(id="f1", followerId="u", followerUsername="bob")], "cursor": None}
        return {"data": X[b], "cursor": None}
    if m == "GET" and b in X:
        return {"data": X[b], "cursor": None}
    if m == "POST" and b == "/v1/cmail":
        return {"data": {"conversationId": "c1"}}
    if m == "GET" and b == "/v1/cmail/c1":
        return {"data": {"messages": [dict(id="d1", senderUsername="bob", content="psst", timestamp=1764700000000)]}}
    if b == "/v1/settings" and m == "GET":
        return {"data": {"notifications": {"poke": True}, "followedTopics": ["a"], "mutedTopics": []}}
    if b == "/v1/notifications/unread-count":
        return {"data": {"count": 120}}
    if b == "/v1/programs/pr/source":
        return {"data": {"source": "print(1)"}}
    if b.startswith("/v1/users/"):
        return {"data": {"username": "me", "userId": "u", "bio": "A bio."}}
    return {"data": {}}


C.Api.raw = raw
streams = []


class FakeStream:
    def __init__(self, app, path, ev):
        streams.append(self); self.path, self.ev, self.off = path, ev, False

    def stop(self):
        self.off = True


M.Stream = FakeStream
PICS = {"calls": [], "fail": set()}


def fake_picture(s, u, pw=0, ph=0):
    PICS["calls"].append((u, pw, ph))
    if u in PICS["fail"]:
        raise C.Err("picture can't be shown")
    return C.Image.new("RGB", (min(pw or 200, 160), min(ph or 90, 90)), (90, 120, 60))


C.Api.picture = fake_picture
# the profile pictures: a faked Firebase (never the network) and the theme dither on top
import avatar as AV
AV.fetch_json = lambda url, tok, timeout=15: (
    {"u": True, "u0": True, "u1": True} if "/pfp_users.json" in str(url) else
    {"fields": {"profilePictureUrl": {"stringValue": "https://bunker.cyberspace.online/pfp.png"}}})
C.set_theme("Dark"); C.set_size("Normal")
a = U.App(*SIZE)


def settle():
    for _ in range(6):
        a.tick(time.time())
        a.draw()
        time.sleep(.012)
        a.pump()


def go(*ks):
    for k in ks:
        ok = a.key(k)
        settle()
    return ok


def ty(s):
    sym = {v: k for k, v in C.SYM.items()}
    plain, shifted = {v: k for k, v in C.PLAIN.items()}, {v: k for k, v in C.SHIFT.items()}
    for c in s:
        if c in sym:
            a.key(sym[c])
        elif c in shifted:
            a.key(shifted[c], True)
        elif c in plain:
            a.key(plain[c])
        else:
            a.key(c.lower(), c.isupper())


class FakeOut:
    w, h = SIZE

    def __init__(self):
        self.im, self.n = C.Image.new("RGB", SIZE), 0

    def put(self, x, y, im):
        assert 0 <= x and x + im.width <= self.w and 0 <= y and y + im.height <= self.h
        self.im.paste(im, (x, y)); self.n += im.width * im.height

    def close(self):
        pass


plain, rainy = D.Screen(FakeOut()), D.Screen(FakeOut())
rainy.set_rain(True)
same = lambda x, y: C.Image.frombytes("RGB", SIZE, x.tobytes()).tobytes() == y.tobytes()


def snap(n):
    a.last = 0                     # tests the mask path, not the key-burst pause
    im = a.draw().copy()
    plain.show(im, a.solid)
    assert same(plain.out.im, im), n             # sending only the changes gives the whole picture
    rainy.show(im, a.solid, None, a.mask)
    for _ in range(3):
        rainy.step()
    old = rainy.out.im.copy()
    rainy.old = None
    rainy.show(im, a.solid, None, a.mask)
    assert same(old, rainy.out.im), n            # and so do the rain's columns
    (rainy.out.im if n.startswith("rain") or n in ("feed", "entry", "chat", "picture", "theme") else im).save(f"{OUT}/{n}.png")
    if n in ("feed", "entry", "chat", "picture", "theme"):
        im.save(f"{OUT}/{n}-dry.png")          # the same page without the rain (store shots)


P = lambda: a.page()
go("enter")
assert P().err == "Type your email" and P().f == 0, P().err
ty("Me_x@example.com")
assert P().v[0] == "Me_x@example.com"
go("enter"); go("enter")
assert P().err == "Type your password", P().err
ty("wrong"); go("enter")
assert P().err and not P().v[1]
snap("login")
ty("Pw_1"); go("enter")
assert isinstance(P(), M.MenuSetup) and P().pick == C.MENU_DEFAULT   # the first log in: pick the side menu
snap("menupick")
go("enter")                                   # Feed is unticked
assert "feed" not in P().pick
for _ in range(9):
    go("down")
go("enter")                                   # Mail (or whatever is tenth) takes the free place
assert len(P().pick) == C.MENU_MAX
go("down"); go("enter")
assert len(P().pick) == C.MENU_MAX            # a ninth is refused
pick = list(P().pick)
go("tab")
assert not a.stack and C.menu_keys() == pick and C.PREF["menuPick"] == "1"
C.set_menu(C.MENU_DEFAULT)
os.remove(C.UI)                               # the theme test below expects no saved settings yet
assert not a.stack and "Pw_1" not in open(C.CONF).read() and len(P().items) == 20
snap("feed")
# feed picture previews: one fetch per picture url, never twice. The panel shows a small
# one too (as tall as the avatar); the HDMI shows bigger ones.
FEEDPIC = "https://bunker.cyberspace.online/x.png"
ATTPIC = "https://bunker.cyberspace.online/feed.png"
cnt = lambda u: len([c for c in PICS["calls"] if c[0] == u])
if HD:
    assert cnt(FEEDPIC) == 1 and cnt(ATTPIC) == 1, PICS["calls"]
    a.draw(); settle()
    assert cnt(FEEDPIC) == 1 and cnt(ATTPIC) == 1, PICS["calls"]
    # a failed picture: one call, a marker, no retry until the failure is cleared
    PICS["fail"].add(FEEDPIC)
    a.thumbs.imgs.clear(); a.thumbs.bytes = 0; a.thumbs.clear_failed()
    a.draw(); settle()
    assert cnt(FEEDPIC) == 2, PICS["calls"]
    a.draw(); settle()
    assert cnt(FEEDPIC) == 2, PICS["calls"]
    a.thumbs.clear_failed()
    a.draw(); settle()
    assert cnt(FEEDPIC) == 3, PICS["calls"]
    PICS["fail"].discard(FEEDPIC)
    a.thumbs.imgs.clear(); a.thumbs.bytes = 0; a.thumbs.clear_failed()
    a.draw(); settle()
    assert cnt(FEEDPIC) == 4 and a.thumbs.get(FEEDPIC) is not None, PICS["calls"]
else:
    assert cnt(FEEDPIC) == 1 and cnt(ATTPIC) == 1, PICS["calls"]   # rows below the view load too
    a.draw(); settle()
    assert cnt(FEEDPIC) == 1, PICS["calls"]     # and never twice
# a preview is the whole picture, fitted: never zoomed or cropped to fill the column
a.thumbs.put("https://bunker.cyberspace.online/wide.png", C.Image.new("RGB", (40, 10), (200, 120, 40)))
fit = a.thumbs.fitted("https://bunker.cyberspace.online/wide.png", 10, 10)
assert fit.size == (10, 2), fit.size
assert a.thumbs.fitted("https://bunker.cyberspace.online/wide.png", 10, 10) is fit   # per size
assert a.thumbs.fitted("https://bunker.cyberspace.online/wide.png", 20, 20).size == (20, 5)
a.thumbs.imgs.pop("https://bunker.cyberspace.online/wide.png")
go("enter"); snap("entry")
import tiles as _tiles
# the feed's picture: a song's thumbnail first, then an image attachment
assert _tiles._pic_url({"attachments": [{"type": "audio", "src": "https://youtu.be/x1"}]}) == C.yt_thumb("https://youtu.be/x1")
assert _tiles._pic_url({"attachments": [{"type": "audio", "src": "https://x/y.mp3"},
                                        {"type": "image", "src": "https://bunker.cyberspace.online/z.png"}]}) == "https://bunker.cyberspace.online/z.png"
# a song row is painted in the song shade, a plain row is not (the header is the accent too,
# so only the preview block is compared)
def _row_px(song):
    im = C.Image.new("RGB", (C.W + 1, 2 * C.LH + 8))
    _tiles._paint_list(C.FastDraw(im), ("h", "r", "\u266a A - T", ""), im.height, song=song)
    body = im.crop((0, C.LH + 2, im.width, im.height))
    return [c for _, c in body.getcolors(1 << 20)]
assert C.SONG in _row_px(True)
assert C.SONG not in _row_px(False)
assert C.NOTE_FG in _row_px(True) and C.NOTE_FG != C.SONG   # the music note has its own colour
assert a.av.get("u0", _tiles._evh() - 2) is not None, "no avatar on the entry header"
go("i"); snap("picture")
assert a.stack[0].imgs and a.stack[0].pix and P().srcs, (a.stack[0].imgs, P().srcs)
go("esc")
# a press never jumps over a picture row: it lands on it, so the picture is seen whole
_pic = [r for r in P().rows if r[2] == "i"][0]
_saved = (P().mark, P().scroll, dict(P().ys))
for _ in range(8):
    before = P().scroll
    go("down")
    assert not (before < _pic[0] < P().scroll), (before, _pic[0], P().scroll)
P().mark, P().scroll, P().ys = _saved
go("n", "n")
assert P().mark == 2
snap("replies")
go("r"); ty("Hello!"); go("enter"); ty("x"); snap("compose"); go("tab")
w = [l for l in log if l[1] == "/v1/replies"]
assert len(w) == 1 and w[0][2] == {"postId": "p0", "parentReplyId": "r1", "content": "Hello!\nx"}, w
assert P().mark == len(P().starts) - 1, "a sent reply should leave the view at the end"   # the walk
go("b")
assert log[-1][2] == {"replyId": "r2", "type": "reply"}
go("u", "p"); snap("user"); assert a.av.get("u", 64 if HD else 44) is not None, "no avatar on the profile"; go("esc", "esc")
assert not a.stack
go("down", "enter")
assert "H shows" in str(P().rows)
snap("cw"); go("h")
assert "H shows" not in str(P().rows)
go("esc", "down", "enter", "esc")
for _ in range(45):
    go("down")
assert len(P().items) == 40
go("t")                                # T returns to the top (no Home key on the device)
assert P().sel == 0, P().sel
for n, i in (("topics", 1), ("notices", 2), ("saved", 3), ("more", 4)):
    a.view = i
    snap(n)
a.view = 1
go("enter")
assert P().items
go("esc")
a.side_focus = False                    # Esc at the top focused the side menu (HDMI)
a.view = 2
go("enter")
assert P().e
go("esc")
a.view = 3
go("enter")
assert P().e
go("esc", "delete")
assert log[-1][0] == "DELETE"
a.view = 4


def more(label):
    while a.stack:
        a.pop()
    a.view = 4
    p = P()
    GROUPS = {"Me": {"My Entries", "My Replies", "Followers", "Following", "Profile", "Edit My Profile"},
              "Display": {"Theme", "Text Size (Panel)", "Text Size (HDMI)", "Line Spacing", "Side Panel",
                          "Side Menu", "Arrow Keys", "Help", "HDMI Screen", "Edit My Profile",
                          "Log Out on This Device"}}
    if isinstance(p, M.Grid):
        names = [x[0] for x in p.items]
        if label in names:
            p.sel = names.index(label)
            go("enter")
            return
        for group in ("Me", "Display"):
            if label in GROUPS[group]:
                p.sel = names.index(group)
                go("enter")
                p = P()
                break
    try:
        p.sel = [x[0] for x in p.items].index(label)
    except AttributeError:
        raise SystemExit("more(%r) landed on %s" % (label, type(p).__name__))
    go("enter")


def pick(label):
    p = P()
    p.sel = next(k for k, x in enumerate(p.items) if x[0].startswith(label))
    go("enter")


def wrote(m, b):
    return [l[2] for l in log if l[0] == m and l[1] == "/v1" + b]


assert a.unread == 119
# Display: the picture line reads MB, and Clear Pictures empties the store (behind a Yes)
more("Display")
p = P()
line = next(x[0] for x in p.items if x[0].startswith("Pictures:"))
assert line.endswith("MB"), line
st = C.picstore()
st.put(st.key("https://x/menu.png", 100), C.Image.new("RGB", (40, 40), (5, 5, 5)))
p.sel = [x[0] for x in p.items].index("Clear Pictures")
go("enter")
assert P().items[0][0] == "No" and P().items[1][0] == "Yes", P().items
go("down", "enter")
assert C.picstore().size() == 0
go("esc")
# themes and sizes
more("Theme"); snap("theme")
go("down"); assert C.PREF["theme"] == "Light"
go("esc"); assert C.PREF["theme"] == "Dark" and not os.path.exists(C.UI)
for n, t in enumerate(C.THEMES):
    more("Theme")
    P().sel = n - 1
    go("down")
    assert C.PREF["theme"] == t
    if n:
        go("enter")
    a.view = 0
    while a.stack: a.pop()
    if n: snap("th_" + t)
    go("enter", "i"); snap("thp_" + t); go("esc")
for z in C.SIZES:
    more(TS); pick(z); a.view = 0; snap("size_" + z)
more(TS); pick("Normal")
# the printed -/+ are on the Sym layer and arrive as kp7/kp8, not minus/equal
a.view = 0
while a.stack: a.pop()
zs = list(C.SIZES); i = zs.index("Normal")
assert C.PREF[SKEY] == "Normal"
go("kp8"); assert C.PREF[SKEY] == zs[i + 1], C.PREF
go("kp7"); assert C.PREF[SKEY] == "Normal", C.PREF
go("equal"); assert C.PREF[SKEY] == zs[i + 1]
go("minus"); assert C.PREF[SKEY] == "Normal"
# plain 1-8 open side menu entries; Fn+1-2 step the panel size, Fn+3-4 the HDMI
# size and Fn+5 is the side panel (the codes arrive as f1-f5)
C.set_size("Normal", "size"); C.set_size("Normal", "size_hdmi")
a.key("2"); assert C.PREF["size"] == zs[i + 1], C.PREF
a.key("1"); assert C.PREF["size"] == "Normal", C.PREF
a.key("4"); assert C.PREF["size_hdmi"] == zs[i + 1], C.PREF
a.key("3"); assert C.PREF["size_hdmi"] == "Normal", C.PREF
a.key("f2"); assert C.PREF["size"] == zs[i + 1], C.PREF
a.key("f1"); assert C.PREF["size"] == "Normal", C.PREF
a.key("f4"); assert C.PREF["size_hdmi"] == zs[i + 1], C.PREF
a.key("f3"); assert C.PREF["size_hdmi"] == "Normal", C.PREF
before = C.side_on()
a.key("f5")
if HD:
    assert C.side_on() != before, C.side_on()
else:
    assert C.side_on() == before, C.side_on()
# on the device the keys run with the panel's setup even while the HDMI is there:
# 5 (and Fn+5) must still toggle the side panel, not say "it is on the HDMI screen"
class _Screens:
    panel, big = object(), object()

old_screens, a.side_focus = getattr(a, "screens", None), False
a.screens = _Screens()
U.setup(320, 170); a.resize(320, 170)
for k in ("5", "f5"):
    before = C.side_on()
    a.key(k)
    assert C.side_on() != before, (k, "must toggle from the panel's keys")
    a.key(k)
    assert C.side_on() == before, k
a.screens = old_screens
U.setup(*SIZE); a.resize(*SIZE)
C.set_side(True); a.buf.clear(); a.restyle()
a.view = 0
assert C.SYM["kp7"] == "-" and C.SYM["kp8"] == "+"
assert (C.SYM["leftbrace"], C.SYM["rightbrace"], C.SYM["muhenkan"]) == ("!", "@", ")")
assert (C.SYM["numlock"], C.SYM["scrolllock"], C.SYM["henkan"]) == ("`", "_", "?")
assert list(C.THEMES)[-1] in open(C.UI).read()
C.load_ui(); assert C.PREF["theme"] == list(C.THEMES)[-1]
# 0.8.4: the HDMI player is on by default; a saved "off" from before (the old default) is
# not a choice, one picked in Settings is
_hd = C.PREF["videoHd"]
C.PREF.update(videoHd="off", videoHdPick=""); C.save_ui(); C.load_ui()
assert C.PREF["videoHd"] == "on"
C.PREF.update(videoHd="off", videoHdPick="1"); C.save_ui(); C.load_ui()
assert C.PREF["videoHd"] == "off"
C.PREF.update(videoHd=_hd, videoHdPick=""); C.save_ui()
_dm = [x[0] for x in M.display_menu(a).build()]
assert "HDMI Video Start" in _dm and "Skip Black Opening" in _dm, _dm
C.set_theme("Dark")
# chat
more("Chat"); snap("rooms"); go("enter")
ch = P()
assert len(ch.msgs) == 8 and streams[-1].path == "chat_messages/lobby", (ch.msgs, streams)
streams[-1].ev("put", {"path": "/m99", "data": {"username": "al", "content": "/me", "isAction": True, "timestamp": 1764703600000}})
streams[-1].ev("patch", {"path": "/m1", "data": {"deleted": True}})
streams[-1].ev("put", {"path": "/m2", "data": None})
snap("chat")
assert "m2" not in ch.msgs and ch.msgs["m1"]["deleted"] and ch.msgs["m1"]["username"] == "bob"
ty("hey Q"); go("enter"); assert wrote("POST", "/circ/lobby") == [{"content": "hey Q"}]
go("tab"); pick("Who"); snap("who"); go("esc", "tab"); pick("Messages"); snap("pick"); go("esc", "up", "esc")
assert streams[-1].off and log[-1][0] == "DELETE" and wrote("POST", "/circ/lobby/presence") and wrote("POST", "/circ/lobby/read")
more("Mail"); snap("cmail"); go("enter"); assert streams[-1].path == "dm_messages/c1" and P().msgs; snap("dm"); go("esc")
assert streams[-1].off
go("n"); ty("bob"); go("enter"); assert wrote("POST", "/cmail") and isinstance(P(), M.Chat); go("esc")
# guilds
more("Forums"); go("enter"); snap("guild"); go("m"); pick("Members"); go("esc", "m"); pick("About"); assert P().text; go("esc", "m")
pick("Join"); go("enter"); assert not wrote("POST", "/guilds/cats/join")
go("m"); pick("Join"); go("down", "enter"); assert wrote("POST", "/guilds/cats/join")
go("n"); ty("thread"); go("tab"); ty("T"); go("tab"); assert wrote("POST", "/guilds/cats/posts") == [{"content": "thread", "title": "T"}], log[-1]
more("My Guilds"); go("enter")
# search, notes, watched, programs, people
more("Search"); ty("cat"); go("tab"); assert P().items; go("enter"); assert P().e
more("Search"); ty("cat"); go("down", "left", "tab"); go("enter"); assert isinstance(P(), C.User)
go("m"); snap("usermenu"); pick("Follow"); assert wrote("POST", "/follows") == [{"followedId": "u"}]
go("m"); pick("Unfollow"); assert wrote("DELETE", "/follows/f1")
go("m"); pick("Poke"); go("m"); pick("Guilds"); go("esc", "m"); pick("Replies"); go("esc", "m"); pick("Followers"); assert P().items
more("Friends"); assert P().title == "Friends" and len(P().items) == 1, P().items
more("Notes"); go("enter"); go("m"); pick("Older"); go("enter", "esc", "esc", "m"); pick("Edit"); ty("!"); go("tab", "tab")
assert wrote("PATCH", "/notes/n1") == [{"content": "A private note!", "topics": ["todo"]}], log[-1]
go("n"); ty("new"); go("tab", "tab"); assert wrote("POST", "/notes")
go("enter", "m"); pick("Delete"); go("down", "enter"); assert wrote("DELETE", "/notes/n1")
more("Watching"); go("enter"); assert P().e; go("esc", "delete"); assert wrote("DELETE", "/posts/p1/watch") == [None]
more("Programs"); go("enter"); assert P().text == "print(1)"; snap("program")
for x in ("My Entries", "My Replies", "Followers", "Following"):
    more(x); assert P().items, x
# profile, settings, entries
more("Edit My Profile"); snap("profile"); ty("Z"); go("tab"); assert wrote("PATCH", "/users/me") == [{"displayName": "Z"}]
C.PREF["audio"] = "auto"                        # not the audio choice of the machine running the test
more("Settings"); snap("settings")
# Audio Out is the first row (moved from Display): a device choice, never sent to the site
assert P().f[0][1] == "Audio Out" and P().f[0][3] == C.audio_name(), P().f[0]
assert not any(x[0].startswith("Audio Out") for x in M.display_menu(a).build())
_apply, C.audio_apply = C.audio_apply, lambda: True
go("right", "tab")
assert C.PREF["audio"] == "bt-usb" and not wrote("PATCH", "/settings"), C.PREF["audio"]
assert not isinstance(P(), M.Form)                 # nothing else changed: the form closes
_job, a.job = a.job, lambda f, done: done({}, "offline")   # the site's settings fail to load
M.settings(a)
assert isinstance(P(), M.Form) and [x[0] for x in P().f] == ["_audio"] and "offline" in P().hint()
go("left", "tab"); assert C.PREF["audio"] == "auto" and not isinstance(P(), M.Form), C.PREF["audio"]
a.job = _job
C.set_audio("auto"); C.audio_apply = _apply
more("Settings"); go("down")
v0 = P().f[1][3]
go("c")                                # the printed right arrow works on a field with no text
assert P().f[1][3] != v0, "the printed arrow key did not move in the form"
go("z")
assert P().f[1][3] == v0
go("right", "tab"); assert wrote("PATCH", "/settings") == [{"filterNSFW": True}], log[-1]
assert a.opts["filterNSFW"] and not a.wanted(post(1, isNSFW=True)) and a.wanted(post(1))
a.opts = {}
more("New Entry"); ty("body"); go("left"); ty("X"); go("tab"); snap("options"); go("down"); ty("#Art, b c d"); go("tab"); assert P().err
go("backspace", "backspace", "tab")
assert wrote("POST", "/posts") == [{"content": "bodXy", "topics": ["art", "b", "c"], "isPublic": False}], log[-1]
a.view = 0
while a.stack: a.pop()
P().sel = 0
go("enter", "enter"); snap("entrymenu"); pick("Report"); ty("spam"); go("enter"); assert wrote("POST", "/posts/p0/flag") == [{"reason": "spam"}]
go("enter"); pick("Watch"); assert wrote("POST", "/posts/p0/watch"); go("enter"); pick("Links"); go("esc")
a.me["username"] = "user0"
P().e["authorUsername"] = "user0"
go("enter"); pick("Edit"); ty("2"); go("tab", "tab"); assert len(wrote("PATCH", "/posts/p0")) == 1
P().e["authorUsername"] = "user0"
go("enter"); pick("Delete"); go("down", "enter"); assert wrote("DELETE", "/posts/p0") and not a.stack
a.view = 3
go("tab", "tab")
state["exp"] = True
go("r")
assert a.api.tok == "b" and P().items
state["down"] = True
go("r")
assert P().err == "No network" and a.api.ref
state["down"] = False
go("n"); ty("draft"); go("esc")
assert a.stack
state["down"] = True
go("tab", "tab")
assert P().err and a.stack[0].text == "draft"
state["down"] = False
go("esc", "esc", "esc")
assert not a.stack
# T goes back to the top of the Feed from anywhere (chat and writing keep it)
a.view = 3
go("t")
assert a.view == 0
tx = M.Text(a, "t", "line\n" * 100)
a.push(tx)
go("t")
assert not a.stack and a.view == 0
state["exp"] = "dead"
go("r")
assert isinstance(P(), C.Login) and not os.path.exists(C.CONF)
# Esc at the root asks first: a second one within three seconds quits
assert go("esc") is True and a.ask
assert go("esc") is False
# the screen: nothing is sent when nothing changed, little for one key
state["exp"] = False
sc = D.Screen(FakeOut()); im = C.Image.new("RGB", SIZE, C.BG)
assert sc.show(im) == SIZE[0] * SIZE[1] and sc.show(im) == 0
im.putpixel((5, 5), (255, 0, 0)); assert sc.show(im) == 1
# the rain: few pixels a step, never over text, dim
for t in C.THEMES:
    C.set_theme(t)
    top = C.mix(C.BG, C.FG, __import__("rain").STRENGTH)
    sc.set_rain(False); sc.set_rain(True)
    im.paste(C.BG, (0, 0) + SIZE); im.paste(C.FG, (40, 20, 90, 60)); sc.show(im)
    ns = [sc.step() for _ in range(40)]
    assert sc.out.im.crop((40, 20, 90, 60)).getcolors() == [(2000, C.FG)]
    sc.out.im.paste(C.BG, (40, 20, 90, 60))
    assert all(min(x, y) <= v <= max(x, y) for (c, px) in sc.out.im.getcolors(99999) for v, x, y in zip(px, C.BG, top)), t
    assert sum(ns) / 40 < SIZE[0] * SIZE[1] * .12, sum(ns) / 40
# both screens: one page keeps a wrapped layout for each size, and reuses it
e = C.Entry(a, "p1", post(1))
e.replies = [dict(replyId="r1", authorUsername="bob", content="A reply. " * 40, createdAt="2026-12-02T10:00:00Z")]
e.busy, e.rows = False, None
a.stack = [e]
for size in ((320, 170), (1280, 720)):
    U.setup(*size); a.resize(*size); a.last = 0; a.draw()
    assert e.rows and len(e.layouts) >= 1, size
    # the app builds no rain mask now (`mask_off` is always on); the Screen's own
    # rain compositor is exercised separately by `snap()`.
    assert a.mask_off
    first = id(e.rows)
    U.setup(*size); a.resize(*size); a.draw()
    assert id(e.rows) == first, size
assert len(e.layouts) == 2, e.layouts.keys()
# keys are read on the panel (screens.primary()) in its own line height, and every other
# screen gets the same place in its own: a post of many short lines is taller on the HDMI,
# and both screens must reach their own bottom together
e.layouts.clear()
e.e["content"] = "short line\n" * 60          # many short lines: taller on the HDMI
a.stack = [e]
keys, ends = {}, {}
for size in ((320, 170), (1280, 720)):
    U.setup(*size); a.resize(*size); a.draw()
    keys[size] = C.look()
    ends[size] = e.layouts[C.look()][2] - e.layouts[C.look()][4]
assert ends[(1280, 720)] > ends[(320, 170)], ends
U.setup(320, 170); a.resize(320, 170)          # the panel reads the keys (screens.primary)
e.mark, e.ys, e.scroll = 0, {}, 0


def _place(scroll, size):
    st, tot = e.layouts[keys[size]][1], e.layouts[keys[size]][2]
    b = max([j for j, y in enumerate(st) if y <= scroll] or [0])
    h = (st[b + 1] if b + 1 < len(st) else tot) - st[b]
    return b, ((scroll - st[b]) / h if h else 1.0)


def _synced(n):
    # after n presses the HDMI shows the same place - or its end, when it has none left
    # (its page is the taller one, so it finishes first and holds)
    for _ in range(n):
        e.key("down")
    pb, pf = _place(e.ys[keys[(320, 170)]], (320, 170))
    hb, hf = _place(e.ys[keys[(1280, 720)]], (1280, 720))
    got = e.layouts[keys[(1280, 720)]]
    at_end = e.ys[keys[(1280, 720)]] >= got[2] - got[4]
    assert at_end or (pb == hb and abs(pf - hf) < 0.1), \
        ((pb, round(pf, 3)), (hb, round(hf, 3)))


_synced(8)                                     # mid-document: both screens show the same place
was = {s: e.ys[keys[s]] for s in keys}
for _ in range(4):                              # the highlight walks back before the view moves
    e.key("up")
    if e.ys[keys[(1280, 720)]] != was[(1280, 720)]:
        break
for s in keys:                                 # a step back, not a jump to the middle
    back = was[s] - e.ys[keys[s]]
    assert 0 < back < e.layouts[keys[s]][4], (s, back, e.ys)
_synced(12)                                    # the HDMI reaches its end first, then holds
e.mark, e.ys, e.scroll = 0, {}, 0
for _ in range(300):
    e.key("down")
assert e.ys.get(keys[(1280, 720)]) == ends[(1280, 720)], (e.ys, ends)
assert e.ys.get(keys[(320, 170)]) == ends[(320, 170)], (e.ys, ends)
assert e.mark == len(e.starts) - 1, e.mark
# keys pressed while a video loads (panel reads the keys, HDMI is redrawn) keep moving the post:
# every key after a redraw of the other screen must still change what the HDMI shows
class _Scr:
    def __init__(self, w, h):
        self.w, self.h, self.old, self.sent = w, h, None, []

    def show(self, im, solid=(), box=None, *x, **k):
        self.sent.append(box)
        self.old = im
        return 1


class _Two:
    def __init__(self):
        self.panel, self.big = _Scr(320, 170), _Scr(1280, 720)

    def primary(self):
        return self.panel


two = _Two()
e.mark, e.ys, e.scroll = 0, {}, 0
U.setup(320, 170); a.resize(320, 170)
a.screens = two
U.show(a, two, two.big)
U.setup(320, 170); a.resize(320, 170)
two.big.sent.clear()
for _ in range(6):
    U._load_key(a, two, two.big, "down")
assert all(b != () for b in two.big.sent) and len(two.big.sent) == 6, two.big.sent
assert e.ys and max(e.ys.values()) > 0, (e.mark, e.ys)
# Tab leaves a post (an Entry on the stack)
a.stack = [e]
a.key("tab", False)
assert a.stack == [], a.stack
a.stack = [e]
U.setup(*SIZE); a.resize(*SIZE)
# damage boxes: a supplied box is trusted/sent whole; a boxed change outside it is ignored
sc2 = D.Screen(FakeOut()); im = C.Image.new("RGB", SIZE, C.BG)
assert sc2.show(im) == SIZE[0] * SIZE[1]
im.putpixel((5, 5), (255, 0, 0))
assert sc2.show(im, box=(0, 0, 10, 10)) == 100
assert sc2.show(im, box=()) == 0
im.putpixel((300, 150), (0, 255, 0))
assert sc2.show(im, box=(0, 0, 10, 10)) == 100
assert sc2.out.im.getpixel((300, 150)) == C.BG     # the box did not send outside pixels
# mask writes are clipped to the body/part box
m = C.Image.new("L", (20, 20))
d = C.FastDraw(C.Image.new("RGB", (20, 20)), mask=m)
d.clip = (0, 0, 10, 10)
d.rectangle((0, 0, 19, 19), fill=(9, 9, 9))
assert m.getpixel((5, 5)) == 255 and m.getpixel((15, 15)) == 0
assert m.getpixel((10, 10)) == 0           # the clip is exclusive: no 1-px bleed
# List row strings are built once
calls = []
ls = C.List(a, "x", "/x", lambda it: calls.append(it) or ("h", "r", "a", "b"), lambda it: None)
ls.items = [{"x": 1}]
ls.loaded = True
ls.rowof(ls.items[0]); ls.rowof(ls.items[0])
assert len(calls) == 1, calls
# a restyle must repaint the body (the gap part wipes the frame)
a.stack, a.view = [], 0
a.dirty = True
ink = lambda im: sum(n for n, c in im.getcolors(1 << 24) if c != C.BG)
if not a.views:
    feed = C.List(a, "Feed", "/posts", a.post_row, a.open_post)
    feed.items = [post(n) for n in range(6)]
    feed.loaded = True
    a.views = [feed]
before = ink(a.draw())
a.restyle()
after = ink(a.draw())
assert after > before * 0.7, (before, after)

# a long Text page scrolls (the view position is per screen)
t = M.Text(a, "About", "\n".join("line %d" % i for i in range(60)))
t.draw(C.FastDraw(C.Image.new("RGB", (C.W, C.H))))
y0 = t.view_y
t.key("down")
t.draw(C.FastDraw(C.Image.new("RGB", (C.W, C.H))))
assert t.view_y > y0, (y0, t.view_y)

# row strings depend on the width, so the row cache is keyed by it
ls3 = C.List(a, "x", "/x", lambda it: ("h", "r", str(C.COLS), "b"), lambda it: None)
ls3.items = [{"x": 1}]
ls3.loaded = True
old = C.COLS
C.COLS = 30
r1 = ls3.rowof(ls3.items[0])
C.COLS = 60
r2 = ls3.rowof(ls3.items[0])
C.COLS = old
assert r1 != r2, (r1, r2)
# Display > Feed Lines sets how many preview lines a row draws (the tiles path too)
import tiles
for v, n in ((2, 2), (4, 4), ("1", 1), (99, 4)):
    C.PREF["preview"] = v
    assert len(tiles._preview("a", "word " * 40)) == n, v
C.PREF["preview"] = "full"                    # the whole post: the height follows the screen
assert len(tiles._preview("a", "word " * 400)) == tiles._plines() > 4, tiles._plines()
C.PREF["preview"] = 2
# Full post mode: rows are as tall as their posts, and a press reads inside a tall one first
C.PREF["preview"] = "full"
feed_f = C.List(a, "Feed", "/posts", a.post_row, a.open_post)
feed_f.items = [post(n) for n in range(6)]
feed_f.items[0]["content"] = "line " * 400
feed_f.loaded, feed_f.busy = True, False
a.views, a.stack, a.view = [feed_f], [], 0
a.resize(*SIZE)
a.draw()
kk = C.look()
assert feed_f.marker is not None, "full mode should set the marker"
# topic tags go in the feed row on both screens (the panel used to drop them)
pv = C.PREF["preview"]                        # setup() reloads the saved prefs: keep "full"
U.setup(320, 170); a.resize(320, 170)
assert "#test" in feed_f.rowof(feed_f.items[1])[1], feed_f.rowof(feed_f.items[1])
U.setup(*SIZE); a.resize(*SIZE)
C.PREF["preview"] = pv
t0 = feed_f.fscroll
a.key("down"); a.draw()
assert feed_f.fscroll > t0 and feed_f.sel == 0, "a press reads inside the tall post first"
# the row crossing the footer is cut at a whole line: nothing is half shown above it
hs_c, pos_c, _ = tiles._full_geom(feed_f)
top = feed_f.fscroll
i = 0
while i + 1 < len(pos_c) and pos_c[i + 1] <= top:
    i += 1
while i < len(feed_f.items) and pos_c[i] - top < C.BOT - C.TOP:
    i += 1
y = C.TOP + pos_c[i - 1] - top
first = y + 1 + C.LH                          # a list row's header is one line
band = a.img.crop((0, first + ((C.BOT - first) // C.LH) * C.LH, C.W, C.BOT))
cols = band.getcolors(1 << 20) or []
assert cols in ([], [(band.width * band.height, C.BG)]), "a half line above the footer"
hs, pos, total = tiles._full_geom(feed_f)
assert hs[0] > C.BOT - C.TOP, "the tall post is taller than one screen"
feed_f.fscroll = pos[0] + hs[0] - (C.BOT - C.TOP)   # its end is visible now
a.key("down")
assert feed_f.sel == 1, "the next press moves to the next post"
a.key("up")
assert feed_f.sel == 0
# a row taller than the strip paints over the cached header/footer: it must repaint them,
# or a frozen line stays in the bar (seen on the panel, scrolling back up then down)
a.key("down"); a.draw()                          # warm the cached bars
feed_f.fscroll = (C.BOT - C.TOP) // 2            # the tall post straddles both edges
a.draw()
got = a.img.copy()
a._psig.clear()                                  # a forced full repaint of the same state
a.draw()
assert got.tobytes() == a.img.tobytes(), "a bleeding row left a line in the cached bars"
# a full row must hold every line of its post at its own preview width: the avatar column
# wraps the text narrower than COLS, and the tail of a post was cut otherwise (both screens)
class _Av:
    def url(self, uid):
        return "http://pic/" + (uid or "")
    def get(self, uid, sz):
        return None

old_av = getattr(a, "av", None)
a.av = _Av()
hs_av, _, _ = tiles._full_geom(feed_f)
for it, h in zip(feed_f.items, hs_av):
    row = feed_f.rowof(it)
    pcols = tiles._row_cols(tiles._thumb_w(h, it), tiles._ax(feed_f, it, h))[1]
    need = len(tiles._preview(row[2], row[3], pcols, 10 ** 6))
    assert (h - 4) // C.LH - 1 >= need, (h, need, pcols)
a.av = old_av
# a tile cached at one row height is never replayed at another (the Feed Lines switch):
# two short posts, both painted as tiles in normal mode, then the same rows in Full post
C.PREF["preview"] = 2
old_av, a.av = a.av, None                       # no avatar indent: it differs per mode anyway
feed_g = C.List(a, "Feed", "/posts", a.post_row, a.open_post)
feed_g.items = [post(0), post(1)]
feed_g.items[0]["content"] = "short post zero"  # selected: it paints direct, never from a tile
feed_g.items[1]["content"] = "line " * 100      # taller in Full post than a normal row
feed_g.loaded, feed_g.busy = True, False
a.views, a.view = [feed_g], 0
a.draw()
C.PREF["preview"] = "full"                      # the same rows want their full height now
feed_g.rcache.clear(); getattr(feed_g, "_hc", {}).clear(); feed_g.fscroll = 0
a.draw()
got = a.img.copy()
feed_g._rc.clear()                              # a forced tile rebuild of the same state
a.draw()
assert got.tobytes() == a.img.tobytes(), "a tile cached at another row height was replayed"
C.PREF["preview"] = 2
a.av = old_av
a.views = [feed_f]
# a one-row page step moves the body image; it must equal a full repaint
feed = C.List(a, "Feed", "/posts", a.post_row, a.open_post)
feed.items = [post(n) for n in range(20)]
feed.items[2]["attachments"] = [{"type": "image", "src": "https://bunker.cyberspace.online/scroll.png"}]
feed.loaded, feed.busy = True, False
a.views, a.stack, a.view = [feed], [], 0
a.resize(*SIZE)
a.draw(); a.draw()
for i in range(8):
    a.key("down")
    a.draw()
    shifted = a.img.copy()
    feed._prevs.clear()
    a.draw()
    assert shifted.tobytes() == a.img.tobytes(), ("scroll-copy", i)
if HD:
    # the strip send must equal a full render of the same state
    class _Out:
        def __init__(self, w, h):
            self.w, self.h, self.stride = w, h, w * 4
            self.mm = bytearray(w * h * 4)
    if D.FAST is not None and getattr(D.FAST, "cz_shift_buf", None) is not None:
        scr = D.Screen(_Out(*SIZE))
        scr.show(a.draw(), a.solid, None, None, rain_ok=False)
        for i in range(6):
            feed.prefetch(); a.key("down"); a.draw()
            box = a.damage()
            dy = a.st.pop("shift", None)
            x0, y0 = getattr(a, "body_off", (0, 0))
            if dy is not None:
                assert scr.scroll(x0, y0, C.W, C.H, dy), "no buffer shift"
            else:
                assert False, "the strip path stopped shifting"
            scr.show(a.frame, a.solid, box, None, rain_ok=False)
            ref = a.frame.copy(); ref.paste(a.img, (x0, y0))
            ro = _Out(*SIZE); D.Screen(ro).show(ref, a.solid, None, None, rain_ok=False)
            assert bytes(scr.out.mm) == bytes(ro.mm), ("strip send", i)
    # the page counter lives in the header now (only the list has one)
    hh = U.S(U.HEAD)
    a.stack, a.view = [feed], 0
    a.toast = ("", 0)
    a.last = time.time(); feed.sel = 0; a.draw()
    im0 = a.frame.crop((0, 0, a.w, hh)).copy()
    feed.sel = 3
    a.last = time.time(); a.draw()
    assert a.frame.crop((0, 0, a.w, hh)).tobytes() != im0.tobytes(), "no page counter in the header"
    feed.sel = 0
    # the profile page draws text only: it must not inherit the body-filling list
    assert not getattr(C.User, "covers_body", True)
# `/` filters the visible list; Esc clears, then closes and restores the cursor
f4 = C.List(a, "Filter", "/x", lambda it: (it["name"], "", "", ""), lambda it: None)
f4.items, f4.loaded = [dict(name=n) for n in ("alpha", "beta", "gamma")], True
f4.sel = 2
a.views, a.stack, a.view = [f4], [], 0
a.key("slash")
assert isinstance(a.page(), M.FilterPage), type(a.page())
f4.items = f4.items                        # the page filters in place
a.key("a"); a.key("m")
assert [x["name"] for x in f4.items] == ["gamma"], f4.items
a.key("esc")
assert [x["name"] for x in f4.items] == ["alpha", "beta", "gamma"], f4.items
a.key("esc")
assert a.page() is f4 and f4.sel == 2, (a.page(), f4.sel)
# an unread post shows a dot until it is opened
e9 = post(99)
assert a.post_row(e9)[0].startswith("\u2022"), a.post_row(e9)
a.seen("p99")
assert not a.post_row(e9)[0].startswith("\u2022"), a.post_row(e9)
if HD:
    # S hides the HDMI side panel and gives the text column the room back
    old_w = C.W
    a.stack, a.view, a.toast = [feed], 0, ("", 0)
    a.key("s"); a.draw()
    assert not C.side_on() and C.W >= old_w, (C.side_on(), C.W, old_w)
    a.key("s")
    assert C.side_on()
    # Tab focuses the side bar: the five views switch as it scrolls, a page preloads
    a.stack, a.view = [], 0
    a.views = [feed] * 5
    a.pre.clear()
    C.set_menu(C.MENU_DEFAULT)
    a.key("tab")
    assert a.side_focus
    a.key("down")
    assert a.view == 1, a.view
    a.key("up")
    assert a.view == 0, a.view
    for _ in range(5):              # the 6th entry is Search: a page, not a view
        a.key("down")
    assert not a.stack, a.stack
    assert "search" in a.pre, a.pre
    assert a.page() is a.pre["search"]      # the hovered section is on screen before Enter
    a.key("up"); a.key("up")                # New Entry (4th): shown too, but keys stay in the menu
    assert isinstance(a.page(), C.Compose) and a.side_focus, type(a.page())
    a.key("x"); a.key("f")                  # the printed arrows still move the menu over a typing page
    assert isinstance(a.page(), C.Compose) and a.side_sel == 3, (type(a.page()), a.side_sel)
    a.key("down"); a.key("down")
    a.key("enter")                 # Enter switches to the preloaded page
    assert a.stack and isinstance(a.page(), M.Form) and a.page().title == "Search", type(a.page())
    assert not a.pre
    a.key("esc")
    a.key("tab")
    assert a.side_focus                 # Enter had left the side menu, so Tab focuses it again
    a.key("tab")
    assert not a.side_focus
    # Esc moves from the page into the side panel and arms the quit ask: a second Esc
    # within three seconds quits (tested at the root above), Tab goes back
    a.key("esc")
    assert a.side_focus and a.ask, "Esc should move into the side panel"
    a.key("tab")
    assert not a.side_focus
    a.ask = 0
    a.key("esc")
    assert a.side_focus and a.ask
    a.ask = 0                        # the window lapses: Esc comes back again
    a.key("esc")
    assert not a.side_focus
# HTML entities from the API are decoded; glyphs the font has no shape for are dropped
assert C.clean("a &gt; b &lt; c &amp; d") == "a > b < c & d", C.clean("a &gt; b &lt; c &amp; d")
assert C.clean("&#128512; ok") == " ok", repr(C.clean("&#128512; ok"))
assert C.clean("\U0001F600\U0001F600") == "", repr(C.clean("\U0001F600"))
# an audio attachment shows in the preview (it used to be a blank row); only https is fetched
assert "\u266a A - T" in C.summary({"content": "", "attachments": [
    {"type": "audio", "artist": "A", "title": "T", "src": "https://x/y.mp3"}]}), C.summary({"content": "", "attachments": []})
try:
    C.audio_get("http://example.com/a.mp3")
    assert False, "http audio was accepted"
except C.Err:
    pass
assert C.is_yt("https://youtu.be/x") and C.is_yt("https://www.youtube.com/watch?v=x")
assert not C.is_yt("https://example.com/x.mp3")
# a song's preview picture: its YouTube thumbnail (any link form), else its image attachment
assert C.yt_id("https://youtu.be/x1") == "x1"
assert C.yt_id("https://www.youtube.com/watch?v=x2&t=3") == "x2"
assert C.yt_id("https://youtube.com/shorts/x3") == "x3"
assert C.yt_id("https://example.com/x") == ""
assert C.yt_thumb("https://youtu.be/x1") == "https://i.ytimg.com/vi/x1/mqdefault.jpg"
assert C.song_thumb({"attachments": [{"type": "audio", "src": "https://youtu.be/x1"}]}) == C.yt_thumb("https://youtu.be/x1")
assert C.song_thumb({"content": "listen https://youtu.be/x1"}) == C.yt_thumb("https://youtu.be/x1")
assert C.song_thumb({"attachments": [{"type": "audio", "src": "https://x/y.mp3"}]}) == ""
assert C.song_thumb({"attachments": [{"type": "image", "src": "https://bunker.cyberspace.online/x.png"}]}) == ""
assert "i.ytimg.com" in C.PIC_HOSTS
assert C.is_song({"attachments": [{"type": "audio", "src": "https://x/y.mp3"}]})
assert C.is_song({"content": "https://youtu.be/x1"})
assert not C.is_song({"content": "plain words"})
# the song row uses a shade of the text colour, distinct from it in every theme
_keep = C.PREF["theme"]
for _name in C.THEMES:
    C.set_theme(_name)
    assert C.SONG != C.FG and C.SONG != C.BG and C.NOTE_FG != C.SONG, _name
C.set_theme(_keep)
# the player belongs to the app: M pauses, K/L seek, J stops, from any page
class _Proc:
    returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = -15


_old_pop = C.subprocess.Popen
C.subprocess.Popen = lambda cmd, **kw: _Proc()
try:
    a.audio = None
    assert a.audio_play("https://x/y.mp3", "file", "Song")
    assert a.audio and a.audio["player"] is not None
    a.key("m")
    assert a.audio["paused"], "M did not pause"
    a.key("l")
    assert a.audio["off"] >= 10, a.audio["off"]
    a.key("k")
    assert a.audio["off"] < 10, a.audio["off"]
    a.key("m")
    a.key("j")
    assert a.audio is None, "J did not stop it"
finally:
    C.subprocess.Popen = _old_pop
# a song's audio uses the resolver's answer when the prefetch already resolved that link
class _UR:
    def __init__(self, rep):
        self.rep = rep
    def urls(self, url):
        return self.rep
e7 = C.Entry(a, "p1", post(70))
e7.e["content"] = "song https://youtu.be/au1"
a.resolver = _UR({"v": "https://vv", "a": "https://aa"})
assert e7.audio_url("https://youtu.be/au1") == "https://aa"
a.resolver = _UR({"v": "https://vv", "a": ""})
assert e7.audio_url("https://youtu.be/au1") == "https://vv"       # no audio track
a.resolver = _UR(None)
assert e7.audio_url("https://youtu.be/au1") is None               # not resolved yet: yt-dlp
a.resolver = None
assert e7.audio_url("https://youtu.be/au1") is None
a.resolver = _UR({"v": "", "a": ""})
assert e7.audio_url("https://youtu.be/au1") is None
old_yt = C.yt_url
def _boom(url):
    raise AssertionError("yt-dlp must not run when the resolver has the urls")
C.yt_url = _boom
old_job, old_play = a.job, a.audio_play
played = []
a.job = lambda fn, done: done(fn(None), None)      # run the fetch on this thread
a.audio_play = lambda url, kind, name: played.append(url) or True
try:
    a.audio = None
    a.resolver = _UR({"v": "https://vv", "a": "https://aa"})
    e7.audio_toggle()
finally:
    C.yt_url = old_yt
    a.job, a.audio_play = old_job, old_play
    a.resolver = None
assert played == ["https://aa"], played           # the audio track, not the video url
a.audio = None
# V on a song plays it here (its picture is already shown); a plain link still opens video
a.audio = {"player": _Proc(), "paused": False, "off": 0, "name": "x"}
_old_stack, a.want_video = a.stack, None
_ev = C.Entry(a, "p3", dict(post(3), content="", attachments=[{"type": "audio", "src": "https://youtu.be/x1"}]))
_ev.replies, _ev.busy = [], False
a.stack = [_ev]
_ev.key("v")
assert a.want_video is None, "a song must not open the video player"
_ev.key("v")                                   # a second V always opens the video
if a.big_screen():
    assert isinstance(P(), M.Menu), P()        # both screens: it asks where
    pick("HDMI")
assert a.want_video and a.want_video[0] == "https://youtu.be/x1", a.want_video
a.want_video = None
_ev2 = C.Entry(a, "p3", dict(post(3), content="https://youtu.be/x1", attachments=[]))
_ev2.replies, _ev2.busy = [], False
a.stack = [_ev2]
_ev2.key("v")
if a.big_screen():
    assert isinstance(P(), M.Menu), P()
    pick("HDMI")
assert a.want_video and a.want_video[0] == "https://youtu.be/x1", a.want_video
a.stack, a.audio, a.want_video = _old_stack, None, None
# video: the Display choice picks the screen, else HDMI when it is there, else the panel
class _SC:
    big = object()
    panel = object()
assert U.video_screen(_SC()) == "hdmi"
assert U.video_screen(_SC(), "panel") == "panel"
assert U.video_screen(_SC(), "hdmi") == "hdmi"
_SC.big = None
assert U.video_screen(_SC(), "hdmi") == "panel"     # no HDMI: the panel, whatever was chosen
# a player that dies at once never takes the screen (nothing is left yielded)
class _VS:
    big = object()
    panel = None

    def __init__(self):
        self.got = []

    def suspend(self, n):
        self.got.append(("suspend", n))
        return True

    def reclaim_screen(self, n, now=None):
        self.got.append(("reclaim", n))
        return True


class _VP:
    stdout = type("O", (), {"read": lambda self: ""})()   # the resolve reads nothing: no video

    def __init__(self, *a, **k):
        pass

    def poll(self):
        return 0                    # already over: the socket wait stops

    def terminate(self):
        pass

    def kill(self):
        pass


_old_pop = C.subprocess.Popen
C.subprocess.Popen = _VP
try:
    for big in (object(), None):
        vs = _VS()
        vs.big = big
        U.play_video(vs, type("K", (), {"poll": lambda self, t=0: []})(), a, "https://youtu.be/x")
        assert vs.got == [], vs.got
finally:
    C.subprocess.Popen = _old_pop
# keys still reach the app (and the other screen redraws) while yt-dlp resolves the video
class _VR(_VP):
    n = 0

    def poll(self):
        _VR.n += 1
        return None if _VR.n < 4 else 0


class _KS:
    def __init__(self):
        self.q = [["down"], ["q_not_stop"], []]

    def poll(self, t=0):
        return self.q.pop(0) if self.q else []


class _IPCX:
    def __init__(self, path):
        self.cmds = []
    def connect(self, wait=15.0, alive=None, tick=None):
        return True
    def cmd(self, *args):
        self.cmds.append(args)
        return {"error": "success"}
    def cmd_wait(self, wait, *args, tick=None):
        if tick is not None:
            tick()
        return self.cmd(*args)
    def send(self, *args):
        self.cmds.append(args)
    def get(self, name, wait=None):
        return None
    def close(self):
        pass


seen, drawn = [], []
_old_key, _old_show, _old_pop = a.key, U.show, C.subprocess.Popen
_old_ipc0 = U.MpvIPC
a.key = lambda k, shift=False: (seen.append(k), True)[1]
U.show = lambda app, screens, scr: drawn.append(scr)
U.MpvIPC, C.subprocess.Popen = _IPCX, _VR
try:
    vs = _VS()
    vs.big, vs.panel = object(), object()
    U.play_video(vs, _KS(), a, "https://youtu.be/x")
finally:
    a.key, U.show, C.subprocess.Popen = _old_key, _old_show, _old_pop
    U.MpvIPC = _old_ipc0
assert seen == ["down", "q_not_stop"], seen
assert drawn.count(vs.panel) >= 3, drawn        # once on entry, once per key
# a V meanwhile is dropped, and a failing page cannot escape
_VR.n = 0
_ks = _KS()
_ks.q = [["v"], ["down"], []]
def _boom(k, shift=False):
    a.want_video = ("https://youtu.be/y", "t")
    if k == "down":
        raise RuntimeError("page")
    return True
a.key, U.show, C.subprocess.Popen, U.MpvIPC = _boom, lambda *x: None, _VR, _IPCX
try:
    U.play_video(vs, _ks, a, "https://youtu.be/x")
finally:
    a.key, U.show, C.subprocess.Popen = _old_key, _old_show, _old_pop
    U.MpvIPC = _old_ipc0
assert getattr(a, "want_video", None) is None
# keys still reach the app while the player starts: during the IPC wait and before the
# first frame (time-pos) the app keeps the free screen; playback keys wait until then
class _Scr:
    w, h = 320, 170
class _VS2(_VS):
    def primary(self):
        return self.panel
class _IPC:
    ticks = 0
    def __init__(self, path):
        self.cmds = []
        _IPC.last = self
    def connect(self, wait=15.0, alive=None, tick=None):
        for _ in range(self.ticks):
            if tick is not None and not tick():
                return False
        return True
    def get(self, name, wait=None):
        return {"video-params/w": 640, "cache-buffering-state": 100,
                "demuxer-cache-time": 2.0, "vo-configured": True}.get(name)     # time-pos: still starting
    def cmd(self, *args):
        self.cmds.append(args)
        return {"error": "success"}
    def cmd_wait(self, wait, *args, tick=None):
        if tick is not None:
            tick()
        return self.cmd(*args)
    def send(self, *args):
        self.cmds.append(args)
    def close(self):
        pass
class _VP2:
    def __init__(self, argv, **k):
        self.mpv, self.n = argv[0] == "mpv", 0
        self.stdout = type("O", (), {"read": lambda s: "http://v  "})()
    def poll(self):
        self.n += 1
        return (0 if self.n > 8 else None) if self.mpv else 0
    def terminate(self): pass
    def kill(self): pass
    def wait(self, t=None): return 0

seen = []
_old_key, _old_show, _old_st = a.key, U.show, U._video_status
_old_ipc, _old_pop = U.MpvIPC, C.subprocess.Popen
a.key = lambda k, shift=False: (seen.append(k), True)[1]
U.show = lambda *x: None
U._video_status = lambda *x: None
U.MpvIPC, C.subprocess.Popen = _IPC, _VP2
try:
    _IPC.ticks = 3                       # the socket wait polls keys too
    vs = _VS2(); vs.big, vs.panel = _Scr(), _Scr()
    ks = _KS(); ks.q = [["tab"], [], [], [], [], [], [], []]
    U.play_video(vs, ks, a, "https://youtu.be/x")
    assert seen == ["tab"], seen
    _IPC.ticks = 0
    seen[:] = []
    ks = _KS(); ks.q = [[], ["left"], [], [], []]      # the loading loop takes the first
    vs = _VS2(); vs.big, vs.panel = _Scr(), _Scr()
    U.play_video(vs, ks, a, "https://youtu.be/x")
    assert seen == ["left"], seen        # the app gets it, not mpv
    assert not [c for c in _IPC.last.cmds if c[0] == "seek"], _IPC.last.cmds
    assert ("suspend", "hdmi") in vs.got and ("reclaim", "hdmi") in vs.got, vs.got
finally:
    a.key, U.show, U._video_status = _old_key, _old_show, _old_st
    U.MpvIPC, C.subprocess.Popen = _old_ipc, _old_pop
# a kept video: J stops it; S and T stay with the page (save/side panel, top)
class _VProc:
    def poll(self): return None
    def terminate(self): pass
    def kill(self): pass
class _VIpc:
    def get(self, name, wait=None): return 7.5 if name == "time-pos" else None
    def close(self): pass
_old_video = getattr(a, "video", None)
a.video = {"proc": _VProc(), "ipc": _VIpc(), "name": "panel", "title": "Song",
           "url": "https://youtu.be/x"}
a.want_video = None
assert a.video_keys("s") is False           # S stays with the page
assert a.video_keys("t") is False           # T stays the page's top
assert a.video_keys("j") is True
assert a.want_video is None
a.video, a.want_video = _old_video, None
# a resolver hands the urls over: no yt-dlp process, and mpv gets the video and audio urls
class _Res:
    def __init__(self, rep):
        self.rep, self.asked = rep, []
    def ask(self, url, fmt):
        self.asked.append((url, fmt))
        return True
    def poll(self):
        return self.rep
argv_seen = []
class _VP3(_VP2):
    def __init__(self, argv, **k):
        argv_seen.append(argv)
        _VP2.__init__(self, argv, **k)
_IPC.ticks = 0
a.resolver = _Res({"v": "http://v", "a": "http://a"})
U.MpvIPC, C.subprocess.Popen = _IPC, _VP3
try:
    vs = _VS2(); vs.big, vs.panel = _Scr(), _Scr()
    ks = _KS(); ks.q = [[], [], []]
    U.play_video(vs, ks, a, "https://youtu.be/x")
finally:
    a.resolver = None
    U.MpvIPC, C.subprocess.Popen = _old_ipc, _old_pop
assert argv_seen and argv_seen[0][0] == "mpv", argv_seen       # no yt-dlp run
assert not any("yt-dlp" in x for x in argv_seen), argv_seen
assert ("loadfile", "http://v", "replace") in _IPC.last.cmds, _IPC.last.cmds
assert ("set_property", "audio-files", ["http://a"]) in _IPC.last.cmds, _IPC.last.cmds
# HDMI goes through the one persistent player: no spawn and no GL init per video
class _HDIpc(_IPCX):
    def get(self, name, wait=None):
        return {"path": "http://hv", "idle-active": False, "video-params/w": 854, "video-out-params/w": 854, "demuxer-cache-time": 5.0, "time-pos": 1.0,
                "pause": False, "eof-reached": True}.get(name)
_old_hd = (U._hd_start, U._hd_alive, U._hd_stop, dict(U.HD), U.show)
hd_calls, hd_ipc, hd_stops = [], _HDIpc("/hd"), []
_alive = [40]
U._hd_start = lambda screens, keys=None, app=None, other=None: (hd_calls.append(1), hd_ipc)[1]
U._hd_alive = lambda: (_alive.__setitem__(0, _alive[0] - 1) or _alive[0] > 0)
U._hd_stop = lambda screens=None: hd_stops.append(1)
U.show = lambda app, screens, scr: None
C.PREF["videoHd"] = "on"
U.HD.update(proc=object(), ipc=hd_ipc, at=time.time())   # the player is up before V
a.video = None
U.PF.update(url="https://youtu.be/hd", fmt=U.FMT_HD, rep={"v": "http://hv", "a": "http://ha"},
            at=time.time(), live=False, dwell="https://youtu.be/hd", since=0.0, chk=0.0)
old_ipc_hd = U.MpvIPC
try:
    hvs = _VS2(); hvs.big, hvs.panel = _Scr(), _Scr()
    U.play_video(hvs, _KS(), a, "https://youtu.be/hd")
finally:
    U.MpvIPC = old_ipc_hd
    U._hd_start, U._hd_alive, U._hd_stop, U.show = _old_hd[0], _old_hd[1], _old_hd[2], _old_hd[4]
    U.HD.update(_old_hd[3])
    C.PREF["videoHd"] = "off"
    a.video = None
assert hd_calls, "HDMI did not take the persistent player"
assert ("loadfile", "http://hv", "replace") in hd_ipc.cmds, hd_ipc.cmds
assert ("set_property", "audio-files", ["http://ha"]) in hd_ipc.cmds, hd_ipc.cmds
# a video preloaded under the page is not loaded again: V lifts the page and unpauses
_old_hd = (U._hd_start, U._hd_alive, U._hd_stop, dict(U.HD), U.show)
hd_ipc2, _alive[0] = _HDIpc("/hd"), 40
U._hd_start = lambda screens, keys=None, app=None, other=None: hd_ipc2
U._hd_alive = lambda: (_alive.__setitem__(0, _alive[0] - 1) or _alive[0] > 0)
U._hd_stop = lambda screens=None: hd_stops.append(1)
U.show = lambda app, screens, scr: None
C.PREF["videoHd"] = "on"
U.HD.update(proc=object(), ipc=hd_ipc2, at=time.time(), pre="https://youtu.be/hd", pre_v="http://hv")
U.PF.update(url="https://youtu.be/hd", fmt=U.FMT_HD, rep={"v": "http://hv", "a": "http://ha"},
            at=time.time(), live=False, dwell="https://youtu.be/hd", since=0.0, chk=0.0)
try:
    hvs = _VS2(); hvs.big, hvs.panel = _Scr(), _Scr()
    U.play_video(hvs, _KS(), a, "https://youtu.be/hd")
    pre_left = U.HD.get("pre")
finally:
    U._hd_start, U._hd_alive, U._hd_stop, U.show = _old_hd[0], _old_hd[1], _old_hd[2], _old_hd[4]
    U.HD.update(_old_hd[3])
    C.PREF["videoHd"] = "off"
    a.video = None
assert not any(c[0] == "loadfile" for c in hd_ipc2.cmds), hd_ipc2.cmds
assert ("set_property", "mute", False) in hd_ipc2.cmds, hd_ipc2.cmds
assert ("set_property", "pause", False) in hd_ipc2.cmds, hd_ipc2.cmds
assert pre_left is None
# and it goes away after a quiet spell: the GL context holds CMA
U.HD.update(proc=object(), ipc=object(), at=time.time() - U.HD_IDLE - 5)
_old_stop2, _old_alive2 = U._hd_stop, U._hd_alive
U._hd_alive = lambda: True
U._hd_stop = lambda screens=None: hd_stops.append("idle")
try:
    assert U._hd_idle(object(), time.time()) is True, U.HD
    U.HD["at"] = time.time()
    assert U._hd_idle(object(), time.time()) is False
finally:
    U._hd_stop, U._hd_alive = _old_stop2, _old_alive2
    U.HD.update(proc=None, ipc=None, at=0.0)
assert "idle" in hd_stops, hd_stops
U.PF.update(url=None, fmt=None, rep=None, at=0.0, live=False, dwell=None, since=0.0, chk=0.0)

# the video prefetch: the post on top resolves ahead, and V reuses the reply without asking
U.PF.update(url=None, fmt=None, rep=None, at=0.0, live=False, dwell=None, since=0.0, chk=0.0)
class _PRes:
    def __init__(self):
        self.asked, self.rep = [], None
        self.have = set()
        self.pending = False
    def ask(self, url, fmt):
        self.asked.append((url, fmt))
        self.pending = True
        return True
    def poll(self):
        rep, self.pending = self.rep, False
        return rep
    def cached(self, url, fmt):
        return url in self.have
    def busy(self):
        return self.pending
e = C.Entry(a, "p1", post(1))
e.e["content"] = "watch https://youtu.be/x1"
class _PA:
    def __init__(self, e):
        self.stack, self.e, self.resolver = [e], e, _PRes()
    def page(self):
        return self.e
pa = _PA(e)
sc = type("S", (), {"big": object(), "panel": object()})()
t = time.time()
U._prefetch_tick(pa, t, sc)
assert not pa.resolver.asked, pa.resolver.asked        # first sight only starts the dwell
U._prefetch_tick(pa, t + 1.1, sc)
assert len(pa.resolver.asked) == 1, pa.resolver.asked
purl, pfmt = pa.resolver.asked[0]
assert purl == "https://youtu.be/x1", pa.resolver.asked
U._prefetch_tick(pa, t + 1.2, sc)
assert len(pa.resolver.asked) == 1                     # already asked: nothing more
pa.resolver.rep = {"v": "http://pv", "a": ""}
U.WARM.update(proc=type("P", (), {"poll": lambda s: None})(), ipc=_IPC("/x"), file=None)
U._prefetch_tick(pa, t + 2.0, sc)                      # the reply is collected
assert U._prefetch_rep(purl, pfmt) == {"v": "http://pv", "a": ""}
assert U._prefetch_rep(purl, "other") is None and U._prefetch_rep("x", pfmt) is None
if pfmt == U.FMT_HD:                                    # a 720p resolve serves the panel too
    assert U._prefetch_rep(purl, U.FMT_PANEL) == {"v": "http://pv", "a": ""}
assert ("loadfile", "http://pv", "replace") in U.WARM["ipc"].cmds, U.WARM["ipc"].cmds
assert U.WARM["file"] == purl                          # the idle player buffers it too
U.WARM.update(proc=None, ipc=None, file=None)
# V with that prefetch ready: mpv is loaded from it and the resolver is never asked
U.PF.update(url=purl, fmt=pfmt, rep={"v": "http://pv2", "a": ""}, at=time.time(), live=False)
argv_seen[:] = []
r2 = _Res({"v": "http://never", "a": ""})
a.resolver = r2
U.MpvIPC, C.subprocess.Popen = _IPC, _VP3
try:
    vs = _VS2(); vs.big, vs.panel = _Scr(), _Scr()
    ks = _KS(); ks.q = [[], [], []]
    U.play_video(vs, ks, a, purl)
finally:
    a.resolver = None
    U.MpvIPC, C.subprocess.Popen = _old_ipc, _old_pop
assert not r2.asked, r2.asked
assert ("loadfile", "http://pv2", "replace") in _IPC.last.cmds, _IPC.last.cmds
U.PF.update(url=None, fmt=None, rep=None, at=0.0, live=False, dwell=None, since=0.0, chk=0.0)
# the warm player: started early, taken once, and gone from the pool afterwards
class _WP:
    def poll(self):
        return None
class _K0:
    def poll(self, t=0):
        return []
w = _WP()
U.WARM["proc"] = w
_old_ipc2 = U.MpvIPC
U.MpvIPC = _IPCX
try:
    got = U._warm_take(_K0(), a, None, None)
finally:
    U.MpvIPC = _old_ipc2
assert got is not None and got[0] is w, got
assert U.WARM["proc"] is None

# the list path: the highlighted row (not only an opened post) is what resolves ahead
class _PL:
    def __init__(self, items, sel=0):
        self.items, self.sel = items, sel
class _PLA:
    def __init__(self, p):
        self.p, self.resolver = p, _PRes()
    def page(self):
        return self.p
rows = [post(7), post(8), post(9)]
rows[1]["content"] = "listen https://youtu.be/row1"
U.PF.update(url=None, fmt=None, rep=None, at=0.0, live=False, dwell=None, since=0.0,
            chk=0.0, load_at=0.0)
pl = _PLA(_PL(rows, 1))
t = time.time()
U._prefetch_tick(pl, t, sc)                    # first sight only starts the dwell
assert not pl.resolver.asked, pl.resolver.asked
U._prefetch_tick(pl, t + 0.1, sc)
assert not pl.resolver.asked, pl.resolver.asked  # 0.2 s of dwell is not over yet
U._prefetch_tick(pl, t + 0.3, sc)
assert pl.resolver.asked == [("https://youtu.be/row1", U._prefetch_fmt(sc))], pl.resolver.asked
assert not U._prefetch_rep("https://youtu.be/row1", U._prefetch_fmt(sc))  # not answered yet
U.PF.update(url=None, fmt=None, rep=None, at=0.0, live=False, dwell=None, since=0.0, chk=0.0)
# a bookmark row wraps the post; a Watching row is only a postId the page has fetched
assert U._item_yt({"post": {"content": "watch https://youtu.be/w1"}}) == "https://youtu.be/w1"
assert U._item_yt({"postId": "w1"}) is None
watch = _PLA(_PL([{"postId": "w1", "createdAt": "2026-12-01T10:00:00Z"}]))
watch.p.post_of = lambda w: dict(post(11), content="listen https://youtu.be/watchrow")
t = time.time()
U._prefetch_tick(watch, t, sc)
U._prefetch_tick(watch, t + 0.3, sc)
assert watch.resolver.asked == [("https://youtu.be/watchrow", U._prefetch_fmt(sc))], \
    watch.resolver.asked
U.PF.update(url=None, fmt=None, rep=None, at=0.0, live=False, dwell=None, since=0.0, chk=0.0)

# the rows below the highlighted one resolve too: one at a time, after the highlight
U.ROWS.update(page=None, sel=None, since=0.0, next=0.0, url=None, fail={})
near = [post(21), post(22), post(23), post(24)]
near_urls = ["https://youtu.be/r1", "https://youtu.be/r2", "https://youtu.be/r3"]
for k, u in enumerate(near_urls):
    near[k]["content"] = "listen " + u
pfmt = U._prefetch_fmt(sc)
U.PF.update(url=near_urls[0], fmt=pfmt, rep={"v": "http://r1", "a": ""}, at=time.time(),
            live=False, dwell=near_urls[0], since=0.0, chk=0.0, load_at=0.0)
nr = _PLA(_PL(near, 0))
t = time.time()
U._prefetch_tick(nr, t, sc)                       # a new row: nothing yet
assert not nr.resolver.asked, nr.resolver.asked
U._prefetch_tick(nr, t + 0.4, sc)                  # the list is not still yet
assert not nr.resolver.asked, nr.resolver.asked
U._prefetch_tick(nr, t + 1.1, sc)
assert nr.resolver.asked == [(near_urls[1], pfmt)], nr.resolver.asked
U._prefetch_tick(nr, t + 1.2, sc)                  # one request at a time
assert len(nr.resolver.asked) == 1, nr.resolver.asked
nr.resolver.rep = {"v": "http://r2", "a": ""}      # the reply lands in the resolver cache
nr.resolver.have.add(near_urls[1])
U._prefetch_tick(nr, t + 1.3, sc)
assert len(nr.resolver.asked) == 1, nr.resolver.asked
U._prefetch_tick(nr, t + 3.0, sc)                  # the next row, not the same one again
assert nr.resolver.asked == [(near_urls[1], pfmt), (near_urls[2], pfmt)], nr.resolver.asked
nr.resolver.rep = {"err": "boom"}                  # that one fails
nr.resolver.pending = True
U._prefetch_tick(nr, t + 3.2, sc)
assert U.ROWS["fail"].get(near_urls[2], 0.0) > t, U.ROWS["fail"]
U._prefetch_tick(nr, t + 5.0, sc)                  # a failed row is not asked again at once
assert len(nr.resolver.asked) == 2, nr.resolver.asked
U.PF.update(url=None, fmt=None, rep=None, at=0.0, live=False, dwell=None, since=0.0, chk=0.0)
U.ROWS.update(page=None, sel=None, since=0.0, next=0.0, url=None, fail={})

# a reply notification opens by metadata.replyId (targetId is the post)
calls = []
old_open = a.open_reply
a.open_reply = lambda rid: calls.append(rid)
a.open_note({"type": "reply", "read": True, "targetType": "reply", "targetId": "POST1",
             "metadata": {"replyId": "REPLY1"}})
a.open_reply = old_open
assert calls == ["REPLY1"], calls
e = M.SideMenu(a)                          # left/right reorders and saves
e.key("down"); e.key("left")
assert C.menu_keys()[:2] == ["topics", "feed"], C.menu_keys()
C.set_menu(C.MENU_DEFAULT)
assert C.menu_keys() == C.MENU_DEFAULT
C.set_menu(C.MENU_DEFAULT)
# the picture store: put/get, a corrupt file, the cap, clear and a late put
import cache as K
ps = K.PicStore(os.path.join(T, "pics2"), cap=20000)
im1 = C.Image.new("RGB", (10, 10), (1, 2, 3))
k1 = ps.key("https://x/1.png", 100)
ps.put(k1, im1)
got = ps.get(k1)
assert got is not None and got.size == (10, 10) and got.getpixel((0, 0)) == (1, 2, 3)
bad = ps._file(ps.key("https://x/bad.png", 100))
open(bad, "wb").write(b"not a png")
assert ps.get(ps.key("https://x/bad.png", 100)) is None and not os.path.exists(bad)
for i in range(6):                          # random pixels do not compress: the cap is real
    k = ps.key(f"https://x/{i}.png", 100)
    ps.put(k, C.Image.frombytes("RGB", (64, 64), os.urandom(64 * 64 * 3)))
    os.utime(ps._file(k), (1000 + i, 1000 + i))
assert ps.size() > ps.cap
ps.prune()
assert ps.size() <= ps.cap
assert ps.get(ps.key("https://x/5.png", 100)) is not None      # the newest stays
assert ps.get(ps.key("https://x/0.png", 100)) is None          # the oldest went
tmp = os.path.join(ps.dir, "old.png.tmp")   # a crashed put is cleaned
open(tmp, "wb").write(b"x")
old = time.time() - 3600
os.utime(tmp, (old, old))
ps.prune()
assert not os.path.exists(tmp)
g = ps.gen                                  # a fetch that started before Clear cannot put it back
ps.clear()
assert ps.size() == 0
ps.put(ps.key("https://x/late.png", 100), im1, gen=g)
assert ps.get(ps.key("https://x/late.png", 100)) is None
# the viewer reaches every picture, loads on demand, and the page survives LRU eviction
import viewer as VW
urls = [f"https://bunker.cyberspace.online/v{n}.png" for n in range(8)]
e8 = C.Entry(a, "p8", dict(post(8), content="\n".join(f"![p{n}]({u})" for n, u in enumerate(urls))))
e8.replies, e8.busy = [], False
a.stack = [e8]
for u in urls[:4]:
    e8.want_pic(u)
settle()
v = VW.open_viewer(a, urls, get=e8.pic, want=e8.want_pic)
assert len(v.srcs) == 8 and v.title.endswith("/8"), v.title
for _ in range(4):
    v.key("right")
a.draw(); settle()
assert cnt(urls[4]) == 1 and e8.pic(urls[5]) is not None, PICS["calls"]
for u in urls:                              # ~1.4 MB each: the 8 MB cap must evict
    e8.put_pic(u, C.Image.new("RGB", (800, 600), (1, 2, 3)))
assert e8.ibytes <= 8 << 20 and len(e8.imgs) < 8, (e8.ibytes, len(e8.imgs))
shown = v.pic()
assert shown is not None
for u in urls:                              # new urls push the shown one out of the LRU
    e8.put_pic(u + "?2", C.Image.new("RGB", (800, 600), (9, 9, 9)))
assert v.pic() is shown, "the shown picture did not survive eviction"
a.stack = []
# a song post's entry shows its own picture (the YouTube thumbnail), full height
e9 = C.Entry(a, "p3", dict(post(3), content="",
                           attachments=[{"type": "audio", "src": "https://youtu.be/x1"}]))
e9.replies, e9.busy = [], False
a.stack = [e9]
a.draw(); settle()
yt = C.yt_thumb("https://youtu.be/x1")
assert yt in [u for _, u in e9.pic_at], e9.pic_at
assert cnt(yt) >= 1, PICS["calls"]
a.stack = []
# a long thread: every page loads, and the scroll reaches the true bottom
e2 = C.Entry(a, "p2", post(2))
a.stack = [e2]
settle()
pages = 0
while e2.cursor and pages < 10:
    e2.load(True)
    settle()
    pages += 1
assert len(e2.replies) == 40, len(e2.replies)
for _ in range(400):
    old = e2.mark
    e2.key("down")
    assert 0 <= e2.mark - old <= 1, ("the highlight skipped a reply", old, e2.mark)
kk = C.look()
assert e2.ys[kk] == max(0, e2.total - e2._page()), (e2.ys[kk], e2.total, e2._page(), e2.scroll)
assert e2.mark == len(e2.starts) - 1, (e2.mark, len(e2.starts))   # the highlight reaches the last reply
for _ in range(50):
    old = e2.mark
    e2.key("up")
    assert -1 <= e2.mark - old <= 0, ("the highlight skipped a reply going up", old, e2.mark)
a.stack = []
# a rate-limited page (429) falls back to the cached answer instead of stopping the feed
cd = os.path.join(T, "c429")
oc = K.Cache(cd, ttl=600)


class Api429:
    calls = 0

    def call(self, *a, **k):
        Api429.calls += 1
        raise C.Err("Too many requests: wait a minute", 429)


o = K.Offline(Api429(), oc)
key429 = oc.key("GET", "/posts", {"limit": 20}, None)
oc.put(key429, {"data": [1], "cursor": "x"})
got = o.call("GET", "/posts", limit=20)
assert got.get("_offline") and got.get("data") == [1], got
assert Api429.calls == 1, Api429.calls
n = Api429.calls
assert o.call("GET", "/posts", limit=20).get("data") == [1], "the cached page reads during the hold"
assert Api429.calls == n, "a request was made during the rate-limit hold"
try:
    o.call("GET", "/uncached")
    assert False, "an uncached 429 was swallowed"
except C.Err as ex:
    assert ex.status == 429, ex.status
assert Api429.calls == n, "the hold still made a request"
o.until = 0                             # the minute is over: it asks again
try:
    o.call("GET", "/uncached")
    assert False
except C.Err:
    pass
assert Api429.calls == n + 1, Api429.calls
# a page already on disk costs no request (what the intro warm is for while scrolling)
cpg = a.cache = K.Cache(os.path.join(T, "cpages"))
feed2 = C.List(a, "Feed", "/posts", a.post_row, a.open_post)
a.views, a.stack, a.view = [feed2], [], 0
cpg.put(cpg.key("GET", "/posts", {"limit": 20, "cursor": "dz"}, None),
        {"data": [post(77)], "cursor": "dy"})
feed2.cursor = "dz"
nposts = len([l for l in log if l[1] == "/v1/posts"])
feed2.load(True)
assert len([l for l in log if l[1] == "/v1/posts"]) == nposts, "a cached page went to the network"
assert any(x.get("postId") == "p77" for x in feed2.items), feed2.items
a.cache = None
# logging out must also drop the legacy copy, or adopt() logs the user back in
C.json.dump({"idToken": "stale", "refreshToken": "r"}, open(C.OLD_CONF, "w"))
assert C.Api().tok == "stale"
C.Api().logout()
assert not os.path.exists(C.CONF) and not os.path.exists(C.OLD_CONF)
assert C.Api().tok is None
print("ok", "hd" if HD else "panel", len(log))

