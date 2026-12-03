# Releasing Cyberspace

## 1. Version

One version, three places:

| Where | What |
|---|---|
| `cs.py` | `VERSION = "x.y.z"` (shown in the UI) |
| `packaging/control` | `@VERSION@` is replaced by `tools/build-deb.sh` |
| `packaging/app-builder.json` | `version` (the store manifest) |

Bump all three, then `CHANGELOG.md`.

The store manifest carries the **upstream** version (`0.7.3`); the Debian
package carries a revision (`0.7.3-1`). Keep the upstream part identical in
`cs.py`, `app-builder.json`, and the package's `Version:` before the `-1`.

## 2. Test

```sh
python -B test.py /tmp/cztest hd        # ok hd 115
python -B test.py /tmp/cztest panel     # ok panel 114
python native/test_czfast.py            # 15/15 on the PC DLL
python perf/runloop/test_run.py         # headless run-loop smoke
```

On the device, with the launcher closed for the screens and the app stopped:
`python3 -B test.py /tmp/cztest hd` (Pillow 11.1.0), then restart the app.

## 3. Build the package

On the device (or any aarch64 Debian host):

```sh
cc -O3 -fPIC -shared -o native/libczfast.so native/czfast.c
sh tools/build-deb.sh
```

Writes `dist/cyberspace_<ver>-1_arm64.deb` and its `.sha256`. Inspect it:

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
sudo apt install --no-install-recommends ./dist/cyberspace_<ver>-1_arm64.deb
/usr/bin/cyberspace        # or the launcher entry
sudo apt remove cyberspace
```

## 4. Store

- The manifest is `packaging/app-builder.json`; screenshots are `screenshots/*.png`
  (exactly 320×170), the icon `packaging/cyberspace.png` (256×256).
- Check the share code (`CYBR`) and the name are still free immediately before
  submitting — a local check cannot reserve them.
- Publishing goes through the official AppBuilder `czdev publish --deb <file>`
  (it uploads the binary to a release and opens the metadata PR), or a manual PR
  with the `.deb` + manifest to `CardputerZero/packages`. Both are write
  operations; there is no dry run.
- Record the SHA-256 from `dist/*.sha256` in the submission.

## 5. Git

```sh
git add -A
git commit -m "..."
git tag v<ver>
git push origin main --tags
```

The repository is the public source the store listing points at.
