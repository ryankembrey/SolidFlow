# SPDX-License-Identifier: LGPL-2.1-or-later
"""Concentration (a passive scalar) in a mixing tee, against conservation.

Clean water enters the main pipe and water carrying 100 % dye enters the branch; both leave
through the main outlet. Whatever goes in must come out, so the outlet's flow-weighted
concentration equals the inflows' flow-weighted mix, 100·Qb / (Qm + Qb), whatever the
turbulence or the mesh.

Run with:  freecadcmd tests/validate_scalar.py
Environment: GWTF_FOAM (OpenFOAM), LV (mesh level, default 2), CASE (case folder).
"""
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geometries  # noqa: E402

from freecad.SolidFlow.foam import case_writer as W  # noqa: E402
from freecad.SolidFlow.foam import environment as E  # noqa: E402
from freecad.SolidFlow.foam import monitor as M  # noqa: E402
from freecad.SolidFlow.foam import pipeline as P  # noqa: E402
from freecad.SolidFlow.foam import spec as S  # noqa: E402
from freecad.SolidFlow.geometry import fluid as G  # noqa: E402

FAILS = []


def check(ok, what):
    print("PASS" if ok else "FAIL", what, flush=True)
    if not ok:
        FAILS.append(what)


def main():
    shape, ends = geometries.tee()
    faces = geometries.end_faces(shape, ends)
    names = {"Inlet": "Inlet", "Outlet Main": "Outlet", "Outlet Branch": "Branch"}   # patch names have no spaces
    caps = {names[name]: G.caps_from_face(shape.getElement(face)) for name, face in faces.items()}
    res = G.build_fluid([shape], [c for cs in caps.values() for c in cs])
    assert res.sealed, res.message
    patches = G.assign_patches(res.shape, caps)
    V = 0.5
    case = S.CaseSpec(
        "mixing", 998.2, 1e-6, "kOmegaSST",
        [S.BoundarySpec("Main", S.INLET_VELOCITY, ["Inlet"], V, concentration=0.0),
         S.BoundarySpec("Dye", S.INLET_VELOCITY, ["Branch"], V, concentration=100.0),
         S.BoundarySpec("Out", S.OUTLET_PRESSURE, ["Outlet"], 0.0)],
        [S.GoalSpec("Qm", S.GOAL_FLOW_RATE, S.Q_VOLUME_FLOW, patches=["Inlet"]),
         S.GoalSpec("Qb", S.GOAL_FLOW_RATE, S.Q_VOLUME_FLOW, patches=["Branch"]),
         S.GoalSpec("Cout", S.GOAL_SURFACE_AVERAGE, S.Q_BULK_CONCENTRATION, patches=["Outlet"]),
         S.GoalSpec("Cavg", S.GOAL_SURFACE_AVERAGE, S.Q_CONCENTRATION, patches=["Outlet"])],
        S.MeshSpec(level=int(os.environ.get("LV", 2))), max_iterations=1500, goal_tolerance=0.002,
        scalar=S.ScalarSpec("Dye", diffusivity=1e-9))
    d = os.environ.get("CASE") or tempfile.mkdtemp(prefix="gwtf_scalar_")
    info = W.write_case(d, case, res.shape, patches)
    check(info.scalar == "Dye" and os.path.exists(os.path.join(d, "0.orig", "C")), "the case carries field C")
    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    r = P.run_headless(inst, d, P.mesh_steps(d))
    assert r["ok"], r
    r = P.run_headless(inst, d, P.solve_steps(d, 1), info.goals, case.goal_tolerance)
    check(r["ok"], f"the run finishes (stopped by goals: {r['stopped_by_goals']})")
    vals = {g["name"]: M.goal_series(d, g)[1] for g in info.goals}
    qm, qb = abs(vals["Qm"][-1]), abs(vals["Qb"][-1])
    expected = 100.0 * qb / (qm + qb)
    got = vals["Cout"][-1]
    print(f"Qm {qm:.4g} Qb {qb:.4g} m³/s; outlet {got:.3f} % against {expected:.3f} %")
    check(abs(got - expected) < 0.01 * expected, f"what comes in goes out: outlet {got:.2f} % = {expected:.2f} %")
    check(0.0 <= vals["Cavg"][-1] <= 100.0, f"the outlet's area average stays between 0 and 100 %: {vals['Cavg'][-1]:.2f}")
    latest = max((t for t in os.listdir(d) if t.replace(".", "").isdigit() and float(t) > 0), key=float)
    check(os.path.exists(os.path.join(d, latest, "C")), f"the concentration is saved with the results ({latest}/C)")


try:
    main()
except Exception:  # noqa: BLE001 - show it: freecadcmd would otherwise run the file again
    import traceback

    traceback.print_exc()
    FAILS.append("exception")
print("FAILS:", FAILS)
print("SCALAR", "PASS" if not FAILS else "FAIL", flush=True)
sys.stdout.flush()       # os._exit drops what print has not written yet
os._exit(0)
