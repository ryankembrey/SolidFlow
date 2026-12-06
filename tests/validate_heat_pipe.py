# SPDX-License-Identifier: LGPL-2.1-or-later
"""Heat transfer gate 1: laminar pipe with a constant wall heat flux.

Fully developed laminar flow with a uniform wall heat flux has Nu = 48/11 = 4.364
(Shah & London). The pipe wall is split into three lengths; the wall temperature is the
average over the last one; the bulk temperature is measured across the pipe at the same
place (tests/bulk.py).

Run with:  freecadcmd tests/validate_heat_pipe.py
Environment: GWTF_ARGS="<mesh level> <cores>", GWTF_FOAM=<conda prefix or bashrc>.
"""
import math
import os
import sys
import tempfile
import time

import FreeCAD
import Part

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bulk import bulk_temperature  # noqa: E402

from freecad.SolidFlow.foam import case_writer as W
from freecad.SolidFlow.foam import environment as E
from freecad.SolidFlow.foam import monitor as M
from freecad.SolidFlow.foam import pipeline as P
from freecad.SolidFlow.foam import spec as S

args = [a for a in os.environ.get("GWTF_ARGS", "").split() if a]
level = int(args[0]) if args else 3
cores = int(args[1]) if len(args) > 1 else 1
out = os.environ.get("GWTF_OUT")


def say(*a):
    text = " ".join(str(x) for x in a)
    print(text)
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(text + "\n")


D, L = 10.0, 400.0                 # mm
cuts = (0.0, 200.0, 300.0, 400.0)  # wall segments
rho, nu, cp, k = 1.2, 1.5e-5, 1007.0, 0.0257     # air, Pr = 0.705
Re = 50.0
V = Re * nu / (D * 1e-3)
q = 20.0                           # W/m²
T_in = 293.15

segs = [Part.makeCylinder(D / 2, b - a, FreeCAD.Vector(a, 0, 0), FreeCAD.Vector(1, 0, 0))
        for a, b in zip(cuts, cuts[1:])]
fluid = segs[0].multiFuse(segs[1:])
assert len(fluid.Solids) == 1
faces = {"Inlet": [], "Outlet": [], "Wall1": [], "Wall2": [], "Wall3": []}
for f in fluid.Faces:
    c = f.CenterOfMass
    if f.Surface.__class__.__name__ == "Plane":
        faces["Inlet" if c.x < 1 else "Outlet"].append(f)
    else:
        i = sum(c.x > x for x in cuts[1:-1]) + 1
        faces[f"Wall{i}"].append(f)
assert all(faces.values()), {k: len(v) for k, v in faces.items()}
walls = ["Wall1", "Wall2", "Wall3"]

foam = os.environ.get("GWTF_FOAM", "/opt/envs/foam")
kind, loc = E.kind_of_path(foam)
inst = E.load(kind, loc)
assert not inst.error, inst.error

case = S.CaseSpec(
    name="heatpipe", density=rho, viscosity=nu, turbulence="laminar",
    boundaries=[S.BoundarySpec("Inlet", S.INLET_VELOCITY, ["Inlet"], V, temperature=T_in),
                S.BoundarySpec("Outlet", S.OUTLET_PRESSURE, ["Outlet"], 0.0),
                S.BoundarySpec("Heated wall", S.WALL, walls, thermal=S.HEAT_FLUX, heat=q)],
    goals=[S.GoalSpec("T wall", S.GOAL_SURFACE_AVERAGE, S.Q_TEMPERATURE, patches=["Wall3"]),
           S.GoalSpec("T out", S.GOAL_SURFACE_AVERAGE, S.Q_BULK_TEMPERATURE, patches=["Outlet"]),
           S.GoalSpec("Q", S.GOAL_SURFACE_AVERAGE, S.Q_HEAT_FLOW, patches=walls),
           S.GoalSpec("dp", S.GOAL_PRESSURE_DROP, patches=["Inlet"], patches_b=["Outlet"], criterion=False)],
    mesh=S.MeshSpec(level=level, boundary_layers=os.environ.get("GWTF_LAYERS", "1") == "1"),
    max_iterations=int(os.environ.get("GWTF_MAXIT", 3000)), processes=cores,
    goal_tolerance=float(os.environ.get("GWTF_TOL", 0.002)),
    thermal=S.ThermalSpec(cp=cp, conductivity=k, initial_temperature=T_in),
)
case_dir = os.environ.get("GWTF_CASE") or tempfile.mkdtemp(prefix="gwtf_heatpipe_")
t0 = time.time()
info = W.write_case(case_dir, case, fluid, faces, location=(200.0, 0.3, 0.2))
say(f"case {case_dir}; estimated cells {info.estimated_cells}")
r = P.run_headless(inst, case_dir, P.mesh_steps(case_dir))
say("mesh:", r["ok"], M.parse_check_mesh(os.path.join(case_dir, "logs", "log.checkMesh")).get("cells"))
assert r["ok"], r
r = P.run_headless(inst, case_dir, P.solve_steps(case_dir, cores), info.goals, case.goal_tolerance)
say("solve:", r)
assert r["ok"], r
vals = {}
for g in info.goals:
    its, v = M.goal_series(case_dir, g)
    vals[g["name"]] = M.settled_value(v)
    say(f"  {g['name']}: {vals[g['name']]:.6g} {g['unit']}  ({its[-1]} iterations)")

area = sum(info.patches[w].area for w in walls)
Q_expected = q * area
m_cp = (vals["T out"] + S.ZERO_CELSIUS - T_in) and Q_expected / (vals["T out"] + S.ZERO_CELSIUS - T_in)
x_mid = 0.5 * (cuts[2] + cuts[3])
Tb = bulk_temperature(inst, case_dir, x_mid * 1e-3) + S.ZERO_CELSIUS
say(f"bulk temperature at x = {x_mid:g} mm: {Tb - S.ZERO_CELSIUS:.4f} °C (from the outlet, linearly: "
    f"{(vals['T out'] + S.ZERO_CELSIUS - T_in) * x_mid / L + T_in - S.ZERO_CELSIUS:.4f} °C)")
Tw = vals["T wall"] + S.ZERO_CELSIUS
h = q / (Tw - Tb)
Nu = h * D * 1e-3 / k
m_cp_design = rho * V * math.pi * (D * 1e-3) ** 2 / 4 * cp
err_q = (vals["Q"] - Q_expected) / Q_expected
err_nu = (Nu - 48 / 11) / (48 / 11)
say(f"heat flow {vals['Q']:.5g} W, expected q·A = {Q_expected:.5g} W ({err_q * 100:+.2f}%)")
say(f"m·cp from energy balance {m_cp:.5g} W/K, from the inlet {m_cp_design:.5g} W/K")
say(f"Nu = {Nu:.4f}  expected 4.364  error {err_nu * 100:+.2f}%")
say(f"total time {time.time() - t0:.1f}s")
say("HEAT1", "PASS" if abs(err_nu) < 0.05 and abs(err_q) < 0.01 else "FAIL")
