# SPDX-License-Identifier: LGPL-2.1-or-later
"""Extract result geometry from a solved case with OpenFOAM's own sampling tools.

Each result object gets a small function-object file in ``system/`` and runs it
once with the case's solver in ``-postProcess -latestTime`` mode. OpenFOAM writes ASCII legacy
VTK (surfaces, streamlines), CSV (lines) or plain tables (probes), read here or by
:mod:`.vtk_legacy`. Each takes about a second.

Quantities that are not stored fields (speed, total pressure, velocity components)
are computed on the fly by function objects run in the same pass. All values are
OpenFOAM's kinematic ones (pressure divided by density); :mod:`.fields` converts.
"""

from __future__ import annotations

import glob
import json
import os
import subprocess

from ..foam import pipeline as P
from ..foam.dictionaries import Raw, fmt_number, vec, write

VTK_FORMAT = {"vtk": {"format": "ascii", "legacy": True}}
LIFETIME = 20000        # tracking steps per trajectory
SUBCYCLES = 4           # steps per cell: fewer corners cut in swirling flow


class SampleError(Exception):
    pass


def latest_time(case_dir: str) -> str | None:
    best, best_v = None, -1.0
    for d in os.listdir(case_dir):
        try:
            v = float(d)
        except ValueError:
            continue
        if v > best_v and os.path.isdir(os.path.join(case_dir, d)) and (
                os.path.exists(os.path.join(case_dir, d, "U"))
                or os.path.exists(os.path.join(case_dir, d, FLUID, "U"))):
            best, best_v = d, v
    return best if best_v > 0 else None


def times(case_dir: str) -> list[str]:
    """Every saved time with a flow field, earliest first (a transient run keeps them all)."""
    found = []
    for d in os.listdir(case_dir) if os.path.isdir(case_dir) else ():
        try:
            v = float(d)
        except ValueError:
            continue
        if v > 0 and (os.path.exists(os.path.join(case_dir, d, "U"))
                      or os.path.exists(os.path.join(case_dir, d, FLUID, "U"))):
            found.append((v, d))
    return [d for _v, d in sorted(found)]


_SHOWN: dict[str, str] = {}     # case folder -> the time results are shown at ("" or absent: latest)


def show_time(case_dir: str, t: str | None) -> None:
    """Results of *case_dir* are sampled at time *t* from now on (None: the latest)."""
    key = os.path.normpath(case_dir)
    if t and t in times(case_dir):
        _SHOWN[key] = t
    else:
        _SHOWN.pop(key, None)


def shown_time(case_dir: str) -> str | None:
    """The time results are shown at: the one chosen with :func:`show_time`, else the latest."""
    t = _SHOWN.get(os.path.normpath(case_dir))
    return t if t and os.path.isdir(os.path.join(case_dir, t)) else latest_time(case_dir)


def _time_args(case_dir: str) -> list[str]:
    t = _SHOWN.get(os.path.normpath(case_dir))
    return ["-time", t] if t and os.path.isdir(os.path.join(case_dir, t)) else ["-latestTime"]


def case_patches(case_dir: str) -> dict:
    """patch name -> kind ("wall" / "patch" / "symmetry") from the case metadata."""
    try:
        with open(os.path.join(case_dir, "gwtf.json"), encoding="utf-8") as f:
            return {k: v["kind"] for k, v in json.load(f)["patches"].items()}
    except (OSError, KeyError, ValueError):
        return {}


def case_patch_info(case_dir: str) -> dict:
    """patch name -> {"kind", "region", "neighbour"} from the case metadata."""
    try:
        with open(os.path.join(case_dir, "gwtf.json"), encoding="utf-8") as f:
            return {k: {"kind": v["kind"], "region": v.get("region", ""), "neighbour": v.get("neighbour", "")}
                    for k, v in json.load(f)["patches"].items()}
    except (OSError, KeyError, ValueError):
        return {}


def surfaces_in_regions(inst, case_dir: str, key: str, names: list) -> str:
    """Boundary surfaces of a case with solids, each sampled in the region it belongs to:
    the wetted surface of a body from the fluid side, a body's outside in the body."""
    info = case_patch_info(case_dir)
    by_region: dict = {}
    for n in names:
        pi = info.get(n)
        if pi is None:
            continue
        if pi["kind"] == "sample":
            srf = {"type": "meshedSurface", "surface": f"{n}.stl", "source": "boundaryFaces", "interpolate": True}
            by_region.setdefault(FLUID, {})[f"s_{n}"] = srf
            continue
        region = pi["region"] or FLUID
        if pi["kind"] == "interface" and FLUID in (pi["region"], pi["neighbour"]):
            region, n = FLUID, f"{FLUID}_to_{pi['neighbour'] if pi['region'] == FLUID else pi['region']}"
        by_region.setdefault(region, {}).setdefault("surf", {"type": "patch", "patches": [], "interpolate": True})
        by_region[region]["surf"]["patches"].append(n)
    for r, sd in by_region.items():
        if "surf" in sd:
            sd["surf"]["patches"] = Raw("(" + " ".join(dict.fromkeys(sd["surf"]["patches"])) + ")")
    if not by_region:
        raise SampleError("No surfaces of that kind in the study.")
    return _surfaces_by_region(inst, case_dir, key, by_region, "surf.vtk")


def lid_patches(case_dir: str) -> dict:
    try:
        with open(os.path.join(case_dir, "gwtf_map.json"), encoding="utf-8") as f:
            return json.load(f).get("lid_patch", {})
    except (OSError, ValueError):
        return {}


def has_mesh(case_dir: str) -> bool:
    return bool(case_dir) and os.path.isfile(os.path.join(case_dir, "constant", "polyMesh", "owner"))


def _run(inst, case_dir: str, key: str, argv: list | None = None) -> None:
    from ..foam import environment as E

    env = P.run_env(inst, case_dir)
    os.makedirs(os.path.join(case_dir, "logs"), exist_ok=True)
    log = os.path.join(case_dir, "logs", f"log.sample.{key}")
    argv = argv or [P.solver_of(case_dir), "-postProcess", *_time_args(case_dir), "-func", key]
    with open(log, "w", encoding="utf-8") as f:
        rc = subprocess.run(inst.command(argv, case_dir), cwd=case_dir, env=env, stdout=f,
                            stderr=subprocess.STDOUT, timeout=600, **E.popen_options()).returncode
    if rc != 0:
        tail = open(log, errors="replace").read().strip().splitlines()[-8:]
        raise SampleError("OpenFOAM could not sample the result:\n" + "\n".join(tail))


def _run_dict(inst, case_dir: str, key: str, functions: dict) -> None:
    """Run several function objects in one pass (``-dict``), in the order given."""
    write(os.path.join(case_dir, "system", key), "dictionary", key, {"functions": functions})
    _run(inst, case_dir, key, [P.solver_of(case_dir), "-postProcess", *_time_args(case_dir), "-dict",
                               f"system/{key}"])


# OpenFOAM field (computed if need be) behind each user-facing scalar quantity
DERIVED = {
    "Pressure": ("p", {}),
    "Total Pressure": ("gwtfTotalP", {"gwtfTotalP": {
        "type": "pressure", "libs": Raw("(fieldFunctionObjects)"), "mode": "total", "p": "p", "U": "U",
        "rho": "rhoInf", "rhoInf": 1, "result": "gwtfTotalP"}}),
    "Velocity": ("gwtfMagU", {"gwtfMagU": {
        "type": "mag", "libs": Raw("(fieldFunctionObjects)"), "field": "U", "result": "gwtfMagU"}}),
    "Temperature": ("T", {}),
    "Concentration": ("C", {}),
}
for _i, _c in enumerate("XYZ"):
    DERIVED[f"Velocity {_c}"] = (f"U{_c.lower()}", {"gwtfComponents": {
        "type": "components", "libs": Raw("(fieldFunctionObjects)"), "field": "U"}})


def is_thermal(case_dir: str) -> bool:
    """Whether the case was written with heat transfer (absolute p in Pa, T in K)."""
    try:
        with open(os.path.join(case_dir, "gwtf.json"), encoding="utf-8") as f:
            return bool(json.load(f).get("thermal", False))
    except (OSError, ValueError, TypeError):
        return False


def has_scalar(case_dir: str) -> bool:
    """Whether the case tracks a concentration (field C)."""
    try:
        with open(os.path.join(case_dir, "gwtf.json"), encoding="utf-8") as f:
            return bool(json.load(f).get("scalar"))
    except (OSError, ValueError, TypeError):
        return False


FLUID = "fluid"


def regions(case_dir: str) -> list:
    """Mesh regions of a case with conduction in solids, fluid first ([] for one region)."""
    return P.regions_of(case_dir)


def _fields(case_dir: str, region: str = "") -> Raw:
    if region and region != FLUID:
        return Raw("(T)")                   # a solid has only a temperature
    names = ["p", "U"] + (["T"] if is_thermal(case_dir) else []) + (["C"] if has_scalar(case_dir) else [])
    return Raw("(" + " ".join(names) + ")")


def _in_region(funcs: dict, region: str) -> dict:
    """The same function objects, run on one mesh region."""
    if not region:
        return funcs
    return {k: dict(v, region=region) for k, v in funcs.items()}


def _named_dirs(case_dir: str, name: str) -> list:
    """Every folder called *name* under postProcessing. Where OpenFOAM puts a region's
    output depends on the function object and on how it ran: postProcessing/<region>/<name>
    from a solver run; postProcessing/<name>, postProcessing/<name>/<region> or
    postProcessing/sets/<name> from -postProcess (v2412)."""
    base = os.path.join(case_dir, "postProcessing")
    out = []
    for pat in (os.path.join(base, name), os.path.join(base, "*", name), os.path.join(base, "*", "*", name)):
        out += [d for d in glob.glob(pat) if os.path.isdir(d)]
    return out


def _region_files(case_dir: str, region: str, name: str, pattern: str) -> list:
    hits = []
    for d in _named_dirs(case_dir, name):
        hits += glob.glob(os.path.join(d, "*", pattern)) + glob.glob(os.path.join(d, "*", "*", pattern))
    return hits


def _clear_region(case_dir: str, region: str, name: str):
    import shutil

    for d in _named_dirs(case_dir, name):
        shutil.rmtree(d, ignore_errors=True)


def _surfaces_by_region(inst, case_dir: str, key: str, surfaces: dict, out_name: str, extra=None) -> str:
    """Sample surfaces in several regions in one pass and merge them into one VTK file.

    *surfaces* maps a region to its ``surfaces`` dictionary (regions left out are not
    sampled); *extra* adds function objects run first (derived fields)."""
    from . import vtk_legacy as VL

    funcs = dict(extra or {})
    names = {}
    for r, sd in surfaces.items():
        name = f"{key}_{r}"
        _clear_region(case_dir, r, name)
        names[r] = name
        funcs[name] = {"type": "surfaces", "libs": Raw("(sampling)"), "surfaceFormat": "vtk",
                       "formatOptions": VTK_FORMAT, "fields": _fields(case_dir, r),
                       "interpolationScheme": "cellPoint", "surfaces": sd, "region": r}
    _run_dict(inst, case_dir, key + "_run", funcs)
    parts = []
    for r, name in names.items():
        for path in _region_files(case_dir, r, name, "*.vtk"):
            try:
                parts.append(VL.read(path))
            except (OSError, ValueError):
                continue
    merged = VL.merge(parts)
    if not len(merged.points):
        raise SampleError("OpenFOAM wrote no result for this plot (is it inside the fluid or a body?).")
    _clear(case_dir, key)
    out_dir = os.path.join(case_dir, "postProcessing", key, "merged")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, out_name)
    VL.write(path, merged)
    return path


def _derived(quantities, thermal: bool = False, region: str = "") -> tuple[list[str], dict]:
    names, funcs = [], {}
    for q in quantities:
        name, fos = DERIVED[q]
        names.append(name)
        if thermal and q == "Total Pressure":
            # absolute pressure in Pa: the dynamic pressure needs the density field
            fos = {k: {kk: vv for kk, vv in v.items() if kk != "rhoInf"} | {"rho": "rho"} for k, v in fos.items()}
        funcs.update(_in_region(fos, region))
    return names, funcs


def field_ranges(inst, case_dir: str) -> dict:
    """quantity -> (min, max) in OpenFOAM's own units (see ``fields.Conversion``) over the
    whole fluid at the shown time. Cached."""
    t = shown_time(case_dir)
    cache = os.path.join(case_dir, "postProcessing", "gwtf_ranges.json")
    try:
        with open(cache, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("time") == t and data.get("mtime") == _mtime(case_dir, t):
            return {k: tuple(v) for k, v in data["ranges"].items()}
    except (OSError, ValueError, KeyError):
        pass
    key = "gwtf_ranges"
    _clear(case_dir, key)
    thermal = is_thermal(case_dir)
    regs = regions(case_dir)
    scalar = has_scalar(case_dir)
    qs = [q for q in DERIVED if (thermal or q != "Temperature") and (scalar or q != "Concentration")]
    fluid = FLUID if regs else ""
    names, funcs = _derived(qs, thermal, fluid)
    funcs[key] = dict({"type": "fieldMinMax", "libs": Raw("(fieldFunctionObjects)"), "mode": "magnitude",
                       "location": False, "fields": Raw("(" + " ".join(names) + ")")},
                      **({"region": fluid} if fluid else {}))
    for r in regs[1:]:                       # solids: temperature only
        _clear_region(case_dir, r, f"{key}_{r}")
        funcs[f"{key}_{r}"] = {"type": "fieldMinMax", "libs": Raw("(fieldFunctionObjects)"), "mode": "magnitude",
                               "location": False, "fields": Raw("(T)"), "region": r}
    if fluid:
        _clear_region(case_dir, fluid, key)
    _run_dict(inst, case_dir, key + "_run", funcs)

    def table(path):
        header, row = None, None
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("# Time"):
                    header = line[1:].split()
                elif line.strip() and not line.startswith("#"):
                    row = line.split()
        return dict(zip(header, row)) if header and row else {}

    if fluid:
        hits = _region_files(case_dir, fluid, key, "fieldMinMax.dat")
        col = table(max(hits, key=os.path.getmtime)) if hits else {}
    else:
        col = table(_found(case_dir, key, "fieldMinMax.dat"))
    if not col:
        raise SampleError("OpenFOAM reported no field ranges.")
    ranges = {q: (float(col[f"min({n})"]), float(col[f"max({n})"])) for q, n in zip(qs, names)
              if f"min({n})" in col}
    for r in regs[1:]:
        hits = _region_files(case_dir, r, f"{key}_{r}", "fieldMinMax.dat")
        c = table(max(hits, key=os.path.getmtime)) if hits else {}
        if "min(T)" in c and "Temperature" in ranges:
            lo, hi = ranges["Temperature"]
            ranges["Temperature"] = (min(lo, float(c["min(T)"])), max(hi, float(c["max(T)"])))
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    with open(cache, "w", encoding="utf-8") as f:
        json.dump({"time": t, "mtime": _mtime(case_dir, t), "ranges": ranges}, f)
    return ranges


def _mtime(case_dir, t):
    for sub in ("", FLUID):
        try:
            return os.path.getmtime(os.path.join(case_dir, t, sub, "U"))
        except (OSError, TypeError):
            continue
    return None


def _clear(case_dir: str, key: str):
    for d in (os.path.join(case_dir, "postProcessing", key),
              os.path.join(case_dir, "postProcessing", "sets", key)):
        if os.path.isdir(d):
            import shutil

            shutil.rmtree(d, ignore_errors=True)


def _found(case_dir: str, key: str, pattern: str) -> str:
    hits = glob.glob(os.path.join(case_dir, "postProcessing", key, "*", pattern)) + glob.glob(
        os.path.join(case_dir, "postProcessing", "sets", key, "*", pattern))
    if not hits:
        raise SampleError("OpenFOAM wrote no result for this plot (is the plane inside the fluid?).")
    return max(hits, key=os.path.getmtime)


def _bounds(bounds_m):
    return Raw(f"{vec(bounds_m[0])} {vec(bounds_m[1])}")


def cut_plane(inst, case_dir: str, key: str, origin_m, normal, bounds_m=None) -> str:
    """A plane through the fluid. Before the study is solved it cuts the bare mesh (no fields),
    which is what Preview Mesh shows."""
    _clear(case_dir, key)
    solved = latest_time(case_dir) is not None
    if solved and regions(case_dir):
        plane = dict({"type": "cuttingPlane", "point": vec(origin_m), "normal": vec(normal), "interpolate": True},
                     **({"bounds": _bounds(bounds_m)} if bounds_m else {}))
        return _surfaces_by_region(inst, case_dir, key, {r: {"plane": plane} for r in regions(case_dir)},
                                   "plane.vtk")
    write(os.path.join(case_dir, "system", key), "dictionary", key, {
        "type": "surfaces", "libs": Raw("(sampling)"), "surfaceFormat": "vtk", "formatOptions": VTK_FORMAT,
        "fields": _fields(case_dir) if solved else Raw("()"), "interpolationScheme": "cellPoint",
        "surfaces": {"plane": dict({"type": "cuttingPlane", "point": vec(origin_m), "normal": vec(normal),
                                    "interpolate": solved}, **({"bounds": _bounds(bounds_m)} if bounds_m else {}))},
    })
    if solved:
        _run(inst, case_dir, key)
    elif has_mesh(case_dir):
        _run(inst, case_dir, key, ["postProcess", "-func", key, "-constant"])
    else:
        raise SampleError("There is no mesh yet. Use Preview Mesh or Run.")
    return _found(case_dir, key, "plane.vtk")


def isosurface(inst, case_dir: str, key: str, quantity: str, value_raw: float) -> str:
    """The surface where *quantity* equals the value (in OpenFOAM's units), carrying the
    fields for colouring."""
    _clear(case_dir, key)
    regs = regions(case_dir)
    if regs:
        # temperature runs through the bodies too; flow quantities exist only in the fluid
        names, funcs = _derived([quantity], True, FLUID)
        iso = {"iso": {"type": "isoSurface", "isoField": names[0],
                       "isoValues": Raw(f"({fmt_number(float(value_raw))})"), "interpolate": True}}
        targets = regs if quantity == "Temperature" else [FLUID]
        try:
            return _surfaces_by_region(inst, case_dir, key, {r: iso for r in targets}, "iso.vtk", funcs)
        except SampleError:
            raise SampleError("No surface at that value: it is outside the range found.") from None
    names, funcs = _derived([quantity], is_thermal(case_dir))
    funcs[key] = {
        "type": "surfaces", "libs": Raw("(sampling)"), "surfaceFormat": "vtk", "formatOptions": VTK_FORMAT,
        "fields": _fields(case_dir), "interpolationScheme": "cellPoint",
        "surfaces": {"iso": {"type": "isoSurface", "isoField": names[0],
                             "isoValues": Raw(f"({fmt_number(float(value_raw))})"), "interpolate": True}},
    }
    _run_dict(inst, case_dir, key + "_run", funcs)
    try:
        return _found(case_dir, key, "iso.vtk")
    except SampleError:
        raise SampleError("No surface at that value: it is outside the range found in the fluid.") from None


def probes(inst, case_dir: str, key: str, points_m: list) -> list:
    """p and U (and T) at each point, in OpenFOAM's units. ``None`` for a point outside the fluid."""
    if not points_m:
        return []
    _clear(case_dir, key)
    thermal = is_thermal(case_dir)
    if regions(case_dir):
        return _probes_by_region(inst, case_dir, key, points_m)
    write(os.path.join(case_dir, "system", key), "dictionary", key, {
        "type": "probes", "libs": Raw("(sampling)"), "fields": _fields(case_dir),
        "probeLocations": Raw("(" + " ".join(vec(pt) for pt in points_m) + ")"),
    })
    _run(inst, case_dir, key)
    out: list = [None] * len(points_m)
    p_rows = _probe_table(_found(case_dir, key, "p"))
    u_rows = _probe_table(_found(case_dir, key, "U"))
    t_rows = _probe_table(_found(case_dir, key, "T")) if thermal else []
    for i in range(len(points_m)):
        if i < len(p_rows) and i < len(u_rows) and p_rows[i] is not None and u_rows[i] is not None:
            out[i] = {"p": p_rows[i][0], "U": u_rows[i]}
            if i < len(t_rows) and t_rows[i] is not None:
                out[i]["T"] = t_rows[i][0]
    return out


def _probes_by_region(inst, case_dir: str, key: str, points_m: list) -> list:
    """Probes in a case with solids: each point takes its values from the region it is in
    (no pressure or velocity inside a body)."""
    import math

    regs = regions(case_dir)
    funcs = {}
    for r in regs:
        _clear_region(case_dir, r, f"{key}_{r}")
        funcs[f"{key}_{r}"] = {"type": "probes", "libs": Raw("(sampling)"), "fields": _fields(case_dir, r),
                               "probeLocations": Raw("(" + " ".join(vec(pt) for pt in points_m) + ")"),
                               "region": r}
    _run_dict(inst, case_dir, key + "_run", funcs)
    out: list = [None] * len(points_m)

    def rows(r, field):
        hits = _region_files(case_dir, r, f"{key}_{r}", field)
        return _probe_table(max(hits, key=os.path.getmtime)) if hits else []

    for r in regs:
        t_rows = rows(r, "T")
        if r == FLUID:
            p_rows, u_rows = rows(r, "p"), rows(r, "U")
        for i in range(len(points_m)):
            if out[i] is not None or i >= len(t_rows) or t_rows[i] is None:
                continue
            if r == FLUID and i < len(p_rows) and p_rows[i] is not None and i < len(u_rows):
                out[i] = {"p": p_rows[i][0], "U": u_rows[i], "T": t_rows[i][0]}
            elif r != FLUID:
                out[i] = {"p": math.nan, "U": [0.0, 0.0, 0.0], "T": t_rows[i][0], "region": r}
    return out


def _probe_table(path: str) -> list:
    """The last row of an OpenFOAM probe file as one entry per probe (None if not found)."""
    last = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.strip() and not line.startswith("#"):
                last = line
    if last is None:
        return []
    nums = [float(x) for x in last.replace("(", " ").replace(")", " ").split()[1:]]
    width = 3 if os.path.basename(path) == "U" else 1
    rows = [nums[k:k + width] for k in range(0, len(nums), width)]
    return [None if any(abs(v) > 1e299 for v in r) else r for r in rows]


def densify(points_m: list, samples: int) -> tuple:
    """*samples* points evenly spaced along a polyline, and their distance from its start."""
    import numpy as np

    pts = np.asarray(points_m, dtype=float)
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    total = float(cum[-1])
    if total <= 0:
        raise SampleError("The line has no length.")
    s = np.linspace(0.0, total, max(2, int(samples)))
    out = np.empty((len(s), 3))
    for k in range(3):
        out[:, k] = np.interp(s, cum, pts[:, k])
    return out, s


def line(inst, case_dir: str, key: str, points_m: list, samples: int = 100) -> dict:
    """p and U along a line or polyline through *points_m*, with the distance from its
    start. Points outside the fluid are left out.
    Returns {"distance": [...], "p": [...], "U": [[...], ...], "points": [[...], ...]}."""
    import numpy as np

    pts, dist = densify(points_m, samples)
    _clear(case_dir, key)
    regs = regions(case_dir)
    sets = {"line": {"type": "cloud", "axis": "xyz", "points": Raw("(" + " ".join(vec(pt) for pt in pts) + ")")}}
    paths = []
    if regs:
        funcs = {}
        for r in regs:
            _clear_region(case_dir, r, f"{key}_{r}")
            funcs[f"{key}_{r}"] = {"type": "sets", "libs": Raw("(sampling)"), "setFormat": "csv",
                                   "fields": _fields(case_dir, r), "interpolationScheme": "cellPoint",
                                   "sets": sets, "region": r}
        _run_dict(inst, case_dir, key + "_run", funcs)
        for r in regs:
            hits = _region_files(case_dir, r, f"{key}_{r}", "line*.csv")
            if hits:
                paths.append(max(hits, key=os.path.getmtime))
    else:
        write(os.path.join(case_dir, "system", key), "dictionary", key, {
            "type": "sets", "libs": Raw("(sampling)"), "setFormat": "csv", "fields": _fields(case_dir),
            "interpolationScheme": "cellPoint", "sets": sets,
        })
        _run(inst, case_dir, key)
        try:
            paths.append(_found(case_dir, key, "line*.csv"))
        except SampleError:
            pass
    if not paths:
        raise SampleError("The line does not pass through the fluid.")
    out = {"distance": [], "p": [], "U": [], "points": []}
    if is_thermal(case_dir):
        out["T"] = []
    for path in paths:
        with open(path, encoding="utf-8", errors="replace") as f:
            head = f.readline().strip().split(",")
            idx = {h: i for i, h in enumerate(head)}
            for row in f:
                v = row.strip().split(",")
                if len(v) < len(head):
                    continue
                xyz = np.array([float(v[idx[c]]) for c in "xyz"])
                k = int(np.argmin(np.linalg.norm(pts - xyz, axis=1)))
                out["distance"].append(float(dist[k]))
                out["points"].append(xyz.tolist())
                out["p"].append(float(v[idx["p"]]) if "p" in idx else float("nan"))
                out["U"].append([float(v[idx[f"U_{c}"]]) for c in range(3)] if "U_0" in idx else [0.0, 0.0, 0.0])
                if "T" in out:
                    out["T"].append(float(v[idx["T"]]))
    if not out["distance"]:
        raise SampleError("The line does not pass through the fluid.")
    order = sorted(range(len(out["distance"])), key=out["distance"].__getitem__)
    return {k: [vals[i] for i in order] for k, vals in out.items()}


def patch_surface(inst, case_dir: str, key: str, patches: list[str], by_region: dict | None = None) -> str:
    """Boundary surfaces. *by_region* (cases with solids) maps each region to its patches."""
    _clear(case_dir, key)
    if by_region:
        surfaces = {r: {"surf": {"type": "patch", "patches": Raw("(" + " ".join(ps) + ")"), "interpolate": True}}
                    for r, ps in by_region.items() if ps}
        return _surfaces_by_region(inst, case_dir, key, surfaces, "surf.vtk")
    write(os.path.join(case_dir, "system", key), "dictionary", key, {
        "type": "surfaces", "libs": Raw("(sampling)"), "surfaceFormat": "vtk", "formatOptions": VTK_FORMAT,
        "fields": _fields(case_dir), "interpolationScheme": "cellPoint",
        "surfaces": {"surf": {"type": "patch", "patches": Raw("(" + " ".join(patches) + ")"),
                              "interpolate": True}},
    })
    _run(inst, case_dir, key)
    return _found(case_dir, key, "surf.vtk")


def streamlines(inst, case_dir: str, key: str, seed_patches: list[str], count: int, seed_points=None,
                bounds_m=None) -> str:
    """Trajectories from lids (*seed_patches*), or from *seed_points* (m) in the fluid."""
    _clear(case_dir, key)
    if seed_points:
        seeds = {"type": "cloud", "axis": "xyz",
                 "points": Raw("(" + " ".join(vec(p) for p in seed_points) + ")")}
    else:
        seeds = {"type": "patchSeed", "patches": Raw("(" + " ".join(seed_patches) + ")"),
                 "axis": "xyz", "maxPoints": int(count)}
    write(os.path.join(case_dir, "system", key), "dictionary", key, {
        "type": "streamLine", "libs": Raw("(fieldFunctionObjects)"), "setFormat": "vtk",
        "formatOptions": VTK_FORMAT, "U": "U", "direction": "forward", "fields": _fields(case_dir),
        "lifeTime": LIFETIME, "nSubCycle": SUBCYCLES, "cloud": f"{key}Tracks",
        **({"region": FLUID} if regions(case_dir) else {}),
        "seedSampleSet": seeds,
        **({"bounds": _bounds(bounds_m)} if bounds_m else {}),
    })
    if regions(case_dir):
        _clear_region(case_dir, FLUID, key)
    _run(inst, case_dir, key)
    if regions(case_dir):
        hits = _region_files(case_dir, FLUID, key, "*.vtk")
        if not hits:
            raise SampleError("OpenFOAM wrote no trajectories.")
        return max(hits, key=os.path.getmtime)
    path = _found(case_dir, key, "*.vtk")
    try:
        return _continued(inst, case_dir, key, path, bounds_m)
    except Exception:  # noqa: BLE001 - the trajectories as OpenFOAM drew them are still good
        return path


def _cell_centres(inst, case_dir: str):
    """Cell and boundary face centres of the mesh (``writeCellCentres``, kept per mesh)."""
    from . import tracks as T

    owner = os.path.join(case_dir, "constant", "polyMesh", "owner")
    found = [p for p in glob.glob(os.path.join(case_dir, "[0-9]*", "C"))
             if os.path.getmtime(p) >= os.path.getmtime(owner)]
    if not found:
        _run(inst, case_dir, "writeCellCentres")
        found = glob.glob(os.path.join(case_dir, "[0-9]*", "C"))
    if not found:
        raise SampleError("OpenFOAM wrote no cell centres.")
    cells, patches = T.read_centres(max(found, key=os.path.getmtime))
    return T.Boundary(cells, patches, T.wall_patches(case_dir))


def _continued(inst, case_dir: str, key: str, path: str, bounds_m) -> str:
    """The trajectories in *path*, carried on past the walls they ran into (see tracks.py)."""
    import numpy as np

    from . import tracks as T
    from . import vtk_legacy as VTK

    pd = VTK.read(path)
    if not pd.lines:
        return path
    boundary = _cell_centres(inst, case_dir)
    more = f"{key}_more"

    def trace(points):
        _clear(case_dir, more)
        write(os.path.join(case_dir, "system", more), "dictionary", more, {
            "type": "streamLine", "libs": Raw("(fieldFunctionObjects)"), "setFormat": "vtk",
            "formatOptions": VTK_FORMAT, "U": "U", "direction": "forward", "fields": _fields(case_dir),
            "lifeTime": LIFETIME, "nSubCycle": SUBCYCLES, "cloud": f"{more}Tracks",
            "seedSampleSet": {"type": "cloud", "axis": "xyz",
                              "points": Raw("(" + " ".join(vec(p) for p in points) + ")")},
            **({"bounds": _bounds(bounds_m)} if bounds_m else {}),
        })
        _run(inst, case_dir, more)
        return VTK.read(_found(case_dir, more, "*.vtk"))

    inside = None
    if bounds_m:
        lo, hi = np.asarray(bounds_m[0], float), np.asarray(bounds_m[1], float)
        pad = 0.01 * np.linalg.norm(hi - lo)
        inside = lambda p: np.all((p > lo + pad) & (p < hi - pad), axis=1)  # noqa: E731
    joined = T.continue_tracks(pd, trace, boundary, inside)
    if joined is pd:
        return path
    out = os.path.join(os.path.dirname(path), "joined.vtk")
    VTK.write(out, joined)
    return out
