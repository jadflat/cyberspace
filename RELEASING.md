# Releasing Cyberspace

## 1. Version

One version, three places:

| Where | What |
|---|---|
| `cs.py` | `VERSION = "x.y.z"` (shown in the UI) |
| `packaging/control` | `@VERSION@` is replaced by `tools/build-deb.sh` |
| `packaging/app-builder.json` | `version` (the store manifest) |

Bump all three, then `CHANGELOG.md`.

The app version, the package `Version:` and the store manifest all carry the
same string; a later update must be strictly higher. If a packaging-only
fix ever needs a Debian revision, add it to the package and record it in the
submission, but leave the manifest on the upstream version.

## 2. Test

```sh
python -B tests/test.py /tmp/cztest hd      # ok hd 125
python -B tests/test.py /tmp/cztest panel   # ok panel 125
python tests/test_resolver.py               # ok 92
python tests/test_media.py                  # ok 25
python tests/test_avatar.py                 # ok 68
python tests/test_paneljobs.py              # PASS
python native/test_czfast.py                # OK
python3 tests/test_run.py                   # Linux: headless run-loop smoke
```

On the device, stop the app first, then run `python3 -B tests/test.py /tmp/cztest hd`.

Regenerate the README pictures with `python tools/shots.py screenshots` and
`python tools/intro_gif.py` when the look changes.

## 3. Build the package

On the device (or any aarch64 Debian host):

```sh
cc -O3 -fPIC -shared -o native/libczfast.so native/czfast.c
sh tools/build-deb.sh
```

Writes `dist/cyberspace_<ver>_arm64.deb` and its `.sha256`. Inspect it:

```sh
dpkg-deb --info dist/cyberspace_*.deb
dpkg-deb --contents dist/cyberspace_*.deb
```

Expect: `/usr/bin/cyberspace`, `/usr/share/cyberspace/*.py` + `libczfast.so`,
`/usr/share/APPLaunch/applications/cyberspace.desktop`,
`/usr/share/APPLaunch/share/images/cyberspace.png`,
`/usr/share/doc/cyberspace/{LICENSE,README.md,CHANGELOG.md,THIRD_PARTY_NOTICES.md,copyright}`.
No `/usr/local`, no services, no setuid, no maintainer scripts.

Install test on the device:

```sh
sudo apt install --no-install-recommends ./dist/cyberspace_<ver>_arm64.deb
/usr/bin/cyberspace        # or the launcher entry
sudo apt remove cyberspace
```

## 4. Release assets

After the tag is pushed:

```sh
gh release create v<ver> dist/cyberspace_<ver>_arm64.deb dist/*.sha256   --title "Cyberspace <ver>" --notes-file CHANGELOG.md
python tools/release-json.py dist/cyberspace_<ver>_arm64.deb   https://github.com/jadflat/cyberspace/releases/download/v<ver>/cyberspace_<ver>_arm64.deb
```

The `.release.json` it writes is the small metadata file the CardputerZero
packages repo keeps beside the catalogue entry (the `.deb` itself lives in the
release). Screenshots and the icon are already in `screenshots/` and
`packaging/`.

## 5. Store

- The manifest is `packaging/app-builder.json`; screenshots are `screenshots/*.png`
  (exactly 320×170), the icon `packaging/cyberspace.png` (256×256).
- Check the share code (`CYBR`) and the name are still free immediately before
  submitting (a local check cannot reserve them).
- Publishing goes through the official AppBuilder `czdev publish --deb <file>`
  (it uploads the binary to a release and opens the metadata PR), or a manual PR
  with the `.deb` + manifest to `CardputerZero/packages`. Both are write
  operations; there is no dry run.
- Record the SHA-256 from `dist/*.sha256` in the submission.

## 6. Git

```sh
git add -A
git commit -m "..."
git tag v<ver>
git push origin main --tags
```

The repository is the public source the store listing points at.
