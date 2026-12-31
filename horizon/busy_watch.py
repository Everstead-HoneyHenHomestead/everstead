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
- One alert per episode (Dec 31, after a script with the same 15-minute
  rule stacked a dozen notifications overnight). An episode starts with the
  alert and ends only after 5 calm checks in a row; then the alert says it has
  calmed down. While it lasts, nothing new is sent: the alert's text is
  refreshed every 30 checks (the service keeps that refresh silent). A new
  episode alerts only if the last one that alerted ended at least 60 minutes
  ago; sooner, it still shows on Health, but sends nothing.
- The processor's temperature only warns when it stays near its limit for
  several checks while the person is idle, and names the busy app if there is
  one. (At the limit itself, the Temperatures check already says so.) It works
  in episodes too, with one exception: if it reaches the safe limit during an
  episode, one more alert is sent, whatever the gap.
- Time asleep (suspended) never counts: after waking, counting starts again
  (woke()), so waking up can't send a burst of alerts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional

from horizon.system import cpu_activity
from horizon.system.cpu_temperature import CpuTemperature, format_celsius

CHECK_SECONDS = 60
IDLE_MS = 30_000
CALM_CHECKS = 5                  # calm this many checks in a row: the episode has ended
REPEAT_GAP_SECONDS = 60 * 60     # from the end of an episode that alerted to the next alert
REFRESH_CHECKS = 30              # refresh an alert's text this often during its episode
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
    key: str = ""                # "busy:<app>", "hot" or "stuck:<app>": one per episode


@dataclass(frozen=True)
class Change:
    """Something to do to an alert already shown (see BusyWatch.take_changes)."""
    kind: str                    # "refresh" (new text, silently), "calm" (it has ended) or "stop"
    key: str
    alert: Alert                 # the new text ("stop": the alert as it was)


@dataclass
class _Episode:
    alert: Alert
    notified: bool               # False: it started within the gap, so it only shows on Health
    checks: int = 0              # busy checks so far (one a minute; time asleep never counts)
    idle_checks: int = 0
    total: float = 0.0
    calm: int = 0                # calm checks in a row
    refreshed_at: int = 0        # checks at the last alert or refresh
    danger_sent: bool = False    # the one extra temperature alert at the safe limit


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
    active: dict[str, Alert] = field(default_factory=dict)     # alerts still true now
    episodes: dict[str, _Episode] = field(default_factory=dict)
    last_alert_at: dict[str, float] = field(default_factory=dict)   # or when that episode ended
    changes: list[Change] = field(default_factory=list)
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
            for key, episode in self.episodes.items():
                if episode.notified:
                    self.changes.append(Change("stop", key, episode.alert))
            self.episodes.clear()

    @property
    def enabled(self) -> bool:
        return self.sensitivity != OFF

    def woke(self) -> None:
        """The PC was asleep: busy counting starts again, so the time asleep never
        counts and waking up can't send a burst of alerts. Episodes carry on."""
        self.streaks.clear()
        self.hot_checks = 0

    def take_changes(self) -> list[Change]:
        """Refreshes and endings since the last call (feed returns new alerts)."""
        changes, self.changes = self.changes, []
        return changes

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
        for key in list(self.episodes):
            if key.startswith("busy:") and key[5:] not in busy_now:
                self._calm_check(key, now)

        for app in sorted(busy_now):
            key = "busy:" + app
            episode = self.episodes.get(key)
            if episode is not None:
                self._episode_check(key, episode, usage[app], idle)
                continue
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
            alert = self._busy_alert(app, streak.total / streak.checks, streak.checks, mostly_idle)
            episode = _Episode(alert, False, streak.checks, streak.idle_checks, streak.total,
                               refreshed_at=streak.checks)
            if self._start_episode(key, episode, now):
                new.append(episode.alert)
            del self.streaks[app]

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
                          f"its window, it's probably stuck: type \"app won't open\" in Home to close it.",
                          key="stuck:" + item.name)
            self.active["stuck:" + item.name] = alert
            alerts.append(alert)
        return alerts

    def _start_episode(self, key: str, episode: _Episode, now: float) -> bool:
        """Start an episode; True if it should alert (not within the gap)."""
        self.episodes[key] = episode
        self.active[key] = episode.alert
        if now < self.last_alert_at.get(key, float("-inf")) + REPEAT_GAP_SECONDS:
            return False
        episode.notified = True
        self.last_alert_at[key] = now
        return True

    def _episode_check(self, key: str, episode: _Episode, percent: float, idle: bool) -> None:
        """One more busy check in an episode: no new alert, a refresh now and then."""
        episode.calm = 0
        episode.checks += 1
        episode.idle_checks += 1 if idle else 0
        episode.total += percent
        if episode.checks - episode.refreshed_at >= REFRESH_CHECKS:
            episode.refreshed_at = episode.checks
            mostly_idle = episode.idle_checks * 3 >= episode.checks * 2
            episode.alert = self._busy_alert(key[5:], episode.total / episode.checks,
                                             episode.checks, mostly_idle)
            if episode.notified:
                self.changes.append(Change("refresh", key, episode.alert))
        self.active[key] = episode.alert

    def _calm_check(self, key: str, now: float) -> None:
        episode = self.episodes[key]
        episode.calm += 1
        if episode.calm < CALM_CHECKS:
            return
        del self.episodes[key]
        if not episode.notified:
            return
        self.last_alert_at[key] = now        # the gap counts from here
        if key == "hot":
            calm = Alert("hot", "", "Your processor has calmed down",
                         "Your processor has calmed down: it isn't running hot any more.", key=key)
        else:
            app = key[5:]
            minutes = max(episode.checks, 1)
            calm = Alert("busy", app, f"{app} has calmed down",
                         f"{app} has calmed down. It used "
                         f"{cpu_activity.describe_cores(episode.total / minutes)} for about "
                         f"{minutes} minutes.", episode.alert.browser, key)
        self.changes.append(Change("calm", key, calm))

    def _busy_alert(self, app: str, average: float, checks: int, mostly_idle: bool = True) -> Alert:
        browser = cpu_activity.is_browser(app)
        minutes = f"{checks} minutes"
        title = (f"{app} is working hard in the background" if browser
                 else f"{app} is keeping your processor busy")
        message = f"{app} has been using {cpu_activity.describe_cores(average)} for {minutes}"
        message += (" while you weren't using the PC." if self.idle_known and mostly_idle else ".")
        if browser:
            message += " A tab or extension is usually the cause."
        return Alert("busy", app, title, message, browser, "busy:" + app)

    def _temperature(self, usage: Mapping[str, float], reading: Optional[CpuTemperature],
                     idle: bool, now: float) -> list[Alert]:
        key = "hot"
        episode = self.episodes.get(key)
        if reading is None or not reading.hot or not idle:
            self.hot_checks = 0
            self.active.pop(key, None)
            if episode is not None:
                self._calm_check(key, now)
            return []
        if episode is not None:
            episode.calm = 0
            episode.checks += 1
            if reading.too_hot and not episode.danger_sent:
                # Clearly dangerous: one more alert, whatever the gap (Dec 31).
                episode.danger_sent = True
                episode.alert = self._hot_alert(usage, reading, episode.checks, danger=True)
                episode.refreshed_at = episode.checks
                episode.notified = True
                self.active[key] = episode.alert
                self.last_alert_at[key] = now
                return [episode.alert]
            if episode.checks - episode.refreshed_at >= REFRESH_CHECKS:
                episode.refreshed_at = episode.checks
                episode.alert = self._hot_alert(usage, reading, episode.checks,
                                                danger=episode.danger_sent)
                if episode.notified:
                    self.changes.append(Change("refresh", key, episode.alert))
            self.active[key] = episode.alert
            return []
        self.hot_checks += 1
        if self.hot_checks < TEMPERATURE_CHECKS:
            return []
        episode = _Episode(self._hot_alert(usage, reading, self.hot_checks), False,
                           self.hot_checks, refreshed_at=self.hot_checks)
        self.hot_checks = 0
        return [episode.alert] if self._start_episode(key, episode, now) else []

    def _hot_alert(self, usage: Mapping[str, float], reading: CpuTemperature, checks: int,
                   danger: bool = False) -> Alert:
        busiest = cpu_activity.ranked(usage)
        cause = busiest[0] if busiest and busiest[0][1] >= NAMED_CAUSE_PERCENT else None
        if danger:
            title = "Your processor is too hot"
            message = (f"Your processor has reached about {format_celsius(reading.celsius)}, its "
                       f"safe limit is {format_celsius(reading.safe_up_to)}. ")
        else:
            title = "Your processor is running hot"
            message = (f"Your processor has been at about {format_celsius(reading.celsius)} for "
                       f"{checks} minutes" + (" while you weren't using the PC" if self.idle_known else "")
                       + f" (safe up to {format_celsius(reading.safe_up_to)}). ")
        if cause:
            message += (f"{cause[0]} is keeping it busy, using "
                        f"{cpu_activity.describe_cores(cause[1])}.")
        else:
            message += ("Nothing is keeping it busy, so its cooling may need help: make sure "
                        "the air vents aren't blocked or full of dust.")
        return Alert("hot", cause[0] if cause else "", title, message,
                     bool(cause and cpu_activity.is_browser(cause[0])), "hot")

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
