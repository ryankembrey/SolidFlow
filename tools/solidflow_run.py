# SPDX-License-Identifier: LGPL-2.1-or-later
"""Run the Solid Flow studies of FreeCAD documents from a shell, with no window.

    freecadcmd tools/solidflow_run.py --pass valve.FCStd json=results.json

See ``freecad.SolidFlow.api.USAGE`` for the options.
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from freecad.SolidFlow import api  # noqa: E402

status = 2
try:
    status = api.main()
except Exception:  # noqa: BLE001 - say what went wrong; freecadcmd would otherwise run the file again
    import traceback

    traceback.print_exc()
    status = 1
sys.stdout.flush()
os._exit(status)
