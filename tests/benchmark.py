# SPDX-License-Identifier: LGPL-2.1-or-later
"""Speed benchmark: mesh and solve test parts at several mesh levels, through the same
document objects and case writer the workbench uses.

Run with:  freecadcmd tests/benchmark.py
Environment:
  GWTF_FOAM     conda prefix or etc/bashrc of OpenFOAM (default /opt/envs/foam)
  GWTF_PARTS    comma-separated parts (default tee,elbow,manifold)
  GWTF_LEVELS   comma-separated mesh levels (default 1,2,3)
  GWTF_CORES    processes (default: what the workbench would pick)
  GWTF_OUT      results CSV (default ./benchmark.csv)
"""
import csv
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geometries as G  # noqa: E402

import FreeCAD  # noqa: E402

from freecad.SolidFlow.foam import case_writer as W  # noqa: E402
from freecad.SolidFlow.foam import environment as E  # noqa: E402
from freecad.SolidFlow.foam import monitor as M  # noqa: E402
from freecad.SolidFlow.foam import pipeline as P  # noqa: E402
from freecad.SolidFlow.foam import spec as S  # noqa: E402
from freecad.SolidFlow.objects import build as B  # noqa: E402
from freecad.SolidFlow.objects import study as ST  # noqa: E402

PARTS = [p for p in os.environ.get("GWTF_PARTS", "tee,elbow,manifold").split(",") if p]
LEVELS = [int(v) for v in os.environ.get("GWTF_LEVELS", "1,2,3").split(",") if v]
CORES = int(os.environ.get("GWTF_CORES", "0"))
OUT = os.environ.get("GWTF_OUT", os.path.abspath("benchmark.csv"))
inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
assert not inst.error, inst.error


def setup(part):
    doc = FreeCAD.newDocument(f"bench_{part}")
    shape, ends = getattr(G, part)()
    obj = doc.addObject("Part::Feature", part)
    obj.Shape = shape
    doc.recompute()
    study = ST.make_study(doc, [obj])
    faces = G.end_faces(shape, ends)
    lid = {name: ST.make_lid(study, [(obj, (face,))], f"Lid: {name}") for name, face in faces.items()}
    names = list(faces)
    inlet = ST.make_condition(study, S.INLET_VELOCITY, [(lid[names[0]], ("",))])
    inlet.Velocity = FreeCAD.Units.Quantity("1.5 m/s")
    for n in names[1:]:
        ST.make_condition(study, S.OUTLET_PRESSURE, [(lid[n], ("",))])
    g = ST.make_goal(study, S.GOAL_PRESSURE_DROP, "Pressure drop")
    g.References = [(lid[names[0]], ("",))]
    g.ReferencesB = [(lid[names[1]], ("",))]
    doc.recompute()
    return doc, study


rows = []
for part in PARTS:
    doc, study = setup(part)
    for level in LEVELS:
        study.Mesh.Level = level
        prepared = B.prepare(study)
        case_dir = tempfile.mkdtemp(prefix=f"gwtf_bench_{part}{level}_")
        t0 = time.time()
        info = prepared.write(case_dir)
        t_write = time.time() - t0
        cores = CORES or B.default_processes(info.estimated_cells)
        if not inst.has_mpi():
            cores = 1
        W.write_decompose(case_dir, cores)
        rm = P.run_headless(inst, case_dir, P.mesh_steps(case_dir))
        cm = M.parse_check_mesh(os.path.join(case_dir, "logs", "log.checkMesh"))
        t_mesh = sum(rm["times"].values())
        rs = P.run_headless(inst, case_dir, P.solve_steps(case_dir, cores), info.goals,
                            prepared.spec.goal_tolerance) if rm["ok"] else {"ok": False, "times": {}}
        t_solve = sum(rs["times"].values())
        parser = M.LogParser(P.solver_log(case_dir) or "")
        parser.update()
        its = parser.iterations[-1] if parser.iterations else 0
        vals = M.goal_series(case_dir, info.goals[0])[1] if rs["ok"] else []
        row = {
            "part": part, "level": level, "cores": cores,
            "estimated_cells": info.estimated_cells, "cells": cm.get("cells") or 0,
            "mesh_ok": cm.get("ok"), "write_s": round(t_write, 1), "mesh_s": round(t_mesh, 1),
            "solve_s": round(t_solve, 1), "iterations": its,
            "s_per_iter": round(t_solve / its, 3) if its else "",
            "stopped_by_goals": rs.get("stopped_by_goals"),
            "dp_Pa": round(M.settled_value(vals), 2) if vals else "",
            "total_s": round(t_write + t_mesh + t_solve, 1),
        }
        print(row, flush=True)
        rows.append(row)
        with open(OUT, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        if not os.environ.get("GWTF_KEEP"):
            shutil.rmtree(case_dir, ignore_errors=True)
    FreeCAD.closeDocument(doc.Name)
print("wrote", OUT)
