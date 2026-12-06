# SPDX-License-Identifier: LGPL-2.1-or-later
"""Porous media and rotating regions (MRF), against exact answers.

1. Porous plug: a 40 mm plug fills a pipe. Its pressure drop is the Darcy-Forchheimer law,
   Δp = (μ·d·U + ½·ρ·f·U²)·L, the pipe's own friction being under 0.1 % of it.
2. Taylor-Couette: fluid between two long cylinders, the inner one turning. Solved in a
   rotating frame (the whole annulus, the outer wall held still), the torque on the inner
   cylinder is T = 4π·μ·H·Ω·R1²·R2² / (R2² − R1²).
3. Pressure-drop curve: coefficients fitted from points made by the law come back exactly.

Run with:  freecadcmd tests/validate_zones.py
Environment: GWTF_FOAM (OpenFOAM), LV (mesh level, default 2), CASE (folder prefix).
"""
import math
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import FreeCAD  # noqa: E402
import Part  # noqa: E402
from case_pipe import pipe  # noqa: E402

from freecad.SolidFlow.foam import case_writer as W  # noqa: E402
from freecad.SolidFlow.foam import environment as E  # noqa: E402
from freecad.SolidFlow.foam import monitor as M  # noqa: E402
from freecad.SolidFlow.foam import pipeline as P  # noqa: E402
from freecad.SolidFlow.foam import spec as S  # noqa: E402

V3 = FreeCAD.Vector
FAILS = []
LV = int(os.environ.get("LV", 2))
PREFIX = os.environ.get("CASE") or tempfile.mkdtemp(prefix="gwtf_zones_")


def check(ok, what):
    print("PASS" if ok else "FAIL", what, flush=True)
    if not ok:
        FAILS.append(what)


def solve(name, case, fluid, patches, zones=None):
    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    d = os.path.join(PREFIX, name)
    info = W.write_case(d, case, fluid, patches, zones=zones)
    r = P.run_headless(inst, d, P.mesh_steps(d))
    assert r["ok"], r
    r = P.run_headless(inst, d, P.solve_steps(d, 1), info.goals, case.goal_tolerance)
    check(r["ok"], f"{name}: solves (stopped by goals: {r['stopped_by_goals']})")
    return {g["name"]: M.goal_series(d, g)[1][-1] for g in info.goals}, d


def porous_plug():
    D, L = 10.0, 200.0
    rho, nu, U = 1000.0, 1e-6, 0.05
    mu = rho * nu
    d, f, plug = 1e9, 1000.0, 0.040
    solid, fluid, patches = pipe(D, L)
    body = Part.makeCylinder(D, plug * 1000, V3(80, 0, 0), V3(1, 0, 0))    # wider than the bore: every cell
    case = S.CaseSpec("plug", rho, nu, "laminar",
                      [S.BoundarySpec("Inlet", S.INLET_VELOCITY, ["Inlet"], U),
                       S.BoundarySpec("Outlet", S.OUTLET_PRESSURE, ["Outlet"], 0.0)],
                      [S.GoalSpec("p1", S.GOAL_POINT, S.Q_PRESSURE, point=(0.070, 0, 0)),
                       S.GoalSpec("p2", S.GOAL_POINT, S.Q_PRESSURE, point=(0.130, 0, 0))],
                      # the plug is made of whole cells: level 3 puts its ends within 2 % (level 2: 2.8 %)
                      S.MeshSpec(level=int(os.environ.get("LV", 3)), boundary_layers=False), max_iterations=1500,
                      goal_tolerance=0.001, porous=[S.PorousSpec("Filter", "Filter", d, f)])
    vals, case_dir = solve("plug", case, fluid, patches, zones={"Filter": body})
    check(os.path.exists(os.path.join(case_dir, "constant", "fvOptions")), "the plug has its fvOptions")
    expected = (mu * d * U + 0.5 * rho * f * U * U) * plug
    dp = vals["p1"] - vals["p2"]
    err = (dp / expected - 1) * 100
    check(abs(err) < 2, f"porous plug: Δp {dp:.1f} Pa against Darcy-Forchheimer {expected:.1f} Pa ({err:+.2f} %)")


def couette():
    R1, R2, H = 10.0, 20.0, 20.0              # mm
    rho, nu, rpm = 1000.0, 1e-3, 60.0         # μ = 1 Pa·s; Re = Ω·R1·(R2 − R1)/ν ≈ 0.6
    fluid = Part.makeCylinder(R2, H).cut(Part.makeCylinder(R1, H))
    patches = {"inner": [], "outer": [], "ends": []}
    for face in fluid.Faces:
        if face.Surface.__class__.__name__ == "Plane":
            patches["ends"].append(face)
        else:
            r = math.hypot(face.CenterOfMass.x, face.CenterOfMass.y) if face.Area else 0
            patches["inner" if face.Surface.Radius < (R1 + R2) / 2 else "outer"].append(face)
    rot = S.RotatingSpec("Rotor", S.ALL_CELLS, (0, 0, 0), (0, 0, 1), rpm, still_patches=["outer"])
    case = S.CaseSpec("couette", rho, nu, "laminar",
                      [S.BoundarySpec("Ends", S.SYMMETRY, ["ends"])],
                      [S.GoalSpec("T", S.GOAL_FORCE, S.Q_TORQUE, patches=["inner"], point=(0, 0, 0),
                                  axis=(0, 0, 1))],
                      S.MeshSpec(level=LV, boundary_layers=True), max_iterations=2000, goal_tolerance=0.001,
                      rotating=[rot])
    vals, case_dir = solve("couette", case, fluid, patches)
    check(os.path.exists(os.path.join(case_dir, "constant", "MRFProperties")), "the annulus has its MRFProperties")
    mu, w = rho * nu, rot.omega
    a, b, h = R1 * 1e-3, R2 * 1e-3, H * 1e-3
    expected = 4 * math.pi * mu * h * w * a * a * b * b / (b * b - a * a)
    got = abs(vals["T"])
    err = (got / expected - 1) * 100
    check(abs(err) < 3, f"Taylor-Couette torque {got:.4e} N·m against {expected:.4e} N·m ({err:+.2f} %)")


def curve_fit():
    mu, rho, L, d, f = 1e-3, 1000.0, 0.02, 2e8, 500.0
    pts = [(u, (mu * d * u + 0.5 * rho * f * u * u) * L) for u in (0.1, 0.5, 1.0, 2.0)]
    p = S.PorousSpec.from_curve("x", "x", pts, L, mu, rho)
    check(abs(p.darcy / d - 1) < 1e-9 and abs(p.forchheimer / f - 1) < 1e-9,
          f"curve fit recovers d {p.darcy:.4g} and f {p.forchheimer:.4g}")


try:
    curve_fit()
    which = os.environ.get("ONLY", "plug,couette").split(",")
    if "plug" in which:
        porous_plug()
    if "couette" in which:
        couette()
except Exception:  # noqa: BLE001 - show it: freecadcmd would otherwise run the file again
    import traceback

    traceback.print_exc()
    FAILS.append("exception")
print("FAILS:", FAILS)
print("ZONES", "PASS" if not FAILS else "FAIL", flush=True)
sys.stdout.flush()       # os._exit drops what print has not written yet
os._exit(0)
