"""The Help page: the app's shortcuts in two groups, Reading and Writing, as one list that
scrolls by whole lines between cs.TOP and cs.BOT, so nothing lands under the footer. The
Arrows row shows the keys the way Display > Arrow keys has them (cs.keys_now()); the rest
follows README's Controls. draw(d) gets the cs.FastDraw the app hands every page, so it
renders the same on the 320x170 panel and the 1280x720 HDMI screen. Esc never reaches
key(): cs.App.key pops the stack for it first. Open it with open_help(app)."""
import cs

ARROWS = (("up", "\u2191"), ("down", "\u2193"), ("left", "\u2190"), ("right", "\u2192"))
COL = 11                             # the key column: "Home/End" (8) + two spaces


def arrow_keys():
    """'F X Z C' as glyphs with their keys: ↑F ↓X ←Z →C; '-' is a direction with no key."""
    m = cs.keys_now()
    out = []
    for a, glyph in ARROWS:
        k = m.get(a) or "-"
        out.append(glyph + (k.upper() if len(k) == 1 else k.title()))
    return " ".join(out)


def shortcut_rows():
    """(key, what it does, is a heading) for every shortcut the app has."""
    rows = [("Reading", "", True),
            ("Arrow Keys", "Move, scroll  " + arrow_keys(), False),
            ("1-4", "Text size", False),
            ("5", "Side panel (HDMI)", False),
            ("6 / 7", "Volume down / up", False),
            ("Alt+Tab", "Switch apps (two-app)", False),
            ("Alt+Delete", "Swap screens (two-app)", False),
            ("Tab", "Next view (Shift+Tab back); leaves a post", False),
            ("Enter", "Open", False),
            ("Esc", "Back (twice quits at top); a video keeps playing", False),
            ("N", "Write a post", False),
            ("R", "Refresh", False),
            ("P", "Profile", False),
            ("M", "Menu", False),
            ("S", "Side panel; in an entry: save", False),
            ("/", "Filter this list", False),
            ("Home / End", "Top / bottom  (T: back to the Feed)", False),
            ("I", "Picture viewer", False),
            ("V", "Play the entry's video or song", False),
            ("J / M", "Stop / pause (audio; video while up)", False),
            ("K / L", "Rewind / forward (audio, video)", False),
            ("Sym+R/T", "Text size / zoom", False),
            ("Fn+1-4", "Text size", False),
            ("Del", "Remove in Saved", False),
            ("H / E", "Show / hide hidden text", False),
            ("W", "Watch the thread", False),
            ("Writing", "", True),
            ("Enter", "New line", False),
            ("Tab", "Send", False),
            ("Esc", "Cancel", False)]
    return rows


class Help:
    """Every shortcut on one scrollable page: Up/Down move it a line at a time."""
    title = "Help"

    def __init__(self, app):
        self.app, self.rows, self.stamp = app, None, None
        self.y, self.ys, self.view_y = 0, {}, 0        # one scroll position per screen

    def build(self):
        """The rows for this screen and these arrow keys: rebuilt when either changes."""
        stamp = (cs.look(), tuple(cs.keys_now().items()))
        if self.stamp != stamp:
            self.stamp, self.rows = stamp, shortcut_rows()
        return self.rows

    def draw(self, d):
        rows = self.build()
        n = max(1, (cs.BOT - cs.TOP - 1) // cs.LH)      # whole lines that fit between the bars
        key = cs.look()
        y = max(0, min(self.ys.get(key, self.y), len(rows) - n))
        self.ys[key] = self.y = y
        self.view_y = y
        for k, (a, b, head) in enumerate(rows[y:y + n]):
            t = cs.TOP + 1 + k * cs.LH
            if head:
                d.text((5, t), a[:cs.COLS], font=cs.FB, fill=cs.CODE)
                d.line((0, t + cs.LH - 2, cs.W - 1, t + cs.LH - 2), fill=cs.LINE)
            else:
                kcol = a.ljust(COL)
                d.text((5, t), kcol[:cs.COLS], font=cs.F, fill=cs.FG)
                d.text((5 + d.textlength(kcol, font=cs.F), t), b[:max(0, cs.COLS - COL)],
                       font=cs.F, fill=cs.DIM)

    def hint(self):
        return "Up/Down scroll  Esc back"

    def jump(self, k):
        kk = cs.look()
        self.y = self.ys[kk] = 0 if k == "home" else max(0, len(self.build()) - 1)
        return True

    def key(self, k):
        step = {"up": -1, "down": 1}.get(k)
        if step is None:
            return False                      # Esc is popped by cs.App.key, never sent here
        kk = cs.look()
        self.y = self.ys[kk] = max(0, self.ys.get(kk, self.y) + step)
        return True


def open_help(app):
    """Shows the Help page: pushes it on the app's stack and returns it."""
    pg = Help(app)
    app.push(pg)
    return pg


# ---- integration: nothing here is wired up yet; these are the two edits that turn it on.
#
# 1. The ? key, in ui.App.key: add this just before the final `return super().key(k, shift)`
#    (p = self.page() is already set a few lines above). Shift+/ arrives from the kernel as
#    k="slash" with shift=True; some keymaps send k="question" straight off, so accept both.
#    While a page is typing, Shift+/ must keep typing "?" (cs.SHIFT maps "slash" to "?"),
#    and the Arrow-keys page captures whatever is pressed, so both are skipped:
#
#        if k == "question" or (k == "slash" and shift):
#            if not getattr(p, "typing", False) and not getattr(p, "rawkeys", False):
#                from help import open_help       # the cs.py idiom: import where it is used
#                open_help(self)
#                return True
#
# 2. The menu, in more.display_menu: put `from help import open_help` at the top of more.py
#    (help.py imports only cs, so more and help can never import each other in a cycle) and
#    add one item to the Menu(app, "Display", [...]) list, e.g. right after "Arrow Keys":
#
#        ("Help", lambda: open_help(app)),
#
# Esc needs no line here: cs.App.key pops the stack for "esc" before any page sees it.
