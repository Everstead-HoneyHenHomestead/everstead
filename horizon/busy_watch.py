# SPDX-License-Identifier: GPL-3.0-or-later
"""The rules of Health's background app watch (Dec 20). No Qt, no files:
the service feeds in one measurement a minute and gets back what to say.

- An app counts as busy when it uses more than the sensitivity's limit (all of
  its processes together, 100 % = one processor core).
- It alerts only when the app has been busy for several checks in a row while
  the person was mostly idle (no keyboard or mouse for at least 30 seconds at
  two out of three of those checks). Someone editing a video knows the PC is
  busy; the point is the browser tab working away unnoticed.
- Even while the person is using the PC, an app busy past the limit for 15
  checks in a row is named (0.6.22: five stuck LocalSends used five cores for
  an hour, but the person was at the keyboard, so nothing was said).
- An app Everstead opened that keeps a core busy for 3 minutes is named
  whatever the sensitivity (unless Off): it may have started with no window
  (horizon/system/launch_guard.py).
- After an alert about an app, that app stays quiet for 15 minutes.
- The processor's temperature only warns when it stays near its limit for
  several checks while the person is idle, and names the busy app if there is
  one. (At the limit itself, the Temperatures check already says so.)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional

from horizon.system import cpu_activity
from horizon.system.cpu_temperature import CpuTemperature, format_celsius

CHECK_SECONDS = 60
IDLE_MS = 30_000
QUIET_SECONDS = 15 * 60
TEMPERATURE_QUIET_SECONDS = 30 * 60
TEMPERATURE_CHECKS = 3
LONG_CHECKS = 15                 # busy this long: say so even while the PC is in use
NAMED_CAUSE_PERCENT = 50.0       # an app this busy is named as the likely cause

OFF, LOW, NORMAL, HIGH = "off", "low", "normal", "high"
SENSITIVITIES = (OFF, LOW, NORMAL, HIGH)
DEFAULT_SENSITIVITY = NORMAL


@dataclass(frozen=True)
class Limits:
    percent: float     # busier than this (100 = one core)
    checks: int        # for this many checks (about a minute each)


LIMITS = {
    LOW: Limits(200.0, 5),       # 2 cores for 5 minutes
    NORMAL: Limits(150.0, 3),    # 1½ cores for 3 minutes (browser-cpu-watch's numbers)
    HIGH: Limits(100.0, 3),      # 1 core for 3 minutes
}

HELP_TOPIC = "Finding a busy browser tab"
HELP_BUTTON = "Show me how to find the tab"


@dataclass(frozen=True)
class Alert:
    kind: str                    # "busy" or "hot"
    app: str                     # the busy app ("" for heat with no busy app)
    title: str
    message: str
    browser: bool = False


@dataclass
class _Streak:
    checks: int = 0
    idle_checks: int = 0
    peak: float = 0.0
    total: float = 0.0


@dataclass
class BusyWatch:
    """Feed it one measurement a minute; it says when to tell the person."""

    sensitivity: str = DEFAULT_SENSITIVITY
    streaks: dict[str, _Streak] = field(default_factory=dict)
    quiet_until: dict[str, float] = field(default_factory=dict)
    active: dict[str, Alert] = field(default_factory=dict)     # alerts still true now
    hot_checks: int = 0
    last_usage: dict[str, float] = field(default_factory=dict)
    last_temperature: Optional[CpuTemperature] = None
    idle_known: bool = True

    def set_sensitivity(self, value: str) -> None:
        value = value if value in SENSITIVITIES else DEFAULT_SENSITIVITY
        if value != self.sensitivity:
            self.sensitivity = value
            self.streaks.clear()
            self.active.clear()
            self.hot_checks = 0

    @property
    def enabled(self) -> bool:
        return self.sensitivity != OFF

    def feed(self, usage: Mapping[str, float], idle_ms: Optional[int], now: float,
             temperature: Optional[CpuTemperature] = None) -> list[Alert]:
        """One check's measurement. Returns the alerts to show now (usually none)."""
        self.last_usage = dict(usage)
        self.last_temperature = temperature
        if not self.enabled:
            return []
        self.idle_known = idle_ms is not None
        idle = idle_ms is None or idle_ms >= IDLE_MS
        limits = LIMITS[self.sensitivity]
        new: list[Alert] = []

        busy_now = {app for app, percent in usage.items() if percent > limits.percent}
        for app in list(self.streaks):
            if app not in busy_now:
                del self.streaks[app]
        for app in list(self.active):
            if app.startswith("busy:") and app[5:] not in busy_now:
                del self.active[app]

        for app in sorted(busy_now):
            streak = self.streaks.setdefault(app, _Streak())
            streak.checks += 1
            streak.idle_checks += 1 if idle else 0
            streak.peak = max(streak.peak, usage[app])
            streak.total += usage[app]
            if streak.checks < limits.checks:
                continue
            mostly_idle = streak.idle_checks * 3 >= streak.checks * 2
            if not mostly_idle and streak.checks < LONG_CHECKS:
                continue
            if now < self.quiet_until.get(app, 0):
                continue
            alert = self._busy_alert(app, streak.total / streak.checks, streak.checks, mostly_idle)
            self.active["busy:" + app] = alert
            self.quiet_until[app] = now + QUIET_SECONDS
            new.append(alert)
            self.streaks[app] = _Streak()

        new.extend(self._temperature(usage, temperature, idle, now))
        return new

    # ------------------------------------------------------------------

    def feed_stuck(self, news, still: set, now: float) -> list[Alert]:
        """Apps Everstead opened that keep a core busy (from LaunchGuard.sample)."""
        for key in list(self.active):
            if key.startswith("stuck:") and key[6:] not in still:
                del self.active[key]
        if not self.enabled:
            return []
        alerts = []
        for item in news:
            alert = Alert("busy", item.name, f"{item.name} may be stuck",
                          f"{item.name}, which you opened from Everstead about {item.minutes} minutes ago, has "
                          f"kept {cpu_activity.describe_cores(item.percent)} busy ever since. If you can't see "
                          f"its window, it's probably stuck: type \"app won't open\" in Home to close it.")
            self.active["stuck:" + item.name] = alert
            alerts.append(alert)
        return alerts

    def _busy_alert(self, app: str, average: float, checks: int, mostly_idle: bool = True) -> Alert:
        browser = cpu_activity.is_browser(app)
        minutes = f"{checks} minutes"
        title = (f"{app} is working hard in the background" if browser
                 else f"{app} is keeping your processor busy")
        message = f"{app} has been using {cpu_activity.describe_cores(average)} for {minutes}"
        message += (" while you weren't using the PC." if self.idle_known and mostly_idle else ".")
        if browser:
            message += " A tab or extension is usually the cause."
        return Alert("busy", app, title, message, browser)

    def _temperature(self, usage: Mapping[str, float], reading: Optional[CpuTemperature],
                     idle: bool, now: float) -> list[Alert]:
        if reading is None or not reading.hot or not idle:
            self.hot_checks = 0
            self.active.pop("hot", None)
            return []
        self.hot_checks += 1
        if self.hot_checks < TEMPERATURE_CHECKS or now < self.quiet_until.get("hot", 0):
            return []
        busiest = cpu_activity.ranked(usage)
        cause = busiest[0] if busiest and busiest[0][1] >= NAMED_CAUSE_PERCENT else None
        message = (f"Your processor has been at about {format_celsius(reading.celsius)} for "
                   f"{self.hot_checks} minutes" + (" while you weren't using the PC" if self.idle_known else "")
                   + f" (safe up to {format_celsius(reading.safe_up_to)}). ")
        if cause:
            message += (f"{cause[0]} is keeping it busy, using "
                        f"{cpu_activity.describe_cores(cause[1])}.")
        else:
            message += ("Nothing is keeping it busy, so its cooling may need help: make sure "
                        "the air vents aren't blocked or full of dust.")
        alert = Alert("hot", cause[0] if cause else "", "Your processor is running hot", message,
                      bool(cause and cpu_activity.is_browser(cause[0])))
        self.active["hot"] = alert
        self.quiet_until["hot"] = now + TEMPERATURE_QUIET_SECONDS
        self.hot_checks = 0
        return [alert]

    # ------------------------------------------------------------------
    # What Health shows
    # ------------------------------------------------------------------

    @property
    def alerting(self) -> bool:
        return self.enabled and bool(self.active)

    @property
    def hot_alert(self) -> Optional[Alert]:
        return self.active.get("hot") if self.enabled else None

    def busy_alerts(self) -> list[Alert]:
        return ([a for key, a in self.active.items() if key.startswith(("busy:", "stuck:"))]
                if self.enabled else [])


def busiest_lines(usage: Mapping[str, float], limit: int = 3, at_least: float = 10.0) -> list[str]:
    """'Chrome: about 2 processor cores' for the busiest apps (for "Show details")."""
    return [f"{app}: {cpu_activity.describe_cores(percent)}"
            for app, percent in cpu_activity.ranked(usage)[:limit] if percent >= at_least]
