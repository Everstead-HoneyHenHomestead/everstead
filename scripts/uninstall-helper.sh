#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Removes Everstead's root helper and its password (polkit) rule.
# Run it yourself with:  sudo scripts/uninstall-helper.sh
# Everstead keeps working; admin fixes go back to "needs a one-time setup".
set -euo pipefail

HELPER_DIR=/usr/libexec/everstead
HELPER="$HELPER_DIR/everstead-helper"
POLICY=/usr/share/polkit-1/actions/com.honeyhenhomestead.everstead.policy

if [ "$(id -u)" -ne 0 ]; then
    echo "This needs administrator rights. Run it like this:"
    echo "  sudo $0"
    exit 1
fi

# Tracker Shield: put DNS back exactly as it was and remove what Everstead
# installed for it (only if Everstead installed it), before the helper goes.
if [ -f "$HELPER" ] && [ ! -L "$HELPER" ] && { [ -e /etc/everstead/shield/installed-by-everstead ] || [ -e /etc/horizon/shield/installed-by-horizon ]; }; then
    echo "Turning off Tracker Shield and putting your normal DNS back…"
    "$HELPER" remove_tracker_shield || echo "Tracker Shield couldn't be removed completely."
fi

rm -f -- "$HELPER" "$POLICY"
if [ -d "$HELPER_DIR" ] && [ ! -L "$HELPER_DIR" ]; then
    rmdir --ignore-fail-on-non-empty -- "$HELPER_DIR"
fi

echo "Everstead's helper has been removed. Your history and settings were not touched."
