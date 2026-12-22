# SPDX-License-Identifier: GPL-3.0-or-later
"""System Health: read-only checks that explain how the computer is doing."""

from horizon.health.models import CheckResult, Status

__all__ = ["CheckResult", "Status"]
