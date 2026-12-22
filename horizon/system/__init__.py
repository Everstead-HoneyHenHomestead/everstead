# SPDX-License-Identifier: GPL-3.0-or-later
"""System abstraction layer.

Everything that depends on which Linux distribution, desktop, display
server, GPU or tools are present is detected here, so the rest of
Everstead can adapt instead of assuming one particular setup.
"""

from horizon.system.system_info import (
    Distro,
    GpuInfo,
    KNOWN_TOOLS,
    SystemInfo,
    SystemSnapshot,
    system_info,
)

__all__ = [
    "Distro",
    "GpuInfo",
    "KNOWN_TOOLS",
    "SystemInfo",
    "SystemSnapshot",
    "system_info",
]
