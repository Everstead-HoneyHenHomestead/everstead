# SPDX-License-Identifier: GPL-3.0-or-later
"""One rule for drive connection hiccups, shared by the Drive health cards and
Recent problems, so the two can never disagree.

An incident is one time a drive's connection failed: the kernel logs an error
("exception Emask"), the failed command and then a link reset, all for one
event, so those lines count once. For NVMe drives a controller reset counts.

- One incident, and no new connection (CRC) errors: a hiccup. Worth knowing,
  nothing to do unless it happens again.
- Two or more incidents, or new CRC errors: it repeats. Needs attention:
  usually a loose or faulty cable.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

REPEATS = 2                  # incidents that make a hiccup a real problem
CRC_FRESH_DAYS = 7           # how long new CRC errors count as "new"

ATA_RESET = re.compile(
    r"\b(ata\d+)(?:\.\d+)?: (hard resetting link|COMRESET failed|link is slow to respond|SATA link down)")
ATA_ERROR = re.compile(r"\b(ata\d+)(?:\.\d+)?: exception Emask")
NVME_RESET = re.compile(
    r"\bnvme (nvme\d+): .*(reset controller|controller is down|Device not ready|Removing after probe failure)",
    re.IGNORECASE)


def incidents_by_port(lines: Iterable[str]) -> dict[str, int]:
    """Incidents per connection ("ata3", "nvme0"): the larger of errors and resets."""
    resets: dict[str, int] = {}
    errors: dict[str, int] = {}
    for line in lines:
        for pattern, counts in ((ATA_RESET, resets), (NVME_RESET, resets), (ATA_ERROR, errors)):
            match = pattern.search(line)
            if match:
                port = match.group(1)
                counts[port] = counts.get(port, 0) + 1
                break
    return {port: max(resets.get(port, 0), errors.get(port, 0))
            for port in set(resets) | set(errors)}


def link_problems(kernel_text: str, port: str) -> int:
    """Incidents on one connection."""
    if not port or not kernel_text:
        return 0
    return incidents_by_port(kernel_text.splitlines()).get(port, 0)


def is_hiccup(incidents: int, new_crc_errors: bool) -> bool:
    """Exactly one incident and no new CRC errors: worth knowing, nothing to do."""
    return incidents == 1 and not new_crc_errors


def needs_attention(incidents: int, new_crc_errors: bool) -> bool:
    """It repeats (2+ incidents) or new CRC errors appeared."""
    return incidents >= REPEATS or new_crc_errors


def any_new_crc_errors(state_file: Path, now: float) -> bool:
    """True if Drive health saw new CRC errors on any drive in the last week
    (read-only; Drive health keeps this file)."""
    try:
        state = json.loads(Path(state_file).read_text())
        seen = state.get("crc", {}) if isinstance(state, dict) else {}
        return any(isinstance(v, dict) and v.get("changed")
                   and now - float(v["changed"]) < CRC_FRESH_DAYS * 86400
                   for v in seen.values())
    except (OSError, ValueError, TypeError, AttributeError):
        return False
