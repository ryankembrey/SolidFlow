# SPDX-License-Identifier: LGPL-2.1-or-later
"""Gate 0: laminar pipe pressure drop against Hagen-Poiseuille.

Run with:  freecadcmd tests/validate_pipe.py  [mesh level] [cores]
Environment: GWTF_FOAM=<conda prefix or bashrc> selects OpenFOAM.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from case_pipe import pipe  # noqa: E402

from freecad.SolidFlow.foam import case_writer as W  # noqa: E402
from freecad.SolidFlow.foam import environment as E  # noqa: E402
from freecad.SolidFlow.foam import monitor as M  # noqa: E402
from freecad.SolidFlow.foam import pipeline as P  # noqa: E402
from freecad.SolidFlow.foam import spec as S  # noqa: E402

args = [a for a in os.environ.get("GWTF_ARGS", "").split() if a]
level = int(args[0]) if args else 3
cores = int(args[1]) if len(args) > 1 else 1

D, L = 10.0, 500.0           # mm
rho, nu = 998.2, 1.0e-6      # water-like
Re = 50.0
V = Re * nu / (D * 1e-3)
x1, x2 = 200.0, 400.0
expected = 32 * rho * nu * V * (x2 - x1) * 1e-3 / (D * 1e-3) ** 2

foam = os.environ.get("GWTF_FOAM", "/opt/envs/foam")
kind, loc = E.kind_of_path(foam)
inst = E.load(kind, loc)
assert not inst.error, inst.error

solid, fluid, patches = pipe(D, L)
case = S.CaseSpec(
    name="pipe", density=rho, viscosity=nu, turbulence="laminar",
    boundaries=[S.BoundarySpec("Inlet", S.INLET_VELOCITY, ["Inlet"], V),
                S.BoundarySpec("Outlet", S.OUTLET_PRESSURE, ["Outlet"], 0.0)],
    goals=[S.GoalSpec("p1", S.GOAL_POINT, S.Q_PRESSURE, point=(x1 * 1e-3, 0, 0)),
           S.GoalSpec("p2", S.GOAL_POINT, S.Q_PRESSURE, point=(x2 * 1e-3, 0, 0)),
           S.GoalSpec("dp", S.GOAL_PRESSURE_DROP, patches=["Inlet"], patches_b=["Outlet"])],
    mesh=S.MeshSpec(level=level, boundary_layers=os.environ.get("GWTF_LAYERS", "1") == "1"),
    max_iterations=int(os.environ.get("GWTF_MAXIT", 3000)), processes=cores,
    goal_tolerance=float(os.environ.get("GWTF_TOL", 0.002)),
)
case_dir = os.environ.get("GWTF_CASE") or tempfile.mkdtemp(prefix="gwtf_pipe_")
t0 = time.time()
info = W.write_case(case_dir, case, fluid, patches)
print(f"case written to {case_dir} in {time.time() - t0:.1f}s; estimated cells {info.estimated_cells}")
r = P.run_headless(inst, case_dir, P.mesh_steps(case_dir))
cm = M.parse_check_mesh(os.path.join(case_dir, "logs", "log.checkMesh"))
print("mesh:", r, cm)
assert r["ok"], r
r = P.run_headless(inst, case_dir, P.solve_steps(case_dir, cores), info.goals, case.goal_tolerance)
print("solve:", r)
assert r["ok"], r
its1, p1 = M.goal_series(case_dir, info.goals[0])
its2, p2 = M.goal_series(case_dir, info.goals[1])
_, dp_all = M.goal_series(case_dir, info.goals[2])
dp = p1[-1] - p2[-1]
err = (dp - expected) / expected
print(f"iterations {its1[-1]}  dp(probes)={dp:.5g} Pa  expected={expected:.5g} Pa  error={err * 100:+.2f}%")
print(f"inlet-outlet dp (includes entrance effect) {dp_all[-1]:.5g} Pa")
print(f"total time {time.time() - t0:.1f}s")
print("GATE0", "PASS" if abs(err) < 0.05 else "FAIL")
