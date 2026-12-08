# Cyberspace — coordination status

**Date:** 2026-12-08
**Branch:** `main`
**Version:** 0.8.0 (picture pipeline, whole-block entry highlight, side-bar scroll opens, K/L seek)

## Now

**Board state (2026-12-05 ~00:1x, user relayed):** the user stopped this session's cyberspace (it needed a second SIGTERM — known quirk, it can sit in a syscall and ignore the first; a wrapper-side TERM→wait→KILL escalation would fix the stop path). The other session's ZeroJ batch aborted and left an orphaned ZeroJ that kept the M5 launcher STOPPED; the user resumed the launcher (`kill -CONT`) and re-ran the panel restore. The broker's state is unknown; the deployed code is current with this branch. The ZeroJ session should adopt the `cz-arduboy` wrapper pattern: under `CZ_MULTI=1` skip the launcher/mirror pause — the broker owns both, and a hard kill then can't leave the launcher stopped.

Keyboard wedge root-caused (2026-12-04 ~23:40) — **two stacked bugs**, both fixed:

1. **The dead-keys-in-game symptom was a userspace bug:** the broker's `Keys` wrapper class had no `grab`/`ungrab` methods, so the handoff ungrab raised AttributeError (swallowed) and the broker never released its EVIOCGRAB — the game's grab failed EBUSY unchecked (strace-proven). Fixed in czmultid.py (wrapper now delegates grab/ungrab) plus retroplay.c now checks and retries the grab loudly (redeployed). The user confirmed game keys work.
2. **The chip-level flat IRQ** was the tca8418's keypad-enable register `0x19` being zeroed by an outside writer (bus 1, addr 0x34); everything else on the chip stays intact, and **`i2cset -y -f 1 0x34 0x19 0x01` revives the keyboard in place, no reboot** (verified live). The zeroing agent is unidentified (not the app stack — traced); prime suspect is the M5 launcher's bit-bang I2C on the same pins. `r19watch` (20 Hz) is armed at /tmp/r19watch.sh → /tmp/r19watch.log to catch its second next time; evidence in /home/pi/wedge-evidence/. Note: modprobe -r fails EBUSY while systemd-logind holds event3 open.
3. **Alt+del never swapped because the printed del emits KEY_BACKSPACE** (verified by capture); the broker's swap now accepts `backspace` as well as `delete`. Deployed and working in menus (user confirmed).
4. **Hotkeys during games and games following swaps** (deployed late 2026-12-04, user testing pending): under `CZ_MULTI` the game no longer EVIOCGRABs (the broker hears Alt+Tab/Alt+del mid-game; the broker keeps polling during a handoff but routes only the hotkeys), the guest app writes `~/.cache/czmulti/guest.state` (`"<screen> <focus>"`, fed from a Popen loop in abgames instead of a blocking subprocess.run), and retroplay polls that file to re-open its framebuffer on a swap and to drop its keys when it loses focus. The state file path travels to the game via `CZ_GUEST_STATE`.

Intro now uses the **real V.8 handshake recording** (public-domain "Dial up connection.ogg" by ezwa via Wikimedia Commons), trimmed 30% to 27.3 s, normalized +19 dB, phases re-timed (tones 2-7 s, negotiation bursts 10-18 s, blizzard 20-27 s; "Connected 56k" at 26 s), commit `73c5ca0`. The synth (tools/mkmodem.py) remains as fallback and history; user-driven edits along the way: no touch tones (quick ticks instead), no answer-tone whistle beyond ~1.2 s in the synth, no sweeps. A python http.server serves files on board port 8081 (pid ~3245, kill when not needed). Store branch `no-second-app` still has the old HDMI title (brand `4403cea` not ported). Not tagged; do not publish the store release until asked.

## Do not

- Do not restart the device app unless the user asks. The board copy of `czmultid.py` is newer than this branch; do not overwrite it.
- Do not restart the launcher or the HDMI mirror under another session.
- Do not overwrite `~/.config/cardputerzero/`.
- Do not read or print real site content.

## Files

- `ui.py` — HDMI chrome; the header brand string
- `czmultid.py` — broker; guest launch is live on this branch
- `more.py` — Apps is on Display and the More grid here
- `HANDOVER.md` / `SUBMISSION.md` — device notes and the store publish steps

## Next

1. User looks at the HDMI title on the two-app version.
2. If it is right, apply the same `ui.py` change on `no-second-app`.
3. Store publish (tag, GitHub release, store) stays waiting.

## Known

Device feed-move was 56.2 ms mean; the panel present was about 22.8 ms of that. Async panel present stays off.
