# Two-app performance — expert plan

Goal: with the broker plus host and guest running (host on one screen, guest on the
other), keep **key-to-photon under ~33 ms** and the host frame under 16.7 ms, with low
idle CPU. The device is a small Pi-class board; assume contention between three Python
processes until measured otherwise.

## Where the time can go

| # | Cost | Current | Hypothesis |
|---|---|---|---|
| 1 | Broker reads the key | fd-driven now (`select` on the evdev fd) | fixed; measure |
| 2 | Host notices the key | run loop sleeps up to **20 ms** in `keys.poll` | the dominant latency; wake on the client socket |
| 3 | Broker work per key | JSON line + one `send` to one client; no state-file write | already cheap; measure |
| 4 | Host draw/send | one screen after `yield_screen` (HDMI-only is the heavy one) | should be inside budget; measure |
| 5 | Guest redraw | czguest repaints the **full** screen per key (panel put ~25 ms) | damage-only redraw; async panel later |
| 6 | Idle wakeups | broker `select(.05)`, guest `sleep(.03)` | keep, but no busy loop |

## Metrics

- **Broker delivery**: monotonic timestamp at key read → client `poll()` returns it.
- **Host input**: key delivered → host applies it and draws one frame.
- **Host frame**: `ui.show()` for the host's single screen (fake outputs; real native pack).
- **Guest**: full redraw vs damage-only, fake panel with a 25 ms full-body `present`.
- **CPU**: process CPU seconds over 10 s idle and over 100 keys.

Every worker records commands and raw numbers in its own README/run file; no number is
estimated.

## Workstreams

1. **Measure** (`perf/multi/`, no app edits): broker + clients + fake screens; compare
   20 ms vs 5 ms vs socket-wake host poll; guest full vs damage redraw.
2. **Host wake** (worktree): make `ui.run` wake on the czmulti socket (select on the
   client fd + the periodic timers) instead of a fixed 20 ms sleep; keep the local
   keyboard path identical. Acceptance: tests green, latency improvement measured,
   idle CPU not up.
3. **Guest redraw** (worktree): czguest damage-only (header once, key line per key),
   optional `CZ_PANEL_ASYNC`; acceptance: per-key draw+put well under 33 ms, screen
   still correct.
4. **Broker audit** (worktree): fd path, per-key syscalls, state writes (must only be
   on focus/lease/guest), `held()` cost; optimize only with numbers. Acceptance:
   `test_czmulti.py` ALL PASS, same or better latency.

## Non-goals

- No board access from workers; all runs are PC + fake devices.
- No mirror work, no ZeroJ port, no visual redesign.
- No change to the app's key mapping or screens.
