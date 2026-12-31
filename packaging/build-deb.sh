#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Builds everstead_<version>_amd64.deb in a fresh temporary folder (never in the
# project), from the files git tracks, with the pinned libraries downloaded
# from PyPI. The result goes to dist/. No root needed: dpkg-deb sets root as
# the owner of every file.
#   packaging/build-deb.sh            # version from packaging/VERSION
#   packaging/build-deb.sh 0.5.1~test2
set -euo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PACKAGING="$PROJECT/packaging"
VERSION="${1:-$(cat "$PACKAGING/VERSION")}"
PYTHON=/usr/bin/python3            # the system Python the build runs on
PIP=("$PROJECT/.venv/bin/python" -m pip)

if ! [[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+(~[a-z]+[0-9]+)?$ ]]; then
    echo "The version must look like 0.5.0 or 0.5.1~test2 (got '$VERSION')."; exit 1
fi
case "$("$PYTHON" -c 'import sys; print("%d.%d" % sys.version_info[:2])')" in
    3.12) ;;
    *) echo "Build this on Python 3.12 (Ubuntu 24.04 family). The .deb runs on 3.12 and newer."; exit 1 ;;
esac

WORK="$(mktemp -d "${TMPDIR:-/tmp}/everstead-deb.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
ROOT="$WORK/everstead_${VERSION}_amd64"
APP="$ROOT/opt/everstead"
mkdir -p "$APP" "$ROOT/DEBIAN"

echo "1/6 Everstead's own files (tracked by git)…"
cd "$PROJECT"
untracked="$(git ls-files --others --exclude-standard -- horizon qml assets tester main.py helper docs/SETUP_GUIDE.md docs/FAQ.md)"
if [ -n "$untracked" ]; then
    echo "These files aren't tracked by git, so they would be left out:"
    echo "$untracked"; exit 1
fi
# The setup guide and the FAQ: Help reads them from docs/ (Dec 30).
git ls-files -z -- main.py horizon qml assets tester docs/SETUP_GUIDE.md docs/FAQ.md | while IFS= read -r -d '' file; do
    install -D -m 0644 "$file" "$APP/$file"
done
install -D -m 0755 helper/everstead-helper "$ROOT/usr/libexec/everstead/everstead-helper"
install -D -m 0644 helper/com.honeyhenhomestead.everstead.policy \
    "$ROOT/usr/share/polkit-1/actions/com.honeyhenhomestead.everstead.policy"

echo "2/6 Bundled libraries (pinned, from PyPI)…"
"${PIP[@]}" install --quiet --disable-pip-version-check --no-compile --only-binary=:all: \
    --target "$APP/lib" -r "$PACKAGING/requirements.txt" -c "$PACKAGING/constraints.txt"
# Plain-language matching (0.6.26): version-free parts in lib/, onnxruntime for
# Python 3.12 in lib/py312 (loaded only there); numpy comes from the system.
"${PIP[@]}" install --quiet --disable-pip-version-check --no-compile --only-binary=:all: --no-deps \
    --target "$APP/lib" -r "$PACKAGING/requirements-nodeps.txt"
"${PIP[@]}" install --quiet --disable-pip-version-check --no-compile --only-binary=:all: --no-deps \
    --python-version 3.12 --platform manylinux_2_28_x86_64 \
    --target "$APP/lib/py312" -r "$PACKAGING/requirements-py312.txt"
# onnxruntime's model-conversion and training tools aren't needed to run a model.
rm -rf "$APP/lib/py312/bin" "$APP"/lib/py312/onnxruntime/{transformers,tools,quantization,datasets,backend}
# Not needed to run Everstead: command-line tools, Qt's developer tools and headers.
rm -rf "$APP/lib/bin"
# Parts built for one Python version only come from the system instead
# (python3-lxml, python3-cffi, python3-cffi-backend in the package's Depends),
# so the same .deb runs on Ubuntu 24.04 (Python 3.12) and 26.04 (3.14).
# Dec 23.
rm -rf "$APP"/lib/lxml "$APP"/lib/lxml-*.dist-info "$APP"/lib/cffi "$APP"/lib/cffi-*.dist-info \
    "$APP"/lib/_cffi_backend.* "$APP"/lib/pycparser "$APP"/lib/pycparser-*.dist-info
for name in designer assistant linguist lupdate lrelease qmlformat qmllint qmlls qmlcachegen \
            qmltyperegistrar qmlimportscanner qsb balsam balsamui rcc uic svgtoqml \
            androiddeployqt androidtestrunner include typesystems glue scripts examples; do
    rm -rf "$APP/lib/PySide6/$name" "$APP/lib/PySide6/Qt/libexec/$name"
done
# Plugins for Qt add-ons that aren't bundled (they could never load), and Qt's
# Wayland compositor parts (for making a desktop, not for running on one).
QT="$APP/lib/PySide6/Qt"
rm -rf "$QT/plugins/designer" "$QT/plugins/sqldrivers" "$QT/plugins/qmltooling" \
    "$QT/plugins/egldeviceintegrations" "$QT/plugins/wayland-graphics-integration-server" \
    "$QT/plugins/platforminputcontexts/libqtvirtualkeyboardplugin.so" \
    "$QT/plugins/imageformats/libqpdf.so" "$QT/qml/QtWayland/Compositor" \
    "$QT/qml/QtQuick/VirtualKeyboard" "$QT/qml/QtQuick/Pdf" "$QT/qml/QtQuick/Scene2D" \
    "$QT/qml/QtQuick/Scene3D" "$QT/qml/QtQml/StateMachine" \
    "$QT"/lib/libQt6WaylandCompositor*.so* "$QT"/lib/libQt6WaylandEglCompositorHwIntegration.so*
rm -rf "$APP/lib/Cryptodome/SelfTest"
find "$APP/lib" -depth -type d -name __pycache__ -exec rm -rf {} +
# Nothing may be tied to one Python version (a "cpython-312" file would stop
# Everstead starting on any other Python).
ONE_VERSION="$(find "$APP" -path "$APP/lib/py3*" -prune -o -name '*.cpython-3*' -print | sed "s|^$APP/||")"
if [ -n "$ONE_VERSION" ]; then
    echo "These files only work on one Python version, so the .deb would break on others:"
    echo "$ONE_VERSION"
    exit 1
fi
# Debugging symbols aren't needed to run (and make the libraries much bigger).
find "$APP/lib" -type f \( -name '*.so' -o -name '*.so.*' \) -exec strip --strip-unneeded {} +

echo "   The plain-language matching model (checked against its SHA-256)…"
"$PYTHON" -I - "$PROJECT" "$APP" <<'PY'
import hashlib, json, shutil, sys
from pathlib import Path
project, app = Path(sys.argv[1]), Path(sys.argv[2])
m = json.loads((project / "horizon/assistant/closest_model.json").read_text())
source = project / "build" / "models" / m["folder"]
target = app / "models" / m["folder"]
target.mkdir(parents=True, exist_ok=True)
for info in m["files"].values():
    path = source / info["name"]
    if not path.is_file():
        sys.exit(f"The model file {path} is missing. Run packaging/fetch-closest-model.sh first.")
    if hashlib.sha256(path.read_bytes()).hexdigest() != info["sha256"]:
        sys.exit(f"{path.name}: the checksum doesn't match closest_model.json.")
    shutil.copyfile(path, target / info["name"])
if (source / "README.md").is_file():
    shutil.copyfile(source / "README.md", target / "MODEL_CARD.md")
(target / "LICENSE").write_text(
    f"{m['credit']}.\nLicence: {m['licence']}. Source: {m['source']} (commit {m['commit']}).\n"
    "The full Apache License 2.0 text is in /usr/share/common-licenses/Apache-2.0.\n")
for f in target.iterdir():
    f.chmod(0o644)
PY

echo "3/6 Start command, menu entry, icons, docs…"
install -D -m 0755 "$PACKAGING/everstead" "$ROOT/usr/bin/everstead"
# Horizon's old command, for 0.6.x only (Dec 19).
ln -s everstead "$ROOT/usr/bin/horizon"
APP_ID=com.honeyhenhomestead.Everstead
install -D -m 0644 "$PACKAGING/$APP_ID.desktop" "$ROOT/usr/share/applications/$APP_ID.desktop"
for size in 16 22 24 32 48 64 128 256 512; do
    install -D -m 0644 "assets/icons/everstead-$size.png" \
        "$ROOT/usr/share/icons/hicolor/${size}x${size}/apps/$APP_ID.png"
done
install -D -m 0644 assets/icons/everstead.svg "$ROOT/usr/share/icons/hicolor/scalable/apps/$APP_ID.svg"
# AppStream: how the Software app lists Everstead (Installed tab, details page).
mkdir -p "$ROOT/usr/share/metainfo"
sed -e "s/@VERSION@/$VERSION/" -e "s/@DATE@/$(date -u +%Y-%m-%d)/" \
    "$PACKAGING/$APP_ID.metainfo.xml.in" > "$ROOT/usr/share/metainfo/$APP_ID.metainfo.xml"
chmod 0644 "$ROOT/usr/share/metainfo/$APP_ID.metainfo.xml"
DOC="$ROOT/usr/share/doc/everstead"
mkdir -p "$DOC"
{
    cat "$PACKAGING/debian/copyright"
    echo
    echo "Bundled libraries in /opt/everstead/lib (from each one's own metadata):"
    for meta in "$APP"/lib/*.dist-info/METADATA "$APP"/lib/py3*/*.dist-info/METADATA; do
        "$PYTHON" - "$meta" <<'PY'
import email.parser, sys
m = email.parser.Parser().parse(open(sys.argv[1], encoding="utf-8"), headersonly=True)
licence = m.get("License-Expression") or ""
if not licence:
    classifiers = [c.split("::")[-1].strip() for c in m.get_all("Classifier") or []
                   if c.startswith("License ::")]
    licence = ", ".join(classifiers) or (m.get("License") or "see its folder").splitlines()[0]
print(f" {m['Name']} {m['Version']}: {licence}")
PY
    done
} > "$DOC/copyright"
install -m 0644 THIRD_PARTY_NOTICES.md "$DOC/THIRD_PARTY_NOTICES.md"
DATE="$(date -R)"
# The public support address (Dec 14). Never a personal address.
MAINTAINER="Everstead <support@honeyhenhomestead.com>"
printf 'everstead (%s) noble; urgency=medium\n\n  * Built from git %s.\n\n -- %s  %s\n' \
    "$VERSION" "$(git rev-parse --short HEAD)$(git diff --quiet HEAD -- . || echo ' with changes')" \
    "$MAINTAINER" "$DATE" | gzip -9n > "$DOC/changelog.gz"
chmod 0644 "$DOC/copyright" "$DOC/changelog.gz"

install -D -m 0644 "$PACKAGING/debian/lintian-overrides" "$ROOT/usr/share/lintian/overrides/everstead"
install -D -m 0644 "$PACKAGING/everstead.1" "$ROOT/usr/share/man/man1/everstead.1"
gzip -9n "$ROOT/usr/share/man/man1/everstead.1"
ln -s everstead.1.gz "$ROOT/usr/share/man/man1/horizon.1.gz"
# Standard permissions: folders 755, files 644, programs 755.
find "$ROOT" -path "$ROOT/DEBIAN" -prune -o -type d -exec chmod 0755 {} +
find "$ROOT" -path "$ROOT/DEBIAN" -prune -o -type f -exec chmod 0644 {} +
chmod 0755 "$ROOT/usr/bin/everstead" "$ROOT/usr/libexec/everstead/everstead-helper" "$APP/horizon/system/packagekit_client.py"
find "$APP/lib/PySide6/Qt/libexec" -type f -exec chmod 0755 {} + 2>/dev/null || true

echo "4/6 Package scripts…"
for script in postinst prerm postrm; do
    install -m 0755 "$PACKAGING/debian/$script" "$ROOT/DEBIAN/$script"
done
install -m 0644 "$PACKAGING/debian/triggers" "$ROOT/DEBIAN/triggers"

echo "5/6 Package details…"
# Libraries Qt needs from the system (Ubuntu 24.04 package names).
LIBS="libc6, libgssapi-krb5-2, libgl1, libegl1, libopengl0, libxkbcommon0, libxkbcommon-x11-0, libfontconfig1, \
libfreetype6, libdbus-1-3, libglib2.0-0t64 | libglib2.0-0, libx11-6, libx11-xcb1, libxcb1, \
libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, \
libxcb-render-util0, libxcb-shape0, libxcb-xinerama0, libxcb-xkb1, libwayland-client0, \
libwayland-cursor0, libwayland-egl1"
SIZE="$(du -sk --exclude=DEBIAN "$ROOT" | cut -f1)"
sed -e "s/@VERSION@/$VERSION/" -e "s/@SIZE@/$SIZE/" -e "s|@MAINTAINER@|$MAINTAINER|" \
    -e "s/@LIBS@/$LIBS/" "$PACKAGING/debian/control.in" > "$ROOT/DEBIAN/control"
(cd "$ROOT" && find . -path ./DEBIAN -prune -o -type f -print0 | sort -z \
    | xargs -0 md5sum | sed 's|  \./|  |' > DEBIAN/md5sums)
chmod 0644 "$ROOT/DEBIAN/control" "$ROOT/DEBIAN/md5sums"

echo "6/6 Building the .deb…"
mkdir -p "$PROJECT/dist"
OUT="$PROJECT/dist/everstead_${VERSION}_amd64.deb"
dpkg-deb --root-owner-group -Zxz --build "$ROOT" "$OUT" >/dev/null
echo "Built $OUT ($(du -h "$OUT" | cut -f1), $((SIZE / 1024)) MB installed)."
