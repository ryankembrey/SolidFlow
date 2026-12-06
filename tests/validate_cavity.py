# SPDX-License-Identifier: LGPL-2.1-or-later
"""Heat transfer gate 2: natural convection in a differentially heated square cavity.

de Vahl Davis (1983) benchmark at Ra = 1e4, Pr = 0.71: mean Nusselt number on the hot
wall 2.243. The cavity is a slab with symmetry planes front and back (a 2D flow); the
hot and cold walls are held at fixed temperatures, top and bottom are insulated, and
gravity points down (-Z). The cavity is sealed: no lids, no inlets.

Run with:  freecadcmd tests/validate_cavity.py
Environment: GWTF_ARGS="<mesh level> <cores>", GWTF_FOAM=<conda prefix or bashrc>.
"""
import os
import tempfile
import time

import FreeCAD
import Part

from freecad.SolidFlow.foam import case_writer as W
from freecad.SolidFlow.foam import environment as E
from freecad.SolidFlow.foam import monitor as M
from freecad.SolidFlow.foam import pipeline as P
from freecad.SolidFlow.foam import spec as S

args = [a for a in os.environ.get("GWTF_ARGS", "").split() if a]
level = int(args[0]) if args else 3
cores = int(args[1]) if len(args) > 1 else 1
Ra = float(os.environ.get("GWTF_RA", 1e4))
NU_REF = {1e3: 1.118, 1e4: 2.243, 1e5: 4.519}[Ra]
out = os.environ.get("GWTF_OUT")


def say(*a):
    text = " ".join(str(x) for x in a)
    print(text)
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(text + "\n")


H, depth = 20.0, 5.0                          # mm (ΔT about 12 K at Ra 1e4)
rho, nu, cp, k = 1.2, 1.5e-5, 1007.0, 0.0257   # air, Pr = 0.705
beta, g = 3.41e-3, 9.81
alpha = k / (rho * cp)
dT = Ra * nu * alpha / (g * beta * (H * 1e-3) ** 3)
T0 = 293.15

fluid = Part.makeBox(H, depth, H)
faces = {"Hot": [], "Cold": [], "Insulated": [], "Sides": []}
for f in fluid.Faces:
    n = f.normalAt(0, 0)
    c = f.CenterOfMass
    if abs(n.x) > 0.9:
        faces["Hot" if c.x < H / 2 else "Cold"].append(f)
    elif abs(n.z) > 0.9:
        faces["Insulated"].append(f)
    else:
        faces["Sides"].append(f)

foam = os.environ.get("GWTF_FOAM", "/opt/envs/foam")
kind, loc = E.kind_of_path(foam)
inst = E.load(kind, loc)
assert not inst.error, inst.error

case = S.CaseSpec(
    name="cavity", density=rho, viscosity=nu, turbulence="laminar",
    boundaries=[S.BoundarySpec("Hot", S.WALL, ["Hot"], thermal=S.WALL_TEMPERATURE, temperature=T0 + dT / 2),
                S.BoundarySpec("Cold", S.WALL, ["Cold"], thermal=S.WALL_TEMPERATURE, temperature=T0 - dT / 2),
                S.BoundarySpec("Insulated", S.WALL, ["Insulated"]),
                S.BoundarySpec("Sides", S.SYMMETRY, ["Sides"])],
    goals=[S.GoalSpec("Q hot", S.GOAL_SURFACE_AVERAGE, S.Q_HEAT_FLOW, patches=["Hot"]),
           S.GoalSpec("Q cold", S.GOAL_SURFACE_AVERAGE, S.Q_HEAT_FLOW, patches=["Cold"], criterion=False)],
    mesh=S.MeshSpec(level=level),
    max_iterations=int(os.environ.get("GWTF_MAXIT", 3000)), processes=cores,
    goal_tolerance=float(os.environ.get("GWTF_TOL", 0.002)),
    thermal=S.ThermalSpec(cp=cp, conductivity=k, expansion=beta, initial_temperature=T0,
                          gravity=(0.0, 0.0, -g)),
)
case_dir = os.environ.get("GWTF_CASE") or tempfile.mkdtemp(prefix="gwtf_cavity_")
t0 = time.time()
info = W.write_case(case_dir, case, fluid, faces)
say(f"case {case_dir}; Ra {Ra:g}, dT {dT:.4g} K; estimated cells {info.estimated_cells}; warnings {info.warnings}")
r = P.run_headless(inst, case_dir, P.mesh_steps(case_dir))
say("mesh:", r["ok"], M.parse_check_mesh(os.path.join(case_dir, "logs", "log.checkMesh")).get("cells"))
assert r["ok"], r
r = P.run_headless(inst, case_dir, P.solve_steps(case_dir, cores), info.goals, case.goal_tolerance)
say("solve:", r)
assert r["ok"], r
vals = {}
for gr in info.goals:
    its, v = M.goal_series(case_dir, gr)
    vals[gr["name"]] = M.settled_value(v)
    say(f"  {gr['name']}: {vals[gr['name']]:.6g} {gr['unit']}  ({its[-1]} iterations)")
area = info.patches["Hot"].area
Nu = vals["Q hot"] / area * (H * 1e-3) / (k * dT)
err = (Nu - NU_REF) / NU_REF
say(f"Nu = {Nu:.4f}  expected {NU_REF}  error {err * 100:+.2f}%   (heat balance hot+cold "
    f"{(vals['Q hot'] + vals['Q cold']) / vals['Q hot'] * 100:+.2f}%)")
say(f"total time {time.time() - t0:.1f}s")
say("HEAT2", "PASS" if abs(err) < 0.03 else "FAIL")
