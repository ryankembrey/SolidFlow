# SPDX-License-Identifier: LGPL-2.1-or-later
"""Heat transfer gate 3: a heated circular cylinder in cross flow, Re 40, Pr 0.71,
through the same document objects as the GUI (external study, wall condition with a
temperature, heat flow goal).

Reference: Lange, Durst & Breuer, Int. J. Heat Mass Transfer 41 (1998) 3409, a fit to
their computations for 1e-4 < Re < 200: Nu = 0.082 Re^0.5 + 0.734 Re^x,
x = 0.05 + 0.226 Re^0.085, which gives Nu = 3.28 at Re 40.

Run with:  freecadcmd tests/validate_heat_external.py
Environment: GWTF_LEVELS (default 3), GWTF_FOAM, GWTF_OUT (also write the lines here).
"""
import math
import os
import tempfile
import time

import FreeCAD

from freecad.SolidFlow.foam import case_writer as W
from freecad.SolidFlow.foam import environment as E
from freecad.SolidFlow.foam import monitor as M
from freecad.SolidFlow.foam import pipeline as P
from freecad.SolidFlow.foam import spec as S
from freecad.SolidFlow.objects import build as B
from freecad.SolidFlow.objects import study as ST

V = FreeCAD.Vector
inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
LEVELS = [int(x) for x in os.environ.get("GWTF_LEVELS", "3").split(",") if x]
out = os.environ.get("GWTF_OUT")
D, U, RE, PR, DT = 20.0, 1.0, 40.0, 0.71, 10.0
CP = 1007.0
x = 0.05 + 0.226 * RE ** 0.085
NU_REF = 0.082 * RE ** 0.5 + 0.734 * RE ** x


def say(*a):
    text = " ".join(str(v) for v in a)
    print(text, flush=True)
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(text + "\n")


failed = []
for level in LEVELS:
    doc = FreeCAD.newDocument(f"heatcyl_{level}")
    cyl = doc.addObject("Part::Cylinder", "Cylinder")
    cyl.Radius, cyl.Height = D / 2, 10 * D
    cyl.Placement.Base = V(0, 0, -5 * D)
    doc.recompute()
    mu = U * D * 1e-3 / RE                       # density 1
    st = ST.make_study(doc, [cyl], "Heated cylinder", ST.REGIMES[1], "Custom", 1.0, mu,
                       analysis="External", speed=U, heat_transfer=True)
    fl = st.Fluid
    fl.SpecificHeat = FreeCAD.Units.Quantity(f"{CP} J/kg/K")
    k = mu * CP / PR
    fl.ThermalConductivity = FreeCAD.Units.Quantity(f"{k} W/m/K")
    st.InitialTemperature = 20.0
    dom = st.Domain
    dom.AutoSize = False
    dom.Min, dom.Max = V(-20 * D, -25 * D, -0.25 * D), V(40 * D, 25 * D, 0.25 * D)
    dom.ZMin = dom.ZMax = "Symmetry"
    wall = ST.make_condition(st, S.WALL, [(cyl, ("Face1",))])
    wall.Thermal = S.WALL_TEMPERATURE
    wall.Temperature = 20.0 + DT
    g = ST.make_goal(st, S.GOAL_SURFACE_AVERAGE, "Heat flow")
    g.Quantity = S.Q_HEAT_FLOW
    g.References = [(cyl, ("Face1",))]
    st.Mesh.Level = level
    st.MaxIterations = 3000
    st.GoalTolerance = 0.2
    doc.recompute()
    prepared = B.prepare(st)
    case = os.environ.get("GWTF_CASE") or tempfile.mkdtemp(prefix=f"gwtf_heatcyl_{level}_")
    t0 = time.time()
    info = prepared.write(case)
    cores = B.default_processes(info.estimated_cells) if inst.has_mpi() else 1
    W.write_decompose(case, cores)
    assert P.run_headless(inst, case, P.mesh_steps(case))["ok"]
    cells = M.parse_check_mesh(os.path.join(case, "logs", "log.checkMesh"))["cells"]
    r = P.run_headless(inst, case, P.solve_steps(case, cores), info.goals, prepared.spec.goal_tolerance)
    q_reader = next(r for r in info.goals if r["quantity"] == S.Q_HEAT_FLOW)
    cd_reader = next(r for r in info.goals if r["quantity"] == S.Q_CD)
    its, q = M.goal_series(case, q_reader)
    _, cd = M.goal_series(case, cd_reader)
    Q = M.settled_value(q)
    area = math.pi * D * 1e-3 * 0.5 * D * 1e-3         # the slice between the symmetry planes
    nu_num = Q / (area * DT) * D * 1e-3 / k
    err = (nu_num - NU_REF) / NU_REF
    ok = abs(err) < 0.05
    if not ok:
        failed.append(level)
    say(f"{'PASS' if ok else 'FAIL'} level {level}: {cells} cells, {its[-1]} iterations, Q = {Q:.5g} W, "
        f"Nu = {nu_num:.4f} (reference {NU_REF:.3f}), error {100 * err:+.2f} %, Cd {M.settled_value(cd):.4f} "
        f"(1.522 without heating), {time.time() - t0:.0f} s, case {case}")
    FreeCAD.closeDocument(doc.Name)
say("HEAT3", "PASSED" if not failed else f"FAILED {failed}")
