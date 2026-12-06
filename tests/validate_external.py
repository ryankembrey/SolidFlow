# SPDX-License-Identifier: LGPL-2.1-or-later
"""Phase 3 gate: drag of a circular cylinder and a sphere against published data,
through the same document objects (external study, domain, goals) the workbench uses.

Run with:  freecadcmd tests/validate_external.py
Environment:
  GWTF_FOAM    conda prefix or etc/bashrc of OpenFOAM (default /opt/envs/foam)
  GWTF_LEVELS  comma-separated mesh levels (default 3)
  GWTF_TOL     allowed error against the reference, percent (default 5)
  GWTF_CASES   comma-separated subset of: cyl20,cyl40,sph100 (default all)

References (steady, laminar flow):
  cylinder, Re 20:  Cd = 2.045  Dennis & Chang, J. Fluid Mech. 42 (1970) 471
  cylinder, Re 40:  Cd = 1.522  Dennis & Chang (1970)
  sphere,   Re 100: Cd = 1.092  Schiller & Naumann correlation, 24/Re (1 + 0.15 Re^0.687),
                                which fits measurements to within a few percent at this Re
The cylinder is a slice between two symmetry planes (a 2-D flow); the sphere is a quarter
model cut on two symmetry planes, which also exercises bodies cut flush with a plane.
"""
import os
import shutil
import tempfile
import time

import FreeCAD
import Part

from freecad.SolidFlow.foam import case_writer as W
from freecad.SolidFlow.foam import environment as E
from freecad.SolidFlow.foam import monitor as M
from freecad.SolidFlow.foam import pipeline as P
from freecad.SolidFlow.objects import build as B
from freecad.SolidFlow.objects import study as ST

V = FreeCAD.Vector
inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
LEVELS = [int(x) for x in os.environ.get("GWTF_LEVELS", "3").split(",") if x]
TOL = float(os.environ.get("GWTF_TOL", "5")) / 100
WANT = set(os.environ.get("GWTF_CASES", "cyl20,cyl40,sph100").split(","))
D = 20.0          # mm
U = 1.0           # m/s


def cylinder_study(doc, re):
    cyl = doc.addObject("Part::Cylinder", "Cylinder")
    cyl.Radius, cyl.Height = D / 2, 10 * D
    cyl.Placement.Base = V(0, 0, -5 * D)
    doc.recompute()
    st = ST.make_study(doc, [cyl], f"Cylinder Re {re}", ST.REGIMES[1], "Custom", 1.0, U * D * 1e-3 / re,
                       analysis="External", speed=U)
    dom = st.Domain
    dom.AutoSize = False
    # 2-D slice 0.5 D thick; 20 D upstream, 40 D downstream, 25 D either side (blockage 2 %)
    dom.Min, dom.Max = V(-20 * D, -25 * D, -0.25 * D), V(40 * D, 25 * D, 0.25 * D)
    dom.ZMin = dom.ZMax = "Symmetry"
    return st


def sphere_study(doc, re):
    quarter = Part.makeSphere(D / 2).common(Part.makeBox(2 * D, D, D, V(-D, 0, 0)))
    sph = doc.addObject("Part::Feature", "Sphere")
    sph.Shape = quarter
    doc.recompute()
    st = ST.make_study(doc, [sph], f"Sphere Re {re}", ST.REGIMES[1], "Custom", 1.0, U * D * 1e-3 / re,
                       analysis="External", speed=U)
    dom = st.Domain
    dom.YMin = dom.ZMin = "Symmetry"          # automatic size, faces flush with the cut faces
    return st


CASES = [
    ("cyl20", "Cylinder, Re 20", cylinder_study, 20, 2.045, "Dennis & Chang 1970"),
    ("cyl40", "Cylinder, Re 40", cylinder_study, 40, 1.522, "Dennis & Chang 1970"),
    ("sph100", "Sphere, Re 100", sphere_study, 100, 1.092, "Schiller & Naumann"),
]

rows, failed = [], []
for key, title, make, re, ref, source in CASES:
    if key not in WANT:
        continue
    for level in LEVELS:
        doc = FreeCAD.newDocument(f"{key}_{level}")
        st = make(doc, re)
        st.Mesh.Level = level
        st.MaxIterations = 3000
        st.GoalTolerance = 0.2
        doc.recompute()
        prepared = B.prepare(st)
        case = tempfile.mkdtemp(prefix=f"gwtf_val_{key}_{level}_")
        t0 = time.time()
        info = prepared.write(case)
        cores = B.default_processes(info.estimated_cells) if inst.has_mpi() else 1
        W.write_decompose(case, cores)
        ok = P.run_headless(inst, case, P.mesh_steps(case))["ok"]
        cells = M.parse_check_mesh(os.path.join(case, "logs", "log.checkMesh"))["cells"]
        cd = None
        if ok:
            P.run_headless(inst, case, P.solve_steps(case, cores), info.goals, prepared.spec.goal_tolerance)
            reader = next(r for r in info.goals if r["quantity"] == "Drag Coefficient")
            _, vals = M.goal_series(case, reader)
            cd = M.settled_value(vals) if vals else None
        secs = time.time() - t0
        err = (cd - ref) / ref if cd else None
        passed = err is not None and abs(err) <= TOL
        rows.append((title, level, cells, cd, ref, err, secs, source))
        print(f"{'PASS' if passed else 'FAIL'} {title} level {level}: {cells} cells, Cd = {cd} "
              f"(reference {ref}, {source}), error {100 * err:+.2f} %, {secs:.0f} s" if err is not None
              else f"FAIL {title} level {level}: no result (case {case})", flush=True)
        if not passed:
            failed.append(f"{title} L{level}")
        if not os.environ.get("GWTF_KEEP"):
            shutil.rmtree(case, ignore_errors=True)
        FreeCAD.closeDocument(doc.Name)

print()
print("| Case | Mesh level | Cells | Cd | Reference | Error | Time |")
print("|---|---|---|---|---|---|---|")
for title, level, cells, cd, ref, err, secs, source in rows:
    if cd is not None:
        print(f"| {title} | {level} | {cells // 1000}k | {cd:.3f} | {ref} ({source}) | {100 * err:+.1f} % | "
              f"{secs:.0f} s |")
print("GATE PASSED" if not failed else f"GATE FAILED: {failed}")
