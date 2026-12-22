#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Tests the .deb in a throwaway Ubuntu 24.04 folder (never on this computer's
# own system, and no root needed): install horizon 0.5.x, upgrade to everstead
# (the rename, 0.6.0) with a pretend person's data and Tracker Shield on, start,
# remove, reinstall, purge.
# Uses Linux user namespaces: inside, you are a pretend root that can only
# change the throwaway folder. Downloads Ubuntu's official 24.04 base image
# (checked against its SHA256) and the packages Everstead needs.
#   packaging/test-deb.sh <work folder> <horizon_0.5.x.deb> <everstead.deb>
set -euo pipefail

WORK="$1"; OLD="$2"; NEW="$3"
BASE_URL=https://cdimage.ubuntu.com/ubuntu-base/releases/24.04/release
BASE=ubuntu-base-24.04.5-base-amd64.tar.gz
BASE_SHA=e77b6f10c2590cef872b33ee9f635a0e3fd1f57fb074c0e52b5c7f56147a0c86
mkdir -p "$WORK"
WORK="$(cd "$WORK" && pwd)"
R="$WORK/root"
PASS=0; FAIL=0
ok()   { echo "  PASS  $1"; PASS=$((PASS + 1)); }
bad()  { echo "  FAIL  $1"; FAIL=$((FAIL + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

# Runs a command as pretend root inside the throwaway system.
inside() {
    unshare -r -m -p -f bash -c '
R="$1"; shift
mount --rbind /dev "$R/dev" 2>/dev/null || true
mount -t proc proc "$R/proc"
mount -t tmpfs tmpfs "$R/tmp"
cp /etc/resolv.conf "$R/etc/resolv.conf"
exec chroot "$R" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin \
    DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LD_PRELOAD=/usr/local/lib/nochown.so \
    /bin/bash -c "$*"
' _ "$R" "$@"
}

echo "Setting up a fresh Ubuntu 24.04 folder in $WORK…"
[ -f "$WORK/$BASE" ] || curl -fsS -o "$WORK/$BASE" "$BASE_URL/$BASE"
echo "$BASE_SHA  $WORK/$BASE" | sha256sum -c --quiet
rm -rf "$R"; mkdir -p "$R"
unshare -r tar -xzf "$WORK/$BASE" -C "$R" --exclude='./dev/*' 2>/dev/null || true
printf 'APT::Sandbox::User "root";\nAPT::Install-Recommends "false";\n' > "$R/etc/apt/apt.conf.d/99throwaway"
# A user namespace maps one user only, so giving a file to another user fails
# there. This tiny library (throwaway system only) pretends it worked.
cat > "$WORK/nochown.c" <<'C'
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <sys/types.h>
#define WRAP(name, sig, args) \
  int name sig { static int (*real) sig; if (!real) real = dlsym(RTLD_NEXT, #name); \
    int r = real args; if (r != 0 && (errno == EINVAL || errno == EPERM)) { errno = 0; return 0; } return r; }
WRAP(chown, (const char *p, uid_t u, gid_t g), (p, u, g))
WRAP(lchown, (const char *p, uid_t u, gid_t g), (p, u, g))
WRAP(fchown, (int fd, uid_t u, gid_t g), (fd, u, g))
WRAP(fchownat, (int d, const char *p, uid_t u, gid_t g, int f), (d, p, u, g, f))
C
mkdir -p "$R/usr/local/lib"
gcc -shared -fPIC -O2 -o "$R/usr/local/lib/nochown.so" "$WORK/nochown.c" -ldl
cp "$OLD" "$R/root/old.deb"; cp "$NEW" "$R/root/new.deb"
OLD_VERSION="$(dpkg-deb -f "$OLD" Version)"; NEW_VERSION="$(dpkg-deb -f "$NEW" Version)"

echo "1. Install $OLD_VERSION (with its dependencies)…"
inside "apt-get update -qq >/dev/null 2>&1; apt-get install -y -qq desktop-file-utils gtk-update-icon-cache appstream >/dev/null 2>&1; apt-get install -y -qq /root/old.deb > /root/install.log 2>&1"
check "installs" "inside 'dpkg -s horizon | grep -q \"Status: install ok installed\"'"
check "version is $OLD_VERSION" "inside 'dpkg -s horizon' | grep -qx 'Version: $OLD_VERSION'"
check "start command, menu entry and icon" "[ -x '$R/usr/bin/horizon' ] && ls '$R'/usr/share/applications/*orizon.desktop >/dev/null && ls '$R'/usr/share/icons/hicolor/scalable/apps/*orizon.svg >/dev/null"
check "helper and password rule, root-owned and not writable by others" \
    "inside 'stat -c %U:%a /usr/libexec/horizon/horizon-helper /usr/share/polkit-1/actions/org.horizon.helper.policy' | tr '\n' ' ' | grep -qx 'root:755 root:644 '"
check "helper version matches the app" \
    "[ \"\$(sed -n 's/^HELPER_VERSION = \"\\(.*\\)\"\$/\\1/p' '$R/usr/libexec/horizon/horizon-helper')\" = \"\$(sed -n 's/^HELPER_VERSION = \"\\(.*\\)\"\$/\\1/p' '$R/usr/lib/horizon/horizon/actions/setup.py')\" ]"
check "no missing system libraries for the Qt parts Horizon uses" \
    "! inside 'cd /usr/lib/horizon/lib/PySide6 && ldd Qt/lib/libQt6{Core,Gui,Qml,Quick,QuickControls2,DBus,Network,Widgets,WaylandClient,XcbQpa}.so.6 *.so Qt/plugins/platforms/*.so Qt/qml/QtQuick/Controls/*.so 2>/dev/null' | grep -q 'not found'"
check "the desktop entry is valid" "inside 'apt-get install -y -qq desktop-file-utils >/dev/null 2>&1; desktop-file-validate /usr/share/applications/*orizon.desktop'"
inside "mkdir -p /tmp/x; XDG_RUNTIME_DIR=/tmp/x XDG_CONFIG_HOME=/tmp/x/c XDG_DATA_HOME=/tmp/x/d XDG_STATE_HOME=/tmp/x/s XDG_CACHE_HOME=/tmp/x/k QT_QPA_PLATFORM=offscreen timeout 25 horizon > /root/start.log 2>&1; echo \$? > /root/start.code" || true
check "Horizon starts and keeps running (no screen; stopped after 25 s)" "grep -qx 124 '$R/root/start.code'"
# Start the installed copy again and check its main window really loaded.
cat > "$R/root/smoke.py" <<'PY'
import gc, runpy, sys
sys.path[:0] = ["/usr/lib/horizon/lib", "/usr/lib/horizon"]   # as "python3 main.py" would
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication
original = QGuiApplication.exec
def fake_exec(app=None):
    def done():
        from PySide6.QtQml import QQmlApplicationEngine
        engines = [o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine)]
        roots = engines[0].rootObjects() if engines else []
        print("HORIZON-SMOKE windows=%d" % len(roots), flush=True)
        QGuiApplication.instance().quit()
    QTimer.singleShot(4000, done)
    return original()
QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["/usr/lib/horizon/main.py"]
runpy.run_path("/usr/lib/horizon/main.py", run_name="__main__")
PY
inside "mkdir -p /tmp/y; XDG_RUNTIME_DIR=/tmp/y XDG_CONFIG_HOME=/tmp/y/c XDG_DATA_HOME=/tmp/y/d XDG_STATE_HOME=/tmp/y/s XDG_CACHE_HOME=/tmp/y/k QT_QPA_PLATFORM=offscreen timeout 60 python3 -s /root/smoke.py > /root/smoke.log 2>&1" || true
check "the main window loads" "grep -q 'HORIZON-SMOKE windows=1' '$R/root/smoke.log'"
check "no Python or QML errors while starting" "! grep -E 'Traceback|ModuleNotFoundError|ImportError|qrc:|\\.qml:[0-9]+' '$R/root/start.log' '$R/root/smoke.log'"

echo "2. Upgrade to everstead $NEW_VERSION (Tracker Shield on, a person's data in place)…"
# A pretend dnscrypt-proxy package (so dpkg's trigger for it really fires), a
# pretend desktop session for the uninstall notification, and pretend systemctl /
# resolvectl / runuser (there is no systemd in here). Throwaway system only.
inside "set -e
getent passwd 1000 >/dev/null || echo 'sam:x:1000:1000::/home/sam:/bin/sh' >> /etc/passwd
mkdir -p /root/fakednscrypt/DEBIAN /root/fakednscrypt/usr/sbin /run/user/1000
printf 'Package: dnscrypt-proxy\nVersion: 9.9-pretend\nArchitecture: all\nMaintainer: Test <test@example.org>\nDescription: pretend dnscrypt-proxy\n pretend\n' > /root/fakednscrypt/DEBIAN/control
printf '#!/bin/sh\nexit 0\n' > /root/fakednscrypt/usr/sbin/dnscrypt-proxy
chmod 755 /root/fakednscrypt/usr/sbin/dnscrypt-proxy
dpkg-deb -b /root/fakednscrypt /root/fakednscrypt.deb >/dev/null
dpkg -i /root/fakednscrypt.deb >/dev/null
touch /run/user/1000/bus
printf '#!/bin/sh\necho \"\$@\" >> /root/notify.log\n' > /usr/sbin/runuser
for t in systemctl resolvectl; do printf '#!/bin/sh\necho example.com: 93.184.215.14\nexit 0\n' > /usr/bin/\$t; chmod 755 /usr/bin/\$t; done
chmod 755 /usr/sbin/runuser
[ -e /usr/bin/gdbus ] || { printf '#!/bin/sh\nexit 0\n' > /usr/bin/gdbus; chmod 755 /usr/bin/gdbus; }"
# Pretend Horizon had turned Tracker Shield on and installed dnscrypt-proxy. Horizon's
# files start with its header line; the helper deletes nothing without it.
inside "H=\"# Made by Horizon's Tracker Shield.\"
mkdir -p /etc/systemd/resolved.conf.d /etc/horizon/shield /var/lib/horizon/shield
printf '%s\\n[Resolve]\\nDNS=127.0.2.1\\n' \"\$H\" > /etc/systemd/resolved.conf.d/90-horizon-shield.conf
for f in /etc/horizon/shield/installed-by-horizon /etc/horizon/shield/dnscrypt-proxy.toml; do echo \"\$H\" > \$f; done
touch /var/lib/horizon/shield/blocked-names.txt
echo '{\"points\": [\"2026-12-01_10-00-00\"]}' > /var/lib/horizon/update-restore-points.json"
# A pretend person's Horizon data (test data only, never anyone's real files).
S="$R/home/sam"
mkdir -p "$S/.config/horizon" "$S/.config/Project Horizon" "$S/.local/share/horizon/vault" \
    "$S/.local/share/horizon/private/abc" "$S/.local/state/horizon" "$S/.config/autostart"
echo 'pretend vault' > "$S/.local/share/horizon/vault/vault.kdbx"
echo "{\"backup\": \"/home/sam/.local/share/horizon/vault/backups\"}" > "$S/.local/share/horizon/vault/settings.json"
head -c 100000 /dev/zero > "$S/.local/share/horizon/private/abc/gocryptfs.diriv"
echo '{"fine": []}' > "$S/.config/horizon/privacy.json"
echo '{"provider": "quad9"}' > "$S/.local/state/horizon/tracker_shield.json"
printf '[welcome]\ndone=true\n' > "$S/.config/Project Horizon/Project Horizon.conf"
printf '[Desktop Entry]\nType=Application\nName=Horizon\nExec=horizon --tray\nX-Horizon-Autostart=true\n' > "$S/.config/autostart/horizon.desktop"
echo '{"time": "2026-12-10T09:00:00+0000", "timestamp": 1796893200, "action": "turn_on_tracker_shield", "title": "Turn on Tracker Shield", "result": "done", "message": "Tracker Shield is on.", "restore_point": false}' > "$S/.local/share/horizon/history.jsonl"
: > "$R/root/notify.log"
inside "apt-get install -y -qq /root/new.deb > /root/upgrade.log 2>&1"
check "everstead $NEW_VERSION replaces horizon" \
    "inside 'dpkg -s everstead' | grep -qx 'Version: $NEW_VERSION' && ! inside 'dpkg -s horizon 2>/dev/null | grep -q \"Status: install ok installed\"'"
check "Horizon's app, helper and password rule are gone" \
    "[ ! -e '$R/usr/lib/horizon' ] && [ ! -e '$R/usr/libexec/horizon' ] && [ ! -e '$R/usr/share/polkit-1/actions/org.horizon.helper.policy' ] && [ ! -e '$R/usr/share/applications/com.honeyhenhomestead.Horizon.desktop' ]"
check "Everstead's helper and password rule, root-owned and not writable by others" \
    "inside 'stat -c %U:%a /usr/libexec/everstead/everstead-helper /usr/share/polkit-1/actions/com.honeyhenhomestead.everstead.policy' | tr '\n' ' ' | grep -qx 'root:755 root:644 '"
check "the password rule has one rule per action and no catch-all" \
    "! grep -q 'org.horizon' '$R/usr/share/polkit-1/actions/com.honeyhenhomestead.everstead.policy' && [ \"\$(grep -c '<action id=\"com.honeyhenhomestead.everstead\\.' '$R/usr/share/polkit-1/actions/com.honeyhenhomestead.everstead.policy')\" -gt 5 ] && ! grep -q 'everstead\\.\\*' '$R/usr/share/polkit-1/actions/com.honeyhenhomestead.everstead.policy'"
check "helper version matches the app" \
    "[ \"\$(sed -n 's/^HELPER_VERSION = \"\\(.*\\)\"\$/\\1/p' '$R/usr/libexec/everstead/everstead-helper')\" = \"\$(sed -n 's/^HELPER_VERSION = \"\\(.*\\)\"\$/\\1/p' '$R/opt/everstead/horizon/actions/setup.py')\" ]"
check "the everstead command, and horizon still works (a link, for 0.6.x)" \
    "[ -x '$R/usr/bin/everstead' ] && [ \"\$(readlink '$R/usr/bin/horizon')\" = everstead ]"
check "Horizon's Tracker Shield was switched off (its uninstall)" \
    "[ ! -e '$R/etc/systemd/resolved.conf.d/90-horizon-shield.conf' ] && [ ! -e '$R/etc/horizon/shield/dnscrypt-proxy.toml' ]"
check "the person was told on their desktop" "grep -q 'org.freedesktop.Notifications.Notify' '$R/root/notify.log'"
check "the note that dnscrypt-proxy came with Tracker Shield moved to Everstead" \
    "[ -f '$R/etc/everstead/shield/installed-by-everstead' ] && [ ! -e '$R/etc/horizon' ]"
check "the record of “before updates” restore points moved to Everstead" \
    "grep -q '2026-12-01_10-00-00' '$R/var/lib/everstead/update-restore-points.json' && [ ! -e '$R/var/lib/horizon' ]"
check "the person's files are untouched by the package" "grep -qx 'pretend vault' '$S/.local/share/horizon/vault/vault.kdbx' && [ ! -e '$S/.local/share/everstead' ]"
ID=com.honeyhenhomestead.Everstead
check "menu entry, icons and AppStream file use Everstead's id" \
    "[ -f '$R/usr/share/applications/$ID.desktop' ] && [ -f '$R/usr/share/icons/hicolor/scalable/apps/$ID.svg' ] && [ -f '$R/usr/share/icons/hicolor/48x48/apps/$ID.png' ] && [ -f '$R/usr/share/metainfo/$ID.metainfo.xml' ]"
check "the menu entry is valid" "inside 'desktop-file-validate /usr/share/applications/$ID.desktop'"
check "the AppStream file is valid (appstreamcli)" "inside 'appstreamcli validate --no-net /usr/share/metainfo/$ID.metainfo.xml' > '$R/root/appstream.log' 2>&1"
check "the system's app catalogue lists Everstead (what the Software app reads)" \
    "inside 'appstreamcli refresh-cache --force >/dev/null 2>&1; appstreamcli get $ID' > '$R/root/ascache.log' 2>&1 && grep -q 'Identifier: $ID' '$R/root/ascache.log' && grep -q 'Name: Everstead' '$R/root/ascache.log'"
check "the catalogue links Everstead to its package (so Software can uninstall it)" \
    "inside 'appstreamcli get --details $ID' | grep -qx 'Package: everstead'"
check "the icon cache knows Everstead's icon" "grep -qa '$ID' '$R/usr/share/icons/hicolor/icon-theme.cache'"
check "no missing system libraries for the Qt parts Everstead uses" \
    "! inside 'cd /opt/everstead/lib/PySide6 && ldd Qt/lib/libQt6{Core,Gui,Qml,Quick,QuickControls2,DBus,Network,Widgets,WaylandClient,XcbQpa}.so.6 *.so Qt/plugins/platforms/*.so Qt/qml/QtQuick/Controls/*.so 2>/dev/null' | grep -q 'not found'"

echo "3. Everstead's first start moves the person's things across…"
inside "mkdir -p /tmp/z; HOME=/home/sam XDG_RUNTIME_DIR=/tmp/z HORIZON_NO_KEYRING=1 QT_QPA_PLATFORM=offscreen timeout 25 everstead > /root/start.log 2>&1; echo \$? > /root/start.code" || true
check "Everstead starts and keeps running (no screen; stopped after 25 s)" "grep -qx 124 '$R/root/start.code'"
check "the vault, settings and history are in Everstead's folders" \
    "grep -qx 'pretend vault' '$S/.local/share/everstead/vault/vault.kdbx' && [ -f '$S/.config/everstead/privacy.json' ] && grep -q 'done=true' '$S/.config/Everstead/Everstead.conf' && grep -q turn_on_tracker_shield '$S/.local/share/everstead/history.jsonl'"
check "a path inside a record points at the new folder" "grep -q '/home/sam/.local/share/everstead/vault/backups' '$S/.local/share/everstead/vault/settings.json'"
check "big encrypted files are hard links (no extra disk space)" \
    "[ \"\$(stat -c %i '$S/.local/share/horizon/private/abc/gocryptfs.diriv')\" = \"\$(stat -c %i '$S/.local/share/everstead/private/abc/gocryptfs.diriv')\" ]"
check "Horizon's folders are kept until the person removes them" \
    "grep -qx 'pretend vault' '$S/.local/share/horizon/vault/vault.kdbx' && [ -d '$S/.config/horizon' ] && [ -f '$S/.config/Project Horizon/Project Horizon.conf' ]"
check "History says Horizon is now called Everstead" "grep -q '\"action\": \"rename_to_everstead\"' '$S/.local/share/everstead/history.jsonl'"
check "the start-up entry moved to Everstead" \
    "[ ! -e '$S/.config/autostart/horizon.desktop' ] && grep -q 'X-Everstead-Autostart=true' '$S/.config/autostart/everstead.desktop'"
check "Tracker Shield page offers to turn it back on" "grep -q '\"fell_back\": \"renamed\"' '$S/.local/state/everstead/tracker_shield.json'"
inside "HOME=/home/sam XDG_RUNTIME_DIR=/tmp/z HORIZON_NO_KEYRING=1 QT_QPA_PLATFORM=offscreen timeout 25 everstead > /root/start2.log 2>&1" || true
check "a second start changes nothing (one History note)" "[ \"\$(grep -c rename_to_everstead '$S/.local/share/everstead/history.jsonl')\" = 1 ]"
# Start the installed copy again and check its main window really loaded.
cat > "$R/root/smoke.py" <<'PY'
import gc, runpy, sys
sys.path[:0] = ["/opt/everstead/lib", "/opt/everstead"]   # as "python3 main.py" would
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication
original = QGuiApplication.exec
def fake_exec(app=None):
    def done():
        from PySide6.QtQml import QQmlApplicationEngine
        engines = [o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine)]
        roots = engines[0].rootObjects() if engines else []
        print("EVERSTEAD-SMOKE windows=%d" % len(roots), flush=True)
        QGuiApplication.instance().quit()
    QTimer.singleShot(4000, done)
    return original()
QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["/opt/everstead/main.py"]
runpy.run_path("/opt/everstead/main.py", run_name="__main__")
PY
inside "HOME=/home/sam XDG_RUNTIME_DIR=/tmp/z HORIZON_NO_KEYRING=1 QT_QPA_PLATFORM=offscreen timeout 60 python3 -s /root/smoke.py > /root/smoke.log 2>&1" || true
check "the main window loads" "grep -q 'EVERSTEAD-SMOKE windows=1' '$R/root/smoke.log'"
check "no Python or QML errors while starting" "! grep -E 'Traceback|ModuleNotFoundError|ImportError|qrc:|\\.qml:[0-9]+' '$R/root/start.log' '$R/root/start2.log' '$R/root/smoke.log'"

echo "4. Remove (apt remove)…"
inside "apt-get remove -y -qq everstead > /root/remove.log 2>&1"
check "removed" "! inside 'dpkg -s everstead 2>/dev/null | grep -q \"Status: install ok installed\"'"
check "app, helper, password rule, menu entry and both commands are gone" \
    "[ ! -e '$R/opt/everstead' ] && [ ! -e '$R/usr/libexec/everstead' ] && [ ! -e '$R/usr/share/polkit-1/actions/com.honeyhenhomestead.everstead.policy' ] && [ ! -e '$R/usr/share/applications/$ID.desktop' ] && [ ! -e '$R/usr/share/metainfo/$ID.metainfo.xml' ] && [ ! -e '$R/usr/bin/everstead' ] && [ ! -L '$R/usr/bin/horizon' ]"
check "the note that Everstead installed dnscrypt-proxy is kept" "[ -f '$R/etc/everstead/shield/installed-by-everstead' ]"
check "the restore-point record is kept until purge" "[ -f '$R/var/lib/everstead/update-restore-points.json' ]"
check "the person's files are untouched" "grep -qx 'pretend vault' '$S/.local/share/everstead/vault/vault.kdbx'"

echo "5. Reinstall and turn Tracker Shield on again…"
inside "apt-get install -y -qq /root/new.deb > /root/reinstall.log 2>&1"
check "reinstalls" "inside 'dpkg -s everstead' | grep -qx 'Status: install ok installed'"
inside "PKEXEC_UID=1000 /usr/libexec/everstead/everstead-helper turn_on_tracker_shield > /root/turnon.log 2>&1" || true
check "Everstead uses its own dnscrypt-proxy (Tracker Shield is on)" \
    "grep -q 'Tracker Shield is on' '$R/root/turnon.log' && ! grep -q 'already installed on this PC before Everstead' '$R/root/turnon.log' && head -1 '$R/etc/systemd/resolved.conf.d/90-everstead-shield.conf' | grep -qx \"# Made by Everstead's Tracker Shield.\""
inside "PKEXEC_UID=1000 /usr/libexec/everstead/everstead-helper turn_off_tracker_shield > /root/turnoff.log 2>&1" || true
check "Off puts DNS back" "grep -q 'exactly how it was' '$R/root/turnoff.log' && [ ! -e '$R/etc/systemd/resolved.conf.d/90-everstead-shield.conf' ]"

echo "6. Purge (apt purge)…"
inside "apt-get purge -y -qq everstead > /root/purge.log 2>&1"
check "Everstead's system files are gone, the note too" "[ ! -e '$R/etc/everstead' ] && [ ! -e '$R/var/lib/everstead' ]"
check "the person's files are still untouched" "grep -qx 'pretend vault' '$S/.local/share/everstead/vault/vault.kdbx'"
check "nothing of Everstead or Horizon left in dpkg's list" "! inside 'dpkg -l everstead horizon 2>/dev/null' | grep -qE '^[a-z][a-z] *(everstead|horizon) '"

echo "7. dnscrypt-proxy removed while Everstead is installed…"
inside "apt-get install -y -qq /root/new.deb > /root/install3.log 2>&1
mkdir -p /etc/everstead/shield && echo \"# Made by Everstead's Tracker Shield.\" > /etc/everstead/shield/installed-by-everstead
apt-get purge -y -qq dnscrypt-proxy > /root/dnspurge.log 2>&1"
check "the out-of-date note is dropped (dpkg trigger)" "[ ! -e '$R/etc/everstead/shield/installed-by-everstead' ]"
inside "apt-get purge -y -qq everstead >/dev/null 2>&1"

echo "Lintian (Debian's package checker), installed in the throwaway system…"
inside "apt-get install -y -qq lintian >/dev/null 2>&1; lintian --no-tag-display-limit /root/new.deb" > "$WORK/lintian.txt" 2>&1 || true
echo "  $(grep -c '^E:' "$WORK/lintian.txt" || true) errors, $(grep -c '^W:' "$WORK/lintian.txt" || true) warnings (full list: $WORK/lintian.txt)"

echo "Result: $PASS passed, $FAIL failed."
[ "$FAIL" -eq 0 ]
