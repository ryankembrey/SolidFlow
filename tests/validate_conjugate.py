# SPDX-License-Identifier: LGPL-2.1-or-later
"""Conduction gate 1: laminar flow in a thick-walled pipe heated on its outside.

Air flows through a pipe (bore 10 mm) with a 2 mm wall of a poor conductor. A uniform
heat flux enters the outer surface; it conducts through the wall into the air. Far
enough downstream, with the wall's axial conduction small:

* the heat reaching the bore is the outer flux scaled by the radii, q_i = q_o r_o / r_i;
* the bore's Nusselt number is that of a uniformly heated pipe, 48/11 = 4.364;
* the wall's temperature drop is that of a cylinder in conduction,
  T_o - T_i = q_i r_i ln(r_o / r_i) / k_wall.

The wall is split into three lengths; the last one is measured.

Run with:  freecadcmd tests/validate_conjugate.py
Environment: GWTF_ARGS="<mesh level> <cores>", GWTF_FOAM, GWTF_CASE, GWTF_OUT.
"""
import math
import os
import tempfile
import time

import sys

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
V = FreeCAD.Vector


def say(*a):
    text = " ".join(str(x) for x in a)
    print(text, flush=True)
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(text + "\n")


ri, ro, L = 5.0, 7.0, 400.0              # mm
cuts = (0.0, 200.0, 300.0, 400.0)
rho, nu, cp, k = 1.2, 1.5e-5, 1007.0, 0.0257     # air
k_wall = float(os.environ.get("GWTF_KWALL", 0.1))  # W/(m·K): a poor conductor, little axial conduction
Re = 50.0
Vin = Re * nu / (2 * ri * 1e-3)
q_o = 20.0                                # W/m² on the outside
T_in = 293.15


def segments(r_in, r_out):
    parts = []
    for a, b in zip(cuts, cuts[1:]):
        c = Part.makeCylinder(r_out, b - a, V(a, 0, 0), V(1, 0, 0))
        if r_in:
            c = c.cut(Part.makeCylinder(r_in, b - a, V(a, 0, 0), V(1, 0, 0)))
        parts.append(c)
    return parts[0].multiFuse(parts[1:])


fluid = segments(0, ri)
wall = segments(ri, ro)
named = {"Inlet": [], "Outlet": [], "Outer1": [], "Outer2": [], "Outer3": [], "Bore3": []}
for f in fluid.Faces:
    if f.Surface.__class__.__name__ == "Plane":
        named["Inlet" if f.CenterOfMass.x < 1 else "Outlet"].append(f)
    elif f.CenterOfMass.x > cuts[2]:
        named["Bore3"].append(f)
for f in wall.Faces:
    if f.Surface.__class__.__name__ != "Plane" and f.BoundBox.YMax > ri + 0.5:
        i = sum(f.CenterOfMass.x > c for c in cuts[1:-1]) + 1
        named[f"Outer{i}"].append(f)
assert all(named.values()), {k_: len(v) for k_, v in named.items()}

foam = os.environ.get("GWTF_FOAM", "/opt/envs/foam")
inst = E.load(*E.kind_of_path(foam))
assert not inst.error, inst.error

outer = ["Outer1", "Outer2", "Outer3"]
case = S.CaseSpec(
    name="cht_pipe", density=rho, viscosity=nu, turbulence="laminar",
    boundaries=[S.BoundarySpec("Inlet", S.INLET_VELOCITY, ["Inlet"], Vin, temperature=T_in),
                S.BoundarySpec("Outlet", S.OUTLET_PRESSURE, ["Outlet"], 0.0),
                S.BoundarySpec("Heated outside", S.WALL, outer, thermal=S.HEAT_FLUX, heat=q_o)],
    goals=[S.GoalSpec("T bore", S.GOAL_SURFACE_AVERAGE, S.Q_TEMPERATURE, patches=["Bore3"]),
           S.GoalSpec("T outside", S.GOAL_SURFACE_AVERAGE, S.Q_TEMPERATURE, patches=["Outer3"]),
           S.GoalSpec("T out", S.GOAL_SURFACE_AVERAGE, S.Q_BULK_TEMPERATURE, patches=["Outlet"]),
           S.GoalSpec("Q bore", S.GOAL_SURFACE_AVERAGE, S.Q_HEAT_FLOW, patches=["Bore3"], criterion=False),
           S.GoalSpec("Wall max", S.GOAL_BODY, S.Q_MAX_TEMPERATURE, bodies=["wall"], criterion=False)],
    mesh=S.MeshSpec(level=level),
    max_iterations=int(os.environ.get("GWTF_MAXIT", 3000)), processes=cores,
    goal_tolerance=float(os.environ.get("GWTF_TOL", 0.002)),
    thermal=S.ThermalSpec(cp=cp, conductivity=k, initial_temperature=T_in),
    solids=[S.SolidSpec("wall", 1200.0, 1500.0, k_wall, label="Pipe wall")],
)
case_dir = os.environ.get("GWTF_CASE") or tempfile.mkdtemp(prefix="gwtf_cht_")
t0 = time.time()
info = W.write_case(case_dir, case, fluid, {}, location=(200.0, 0.3, 0.2), solids={"wall": wall}, named=named)
say(f"case {case_dir}; estimated cells {info.estimated_cells}; base {info.cell_size * 1000:.3g} mm; "
    f"warnings {info.warnings}")
r = P.run_headless(inst, case_dir, P.mesh_steps(case_dir))
cm = M.parse_check_mesh(os.path.join(case_dir, "logs", "log.checkMesh"))
say("mesh:", r["ok"], r.get("failed_step"), cm.get("cells"), P.regions_of(case_dir))
assert r["ok"], r
r = P.run_headless(inst, case_dir, P.solve_steps(case_dir, cores), info.goals, case.goal_tolerance)
say("solve:", r["ok"], r.get("failed_step"), r["stopped_by_goals"], {k_: round(v, 1) for k_, v in r["times"].items()})
assert r["ok"], r
vals = {}
for g in info.goals:
    its, v = M.goal_series(case_dir, g)
    vals[g["name"]] = M.settled_value(v) if v else float("nan")
    say(f"  {g['name']}: {vals[g['name']]:.6g} {g['unit']}  ({its[-1] if its else 0} iterations)")

C0 = S.ZERO_CELSIUS
q_i = q_o * ro / ri
x_mid = 0.5 * (cuts[2] + cuts[3])
T_out = vals["T out"] + C0
Tb = bulk_temperature(inst, case_dir, x_mid * 1e-3, "fluid") + C0
say(f"bulk temperature at x = {x_mid:g} mm: {Tb - C0:.4f} °C (from the outlet, linearly: "
    f"{T_in - C0 + (T_out - T_in) * x_mid / L:.4f} °C)")
Twi = vals["T bore"] + C0
Two = vals["T outside"] + C0
Nu = q_i / (Twi - Tb) * 2 * ri * 1e-3 / k
drop_ref = q_i * ri * 1e-3 * math.log(ro / ri) / k_wall
area_outer = 2 * math.pi * ro * 1e-3 * L * 1e-3
Q_ref = q_o * area_outer
m_cp = Q_ref / (T_out - T_in)
err_nu = (Nu - 48 / 11) / (48 / 11)
err_drop = ((Two - Twi) - drop_ref) / drop_ref
err_q = (vals["Q bore"] - q_i * 2 * math.pi * ri * 1e-3 * (cuts[3] - cuts[2]) * 1e-3) / (
    q_i * 2 * math.pi * ri * 1e-3 * (cuts[3] - cuts[2]) * 1e-3)
say(f"bore Nu = {Nu:.4f}  expected 4.364  error {err_nu * 100:+.2f}%")
say(f"wall drop {Two - Twi:.4f} K  expected {drop_ref:.4f} K  error {err_drop * 100:+.2f}%")
say(f"heat through the last bore length: error {err_q * 100:+.2f}%; m·cp from the energy balance {m_cp:.5g} W/K "
    f"(inlet {rho * Vin * math.pi * (ri * 1e-3) ** 2 * cp:.5g})")
say(f"total time {time.time() - t0:.1f}s")
say("CHT1", "PASS" if abs(err_nu) < 0.05 and abs(err_drop) < 0.10 else "FAIL")
