#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Installs Everstead's root helper and its password (polkit) rule.
# Run it yourself with:  sudo scripts/install-helper.sh
# Run it again after the helper changes ("Everstead's helper needs updating").
set -euo pipefail

HELPER_DIR=/usr/libexec/everstead
HELPER="$HELPER_DIR/everstead-helper"
POLICY=/usr/share/polkit-1/actions/com.honeyhenhomestead.everstead.policy
# Before the rename (Horizon 0.5.x): removed below, so only one helper is left.
OLD_HELPER_DIR=/usr/libexec/horizon
OLD_HELPER="$OLD_HELPER_DIR/horizon-helper"
OLD_POLICY=/usr/share/polkit-1/actions/org.horizon.helper.policy

if [ "$(id -u)" -ne 0 ]; then
    echo "This needs administrator rights. Run it like this:"
    echo "  sudo $0"
    exit 1
fi

SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE_HELPER="$SOURCE/helper/everstead-helper"
SOURCE_POLICY="$SOURCE/helper/com.honeyhenhomestead.everstead.policy"

for file in "$SOURCE_HELPER" "$SOURCE_POLICY"; do
    if [ ! -f "$file" ] || [ -L "$file" ]; then
        echo "Couldn't find $file. Run this script from inside the Everstead folder."
        exit 1
    fi
done

if [ ! -x /usr/bin/python3 ]; then
    echo "Python 3 is missing (/usr/bin/python3), so the helper can't run. Nothing was installed."
    exit 1
fi
if ! command -v pkexec >/dev/null 2>&1; then
    echo "pkexec is missing (package 'pkexec' or 'policykit-1'). Nothing was installed."
    exit 1
fi

# Refuse to write through links someone may have planted.
for path in "$HELPER_DIR" "$HELPER" "$POLICY"; do
    if [ -L "$path" ]; then
        echo "$path is a link, which isn't safe. Remove it and run this again. Nothing was installed."
        exit 1
    fi
done

# Check the helper is valid Python before installing it.
/usr/bin/python3 -I -c 'import ast, sys; ast.parse(open(sys.argv[1]).read())' "$SOURCE_HELPER"

install -d -o root -g root -m 0755 "$HELPER_DIR"
install -o root -g root -m 0755 "$SOURCE_HELPER" "$HELPER"
install -o root -g root -m 0644 "$SOURCE_POLICY" "$POLICY"

# Horizon's old helper and its rule (only real files, never through a link).
for path in "$OLD_HELPER" "$OLD_POLICY"; do
    # Not one the horizon package installed: that one goes when the package does.
    if [ -f "$path" ] && [ ! -L "$path" ] && ! dpkg -S "$path" >/dev/null 2>&1; then
        rm -f -- "$path"
        echo "Removed Horizon's old $path"
    fi
done
if [ -d "$OLD_HELPER_DIR" ] && [ ! -L "$OLD_HELPER_DIR" ]; then
    rmdir --ignore-fail-on-non-empty -- "$OLD_HELPER_DIR"
fi

VERSION="$(sed -n 's/^HELPER_VERSION = "\(.*\)"$/\1/p' "$HELPER")"
echo "Everstead's helper (version $VERSION) is installed:"
echo "  $HELPER"
echo "  $POLICY"
echo "Admin fixes in Everstead will now ask for your password. Nothing else was changed."
