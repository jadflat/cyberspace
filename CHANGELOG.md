# Changelog

## 0.8.11

- Shortly after the app starts, when the video player takes over the HDMI screen, the app's
  page goes back on before the player's warm-up clip, so the black gap is shorter.

## 0.8.9

Fixes from a full code review:

- Display > Video Screen and Keep Video Playing open again, and their choices are kept.
- Without sound, the short intro shows the whole name.
- Plain video files and streams play directly, without a yt-dlp lookup.
- Saving a linked file stops at the size limit instead of reading it all into memory, and
  only web links are fetched.
- Key 0 no longer changes the HDMI text size; an empty picture viewer and a damaged avatar
  cache no longer crash; a cancelled HDMI video leaves no stray process behind.

## 0.8.8

- **Pick your side menu at the first login:** tick up to eight sections; Esc keeps the
  standard eight. Display > Side Menu still changes it later.
- On the built-in screen, a feed row with a picture keeps the author's name and drops
  topic tags first.
- A setup guide (docs/SETUP.md), new screenshots and GIFs.

## 0.8.7

- **Audio Out is in Settings**, at the top, not under Display. It works offline too.
- The HDMI video player asks the TV for a mode the TV lists.
- Fixes from a code review: arrow keys reach the side menu while a typing page is behind it;
  a video falls back to the plain player when the persistent one did not start; a failed
  black skip no longer leaves the player muted or slowed; the player is stopped with the app.

## 0.8.6

- **The intro connects.** The dial-up now runs to the end: dial, a ring, the handshake and the
  last negotiation, then the line goes quiet on "Connected 56k" (about 21 s; any key skips it).

## 0.8.5

- **New side menu order.** Feed, Topics, Notices, New Entry, Saved, Search, Help, More. A menu
  still on the old default moves to the new one; a menu you arranged yourself is kept.

## 0.8.4

- **Videos start on the TV in under a second.** A persistent HDMI player (now on by default)
  keeps the post's video loaded, paused, under the app's page; V lifts the page and plays.
  Measured on the device: 0.3-2 s from the screen menu to the first picture, against 10-14 s
  before. It holds about 100 MB while a TV is connected; Display > HDMI Video Start turns it
  off. A setting saved by an older version (where off was only the default) does not count
  as a choice.
- **Videos start on the small screen in about a second.** The idle player now hands over to
  the panel without the zimg scaler set-up and a second decoder start (0.4 s instead of 2.3 s
  inside mpv), and picks the panel's own mode.
- **No black screen at the start.** A video that fades in from black starts at its first
  picture: while you read the post, the preloaded player runs muted through the black opening
  (at most 3 s; longer black is left alone). Display > Skip Black Opening turns it off.
- **HDMI at 1920x1080.** A boot that could not read the TV's EDID left only 640x480 to
  1024x768 in the mode list; the app now re-probes the screen and runs the TV at 1080p (720p,
  then the biggest mode, when the TV lacks it). With the HDMI video player on, the app's page
  is still drawn at 854x480 and scaled: larger pages do not fit the 64 MB of video memory.
- **The side menu shows a section as you scroll to it.** Forums, Watching, New Entry and the
  other sections appear on the TV while hovered; Enter still opens them.
- **Faster scrolling.** The small screen is sent on its own thread, so drawing no longer waits
  25 ms for it. The rows just off screen are drawn ahead while you read. On the TV, the
  post counter redraws on its own and a highlighted entry is no longer redrawn through a
  mask. Measured on the device with both screens on, a feed step went from 70 ms to 20 ms
  (48 ms with the key held) and an entry step on the TV from 58 ms to 32 ms. On the small
  screen alone, a feed step takes about 4 ms.
- **A refused stream is resolved afresh.** When YouTube revokes a stream link early, the app
  forgets it and retries the prefetch after a minute, instead of failing on every V.
- T (the feed) and scrolling while a video plays keep the video playing on both screens.

## 0.8.3

- **Esc while a video loads no longer costs you the app.** During the resolve, the mpv start
  and the first frame, Esc reached the page and armed "Esc again quits", so the next Esc
  dropped the app to the launcher even though the video was still loading. Esc is now ignored
  while a video loads, exactly as V already was. (Reported from the device: "loading screen
  then launcher".)
- **The idle player stops holding memory it never uses.** It was started with
  `--gpu-context=drm --gpu-api=opengl` while its output was `vo=null`, which built a vc4 GL
  context for nothing and held ~10-15 MB of CMA for the whole session. HDMI videos need that
  memory: with it freed, the same video that stalled now reaches its first frame in ~10 s
  (measured on the packaged build from this release).
- **`videoHd` is a real preference** (default off) for the one-persistent-HDMI-player path.
  `load_ui` had only adopted keys already in `cs.PREF`, so it could not be set from
  `ui.json`; the player itself stays off until the CMA budget is understood.

## 0.8.2

- **The package installs the whole app again:** 0.8.1 shipped without `resolver.py`, so an
  install from the store could not start (the app imports it at launch). The intro's
  `modem.wav` was missing from the package too, which silenced the opening. Both are in the
  package now, and a test install of the `.deb` is part of the release check.
- **A repeat video starts at once.** The resolver keeps its last answers for 20 minutes, so
  reopening a post, or scrolling back to a row you looked at, costs no resolve at all (0.000 s
  on the board, was 3.5-8.5 s). A row you scrolled past is kept too, so coming back to it is
  instant.
- **The rows below the highlighted one resolve in the background**, one at a time and only while
  the row you are on has nothing going, so opening the next row costs no resolve and never makes
  `V` queue behind a row that is merely on screen. A row whose resolve fails is left alone for
  90 s instead of being retried every couple of seconds.
- **Watching and Saved rows prefetch too** (they are only a post id, their post is fetched for
  the row), and so do the rows below them: a song's audio now starts from the urls the prefetch
  already resolved instead of running yt-dlp again - that second yt-dlp run was what starved
  mpv and made the first frame take 14 s on a song post (now 1.1 s).
- **HDMI video plays again.** A cold player was started without mpv's cache options, so a
  paused `vo=null` player never demuxed: the app waited out its 40 s cap and said "The video did
  not load". It now gets the same cache and demuxer limits as the idle player, and the readiness
  probes use short timeouts so a busy player cannot freeze the loop for minutes.
- Panel, measured on the board with the same post: V to first frame **0.64 s** after a moment on
  the row, **1.11 s** when you scroll to it and press V at once (was 14.7 s). HDMI: **13.3 s**,
  of which 5.6 s is starting mpv and 5.0 s is the vc4 GL init.

## 0.8.1

- **Tab leaves a post:** inside an entry `Tab` goes back like Esc (at the top level it still
  switches views, Shift+Tab back).
- **Keys work while a video loads:** during the yt-dlp resolve and the mpv start the app still
  reads keys on the free screen (the layout is re-read for the panel each time, so scrolling
  uses the right size); a `V` pressed meanwhile is dropped, a page that raises cannot break the
  load, and the resolver process is reaped. The same holds while mpv's socket comes up and
  until its first frame: keys go to the app, not to a player that cannot answer yet. Debug
  lines go to `/tmp/cz-vkeys.log` on the board.
- **A video starts sooner:** the loading wait no longer requires mpv's buffering percentage
  (it can stay low while paused), so it does not sit out the 40 s cap before handing the
  screen over; readiness is polled every 150 ms, and a video that never loads says so
  instead of blanking a screen. mpv also starts with the on-screen controls, the OSD bar and
  the default input bindings off, which is less probing at startup, and the IPC socket wait
  no longer leaks a socket per try.
- **The yt-dlp import is paid once:** a small child process (`resolver.py`) imports yt-dlp at
  app start and answers one resolve at a time over pipes, so the 5-7 s import is not paid
  again for every video; it ends with the app (and by itself if the app crashes). Its last
  answers are also kept for 20 minutes, so the same video asked again (a post reopened, a row
  scrolled back to) starts at once instead of resolving again; a row abandoned by scrolling
  is kept too, so scrolling back costs nothing. The highlighted row of a list (not only an
  opened post) is resolved ahead, including a Watching/Saved row that is only a post id and
  whose post the list has fetched, and so are the rows below it, so a song's audio starts from
  the resolved urls instead of running yt-dlp again (which starved the video on this board). A
  cold player is now started with the same mpv cache options as the idle one: without them a
  paused `vo=null` player never demuxed, so a video with no warm player (every HDMI one) waited
  out the 40 s cap and said "The video did not load".
- **A warm player and a cheaper one on the panel:** one idle mpv is kept from app start (and
  again after each video), so its 12-20 s cold start happens while reading; the panel uses
  mpv's plain DRM output (its 320x170 screen makes software scaling cheap) and skips the
  ~10 s GL init, with the GPU output as the fallback. The post on top prefetches its video
  resolve, and one `Loading` page with one bar covers resolve, buffer and player start.
- **Song posts stand out:** a song's feed row shows its YouTube thumbnail (watch, youtu.be,
  shorts and embed links) as the preview picture, and falls back to the post's own image
  attachment when it has one; `i.ytimg.com` joins the allowed picture hosts. Its text is
  drawn in the theme's accent colour (brighter in the terminal themes), its first line in
  bold, so a song reads differently from a post. Opening one shows that picture too, as
  tall as the body.
- **Pictures load in parallel:** the API still has one worker, but picture fetches (feed
  thumbnails, avatars, entry pictures) run on two workers of their own, so a screen fills
  in about a third of the time instead of one fetch after another. Feed thumbnails always
  use the two-colour look (an icon, not a photo), even when full pictures keep their
  colours, and are processed on the worker.
- **A progress bar while a video loads:** the screen the video is not using shows the title,
  the state (starting, buffering with mpv's own percentage, playing with the position) and a
  bar, once a second - so the long mpv startup is visible instead of a frozen page.
- **Friends means mutual follows:** the Friends section lists the people you follow who
  follow you back (both lists, intersected) instead of the followers list.
- **Move the video between screens:** `T` (or `V` again) while it plays stops it, hands the
  other screen over and restarts at the same position; if the other screen is busy it stays
  where it was. It is its own path, separate from the two-app mode's screen swap.
- **The video can outlive the post:** with Display > Keep Video Playing on (the default),
  Esc leaves the post and the video keeps its screen; the footer shows `J stops the video`,
  the rest of the keys stay with the page, and the screen comes back when mpv ends or `J`
  stops it. Pause and seek are in the player page before leaving it.
  `V` asks which screen to use when both are there, and Display > Video Screen sets the
  default (the status page lists `T screen` too).
- **No player outlives the app:** quitting stops the audio player, and the launcher wrapper sweeps a leftover `ffplay` or `mpv` after a crash - they used to keep playing (and holding a screen) with no app.
- **A song stays in the app:** `V` on a post with an audio attachment plays the song here (the
  entry already shows its big picture) instead of opening the video player; a YouTube link in
  the text still opens the video, and a second `V` on a song always does.
- **Prefetch runs far ahead:** each feed draw requests the pictures and avatars of the
  next 100 rows, not just the visible ones, so a scroll lands on rows that are already
  cached; the job caps keep the visible rows first.
- **Avatar pictures are kept between launches:** the 64 px sources live on disk (16 MB,
  next to the saved avatar urls), so a known author shows at once and the network is asked
  once per picture. Clear Avatars wipes them with the rest, and a logout clears them.
- **A tidier header and footer:** the page counter and the key legend (`1-4 Size`,
  `5 Side`, `? Help`) moved from the footer into the top header, next to the version. The
  footer is one full-width line for the hint or the audio controls, so a playing track's
  name is no longer cut short.

## 0.8.0

- **HDMI feed thumbnails:** a picture entry reserves a thumbnail column in the feed
  (Display > Feed Pictures hides it). The picture is fetched in the background, at most
  two at a time, and a failed one shows a dim `[pic]` without a retry for a minute (R retries).
  The thumbnail is the pixelated version, like the post itself.
- **A picture cache on disk:** processed pictures are kept as PNG under
  `~/.cache/cyberspace/pics` (32 MB, oldest pruned), so each one is decoded once and still
  shows offline. Display lists `Pictures: 12.3 MB` and `Clear Pictures` (behind a Yes).
- **The viewer reaches every picture:** `I` opens the viewer over all of an entry's pictures
  and loads them on demand (an 8 MB LRU in the entry), so an entry with 30 pictures works;
  the page keeps the picture it shows even when the cache evicts it.
- **Pictures load when a post opens:** the pictures on screen start loading as soon as an
  entry is shown (and more as you scroll), so `I` is only for the viewer. The original is
  kept for the viewer and the pixelated (website-look) copy is made once on the worker, not
  again on every rebuild.
- **The marked post or reply is highlighted as a whole block** (tint plus a left bar), so it
  is clear which one R replies to, B saves and U opens.
- **Scrolling the side bar switches views:** while Tab focuses the HDMI side menu, up/down
  moves and the five views switch as they scroll; a page (Chat, Display...) still opens with Enter.
- **Hovering a side bar page preloads it:** its content is built and loads in the background
  without leaving the menu; Enter switches to it.
- **Song posts stand out:** a song's feed row shows its YouTube thumbnail (watch, youtu.be,
  shorts and embed links) as the preview picture, and falls back to the post's own image
  attachment when it has one; `i.ytimg.com` joins the allowed picture hosts. Its text is
  drawn in a shade of the theme's text colour, so a song reads differently from a post.
- **Full post feed rows:** Display > Feed Lines > Full post gives every feed row its post's
  height, so a long post is read in the feed (a press reads a few lines inside it, then the
  next post). A row taller than the body repaints the header and footer it covers, so no
  frozen line stays in the bar when the feed scrolls back up then down. Every line of a post
  is shown: a row counts its lines at the width it draws at (the avatar and thumbnail columns
  wrap the text narrower than the plain width), and a cached row tile is never reused at
  another row height (switching Feed Lines replayed a short row into a tall one). A row taller
  than the body is cut at its last whole line (the marker bar too), so no line is half hidden
  under the footer.
- **An entry scrolls to the true bottom:** the last reply reaches the bottom of the screen
  (like the feed's last row) instead of stopping where the rest first fits. Down/up read a
  reply and then move to the next one: the highlight walks reply by reply and never skips.
- **Both screens scroll an entry to their own bottom:** keys stay on the smallest page in
  its own line height, and every other screen follows the same place (the same part of the
  same block) in its own, read from the top of the view - so the first visible line is the
  same on both screens - and clamped to each screen's own end (the HDMI, with the taller
  page, reaches its end first and holds). A post of many short lines is taller on the HDMI
  (its lines cost more height), and both screens now reach their own bottom together - the
  panel used to leave the HDMI stuck near its top. A rebuilt layout takes its place from
  the other screen instead of reusing a pixel value from a different line height.
- **Feed pictures on the small screen:** the panel's feed rows show a small preview of the
  post's picture too, as tall as the avatar (the HDMI keeps its bigger one); a row without
  it yet shows a `[pic]` placeholder and loads in the background. The preview is the whole
  picture fitted into its column, never zoomed or cropped to fill it, and each screen's
  copy is cached per size and never written back over the fetched one (sharing one fit
  between two sizes zoomed and degraded it on every switch). Entry pictures are fitted to
  the screen that draws them too, up to the full height of its body: one fetch serves
  both, so an HDMI-sized picture used to be cut off on the panel. A press never jumps
  over a picture row - it lands on it, or the picture was only half seen once.
- **Feed rows fill the body:** the preview lines are a minimum - the leftover height is
  shared between the rows (and they draw the extra lines), so no black strip is left under
  the last row.
- **A tidier footer:** when the hint does not fit, whole items are dropped instead of
  cutting one in half with an ellipsis.
- **More text sizes:** Tiny, Tiny+, Small- and Max+ join the list (8 to 20 px), and
  Small++ / Small+++ sit between Small+ and Normal (a font size is whole pixels, so these
  keep Small+'s letters with one and two more pixels of line spacing). The feed can be
  tuned to the screen: at 10 px three rows fit, at 13 px two.
- **Topic tags in the feed on both screens:** the row's topic tags were only added at HDMI
  width; the panel shows them too now, right-aligned in the header line with the time
  (two of them there, five on the HDMI) instead of mixed into the post text.
- **Profile pictures (avatars):** the picture URL is read from Firebase (Firestore
  `users/<uid>.profilePictureUrl`, with RTDB `pfp_users` as the index) using the app's own
  token, cached, and the picture is dithered in the theme's two colours as the website does.
  They show left of feed rows (as tall as the post's preview block) and entry headers (a little
  bigger) and on the profile page; Display > Avatars turns them off.
  Off-site picture URLs are skipped (only the picture hosts are fetched).
- **Esc moves into the side panel** on HDMI: the first Esc focuses it (the page's
  side menu takes the keys), a second Esc within three seconds quits, Tab goes back.
- **`5` toggles the side panel again:** the key handler checked the width of the screen being
  drawn, but keys are read on the panel (320 wide), so it always answered "the side panel is
  on the HDMI screen". It now asks whether an HDMI screen exists.
- **Audio seek is on K/L** (K rewinds, L fast-forwards 10 s) instead of `,`/`.`.
- **Keys match the official app where the hardware allows:** `E` shows hidden text (`H`
  stays), `W` watches the thread, and `S` saves in an entry (outside one it still toggles the
  HDMI side panel, as do Fn+5 and Display). Our audio keys stay `J`/`M`/`K`/`L`.
- **The version shows under the title on both intros**, HDMI included and scaled for the
  big screen.

## 0.7.18

- **A download shows its progress:** while a track is fetched the footer has a
  `Loading audio [####------] 42%` bar (with the length when the server sends one),
  then switches to the player controls.

## 0.7.17

- **The player's controls are in the footer on every page:** while music plays it shows
  `M pause` (or `M play`), `,/. seek` and `J stop` with the track name.

## 0.7.16

- **The music controls work from anywhere:** `M` pause/resume, `,`/`.` seek and `J` stop are
  handled by the app, so they still work after leaving the post (or swapping screens).

## 0.7.15

- **The music keeps playing after you leave a post:** the player belongs to the app, not
  the entry (swapping screens does not stop it either).
- **Pause and seek:** `M` pauses or resumes, `,` and `.` rewind or fast-forward 10 s.
- The playing line shows the whole track name (it was cut at 18 characters).

## 0.7.14

- **Music in the post preview:** an audio attachment shows as `♪ artist - title` in the feed
  row instead of a blank line.
- **Audio playback:** `J` on an entry plays its audio (downloaded once to the cache), `J` again
  stops it, and each `J` plays the next one.
- **YouTube:** a YouTube audio attachment or link plays too, through `yt-dlp` (a Recommends).

## 0.7.13

- **No more rows of blocks:** text is filtered against the font's real glyphs, so emoji and
  other characters it has no shape for are dropped instead of drawn as boxes.

## 0.7.12

More review fixes:

- **The cache prune waits** for the calls already queued, so an old answer cannot be
  written back after it.
- **Each screen keeps its own place** in an entry (the scroll is per layout, like Text).
- **A legacy config written last is the one read:** the fallback path is no longer
  write-only.
- **A closed chat stream stops at once:** its backoff sleep is woken by stop().
- The last hardcoded `/home/pi` paths follow `$HOME` (the wrapper, the broker, cz import).

## 0.7.11

Review fixes:

- **Home/End on a still-loading entry** no longer crashes.
- **The czmulti broker survives malformed messages:** a non-object line or a bad
  field costs that client only (it gets an error), never both apps' keyboards.
- **Drafts** are written 0600, kept per account and cleared on logout; an edit of
  existing text keeps no draft.
- **The cache** is pruned on a forced (401) logout too.
- **The footer counter** only wipes its own box - it no longer erases the end of the hint.
- **The HDMI selection marker** uses the same row height as the list (Feed Lines).
- **Chat rows** survive a non-numeric timestamp or a non-text art message.
- Also: "apps" can be added to the side menu, an empty Side Menu still shows its Add row,
  `s` stays typeable on raw-key pages, and Tab focus is cleared when HDMI goes away.

## 0.7.10

- **Log in wizard:** it says what is missing ("Type your email", "Type your password")
  instead of doing nothing, and an email without @ does not move on to the password.

## 0.7.9

- **HTML entities in posts and replies are decoded:** `&gt;` shows as `>`, `&lt;` as `<`,
  `&amp;` as `&` (they were printed literally). Emoji still show as the small box the
  font can draw.

## 0.7.8

- **A reply notification opens its post:** it treated targetId (the post) as a
  reply id and got "Reply not found"; it now uses metadata.replyId.

## 0.7.7

- **Feed preview lines:** a list row previews 1-4 lines of the post (the summary wraps
  into them); Display > Feed Lines sets the number and the row height follows.
- **Numbers keep their old job outside the side menu:** `1`-`2` / `3`-`4` change the
  panel / HDMI text size and `5` the side panel; `1`-`8` open side-menu entries only
  while Tab has focused it (the Fn layer can send either form).

## 0.7.6

- **HDMI feed rows carry what the web card shows:** the post's tags (`#tag #tag`),
  its saved count and an NSFW marker. The 320x170 panel keeps the short row.
  (The API sends no avatar or view count, so those cannot be shown.)

## 0.7.5

- **Numbers open the side menu:** `1`–`8` open that entry in the order the side bar
  lists it (the same table the bar draws). `Fn+1`/`Fn+2` and `Fn+3`/`Fn+4` keep the
  panel / HDMI text sizes, and `Fn+5` the HDMI side panel.
- **Tab focuses the side menu:** up/down move in it, Enter opens the entry, Tab goes
  back across to the page; the small screen's header scrolls with the selection.

## 0.7.4

- **The panel is driven through KMS when it can be:** a dumb buffer plus damage
  rects. The kernel's fbdev path batches damage in a 50 ms workqueue (about 20
  updates/s, ~50 ms late); direct KMS sends a two-row strip in 0.5 ms and a whole
  body in ~25 ms, so the panel keeps up with a key burst. Falls back to fbdev.
- **Holding a direction repeats the move:** after 0.32 s, one step every 75 ms.
  This covers the arrow keys and, outside typing, the printed `F` `X` `Z` `C`
  arrows; their kernel auto-repeat is filtered so it cannot double-step.
- **`1`–`2` step the panel text size and `3`–`4` the HDMI one**; `5` hides/shows
  the HDMI side panel (the view takes the full width). They work whether the
  keypad sends 1–5 or F1–F5 (a held or locked Fn layer).
- **The printed arrow keys work without Fn** (`F` `X` `Z` `C` = up, down, left,
  right) except while typing, where they still type `f x z c`. The Saved list's
  remove moves from `X` (now down) to `Del`.
- **`S` hides the HDMI side panel** (also Display → Side Panel); the choice is
  remembered, and the text column widens to the window.
- **Long entries scroll in whole lines:** the Entry, Text and Chat bodies are a
  whole number of lines, the scroll snaps to a row start, and the footer never
  cuts a line.
- **Home / End jump to the top / bottom** of a list, entry, text page or chat.
- **`?` opens a Help page** (also Display → Help) listing every shortcut and the
  current remapped arrow keys; it scrolls by whole lines on both screens, and every
  footer shows a `? Help` key.
- **`/` filters the current list:** type words to narrow a list by any text in its
  rows (case-insensitive, any order); Enter opens the selected row, Esc clears the
  query and then closes and restores the full list and its cursor.
- **The HDMI side menu is yours:** eight entries out of the box (the five
  views plus Search, New entry and Help) and up to eight chosen from all of
  them, in any order (Display → Side Menu; arrows move, Left/Right reorder,
  Enter removes, A adds, R resets; the list ends with **+ Add an app**).
  `1`–`5` are the zoom/panel keys, and the dock itself is display-only. A
  **Side panel** entry can be added to the menu too. The bottom legend is a set
  of keycaps: `[1-2] Panel  [3-4] HDMI  [5] Side  [?] Help`; hiding the panel
  gives the view the full window width. Fn+1..4 still changes text size, and
  views are on Tab/Shift+Tab.
- **The footer shows the short keys everywhere:** `-/+ zoom` (the printed −/+
  keys), `S side` on HDMI and
  `? Help` sit on the right of the hint line on both screens, and the list,
  entry, filter and viewer hints name their own keys.
- **Two-app mode (body only so far):** Cyberspace can take its keyboard from
  the `czmulti` broker, share the two screens with another app, and shows a
  filled/hollow dot beside the version when it has / has not got the controls.
  Without a broker it behaves exactly as before.
- **Two bigger HDMI sizes:** Huge+ (31 px) and Max (34 px); at the largest
  sizes the footer keeps only `? Help` so the page hint stays readable.
- **Two-app keys:** `Alt+Tab` switches controls; `Alt+Delete` swaps screens.
- **Apps (two-app mode):** Display → Apps lists any app and launches one on the panel or HDMI; the screen is yielded and taken
  back when the guest exits. `czguest.py` is a test guest.
- **Unread feed dots:** the first launch marks the current feed as read; new posts
  get a `•` in front of the author, and opening an entry clears it.
- **Replies are threaded:** the author header is indented by reply depth (the body
  keeps the full width); the `> @parent` marker remains.
- **Pictures have a viewer:** after `I` loads them, press `I` again (or Enter →
  Pictures) for arrows, fit/actual and 2×–4× zoom.
- **Offline cache:** GET answers are cached for 10 minutes and the last answer is
  shown with an “Offline: showing cached” toast when the network fails.
- **Long usernames wrap** in the HDMI side panel instead of ending in `…`.
- **Display gains Line spacing** (tight / normal / loose) and a **High contrast**
  theme; the themes work on both screens.
- **The five views remember their selection and scroll**, and the last view is
  restored on the next launch.
- **Composers autosave a draft** and restore it next time; sending or discarding
  the draft clears it.
- **The HDMI text column is capped at 1040 px** when the side panel is hidden, so
  hiding the panel does not produce 150-character lines.
- **Page turns send only the exposed rows:** the destination framebuffer rows are
  shifted natively and the body image/frame follow, so a page step sends two rows
  instead of the whole body. Pixel-identical to a full render (test.py checks it).
- The body shift is O(1): Pillow's row pointers are rotated in C (`cz_rotate4`)
  instead of copying ~2 MB; direction reversals are covered by the strip test.
- The panel caches its header, footer and counter parts (they redraw only when
  their content changes).
- Bundle the Cardputer Zero keyboard helper (`cz.py`) so the packaged app starts
  outside the launcher's Python path too; declare `python3-evdev`.
- Version 0.7.4.

## 0.7.3

- **In-place send:** the frame is packed from Pillow's own pixels through
  `Image.getim()` and `libczfast` (`cz_pack4_bgrx` two pixels per 64-bit round
  trip), so a key frame no longer copies the screen through `tobytes()`.
- **Row tiles** for List and Entry with text-only keys, lazy rain masks, LRU
  eviction per screen/theme/size, and `cz_recolor` for the selected row.
- **Cached glyph text composer** for the monospaced font: new lines cost pastes,
  not a FreeType pass per string (pixel-identical at 12/15/20/21 px).
- **One-row page steps** move the body image instead of re-blitting every tile,
  and the next row's tile is built while the app is idle.
- The list counter is its own footer part and holds still during a key burst, so
  moving the selection damages one or two rows instead of the whole screen.
- Fixes from the new-path audit: the HDMI body no longer blanks after a restyle,
  Text/Chat pages scroll, row strings are cached per width, text never punches
  rain holes in the mask, mask clips are 1-px exact, watched rows refresh.
- The **More** tab is now a 3-column section grid (the whole site on one
  screen) with a Display menu for app options and Settings for the server form.
- The background rain was removed; it made the small panel hard to read.
- The panel text sizes are one step larger, and the default is now Normal+.
- Version 0.7.3.

## 0.7.2

- Both screens redraw on every change; the temporary panel throttle is gone.
- Rain and mask work are skipped during a key burst; one full rain-corrected
  frame follows 200 ms after the last key.
- Fn+1/Fn+2 set the panel text size, Fn+3/Fn+4 the HDMI one (seven steps each).
- Esc asks before quitting (a second Esc within three seconds quits).
- Removed the old `cyberspace.v04` deployment and the separate web app.

## 0.7.1

- Seven text sizes, halfway between the old ones.

## 0.7.0

- First dual-screen release: panel + HDMI, one app.
