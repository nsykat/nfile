#!/usr/bin/env bash
# Build standalone nfile_<version>_all.deb (works on Debian 11/12, Ubuntu 22.04+, Linux Mint 21+)
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="${1:-$(python3 -c "import sys; sys.path.insert(0, '${ROOT_DIR}'); import nfile; print(nfile.__version__)")}"
OUT_DIR="${2:-${ROOT_DIR}/output}"
STAGE="/tmp/nfile-deb-pkg"

rm -rf "${STAGE}"
mkdir -p \
    "${OUT_DIR}" \
    "${STAGE}/DEBIAN" \
    "${STAGE}/usr/bin" \
    "${STAGE}/usr/lib/nfile" \
    "${STAGE}/usr/share/applications" \
    "${STAGE}/usr/share/metainfo" \
    "${STAGE}/usr/share/dbus-1/services" \
    "${STAGE}/usr/share/icons/hicolor/scalable/apps"

cp -f "${ROOT_DIR}/bin/nfile" "${STAGE}/usr/bin/nfile"
chmod 755 "${STAGE}/usr/bin/nfile"

cp -a "${ROOT_DIR}/nfile" "${STAGE}/usr/lib/nfile/"
find "${STAGE}/usr/lib/nfile" -type d -name "__pycache__" -exec rm -rf {} +

cp -f "${ROOT_DIR}/data/org.nos.NFile.desktop" "${STAGE}/usr/share/applications/"
cp -f "${ROOT_DIR}/data/org.nos.NFile.metainfo.xml" "${STAGE}/usr/share/metainfo/"
cp -f "${ROOT_DIR}/data/org.nos.NFile.service" "${STAGE}/usr/share/dbus-1/services/"
cp -f "${ROOT_DIR}/data/icons/hicolor/scalable/apps/org.nos.NFile.svg" "${STAGE}/usr/share/icons/hicolor/scalable/apps/"

# Verify Python syntax before packaging
python3 -m compileall -q "${STAGE}/usr/lib/nfile"
find "${STAGE}/usr/lib/nfile" -type d -name "__pycache__" -exec rm -rf {} +

INSTALLED_KB=$(du -sk "${STAGE}" | awk '{print $1}')

cat << EOF > "${STAGE}/DEBIAN/control"
Package: nfile
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: all
Installed-Size: ${INSTALLED_KB}
Depends: python3 (>= 3.9), python3-gi, gir1.2-gtk-3.0, gvfs
Recommends: gvfs-backends, ffmpegthumbnailer, libarchive-tools, p7zip-full
Suggests: gir1.2-gtksource-4, gir1.2-poppler-0.18, plocate
Maintainer: SOFTOPARKBD <support@nsykat.com>
Homepage: https://github.com/nsykat/nfile
Description: Lightweight dark frosted-glass GTK 3 file manager
 nfile is a fast, lightweight file manager built by SOFTOPARKBD for NOS and
 compatible with any Debian, Ubuntu, or Linux Mint desktop. Features async
 folder loading, live monitoring, Grid/List/Compact views, bottom-right view
 switcher and zoom slider, bookmarks, devices, thumbnails, and optional NOS
 integrations.
EOF

cat << 'EOF' > "${STAGE}/DEBIAN/postinst"
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
exit 0
EOF
chmod 755 "${STAGE}/DEBIAN/postinst"

DEB_PATH="${OUT_DIR}/nfile_${VERSION}_all.deb"
dpkg-deb --build --root-owner-group "${STAGE}" "${DEB_PATH}"
rm -rf "${STAGE}"
echo "[nfile] Built ${DEB_PATH}"
