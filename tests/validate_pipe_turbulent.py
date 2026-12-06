# SPDX-License-Identifier: LGPL-2.1-or-later
"""Turbulent pipe (Re = 20 000) pressure gradient against the Blasius correlation.

Run with:  freecadcmd tests/validate_pipe_turbulent.py
Environment: GWTF_FOAM (OpenFOAM location), LV (mesh level), CASE (case folder).
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from case_pipe import pipe
from freecad.SolidFlow.foam import case_writer as W, environment as E, monitor as M, pipeline as P, spec as S
solid, fluid, patches = pipe(10.0, 500.0)
rho, nu, V = 998.2, 1e-6, 2.0
case = S.CaseSpec("pipeT", rho, nu, os.environ.get("MODEL","kOmegaSST"),
    [S.BoundarySpec("Inlet", S.INLET_VELOCITY, ["Inlet"], V), S.BoundarySpec("Outlet", S.OUTLET_PRESSURE, ["Outlet"], 0)],
    [S.GoalSpec("p1", S.GOAL_POINT, S.Q_PRESSURE, point=(0.2, 0, 0)), S.GoalSpec("p2", S.GOAL_POINT, S.Q_PRESSURE, point=(0.4, 0, 0))],
    S.MeshSpec(level=int(os.environ.get("LV", 2)), boundary_layers=True), max_iterations=1500, processes=int(os.environ.get("PROCS", 2)), goal_tolerance=0.001)
d = os.environ.get("CASE") or __import__("tempfile").mkdtemp(prefix="gwtf_pipeT_")
info = W.write_case(d, case, fluid, patches)
inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
r=P.run_headless(inst, d, P.mesh_steps(d)); print(r['ok'], M.parse_check_mesh(d + "/logs/log.checkMesh")["cells"], r['times'])
r=P.run_headless(inst, d, P.solve_steps(d, case.processes), info.goals, case.goal_tolerance); print(r['ok'], r['stopped_by_goals'], r['times'].get('Solving'))
its, p1 = M.goal_series(d, info.goals[0]); _, p2 = M.goal_series(d, info.goals[1])
f = 0.316*(V*0.01/nu)**-0.25; exp = f/0.01*rho*V*V/2*0.2
err = ((p1[-1] - p2[-1]) / ((0.316 * (V * 0.01 / nu) ** -0.25) / 0.01 * rho * V * V / 2 * 0.2) - 1) * 100
print("iters", its[-1], "turb dp", p1[-1]-p2[-1], "Blasius", exp, "err %", ((p1[-1]-p2[-1])/exp-1)*100)
print("TURBULENT", "PASS" if abs(err) < 10 else "FAIL")
