# SPDX-License-Identifier: LGPL-2.1-or-later
"""LES and DES start and march: each eddy-resolving model runs a few hundred time steps of a
turbulent pipe without failing, with its fields written.

Run with:  freecadcmd tests/smoke_les.py
"""
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from case_pipe import pipe  # noqa: E402

from freecad.SolidFlow.foam import case_writer as W  # noqa: E402
from freecad.SolidFlow.foam import environment as E  # noqa: E402
from freecad.SolidFlow.foam import pipeline as P  # noqa: E402
from freecad.SolidFlow.foam import spec as S  # noqa: E402

FAILS = []
prefix = os.environ.get("CASE") or tempfile.mkdtemp(prefix="gwtf_les_")
inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
solid, fluid, patches = pipe(10.0, 100.0)
try:
    for model in ("WALE", "kOmegaSSTDES", "SpalartAllmarasDDES"):
        case = S.CaseSpec(model, 998.2, 1e-6, model,
                          [S.BoundarySpec("Inlet", S.INLET_VELOCITY, ["Inlet"], 2.0),
                           S.BoundarySpec("Outlet", S.OUTLET_PRESSURE, ["Outlet"], 0.0)],
                          [S.GoalSpec("dp", S.GOAL_PRESSURE_DROP, patches=["Inlet"], patches_b=["Outlet"])],
                          S.MeshSpec(level=1), processes=1,
                          transient=S.TransientSpec(end_time=0.02, max_courant=1.0, saves=2))
        d = os.path.join(prefix, model)
        info = W.write_case(d, case, fluid, patches)
        r = P.run_headless(inst, d, P.mesh_steps(d))
        assert r["ok"], r
        r = P.run_headless(inst, d, P.solve_steps(d, 1), info.goals, 0.01)
        ok = r["ok"] and os.path.isdir(os.path.join(d, "0.02"))
        print("PASS" if ok else "FAIL", model, "runs to 0.02 s", r["times"].get("Solving"), flush=True)
        if not ok:
            FAILS.append(model)
            print(open(os.path.join(d, "logs", "log.pimpleFoam")).read()[-1500:])
except Exception:  # noqa: BLE001
    import traceback

    traceback.print_exc()
    FAILS.append("exception")
print("FAILS:", FAILS)
print("LES", "PASS" if not FAILS else "FAIL", flush=True)
sys.stdout.flush()       # os._exit drops what print has not written yet
os._exit(0)
