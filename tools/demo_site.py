"""An invented cyberspace.online for screenshots and demos: made-up users, posts, chat and
pictures, served in place of the API. install() switches the app over to it: no account,
no network."""
import colorsys
import threading
import time

from PIL import Image, ImageDraw

NOW = int(time.time() * 1000)            # demo clock (ms)


def iso(mins):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW / 1000 - mins * 60))


# ---- the demo site ------------------------------------------------------------------
POSTS = [
    ("vela", "Restored a 1987 terminal this weekend",
     "The amber tube was dim, the flyback whined, and one key "
     "only worked when it felt like it. Two evenings later:\n\n- recapped the power board\n"
     "- new foam for every key\n- cleaned the tube with a soft cloth\n\n"
     "![terminal](https://demo/terminal.png)\n\n"
     "It now runs a serial login to a Pi in the cupboard. The font is still the nicest "
     "thing I own.\n\n```\nstty -F /dev/ttyUSB0 9600 cs8 -parenb\n```\n\n"
     "> If it has a phosphor, it deserves a second life.", ["retro", "hardware"], 14),
    ("lowpass", None, "Night walk recording: rain on a tin roof, a far train, one owl. "
     "Forty minutes, no edits. Good for writing to.", ["sound", "ambient"], 6),
    ("kestrel", "Small web, slow web",
     "A page that loads in a blink, has no pop ups and says what it means. That is the whole "
     "manifesto. Who else is building one?", ["web"], 23),
    ("rasterbyte", None, "Pixel sunset, 64 colours, drawn on the train home.", ["art", "pixel"], 9),
    ("moth", "Reading list for the long nights",
     "Three books on the stand: one on radio, one on gardens, one on old maps. "
     "Swap me one?", ["books"], 4),
    ("quill", None, "Wrote 500 words before the kettle boiled. The trick is not reading "
     "them back until tomorrow.", ["writing"], 3),
    ("delta9", "Mesh network on the allotment",
     "Three nodes, solar, a weather sensor and a camera on the bean poles. Range is better "
     "than I thought.", ["radio", "diy"], 11),
    ("orbit", None, "Clear sky tonight: Jupiter and four moons in a 70 mm scope.",
     ["space"], 8),
    ("vela", None, "Anyone know a good source for 5 mm keycap stems?", ["hardware"], 2),
    ("kestrel", None, "The forum is quiet in the mornings. I like it that way.", [], 5),
    ("lowpass", "Tape loop experiment",
     "A two-second loop on an old cassette deck, slowed down. It sounds like a choir "
     "under water.", ["sound"], 7),
    ("rasterbyte", None, "New palette: twelve greens and one red.", ["pixel"], 1),
]
USERS = sorted({p[0] for p in POSTS} | {"juniper", "fennec", "sol"})
REPLIES = [
    ("orbit", "That amber looks lovely. What was wrong with the key?", None),
    ("vela", "A cracked solder joint under the switch. Easy once found.", "r0"),
    ("quill", "The quote at the end is going on my wall.", None),
    ("kestrel", "Serial login to a Pi is the best kind of overkill.", None),
]


def post(n):
    u, title, body, topics, nrep = POSTS[n % len(POSTS)]
    d = dict(postId=f"p{n}", authorId=f"id-{u}", authorUsername=u, content=body, topics=topics,
             repliesCount=nrep, createdAt=iso(7 + n * 37))
    if title:
        d["title"] = title
    pic = {0: "https://demo/terminal.png", 3: "https://demo/sunset.png"}.get(n % len(POSTS))
    if pic:
        d["attachments"] = [{"type": "image", "src": pic}]
    return d


def raw(self, m, p, body, auth):
    b = p.split("?")[0]
    if b == "/v1/auth/login":
        return {"data": {"idToken": "a", "refreshToken": "r"}}
    if b == "/v1/auth/refresh":
        return {"data": {"idToken": "b"}}
    if b == "/v1/posts" and m == "GET":
        return {"data": [post(n) for n in range(len(POSTS))], "cursor": None}
    if b.endswith("/replies") and m == "GET":
        return {"data": [dict(replyId=f"r{k}", authorId=f"id-{u}", authorUsername=u, content=t,
                              createdAt=iso(5 + k * 9), parentReplyId=par)
                         for k, (u, t, par) in enumerate(REPLIES)], "cursor": None}
    if b.startswith("/v1/posts/"):
        return {"data": post(int(b.split("/")[3][1:] or 0))}
    if b == "/v1/topics":
        return {"data": [{"slug": s, "postCount": c} for s, c in
                         (("retro", 214), ("sound", 180), ("pixel", 132), ("radio", 97), ("web", 88),
                          ("writing", 75), ("books", 61), ("space", 44), ("diy", 39), ("ambient", 22))]}
    if b == "/v1/notifications":
        kinds = (("reply", "orbit", "That amber looks lovely."), ("bookmark", "quill", ""),
                 ("new_follower", "fennec", ""), ("post_mention", "kestrel", ""),
                 ("dm_message", "juniper", ""), ("new_post_following", "lowpass", ""))
        return {"data": [dict(id=f"n{k}", type=t, actorUsername=u, targetId="p0", targetType="post",
                              read=k > 2, createdAt=iso(3 + k * 41), metadata={"replyContent": c})
                         for k, (t, u, c) in enumerate(kinds)]}
    if b == "/v1/notifications/unread-count":
        return {"data": {"count": 3}}
    if b == "/v1/bookmarks" and m == "GET":
        return {"data": [dict(id=f"b{n}", type="post", postId=f"p{n}") for n in (0, 3, 6)], "cursor": None}
    X = {"/v1/circ": [dict(id="lobby", slug="lobby", name="Lobby", onlineCount=7, lastMessageAt=NOW),
                      dict(id="synth", slug="synth", name="Synth corner", onlineCount=3, lastMessageAt=NOW - 600000),
                      dict(id="night", slug="night", name="Night owls", onlineCount=2, lastMessageAt=NOW - 3600000)],
         "/v1/circ/lobby/users": [dict(username=u, lastSeen=NOW, lastActivity=NOW) for u in ("vela", "orbit", "quill")],
         "/v1/circ/lobby": [dict(id=f"m{k}", username=u, content=t, timestamp=NOW - (8 - k) * 60000)
                            for k, (u, t) in enumerate((
                                ("orbit", "evening all"), ("vela", "hey! the terminal lives"),
                                ("quill", "photos or it didn't happen"), ("vela", "posted them in the feed"),
                                ("orbit", "that amber glow, wow"), ("lowpass", "what font is that?"),
                                ("vela", "the built-in one, 1987 vintage"), ("quill", "love it")))],
         "/v1/cmail": [dict(conversationId="c1", otherUser={"username": "juniper"},
                            lastMessage={"content": "see you in the lobby later?"}, unreadCount=1, lastMessageAt=NOW),
                       dict(conversationId="c2", otherUser={"username": "delta9"},
                            lastMessage={"content": "node three is up"}, unreadCount=0, lastMessageAt=NOW - 7200000)],
         "/v1/cmail/c1": None,
         "/v1/guilds": [dict(id="g1", slug="tinkerers", name="Tinkerers", bio="Soldering irons welcome", memberCount=41),
                        dict(id="g2", slug="night-radio", name="Night Radio", bio="Static and stars", memberCount=17)],
         "/v1/users/me/guilds": [dict(slug="tinkerers", name="Tinkerers", role="member")],
         "/v1/notes": [dict(noteId="n1", content="Order new key foam", topics=["todo"])],
         "/v1/watches": [dict(id="w1", postId="p0", createdAt=iso(60))],
         "/v1/follows": [dict(id=f"f{k}", followedId=f"id-{u}", followedUsername=u, followerUsername="me")
                         for k, u in enumerate(("vela", "kestrel", "lowpass", "orbit"))],
         "/v1/search": [post(0)],
         "/v1/programs": [dict(id="pr", name="Moon phase", ownerUsername="orbit",
                               description="Tonight's moon in ASCII", publishedAt=NOW)]}
    q = b.split("/")
    if m == "POST" and len(q) == 4 and q[2] in ("circ", "cmail") and isinstance(body, dict):
        echo(q[3], str(body.get("content") or ""))
        return {"data": {}}
    if m == "GET" and b == "/v1/cmail/c1":
        return {"data": {"messages": [dict(id="d1", senderUsername="juniper", content="see you in the lobby later?",
                                           timestamp=NOW)]}}
    if m == "GET" and b in X:
        return {"data": X[b], "cursor": None}
    if b == "/v1/settings" and m == "GET":
        return {"data": {"notifications": {"reply": True}, "followedTopics": ["retro"], "mutedTopics": []}}
    if b.startswith("/v1/users/"):
        return {"data": {"username": "me", "userId": "id-me", "bio": "Reading on a pocket computer."}}
    return {"data": {}}


# ---- invented pictures --------------------------------------------------------------
def art(u, w, h):
    w, h = max(40, w or 320), max(30, h or 180)
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    if "sunset" in u:
        for y in range(h):
            t = y / h
            r, g, bl = colorsys.hsv_to_rgb(0.95 - 0.12 * t, 0.7, 0.35 + 0.6 * t)
            d.line((0, y, w, y), fill=(int(r * 255), int(g * 255), int(bl * 255)))
        d.ellipse((w * .35, h * .35, w * .65, h * .35 + w * .3), fill=(255, 210, 90))
        for k in range(12):
            y = int(h * .65 + (k * k) * h * .004)
            d.line((0, y, w, y), fill=(80, 20, 90))
        for k in range(-10, 11):
            d.line((w / 2 + k * w * .02, h * .65, w / 2 + k * w * .2, h), fill=(80, 20, 90))
        d.rectangle((0, int(h * .62), w, int(h * .65)), fill=(30, 10, 40))
    elif "terminal" in u:
        d.rectangle((0, 0, w, h), fill=(28, 26, 24))
        d.rounded_rectangle((w * .12, h * .08, w * .88, h * .8), radius=int(h * .06), fill=(60, 56, 50))
        d.rounded_rectangle((w * .18, h * .14, w * .82, h * .72), radius=int(h * .05), fill=(20, 12, 4))
        for k in range(7):
            y = h * .2 + k * h * .07
            d.rectangle((w * .23, y, w * (.3 + .07 * ((k * 5) % 7)), y + h * .03), fill=(255, 176, 0))
        d.rectangle((w * .06, h * .84, w * .94, h * .96), fill=(70, 66, 60))
    else:                                   # an avatar: a soft disc in a colour from the name
        hue = (sum(map(ord, u)) % 360) / 360
        r, g, bl = colorsys.hsv_to_rgb(hue, .55, .85)
        d.rectangle((0, 0, w, h), fill=(int(r * 90), int(g * 90), int(bl * 90)))
        d.ellipse((w * .3, h * .18, w * .7, h * .58), fill=(int(r * 255), int(g * 255), int(bl * 255)))
        d.ellipse((w * .15, h * .62, w * .85, h * 1.3), fill=(int(r * 255), int(g * 255), int(bl * 255)))
    return im


def picture(s, u, pw=0, ph=0):
    return art(u, pw or 320, ph or 180)


LIVE = {}                                   # stream path -> the open Quiet stream
SAID = [0]


class Quiet:
    """The realtime stream: no network; it only carries what the demo user sends."""
    def __init__(self, app, path, ev):
        self.app, self.path, self.ev = app, path, ev
        LIVE[path] = self

    def stop(self):
        if LIVE.get(self.path) is self:
            del LIVE[self.path]

    def post(self, ev, data):
        def fn(r, err):
            if LIVE.get(self.path) is self:
                self.ev(ev, data)
        self.app.done.put((fn, None, None, 0))


def echo(rid, text):
    """A message sent to a room shows up in it, and someone answers."""
    s = LIVE.get("chat_messages/" + rid) or LIVE.get("dm_messages/" + rid)
    if not s:
        return
    t = max(NOW + 60000, int(time.time() * 1000))
    SAID[0] += 1
    k = SAID[0]
    s.post("put", {"path": f"/me{k}", "data": dict(username="me", content=text, timestamp=t)})
    said = "hi! welcome to the lobby" if s.path == "chat_messages/lobby" else "hi! good to hear from you"
    tm = threading.Timer(2.2, s.post, ("put", {"path": f"/re{k}", "data": dict(
        username="vela", content=said, timestamp=t + 2200)}))
    tm.daemon = True                        # a pending answer does not hold the exit
    tm.start()


def install(C, M):
    """Serve the demo site instead of cyberspace.online."""
    C.Api.raw = raw
    C.Api.picture = picture
    M.Stream = Quiet
    import avatar as AV
    AV.fetch_json = lambda url, tok, timeout=15: (
        {"id-" + u: True for u in USERS} if "/pfp_users.json" in str(url) else
        {"fields": {"profilePictureUrl": {"stringValue": "https://demo/pfp-" + url.rstrip("/").split("/")[-1] + ".png"}}})
