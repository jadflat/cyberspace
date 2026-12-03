#!/usr/bin/env python3
"""Write the CardputerZero packages manifest for a built .deb.

Usage: python tools/release-json.py dist/cyberspace_0.7.3-1_arm64.deb <download-url> [out]

The URL is where the file is published (a GitHub release asset).  The result is
<pkg>_<ver>_<arch>.deb.release.json, the small metadata file the packages repo
keeps next to the catalogue entry; the binary itself lives in a release.
"""
import hashlib
import json
import os
import re
import sys


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    deb, url = sys.argv[1], sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else deb + ".release.json"

    name = os.path.basename(deb)
    m = re.match(r"([a-z0-9][a-z0-9+.-]*)_([^_]+)_([a-z0-9]+)\.deb$", name)
    if not m:
        raise SystemExit("unexpected .deb name: " + name)
    pkg, version, arch = m.groups()

    data = open(deb, "rb").read()
    meta = {
        "filename": name,
        "url": url,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "package": pkg,
        "version": version,
        "architecture": arch,
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")
    print(json.dumps(meta, indent=2))
    print("wrote", out)


if __name__ == "__main__":
    main()
