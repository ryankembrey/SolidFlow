# SPDX-License-Identifier: LGPL-2.1-or-later
"""Bulk (flow-weighted) temperature across a pipe at a given x, for the heat tests.

The bulk temperature is ∫ρ u T dA / ∫ρ u dA over a cross-section; with constant density
that is ∫u T dA / ∫u dA, taken here on a cutting plane normal to x.
"""
import os
import re
import subprocess

from freecad.SolidFlow.foam import pipeline as P
from freecad.SolidFlow.foam.dictionaries import Raw, write


def bulk_temperature(inst, case_dir: str, x_m: float, region: str = "") -> float:
    """°C at x (m) on the latest result."""
    reg = {"region": region} if region else {}
    write(os.path.join(case_dir, "system", "gwtfBulk"), "dictionary", "gwtfBulk", {"functions": {
        "bulkUx": {"type": "components", "libs": Raw("(fieldFunctionObjects)"), "field": "U", **reg},
        "bulkTUx": {"type": "multiply", "libs": Raw("(fieldFunctionObjects)"), "fields": Raw("(T Ux)"),
                    "result": "TUx", **reg},
        "bulkCut": {"type": "surfaceFieldValue", "libs": Raw("(fieldFunctionObjects)"), "regionType": "sampledSurface",
                    "name": "bulkCut", "writeFields": False, "operation": "areaIntegrate", "fields": Raw("(TUx Ux)"),
                    "sampledSurfaceDict": {"type": "cuttingPlane", "point": Raw(f"({x_m} 0 0)"),
                                           "normal": Raw("(1 0 0)"), "interpolate": False}, **reg},
    }})
    env = P.run_env(inst)
    out = subprocess.run([P.solver_of(case_dir), "-postProcess", "-latestTime", "-dict", "system/gwtfBulk"],
                         cwd=case_dir, env=env, capture_output=True, text=True).stdout
    tux = float(re.search(r"of TUx = ([0-9.eE+-]+)", out).group(1))
    ux = float(re.search(r"of Ux = ([0-9.eE+-]+)", out).group(1))
    return tux / ux - 273.15
