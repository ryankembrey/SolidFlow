# SPDX-License-Identifier: LGPL-2.1-or-later
"""Check every result sampler against a solved case.

Run with:  freecadcmd tests/test_samplers.py
Environment:
  GWTF_CASE   a solved case written by the workbench (for example one kept by
              GWTF_KEEP=1 tests/benchmark.py with the tee part)
  GWTF_FOAM   conda prefix or etc/bashrc of OpenFOAM (default /opt/envs/foam)
"""
import os
import shutil
import tempfile

from freecad.SolidFlow.foam import environment as E
from freecad.SolidFlow.results import sample as S
from freecad.SolidFlow.results import vtk_legacy

inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
src = os.environ["GWTF_CASE"]
case = tempfile.mkdtemp(prefix="gwtf_samplers_")
shutil.rmtree(case)
shutil.copytree(src, case)
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)
    if not cond:
        failures.append(name)


r = S.field_ranges(inst, case)
# every quantity the case has (temperature only with heat transfer, concentration when tracked)
expected = {q for q in S.DERIVED if (S.is_thermal(case) or q != "Temperature")
            and (S.has_scalar(case) or q != "Concentration")}
check("ranges: all quantities", set(r) == expected, sorted(r))
vmax = r["Velocity"][1]
check("ranges: speed positive", vmax > 0, vmax)
check("ranges: cached", S.field_ranges(inst, case) == r)

for q in ("Velocity", "Pressure", "Total Pressure", "Velocity X"):
    lo, hi = r[q]
    path = S.isosurface(inst, case, "gwtf_t_iso", q, lo + 0.5 * (hi - lo))
    pd = vtk_legacy.read(path)
    check(f"isosurface {q}", len(pd.points) > 100 and "p" in pd.point_data and "U" in pd.point_data,
          f"{len(pd.points)} points")
try:
    S.isosurface(inst, case, "gwtf_t_iso", "Velocity", vmax * 10)
    check("isosurface outside range raises", False)
except S.SampleError as exc:
    check("isosurface outside range raises", "outside" in str(exc))

bb_lo, bb_hi = None, None
probe = S.probes(inst, case, "gwtf_t_probe", [(0.04, 0, 0), (5, 5, 5)])
check("probe inside", probe[0] is not None and abs(probe[0]["U"][0]) > 0.1, probe[0])
check("probe outside is None", probe[1] is None)

ln = S.line(inst, case, "gwtf_t_line", [(0, 0, 0), (0.16, 0, 0)], 40)
check("straight line", len(ln["distance"]) >= 30 and abs(ln["distance"][-1] - 0.16) < 0.01,
      f"{len(ln['distance'])} samples")
check("pressure falls along the pipe", ln["p"][0] > ln["p"][-1], (ln["p"][0], ln["p"][-1]))
pl = S.line(inst, case, "gwtf_t_poly", [(0.01, 0, 0), (0.08, 0, 0), (0.08, 0.05, 0)])
check("polyline", len(pl["distance"]) > 50 and abs(pl["distance"][-1] - 0.12) < 0.005, f"{len(pl['distance'])} samples")

cut = vtk_legacy.read(S.cut_plane(inst, case, "gwtf_t_cut", (0.08, 0, 0), (0, 0, 1)))
check("cut plane with fields", len(cut.polygons) > 100 and "p" in cut.point_data)

# the same plane on the bare mesh, as after Preview Mesh
for d in os.listdir(case):
    try:
        if float(d) > 0:
            shutil.rmtree(os.path.join(case, d))
    except ValueError:
        pass
mesh = vtk_legacy.read(S.cut_plane(inst, case, "gwtf_t_mesh", (0.08, 0, 0), (0, 0, 1)))
check("mesh-only cut", len(mesh.polygons) > 100 and "p" not in mesh.point_data, f"{len(mesh.polygons)} cells")

shutil.rmtree(case, ignore_errors=True)
print("ALL PASSED" if not failures else f"{len(failures)} FAILED: {failures}")
