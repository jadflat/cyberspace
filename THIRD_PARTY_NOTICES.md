# Third-party notices

Cyberspace is MIT-licensed (see `LICENSE`). It runs on components that are not
bundled in the package; they are installed by the system package manager:

| Component | Use | Licence |
|---|---|---|
| Python 3 | runtime | PSF Licence |
| Pillow (`python3-pil`) | image drawing, fonts, output buffers | HPND |
| DejaVu Sans Mono (`fonts-dejavu-core`) | the UI font | Bitstream Vera Fonts Licence |
| `cz.py` | Cardputer Zero keyboard helper (bundled, same project) | MIT |
| python-evdev (`python3-evdev`) | keyboard input | BSD-3-Clause |

The app talks to the public API at `cyberspace.online`; no third-party service
code is distributed here.

The icon (`cz-cyberspace.png`, `packaging/cyberspace.png`) is drawn by
`mkicon.py` and is original to this project.

`native/libczfast.so` is built from `native/czfast.c` in this repository and is
covered by the same MIT licence.
