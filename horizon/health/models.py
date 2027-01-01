# SPDX-License-Identifier: GPL-3.0-or-later
"""Data types for System Health: a check's status and its result."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable


class Status(Enum):
    """How a check turned out, from best to "couldn't tell"."""

    OK = "ok"
    ATTENTION = "attention"
    PROBLEM = "problem"
    UNKNOWN = "unknown"


# Problems first, then things to look at, then things we couldn't check,
# then everything that is fine.
STATUS_RANK = {
    Status.PROBLEM: 0,
    Status.ATTENTION: 1,
    Status.UNKNOWN: 2,
    Status.OK: 3,
}


@dataclass(frozen=True)
class CheckResult:
    """The plain-language outcome of one health check."""

    id: str
    title: str
    status: Status
    summary: str
    details: str = ""
    action_ids: tuple[str, ...] = ()
    page: str = ""          # an Everstead page the card links to, e.g. "recentProblems"
    # What's behind the summary, so a dismissed item comes back when that changes
    # (0.6.49): "items" (names, e.g. failed services), "free_bytes", "security".
    facts: dict = field(default_factory=dict, compare=False, hash=False)

    def to_dict(self) -> dict:
        """A plain dictionary for QML."""
        return {
            "id": self.id,
            "title": self.title,
            "status": self.status.value,
            "summary": self.summary,
            "details": self.details,
            "actionIds": list(self.action_ids),
            "page": self.page,
            "facts": dict(self.facts),
        }


def worse(a: Status, b: Status) -> Status:
    """Return whichever of two statuses is more serious (UNKNOWN counts as least)."""
    order = {Status.UNKNOWN: 0, Status.OK: 1, Status.ATTENTION: 2, Status.PROBLEM: 3}
    return a if order[a] >= order[b] else b


def overall_status(results: Iterable[CheckResult]) -> Status:
    """PROBLEM if any check is a problem, else ATTENTION if any needs a look, else OK."""
    statuses = {result.status for result in results}
    if Status.PROBLEM in statuses:
        return Status.PROBLEM
    if Status.ATTENTION in statuses:
        return Status.ATTENTION
    return Status.OK


def headline(results: Iterable[CheckResult]) -> str:
    """One plain-language sentence describing the computer's overall health."""
    results = list(results)
    problems = sum(1 for r in results if r.status is Status.PROBLEM)
    attention = sum(1 for r in results if r.status is Status.ATTENTION)

    if problems:
        if problems == 1:
            return "1 problem needs your attention."
        return f"{problems} problems need your attention."
    if attention:
        things = "1 thing" if attention == 1 else f"{attention} things"
        return f"Your computer is fine, but {things} could use a look."
    return "Your computer is in good shape."


def short_summary(results: Iterable[CheckResult]) -> str:
    """A few words for the Home card, e.g. "2 things to look at"."""
    results = list(results)
    problems = sum(1 for r in results if r.status is Status.PROBLEM)
    attention = sum(1 for r in results if r.status is Status.ATTENTION)

    if problems:
        return "1 problem to fix" if problems == 1 else f"{problems} problems to fix"
    if attention:
        return "1 thing to look at" if attention == 1 else f"{attention} things to look at"
    return "All good"
