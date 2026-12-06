# SPDX-License-Identifier: LGPL-2.1-or-later
"""Save the example tee (coarse mesh) for the command-line runner test.

Run with:  freecadcmd tests/cli_example.py   (writes $RUNNER_TEMP/tee.FCStd, or /tmp/tee.FCStd)
"""
import os
import sys

from freecad.SolidFlow.gui.example import make_example

study = make_example(show=False)
study.Mesh.Level = 1
study.MaxIterations = 300
study.Document.recompute()
study.Document.saveAs(os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "tee.FCStd"))
sys.stdout.flush()       # os._exit drops what print has not written yet
os._exit(0)
