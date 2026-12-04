# Cyberspace — Cardputer Zero app-store submission prep (single-app build)

Branch: `no-second-app` (commit `4e2e2f7` + this documentation commit). Version: **0.7.4**.
Nothing has been published: no tag pushed, no GitHub release created, no store PR opened.

## Artifacts

Built on the board (`pi@192.168.2.200`, aarch64 Debian) in `/tmp/czstore-src` from a
clean `git archive no-second-app`; copied back to this worktree's `dist/` (`dist/` is
git-ignored, so the binaries are **not** committed).

| Artifact | Size | SHA-256 |
|---|---|---|
| `dist/cyberspace_0.7.4_arm64.deb` | 92420 bytes | `1203ec9395f7c0e81fd1fcb8fcc147bce99913bae5eef0ea4dd59accff577bdf` |
| `dist/cyberspace_0.7.4_arm64.deb.sha256` | 98 bytes | checksum file (same hash as above) |
| `dist/cyberspace_0.7.4_arm64.deb.release.json` | 331 bytes | packages-repo metadata (hash, size, URL embedded) |

The `.release.json` URL assumes the tag `v0.7.4`:
`https://github.com/jadflat/cyberspace/releases/download/v0.7.4/cyberspace_0.7.4_arm64.deb`.

### .deb metadata (verified with `dpkg-deb -I` / `-c`)

- `Package: cyberspace`, `Version: 0.7.4`, `Architecture: arm64`
- `Depends: python3 (>= 3.11), python3-pil, python3-evdev, fonts-dejavu-core`
- `Maintainer: jadflat <3272531+jadflat@users.noreply.github.com>`, `Section: misc`, `Priority: optional`
- Contains `/usr/bin/cyberspace`, `/usr/share/cyberspace/*.py` + `libczfast.so`,
  `/usr/share/APPLaunch/applications/cyberspace.desktop`,
  `/usr/share/APPLaunch/share/images/cyberspace.png` and the five files under
  `/usr/share/doc/cyberspace/` (`LICENSE`, `README.md`, `CHANGELOG.md`,
  `THIRD_PARTY_NOTICES.md`, `copyright`).
- No `/usr/local`, no services, no setuid files, no maintainer scripts.
- `native/libczfast.so` built with `cc -O3 -fPIC -shared` and confirmed `ELF 64-bit ... ARM aarch64`.

## Manifest summary (`packaging/app-builder.json`)

- Package / bin: `cyberspace`, app name: `Cyberspace`, version `0.7.4`
- Share code: **`CYBR`** (must be re-checked as free immediately before submitting)
- Categories: `Lifestyle` (1 of 1–2)
- Permissions: camera `false`, microphone `false`, imu `false`, network `true`,
  additional_hardware `false`, background_service `false`, external_display `true`
- Summary: "Read, reply and write on cyberspace.online from the Cardputer Zero."
- Description: native cyberspace.online client — feed, topics, notices, saved posts,
  long entries with markdown/code/pictures, replies, posts, C-Mail and cIRC; drives the
  320x170 panel and a 1280x720 HDMI screen simultaneously; network limited to
  cyberspace.online and its image CDN; HDMI is the only external display.
- Screenshots: 4 × 320x170 (`feed.png`, `entry.png`, `compose.png`, `more.png`);
  icon `packaging/cyberspace.png` 256x256; license MIT; author `jadflat`.
- `python tools/check-manifest.py` → `manifest OK: cyberspace 0.7.4, 4 screenshots, 256x256 icon, share CYBR`.

## Test results (PC, no board)

| Command | Result |
|---|---|
| `python -B test.py <tmp> panel` | `ok panel 115` |
| `python -B test.py <tmp> hd` | `ok hd 116` |
| `python perf/present/test_apps.py` | `ALL PASS` (apps list, launch on panel, refusal, no broker) |
| `python perf/present/test_yield.py` | `ALL PASS` (setup, panel handover, hdmi handover, sync respects a yield) |
| `python tools/check-manifest.py` | `manifest OK` |

Not run: on-device `test.py` (needs the launcher stopped — the board is running the DEV
session and must stay intact), and install-test of the `.deb` (would disturb the session).

## Remaining publish steps (run from a checkout that has `dist/`)

```sh
# 1) Tag and push the single-app commit (from the repo, on the branch being released)
git tag v0.7.4
git push origin no-second-app
git push origin v0.7.4

# 2) Create the GitHub release (assets = .deb + .sha256)
gh release create v0.7.4 \
  dist/cyberspace_0.7.4_arm64.deb \
  dist/cyberspace_0.7.4_arm64.deb.sha256 \
  --title "Cyberspace 0.7.4" --notes-file CHANGELOG.md

# 3a) Preferred: official AppBuilder publish (opens the metadata PR).
#     czdev is NOT installed on this PC — install/provide it first.
czdev publish --deb dist/cyberspace_0.7.4_arm64.deb

# 3b) Manual alternative: open a PR against CardputerZero/packages carrying
#     dist/cyberspace_0.7.4_arm64.deb.release.json plus packaging/app-builder.json,
#     screenshots/*.png and packaging/cyberspace.png. The .deb itself stays on the release.
```

Both step 3 options are write operations with no dry run.

## Prerequisites / unverified

- **Store account and AppBuilder CLI**: no `czdev` on this PC; signing in and the PR are left to the user.
- **Share code `CYBR`** and app name `Cyberspace` availability: a local check cannot reserve them; re-check at submit time.
- **aarch64 host**: verified on the board (`uname -m` = `aarch64`, `cc`/`dpkg-deb`/`sha256sum` present). No system packages were installed.
- **Release/tag**: `v0.7.3` is the only existing tag/release; `v0.7.4` is free and unused.
- **`dist/` is git-ignored**: the built binaries are local artifacts only and are not in the commit; keep them until publication (a copy remains on the board at `/tmp/czstore-src/dist/`).
