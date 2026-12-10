#!/bin/sh
# Build the Cardputer Zero .deb: cyberspace_<version>_arm64.deb.
# Run from a Debian/arm64 host (the device works); needs dpkg-deb and sha256sum.
set -eu
cd "$(dirname "$0")/.."

VER=$(sed -n 's/^VERSION = "\([0-9][0-9.]*\)"/\1/p' cs.py | head -n 1)
case "$VER" in
    [0-9]*.[0-9]*.[0-9]*) ;;
    *) echo "no sane VERSION in cs.py (got '$VER')" >&2; exit 1 ;;
esac
OUT=${1:-dist}
PKG=cyberspace
ARCH=arm64

[ -f native/libczfast.so ] || { echo "native/libczfast.so is missing (build it first)" >&2; exit 1; }
if command -v file >/dev/null 2>&1; then
    file native/libczfast.so | grep -q "aarch64\|ARM aarch64" || {
        echo "native/libczfast.so is not an aarch64 binary" >&2; exit 1; }
fi

STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
chmod 0755 "$STAGE"
umask 022

install -d "$STAGE/DEBIAN" \
           "$STAGE/usr/bin" \
           "$STAGE/usr/share/$PKG" \
           "$STAGE/usr/share/APPLaunch/applications" \
           "$STAGE/usr/share/APPLaunch/share/images" \
           "$STAGE/usr/share/doc/$PKG"

for f in cs.py ui.py more.py display.py rain.py intro.py cyberspace.py tiles.py cz.py help.py cache.py viewer.py unread.py threads.py find.py czmulti.py czmultid.py avatar.py resolver.py; do
    install -m 644 "$f" "$STAGE/usr/share/$PKG/$f"
done
install -m 644 modem.wav "$STAGE/usr/share/$PKG/modem.wav"   # the intro's dial-up handshake
install -m 644 warm.mp4 "$STAGE/usr/share/$PKG/warm.mp4"     # 1 s black clip: warms the HDMI player's decoder
install -m 644 native/libczfast.so "$STAGE/usr/share/$PKG/libczfast.so"
install -m 755 packaging/cyberspace "$STAGE/usr/bin/cyberspace"
install -m 644 packaging/cyberspace.desktop "$STAGE/usr/share/APPLaunch/applications/cyberspace.desktop"
install -m 644 packaging/cyberspace.png "$STAGE/usr/share/APPLaunch/share/images/cyberspace.png"
install -m 644 LICENSE THIRD_PARTY_NOTICES.md README.md CHANGELOG.md "$STAGE/usr/share/doc/$PKG/"
install -m 644 packaging/copyright "$STAGE/usr/share/doc/$PKG/copyright"
sed "s/@VERSION@/$VER/" packaging/control > "$STAGE/DEBIAN/control"
chmod 644 "$STAGE/DEBIAN/control"

# reproducible mtimes when the build asks for it
if [ -n "${SOURCE_DATE_EPOCH:-}" ] && command -v find >/dev/null 2>&1; then
    find "$STAGE" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
fi

mkdir -p "$OUT"
DEB="$OUT/${PKG}_${VER}_${ARCH}.deb"
dpkg-deb --root-owner-group -Zxz --build "$STAGE" "$DEB"
sha256sum "$DEB" | tee "$DEB.sha256"
dpkg-deb --info "$DEB" | sed -n '1,14p'
echo "built $DEB"
