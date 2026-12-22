# SPDX-License-Identifier: GPL-3.0-or-later
"""Print what Everstead detects about this system: python -m horizon.system"""

import json

from horizon.system import system_info

print(json.dumps(system_info().snapshot().as_dict(), indent=2))
