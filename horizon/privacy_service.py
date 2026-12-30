# SPDX-License-Identifier: GPL-3.0-or-later
"""The Privacy dashboard for QML (Dec 14). Read-only; the only change it
offers (moving a possible password file to the Trash) goes through the action
runner's card, and Tracker Shield and Passwords have their own pages."""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from horizon.system import privacy

IN_USE_INTERVAL_MS = 4000


class PrivacyService(QObject):
    changed = Signal()
    _scanned = Signal(object)
    _usage = Signal(object)

    def __init__(self, shield: Any = None, vault: Any = None, home: Optional[Path] = None,
                 flatpaks: Optional[privacy.FlatpakPaths] = None,
                 devices: Optional[privacy.DevicePaths] = None,
                 run: Callable = privacy.run_read_only, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._home = Path(home) if home else Path.home()
        self._flatpaks = flatpaks or privacy.FlatpakPaths(home=self._home)
        self._devices = devices or privacy.DevicePaths()
        self._changes = privacy.ChangePaths(home=self._home)
        self._settings = privacy.settings_file(self._home)
        self._run = run
        self._shield, self._vault = shield, vault
        self._apps: list[dict] = []
        self._grants: dict = {}
        self._using: dict = {"camera": [], "microphone": []}
        self._mics: Optional[list] = None
        self._files: list[dict] = []
        self._loaded = False
        self._scanning = False
        self._closing = False
        self._scanned.connect(self._on_scanned)
        self._usage.connect(self._on_usage)
        for source in (shield, vault):
            signal = getattr(source, "changed", None)
            if signal is not None:
                signal.connect(self.changed)
        self._timer = QTimer(self)
        self._timer.setInterval(IN_USE_INTERVAL_MS)
        self._timer.timeout.connect(self._check_usage)

    # ------------------------------------------------------------------

    def _read(self, source: Any, name: str, default: Any) -> Any:
        try:
            value = getattr(source, name) if source is not None else default
            return value() if callable(value) else value
        except Exception:
            return default

    def _get_status(self) -> dict:
        shield = privacy.shield_section(self._read(self._shield, "status", {}) or {})
        vault = privacy.vault_section(self._read(self._vault, "screen", ""))
        apps = [dict(app, flags=[dict(f) for f in app["flags"]]) for app in self._apps]
        return {
            "loaded": self._loaded,
            "summary": privacy.summary(shield, vault, self._apps, self._files) if self._loaded
            else {"state": "checking", "count": 0, "text": "Checking…"},
            "shield": shield, "vault": vault,
            "apps": apps,
            "cameraMic": privacy.camera_mic(self._apps, self._devices, self._grants, self._using,
                                            self._mics),
            "passwordFiles": [dict(f) for f in self._files],
        }

    status = Property("QVariant", _get_status, notify=changed)

    def _get_self_view(self) -> dict:
        return privacy.self_view()

    # "What Everstead itself can see" (0.6.49).
    selfView = Property("QVariant", _get_self_view, constant=True)

    # ------------------------------------------------------------------

    @Slot()
    def refresh(self) -> None:
        """Read every app's access and the device permissions, in the background."""
        if self._scanning:
            return
        self._scanning = True
        fine = privacy.load_fine(self._settings)

        def job() -> None:
            try:
                apps = privacy.scan_apps(self._flatpaks, fine)
                files = privacy.password_files(self._home, fine)
                listing = self._run(["flatpak", "permissions", "devices"], 10)
                grants = privacy.portal_grants(listing[1]) if listing and listing[0] == 0 else {}
            except Exception as error:  # A read must never take Everstead down.
                print(f"Everstead: privacy check failed: {type(error).__name__}: {error}",
                      file=sys.stderr, flush=True)
                apps, grants, files = [], {}, []
            if not self._closing:
                self._scanned.emit((apps, grants, files))

        threading.Thread(target=job, daemon=True).start()
        self._check_usage()

    @Slot(object)
    def _on_scanned(self, result) -> None:
        self._apps, self._grants, self._files = result
        self._loaded = True
        self._scanning = False
        self.changed.emit()

    @Slot(bool)
    def watch(self, on: bool) -> None:
        """While the page is open, look every few seconds at what's using the camera or mic."""
        if on:
            self._timer.start()
            self._check_usage()
        else:
            self._timer.stop()

    def _check_usage(self) -> None:
        def job() -> None:
            result = self._run(["pw-dump"], 5)
            ok = bool(result) and result[0] == 0
            using = privacy.in_use(result[1]) if ok else {"camera": [], "microphone": []}
            mics = privacy.microphones_from_pipewire(result[1]) if ok else None
            if not self._closing:
                self._usage.emit((using, mics))

        threading.Thread(target=job, daemon=True).start()

    @Slot(object)
    def _on_usage(self, result) -> None:
        using, mics = result
        if (using, mics) != (self._using, self._mics):
            self._using, self._mics = using, mics
            self.changed.emit()

    # ------------------------------------------------------------------

    @Slot(str, result=str)
    def prepareTrash(self, path: str) -> str:
        """Save which file the card is about; returns the card's text ("" if not listed)."""
        item = next((f for f in self._files if f["path"] == path), None)
        if item is None:
            return ""
        self._changes.folder.mkdir(parents=True, exist_ok=True)
        self._changes.trash_request.write_text(json.dumps({"path": path}),
                                               encoding="utf-8")
        return (f"Move “{item['name']}” (in {item['folder']}) to the Trash. Everstead hasn't opened "
                "it. If it holds passwords, copy them into Passwords first. You can take it back "
                "out of the Trash until you empty it.")

    @Slot(str, bool)
    def markFileFine(self, path: str, fine: bool) -> None:
        """An Everstead setting only: hide (or show again) one possible password file."""
        values = set(privacy.load_fine(self._settings))
        (values.add if fine else values.discard)(f"file:{path}")
        try:
            privacy.save_fine(self._settings, values)
        except OSError:
            return
        for item in self._files:
            if item["path"] == path:
                item["fine"] = fine
        self.changed.emit()

    @Slot(str, str, bool)
    def markFine(self, app_id: str, key: str, fine: bool) -> None:
        """An Everstead setting only: hide (or show again) one suggestion."""
        values = set(privacy.load_fine(self._settings))
        item = f"{app_id}/{key}"
        if fine:
            values.add(item)
        else:
            values.discard(item)
        try:
            privacy.save_fine(self._settings, values)
        except OSError:
            return
        for app in self._apps:
            if app["id"] == app_id:
                for flag in app["flags"]:
                    if flag["key"] == key:
                        flag["fine"] = fine
                app["suggestions"] = sum(1 for f in app["flags"] if not f["normal"] and not f["fine"])
        self.changed.emit()

    @Slot()
    def shutdown(self) -> None:
        self._closing = True
        self._timer.stop()
