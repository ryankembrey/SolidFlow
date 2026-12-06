# SPDX-License-Identifier: LGPL-2.1-or-later
"""Turn a :class:`~.spec.CaseSpec` plus fluid geometry into an OpenFOAM case.

The case targets OpenCFD OpenFOAM (v2306 and later). Without heat transfer it uses
``simpleFoam`` (steady, incompressible): pressure inside OpenFOAM is kinematic (p/ρ)
and every value shown to the user is converted back to Pa. With heat transfer it uses
``buoyantSimpleFoam`` with constant properties (Boussinesq density when gravity is
on): pressure is absolute around 1 bar and temperature is in kelvin.
"""

from __future__ import annotations

import json
import math
import os
import shutil
from dataclasses import asdict, dataclass, field

from . import spec as S
from . import scalars as SC
from . import particles as PT
from . import zones as ZN
from . import timefunc as TF
from . import turbulence as T
from .dictionaries import Raw, uniform, vec, write

SCALE = 0.001          # FreeCAD works in mm, OpenFOAM in m

# Mesh levels: base cells across the smallest passage, surface refinement level,
# and the number of boundary layers used when layers are switched on.
MESH_LEVELS = {
    1: dict(cells_across=5, surface=1, layers=2),
    2: dict(cells_across=7, surface=1, layers=3),
    3: dict(cells_across=10, surface=1, layers=3),
    4: dict(cells_across=12, surface=2, layers=4),
    5: dict(cells_across=16, surface=2, layers=5),
}
LEVEL_NAMES = {1: "Coarse", 2: "Medium-coarse", 3: "Medium", 4: "Fine", 5: "Very fine"}
CELLS_BETWEEN_LEVELS = 3


@dataclass
class PatchInfo:
    name: str
    kind: str          # "patch", "wall", "symmetry", "domain"; with conduction in solids also
                       # "interface" (between two regions) and "sample" (picked faces on one)
    area: float        # m²
    hydraulic_diameter: float  # m
    region: str = ""   # mesh region (conduction in solids), "" for a single-region case
    neighbour: str = ""  # interfaces: the region on the other side


@dataclass
class CaseInfo:
    case_dir: str
    cell_size: float                   # base cell size, m
    estimated_cells: int
    location_in_mesh: tuple
    patches: dict = field(default_factory=dict)
    u_ref: float = 1.0
    goals: list = field(default_factory=list)    # how to read each goal back
    warnings: list = field(default_factory=list)
    thermal: bool = False                        # heat transfer: absolute p in Pa, T in K
    density: float = 1.0                         # reference density, kg/m³
    regions: dict = field(default_factory=dict)  # conduction in solids: region -> "fluid"/"solid"
    solid_labels: dict = field(default_factory=dict)  # region -> the body's label
    volumes: dict = field(default_factory=dict)  # solid region -> volume, m³
    transient: bool = False                      # marches in seconds to an end time
    scalar: str = ""                             # the tracked concentration's name ("" when none)
    end_time: float = 0.0                        # s (transient)

    def save(self):
        with open(os.path.join(self.case_dir, "gwtf.json"), "w", encoding="utf-8") as f:
            d = asdict(self)
            json.dump(d, f, indent=1)

    @staticmethod
    def load(case_dir: str) -> "CaseInfo":
        with open(os.path.join(case_dir, "gwtf.json"), encoding="utf-8") as f:
            d = json.load(f)
        d["patches"] = {k: PatchInfo(**v) for k, v in d["patches"].items()}
        d["location_in_mesh"] = tuple(d["location_in_mesh"])
        return CaseInfo(**d)


# --------------------------------------------------------------------------------------
# Sizing
# --------------------------------------------------------------------------------------

def _face_set_dh(faces) -> float:
    area = sum(f.Area for f in faces)
    perim = sum(e.Length for f in faces for w in [f.OuterWire] + [x for x in f.Wires if not x.isSame(f.OuterWire)]
                for e in w.Edges)
    return 4.0 * area / perim if perim > 0 else math.sqrt(area)


def sizing(fluid, patches: dict, bc_patches: set, level: int) -> tuple[float, float]:
    """Return (base cell size in m, smallest passage in m).

    The smallest passage is the smaller of the volume's hydraulic diameter
    (4V/A) and the hydraulic diameter of each opening that has a condition.
    """
    dh_volume = 4.0 * fluid.Volume / fluid.Area * SCALE
    passage = dh_volume
    for name, faces in patches.items():
        if name in bc_patches:
            passage = min(passage, _face_set_dh(faces) * SCALE)
    lv = MESH_LEVELS[level]
    base = passage / lv["cells_across"]
    return base, passage


# Measured against snappyHexMesh on the benchmark parts (tests/benchmark.py): the octree
# estimate below misses the cells added by boundary layers and by snapping, which come
# to between a third and two thirds more on top.
ESTIMATE_FACTOR = 1.65


def estimate_cells(volume_m3: float, area_m2: float, base: float, surface_level: int) -> int:
    n = volume_m3 / base ** 3
    for lvl in range(1, surface_level + 1):
        h = base / 2 ** lvl
        shell = area_m2 * CELLS_BETWEEN_LEVELS * h
        n += shell / h ** 3 * (1 - 1 / 8)
    return int(n * ESTIMATE_FACTOR)


# --------------------------------------------------------------------------------------
# Writer
# --------------------------------------------------------------------------------------

def patch_kinds(case: S.CaseSpec) -> dict[str, str]:
    kinds = {}
    for b in case.boundaries:
        for p in b.patches:
            if b.bc_type in (S.WALL, S.SLIP_WALL):
                kinds[p] = "wall"
            elif b.bc_type == S.SYMMETRY:
                kinds[p] = "symmetry"
            else:
                kinds[p] = "patch"
    return kinds


def write_case(case_dir: str, case: S.CaseSpec, fluid, patches: dict, location=None, solids=None,
               named=None, zones=None) -> CaseInfo:
    """Write a complete case. *fluid* and *patches* are FreeCAD shapes in mm.

    For external flow *fluid* is the bodies (fitted to the domain, see
    ``geometry.external.fit_bodies``) and *patches* their faces by patch name. With
    conduction in solids (``case.conjugate``) *solids* maps each solid region to its body
    and *named* gives the faces that keep their own patch (lids, picked faces). *zones* maps
    each porous or rotating region's zone name to its body (mm)."""
    from ..geometry import fluid as G

    if case.external is not None:
        return _write_external(case_dir, case, fluid, patches)
    if case.conjugate:
        from .conjugate_writer import write_conjugate

        return write_conjugate(case_dir, case, fluid, solids or {}, named or {}, location)

    os.makedirs(case_dir, exist_ok=True)
    for sub in ("system", "constant", "0.orig", "logs"):
        os.makedirs(os.path.join(case_dir, sub), exist_ok=True)
    tri = os.path.join(case_dir, "constant", "triSurface")
    if os.path.isdir(tri):
        shutil.rmtree(tri)
    os.makedirs(tri)

    kinds = patch_kinds(case)
    for name in patches:
        kinds.setdefault(name, "wall")
    bc_patches = {p for b in case.boundaries if b.bc_type not in (S.WALL, S.SLIP_WALL) for p in b.patches}
    level = max(1, min(5, int(case.mesh.level)))
    lv = MESH_LEVELS[level]
    base, passage = sizing(fluid, patches, bc_patches, level)

    info = CaseInfo(case_dir, base, 0, (0, 0, 0))
    # -- geometry --------------------------------------------------------------------
    deflection = min(G.tessellation_tolerance(fluid), base / SCALE / 20)
    for name, faces in patches.items():
        G.write_stl(os.path.join(tri, f"{name}.stl"), name, faces, SCALE, deflection)
        area = sum(f.Area for f in faces) * SCALE ** 2
        info.patches[name] = PatchInfo(name, kinds[name], area, _face_set_dh(faces) * SCALE)
    G.write_emesh(os.path.join(tri, "fluid.eMesh"), G.feature_edges(fluid), SCALE, deflection)
    ZN.write_all(case_dir, case, tri, zones or {}, deflection)

    if location is None:
        found = G.interior_point(fluid, clearance=True)
        if found is None:
            raise RuntimeError("Could not find a point inside the fluid region.")
        location = found[0]
    # nudge off any cell face so snappy never sits exactly on one
    loc = tuple(c * SCALE + base * f for c, f in zip(location, (0.1234567, 0.0987654, 0.0567891)))
    info.location_in_mesh = loc
    info.estimated_cells = estimate_cells(fluid.Volume * SCALE ** 3, fluid.Area * SCALE ** 2, base,
                                          lv["surface"])

    _write_block_mesh(case_dir, fluid.BoundBox, base)
    _write_snappy(case_dir, case, info, lv, level)
    _write_mesh_quality(case_dir)
    u_ref = _reference_velocity(case, info)
    info.u_ref = u_ref
    _write_constant(case_dir, case)
    _write_fields(case_dir, case, info, passage)
    info.thermal, info.density = case.thermal is not None, case.density
    info.transient = case.transient is not None
    info.scalar = case.scalar.name if case.scalar else ""
    info.end_time = case.transient.end_time if case.transient else 0.0
    info.goals = _goal_readers(case, info)
    _write_system(case_dir, case, info)
    PT.write_all(case_dir, case, kinds)
    _check(case, info)
    info.save()
    return info


def _write_block_mesh(case_dir, bb, base):
    margin = 1.5 * base
    lo = [bb.XMin * SCALE - margin, bb.YMin * SCALE - margin, bb.ZMin * SCALE - margin]
    hi = [bb.XMax * SCALE + margin, bb.YMax * SCALE + margin, bb.ZMax * SCALE + margin]
    n = [max(1, math.ceil((h - l) / base)) for l, h in zip(lo, hi)]
    hi = [l + k * base for l, k in zip(lo, n)]   # keep cells exactly cubic
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    verts = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
             (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    write(os.path.join(case_dir, "system", "blockMeshDict"), "dictionary", "blockMeshDict", {
        "scale": 1,
        "vertices": [vec(v) for v in verts],
        "blocks": [Raw(f"hex (0 1 2 3 4 5 6 7) ({n[0]} {n[1]} {n[2]}) simpleGrading (1 1 1)")],
        "edges": Raw("()"),
        "boundary": Raw("(\n    background\n    {\n        type patch;\n        faces\n        (\n"
                        "            (3 7 6 2) (0 4 7 3) (2 6 5 1) (1 5 4 0) (0 3 2 1) (4 5 6 7)\n"
                        "        );\n    }\n)"),
    })


def _write_snappy(case_dir, case: S.CaseSpec, info: CaseInfo, lv, level, surf_level=None, boxes=(),
                  locations=None):
    """*boxes*: [(name, min_m, max_m, level)] volumes refined to a fixed level (external flow).
    *locations*: {region: point in m} to mesh several regions at once (conduction in solids)."""
    surf_level = lv["surface"] if surf_level is None else surf_level
    refine_extra = {}
    for r in case.mesh.refinements:
        for p in r.patches:
            refine_extra[p] = max(refine_extra.get(p, 0), int(r.level))
    geometry, ref_surfaces, layers, regions = {}, {}, {}, {}
    for bname, bmin, bmax, blevel in boxes:
        geometry[bname] = {"type": "searchableBox", "min": vec(bmin), "max": vec(bmax)}
        regions[bname] = {"mode": "inside", "levels": Raw(f"((1e15 {int(blevel)}))")}
    for name, p in info.patches.items():
        if p.kind in ("domain", "sample"):
            continue                       # blockMesh faces of an external domain, or faces only sampled
        geometry[f"{name}.stl"] = {"type": "triSurfaceMesh", "name": name}
        lvl = surf_level + refine_extra.get(name, 0)
        ref_surfaces[name] = {"level": (lvl, lvl), "patchInfo": {"type": "wall" if p.kind == "interface" else p.kind}}
        if p.kind == "wall" and (not locations or p.region == FLUID_REGION):
            n_layers = case.mesh.layers if case.mesh.layers else lv["layers"]
            layers[name] = {"nSurfaceLayers": n_layers}
    # porous and rotating regions: cells near their bodies are refined to the surface level, so
    # the zones made from them (whole cells, see foam.zones) follow the bodies closely. The
    # bodies are not snapped to: they lie inside the fluid.
    for z in [p.zone for p in case.porous] + [r.zone for r in case.rotating]:
        if z == S.ALL_CELLS or f"zone_{z}" in geometry:
            continue
        geometry[ZN.zone_file(z)] = {"type": "triSurfaceMesh", "name": f"zone_{z}"}
        near = 2.0 * info.cell_size / 2 ** surf_level
        regions[f"zone_{z}"] = {"mode": "distance", "levels": Raw(f"(({near:.6g} {int(surf_level)}))")}
    add_layers = bool(case.mesh.boundary_layers and layers)
    write(os.path.join(case_dir, "system", "snappyHexMeshDict"), "dictionary", "snappyHexMeshDict", {
        "castellatedMesh": True,
        "snap": True,
        "addLayers": add_layers,
        "geometry": geometry,
        "castellatedMeshControls": {
            "maxLocalCells": 2000000,
            "maxGlobalCells": 30000000,
            "minRefinementCells": 0,
            "maxLoadUnbalance": 0.10,
            "nCellsBetweenLevels": CELLS_BETWEEN_LEVELS,
            "features": [{"file": '"fluid.eMesh"', "level": surf_level}],
            "refinementSurfaces": ref_surfaces,
            "resolveFeatureAngle": 30,
            "refinementRegions": regions,
            "locationInMesh": vec(info.location_in_mesh),
            "allowFreeStandingZoneFaces": True,
        },
        "snapControls": {
            "nSmoothPatch": 3,
            "tolerance": 2.0,
            "nSolveIter": 50,
            "nRelaxIter": 5,
            "nFeatureSnapIter": 10,
            "implicitFeatureSnap": False,
            "explicitFeatureSnap": True,
            "multiRegionFeatureSnap": False,
        },
        "addLayersControls": {
            "relativeSizes": True,
            "layers": layers,
            "expansionRatio": 1.2,
            "finalLayerThickness": 0.4,
            "minThickness": 0.1,
            "nGrow": 0,
            "featureAngle": 120,
            "slipFeatureAngle": 30,
            "nRelaxIter": 5,
            "nSmoothSurfaceNormals": 1,
            "nSmoothNormals": 3,
            "nSmoothThickness": 10,
            "maxFaceThicknessRatio": 0.5,
            "maxThicknessToMedialRatio": 0.3,
            "minMedialAxisAngle": 90,
            "nBufferCellsNoExtrude": 0,
            "nLayerIter": 50,
        },
        "meshQualityControls": {"#include": Raw('"meshQualityDict"')},
        "mergeTolerance": 1e-6,
    })
    # '#include' must not be written as a key/value pair with a semicolon
    path = os.path.join(case_dir, "system", "snappyHexMeshDict")
    text = open(path, encoding="utf-8").read().replace('#include "meshQualityDict";', '#include "meshQualityDict"')
    if locations:
        import re

        rows = "".join(f"        ({vec(pt)} {name})\n" for name, pt in locations.items())
        text = re.sub(r"^(\s*)locationInMesh\s+[^;]*;", lambda m: f"{m.group(1)}locationsInMesh\n{m.group(1)}(\n"
                      + rows + f"{m.group(1)});", text, count=1, flags=re.M)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _write_mesh_quality(case_dir):
    write(os.path.join(case_dir, "system", "meshQualityDict"), "dictionary", "meshQualityDict", {
        "maxNonOrtho": 65,
        "maxBoundarySkewness": 20,
        "maxInternalSkewness": 4,
        "maxConcave": 80,
        "minVol": 1e-30,
        "minTetQuality": 1e-15,
        "minArea": -1,
        "minTwist": 0.02,
        "minDeterminant": 0.001,
        "minFaceWeight": 0.05,
        "minVolRatio": 0.01,
        "minTriangleTwist": -1,
        "nSmoothScale": 4,
        "errorReduction": 0.75,
        "relaxed": {"maxNonOrtho": 75},
    })


def _write_constant(case_dir, case: S.CaseSpec):
    write(os.path.join(case_dir, "constant", "transportProperties"), "dictionary", "transportProperties", {
        "transportModel": "Newtonian",
        "nu": case.viscosity,
        "rho": case.density,     # read by Solid Flow only; simpleFoam ignores it
    })
    write(os.path.join(case_dir, "constant", "turbulenceProperties"), "dictionary", "turbulenceProperties",
          T.properties(T.model_of(case.turbulence)))
    for f in ("thermophysicalProperties", "g"):
        path = os.path.join(case_dir, "constant", f)
        if os.path.exists(path):
            os.remove(path)
    if case.thermal is not None:
        _write_thermophysical(case_dir, case)


def _reference_velocity(case: S.CaseSpec, info: CaseInfo) -> float:
    speeds = []
    for b in case.boundaries:
        area = sum(info.patches[p].area for p in b.patches if p in info.patches) or 1.0
        if b.bc_type == S.INLET_VELOCITY:
            speeds.append(abs(b.value))
        elif b.bc_type == S.INLET_VOLUME_FLOW:
            speeds.append(abs(b.value) / area)
        elif b.bc_type == S.INLET_MASS_FLOW:
            speeds.append(abs(b.value) / (case.density * area))
        elif b.bc_type == S.INLET_PRESSURE:
            speeds.append(math.sqrt(2 * abs(b.value) / case.density))
    speeds = [s for s in speeds if s > 0]
    return max(speeds) if speeds else 1.0


def _write_fields(case_dir, case: S.CaseSpec, info: CaseInfo, passage: float, d0=None):
    rho = case.density
    mix_len = 0.07 * passage
    tf = T.TurbulenceFields(T.model_of(case.turbulence), info.u_ref, 0.05, mix_len, case.viscosity)
    U, p = {}, {}
    assigned = set()
    for b in case.boundaries:
        for name in b.patches:
            if name not in info.patches:
                continue
            assigned.add(name)
            area = info.patches[name].area
            t = b.bc_type
            varying = case.transient is not None and TF.varies(b)

            def profiled(value, b=b, varying=varying):
                return TF.function1(b.profile, value) if varying else value

            if t == S.INLET_VELOCITY:
                U[name] = {"type": "surfaceNormalFixedValue", "refValue": uniform(-abs(b.value)),
                           "value": uniform((0, 0, 0))}
                if varying:
                    U[name]["ramp"] = TF.function1(b.profile, 1.0)     # a factor on refValue
                p[name] = {"type": "zeroGradient"}
                tf.inlet(name, b.turbulence_intensity)
            elif t in (S.INLET_VOLUME_FLOW, S.INLET_MASS_FLOW):
                # flowRateInletVelocity spreads the flow over the whole condition; with several
                # patches each gets its share by area.
                share = area / sum(info.patches[q].area for q in b.patches if q in info.patches)
                if t == S.INLET_VOLUME_FLOW:
                    U[name] = {"type": "flowRateInletVelocity",
                               "volumetricFlowRate": profiled(abs(b.value) * share),
                               "extrapolateProfile": False, "value": uniform((0, 0, 0))}
                else:
                    # the density is constant here, so a mass flow is a volume flow of m / ρ (the
                    # heat-transfer writer turns it back into a mass flow on the solver's ρ field)
                    U[name] = {"type": "flowRateInletVelocity",
                               "volumetricFlowRate": profiled(abs(b.value) * share / rho),
                               "extrapolateProfile": False, "value": uniform((0, 0, 0)),
                               "_massFlowRate": profiled(abs(b.value) * share)}
                p[name] = {"type": "zeroGradient"}
                tf.inlet(name, b.turbulence_intensity)
            elif t == S.INLET_PRESSURE:
                p[name] = {"type": "totalPressure", "p0": uniform(b.value / rho), "value": uniform(b.value / rho),
                           "_pa": b.value}
                if varying:       # (heat-transfer runs refuse a varying pressure: see objects.build)
                    p[name].update(type="uniformTotalPressure", p0=profiled(b.value / rho))
                U[name] = {"type": "pressureInletOutletVelocity", "value": uniform((0, 0, 0))}
                tf.inlet(name, b.turbulence_intensity)
            elif t == S.OUTLET_PRESSURE:
                p[name] = {"type": "fixedValue", "value": uniform(b.value / rho), "_pa": b.value}
                if varying:
                    p[name].update(type="uniformFixedValue", uniformValue=profiled(b.value / rho))
                U[name] = {"type": "inletOutlet", "inletValue": uniform((0, 0, 0)), "value": uniform((0, 0, 0))}
                tf.outlet(name)
            elif t == S.OUTLET_OUTFLOW:
                p[name] = {"type": "zeroGradient"}
                U[name] = {"type": "zeroGradient"}
                tf.plain(name, "zeroGradient")
            elif t == S.SLIP_WALL:
                for d in (U, p):
                    d[name] = {"type": "slip"}
                tf.plain(name, "slip")
            elif t == S.SYMMETRY:
                for d in (U, p):
                    d[name] = {"type": "symmetry"}
                tf.plain(name, "symmetry")
            else:  # wall
                U[name] = {"type": "noSlip"}
                p[name] = {"type": "zeroGradient"}
                tf.wall(name)
    for name in list(info.patches) + ["background"]:
        if name in assigned:
            continue
        U[name] = {"type": "noSlip"}
        p[name] = {"type": "zeroGradient"}
        tf.wall(name)

    _save_fields(case_dir, case, info, (0, 0, 0), U, p, tf, d0)


# --------------------------------------------------------------------------------------
# External flow
# --------------------------------------------------------------------------------------

# Surface cells across the body (its reference length) and boundary layers, per level
EXTERNAL_LEVELS = {
    1: dict(cells_across=10, layers=2),
    2: dict(cells_across=16, layers=3),
    3: dict(cells_across=24, layers=3),
    4: dict(cells_across=34, layers=4),
    5: dict(cells_across=48, layers=5),
}
FACE_QUADS = {"XMin": "(0 4 7 3)", "XMax": "(1 2 6 5)", "YMin": "(0 1 5 4)", "YMax": "(3 7 6 2)",
              "ZMin": "(0 3 2 1)", "ZMax": "(4 5 6 7)"}
FAR_FIELD_PATCH = "farField"


def domain_patch(face: str, kind: str) -> str:
    if kind == S.FAR_FIELD:
        return FAR_FIELD_PATCH
    return ("symmetry" if kind == S.SYMMETRY_PLANE else "ground") + face


def external_sizing(ext: S.ExternalSpec, level: int) -> tuple:
    """(base cell, surface level, surface cell) in m. The background cell is about the body
    size; the surface level halves it down to the cell size the mesh level asks for."""
    L = max(ext.reference_length, 1e-9)
    h_surface = L / EXTERNAL_LEVELS[level]["cells_across"]
    surf_level = max(2, min(8, int(round(math.log2(0.8 * L / h_surface)))))
    return h_surface * 2 ** surf_level, surf_level, h_surface


def _write_external(case_dir, case: S.CaseSpec, bodies, patches: dict) -> CaseInfo:
    from ..geometry import external as X
    from ..geometry import fluid as G

    import FreeCAD

    ext = case.external
    os.makedirs(case_dir, exist_ok=True)
    for sub in ("system", "constant", "0.orig", "logs"):
        os.makedirs(os.path.join(case_dir, sub), exist_ok=True)
    tri = os.path.join(case_dir, "constant", "triSurface")
    if os.path.isdir(tri):
        shutil.rmtree(tri)
    os.makedirs(tri)

    level = max(1, min(5, int(case.mesh.level)))
    base, surf_level, h_surface = external_sizing(ext, level)
    lo = [c for c in ext.domain_min]
    hi = [c for c in ext.domain_max]
    info = CaseInfo(case_dir, base, 0, (0, 0, 0))

    # body surfaces
    kinds = patch_kinds(case)
    deflection = min(G.tessellation_tolerance(bodies), h_surface / SCALE / 10)
    for name, faces in patches.items():
        G.write_stl(os.path.join(tri, f"{name}.stl"), name, faces, SCALE, deflection)
        area = sum(f.Area for f in faces) * SCALE ** 2
        info.patches[name] = PatchInfo(name, kinds.get(name, "wall"), area, _face_set_dh(faces) * SCALE)
    G.write_emesh(os.path.join(tri, "fluid.eMesh"), G.feature_edges(bodies), SCALE, deflection)

    # domain faces (made by blockMesh)
    for face, kind in ext.faces.items():
        name = domain_patch(face, kind)
        i = "XYZ".index(face[0])
        dims = [hi[k] - lo[k] for k in range(3) if k != i]
        area = dims[0] * dims[1]
        if name in info.patches:
            info.patches[name].area += area
        else:
            info.patches[name] = PatchInfo(name, "domain", area, 0.0)

    # a point in the fluid: near a domain corner, nudged off cell faces
    bb_body = bodies.BoundBox
    loc = None
    for fx, fy, fz in ((0.31, 0.29, 0.27), (0.69, 0.33, 0.71), (0.27, 0.73, 0.31), (0.5, 0.5, 0.93)):
        p = [lo[0] + fx * (hi[0] - lo[0]), lo[1] + fy * (hi[1] - lo[1]), lo[2] + fz * (hi[2] - lo[2])]
        pm = FreeCAD.Vector(*(c / SCALE for c in p))
        if not bb_body.isInside(pm) or not any(s.isInside(pm, 1e-6, True) for s in bodies.Solids):
            loc = tuple(c + base * f for c, f in zip(p, (0.1234567, 0.0987654, 0.0567891)))
            break
    if loc is None:
        raise RuntimeError("Could not find a point in the fluid around the bodies.")
    info.location_in_mesh = loc

    # refinement around the bodies and along the wake
    boxes = []
    for k, (bmin, bmax, depth) in enumerate(X.refinement_boxes(bb_body, ext.direction, ext.reference_length / SCALE,
                                                              FreeCAD.Vector(*(c / SCALE for c in lo)),
                                                              FreeCAD.Vector(*(c / SCALE for c in hi)))):
        lvl = surf_level - depth
        if lvl >= 1:
            boxes.append((f"{'near' if depth == 1 else 'wake'}Region", tuple(c * SCALE for c in bmin),
                          tuple(c * SCALE for c in bmax), lvl))

    n = [max(1, math.ceil((h - l) / base - 1e-9)) for l, h in zip(lo, hi)]
    verts = [(lo[0], lo[1], lo[2]), (hi[0], lo[1], lo[2]), (hi[0], hi[1], lo[2]), (lo[0], hi[1], lo[2]),
             (lo[0], lo[1], hi[2]), (hi[0], lo[1], hi[2]), (hi[0], hi[1], hi[2]), (lo[0], hi[1], hi[2])]
    groups: dict = {}
    for face, kind in ext.faces.items():
        groups.setdefault(domain_patch(face, kind), (kind, []))[1].append(FACE_QUADS[face])
    btype = {S.FAR_FIELD: "patch", S.SYMMETRY_PLANE: "symmetry", S.GROUND: "wall"}
    boundary = "(\n" + "".join(
        f"    {name}\n    {{\n        type {btype[kind]};\n        faces ({' '.join(quads)});\n    }}\n"
        for name, (kind, quads) in groups.items()) + ")"
    write(os.path.join(case_dir, "system", "blockMeshDict"), "dictionary", "blockMeshDict", {
        "scale": 1,
        "vertices": [vec(v) for v in verts],
        "blocks": [Raw(f"hex (0 1 2 3 4 5 6 7) ({n[0]} {n[1]} {n[2]}) simpleGrading (1 1 1)")],
        "edges": Raw("()"),
        "boundary": Raw(boundary),
    })

    lv = {"surface": surf_level, "layers": EXTERNAL_LEVELS[level]["layers"]}
    _write_snappy(case_dir, case, info, lv, level, surf_level=surf_level, boxes=boxes)
    _write_mesh_quality(case_dir)

    # cell estimate: background, refinement boxes, then shells around the bodies
    vol = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])
    est = vol / base ** 3
    for _, bmin, bmax, lvl in boxes:
        bv = math.prod(max(b - a, 0) for a, b in zip(bmin, bmax))
        est += bv / (base / 2 ** lvl) ** 3 * (1 - 1 / 8 ** lvl) * 0.9
    body_area = sum(f.Area for f in bodies.Faces) * SCALE ** 2
    top = surf_level - (2 if len(boxes) == 2 else 1 if boxes else 0)
    for lvl in range(max(1, top), surf_level + 1):
        h = base / 2 ** lvl
        est += body_area * CELLS_BETWEEN_LEVELS * h / h ** 3 * (1 - 1 / 8)
    info.estimated_cells = int(est * ESTIMATE_FACTOR)

    info.u_ref = ext.speed
    _write_constant(case_dir, case)
    _write_external_fields(case_dir, case, info)
    info.thermal, info.density = case.thermal is not None, case.density
    info.transient = case.transient is not None
    info.scalar = case.scalar.name if case.scalar else ""
    info.end_time = case.transient.end_time if case.transient else 0.0
    info.goals = _goal_readers(case, info)
    _write_system(case_dir, case, info)
    if ext.speed <= 0:
        info.warnings.append("The free-stream speed is zero, so nothing drives the flow.")
    if info.estimated_cells > 3_000_000:
        info.warnings.append(f"About {info.estimated_cells / 1e6:.1f} million cells are expected; "
                             "this needs a lot of memory and time. Consider a lower mesh level.")
    info.save()
    return info


def _write_external_fields(case_dir, case: S.CaseSpec, info: CaseInfo):
    ext = case.external
    u = ext.velocity
    # the free stream's eddy viscosity is ten times the molecular: that sets its length scale
    k0 = 1.5 * (max(ext.speed, 1e-6) * ext.turbulence_intensity) ** 2
    length = math.sqrt(k0) / (T.C_MU ** 0.25 * (k0 / (10.0 * case.viscosity)))
    tf = T.TurbulenceFields(T.model_of(case.turbulence), ext.speed, ext.turbulence_intensity, length,
                            case.viscosity)
    U, p = {}, {}
    kinds = patch_kinds(case)
    for name, pinfo in info.patches.items():
        if name == FAR_FIELD_PATCH:
            U[name] = {"type": "freestreamVelocity", "freestreamValue": uniform(u), "value": uniform(u)}
            p[name] = {"type": "freestreamPressure", "freestreamValue": uniform(0), "value": uniform(0), "_pa": 0.0}
            tf.far_field(name)
        elif (name.startswith("symmetry") and pinfo.kind == "domain") or kinds.get(name) == "symmetry":
            for d in (U, p):
                d[name] = {"type": "symmetry"}
            tf.plain(name, "symmetry")
        elif kinds.get(name) == "wall" and any(name in b.patches and b.bc_type == S.SLIP_WALL
                                               for b in case.boundaries):
            for d in (U, p):
                d[name] = {"type": "slip"}
            tf.plain(name, "slip")
        else:   # body walls and ground
            U[name] = {"type": "noSlip"}
            p[name] = {"type": "zeroGradient"}
            tf.wall(name)
    _save_fields(case_dir, case, info, u, U, p, tf)


P_ATM = 1e5     # absolute pressure the heat-transfer solver works around, Pa
FLUID_REGION = "fluid"


def _save_fields(case_dir, case: S.CaseSpec, info: CaseInfo, u0, U, p, tf: T.TurbulenceFields, d0=None):
    """Write 0.orig (or *d0*, a region's folder in it). *p* holds kinematic pressure
    conditions; with heat transfer they become p_rgh conditions in absolute pressure and T
    (and alphat) are added. *tf* holds the turbulence fields' conditions."""
    d0 = d0 or os.path.join(case_dir, "0.orig")
    if os.path.isdir(d0):
        shutil.rmtree(d0)
    os.makedirs(d0)
    plain_U = {n: {k: v for k, v in d.items() if not k.startswith("_")} for n, d in U.items()}
    write(os.path.join(d0, "U"), "volVectorField", "U",
          {"dimensions": Raw("[0 1 -1 0 0 0 0]"), "internalField": uniform(u0), "boundaryField": plain_U})
    if case.thermal is None:
        for d in p.values():
            d.pop("_pa", None)
        write(os.path.join(d0, "p"), "volScalarField", "p",
              {"dimensions": Raw("[0 2 -2 0 0 0 0]"), "internalField": uniform(0), "boundaryField": p})
    else:
        _write_thermal_fields(d0, case, info, p, U, u0)
    tf.write(d0)
    SC.write_field(d0, case, U)


def _p_rgh(d: dict) -> dict:
    """The p_rgh condition matching a kinematic p condition."""
    t = d["type"]
    pa = d.get("_pa")
    if t == "totalPressure":
        return {"type": "prghTotalPressure", "p0": uniform(P_ATM + pa), "value": uniform(P_ATM + pa)}
    if t == "fixedValue":
        return {"type": "prghPressure", "p": uniform(P_ATM + pa), "value": uniform(P_ATM + pa)}
    if t == "freestreamPressure":
        # p_rgh uniform is the hydrostatic state, so the far field holds it whatever gravity is
        return {"type": "freestreamPressure", "freestreamValue": uniform(P_ATM), "value": uniform(P_ATM)}
    if t in ("slip", "symmetry"):
        return {"type": t}
    return {"type": "fixedFluxPressure", "value": uniform(P_ATM)}


def _condition_of(case: S.CaseSpec) -> dict:
    return {p: b for b in case.boundaries for p in b.patches}


def _wall_temperature(b, t0, total_area: float = 0.0, kappa_method: str = "fluidThermo") -> dict:
    """T condition of a wall. *total_area* (m²) is the area of all the condition's patches:
    a heat power is shared between them by area (as a uniform flux)."""
    kind = b.thermal if b is not None else S.ADIABATIC
    if kind == S.WALL_TEMPERATURE:
        return {"type": "fixedValue", "value": uniform(b.temperature)}
    if kind in (S.HEAT_FLUX, S.HEAT_POWER, S.CONVECTION):
        d = {"type": "externalWallHeatFluxTemperature", "kappaMethod": kappa_method}
        if kind == S.HEAT_FLUX:
            d.update({"mode": "flux", "q": uniform(b.heat)})
        elif kind == S.HEAT_POWER:
            # OpenFOAM's power mode puts the whole power on each patch; the faces of one
            # condition can be several patches, so spread it as a flux instead
            d.update({"mode": "flux", "q": uniform(b.heat / total_area if total_area > 0 else 0.0)})
        else:
            d.update({"mode": "coefficient", "h": uniform(b.htc), "Ta": uniform(b.temperature)})
        d["value"] = uniform(t0)
        return d
    return {"type": "zeroGradient"}


def coupled_temperature(kappa_method: str, t0: float) -> dict:
    """T on a fluid-solid or solid-solid interface: both sides share temperature and flux."""
    return {"type": "compressible::turbulentTemperatureRadCoupledMixed", "Tnbr": "T", "qrNbr": "none",
            "qr": "none", "kappaMethod": kappa_method, "value": uniform(t0)}


def _write_thermal_fields(d0, case: S.CaseSpec, info: CaseInfo, p: dict, U: dict, u0):
    th = case.thermal
    t0 = th.initial_temperature
    cond = _condition_of(case)
    p_rgh, p_abs, T, alphat = {}, {}, {}, {}
    for name, d in p.items():
        p_rgh[name] = _p_rgh(d)
        p_abs[name] = {"type": "calculated", "value": uniform(P_ATM)}
        b = cond.get(name)
        pinfo = info.patches.get(name)
        kind = d["type"]
        if kind in ("symmetry",):
            T[name] = {"type": "symmetry"}
            alphat[name] = {"type": "symmetry"}
            p_abs[name] = {"type": "symmetry"}
            continue
        alphat[name] = {"type": "calculated", "value": uniform(0)}
        if kind == "slip":
            T[name] = {"type": "zeroGradient"}
            continue
        t = b.bc_type if b is not None else None
        if pinfo is not None and pinfo.kind == "interface":
            T[name] = coupled_temperature("fluidThermo", t0)
            alphat[name] = {"type": "compressible::alphatJayatillekeWallFunction", "Prt": 0.85, "value": uniform(0)}
            continue
        if name == FAR_FIELD_PATCH:
            T[name] = {"type": "inletOutlet", "inletValue": uniform(t0), "value": uniform(t0)}
        elif t in (S.INLET_VELOCITY, S.INLET_VOLUME_FLOW, S.INLET_MASS_FLOW):
            T[name] = {"type": "fixedValue", "value": uniform(b.temperature)}
        elif t == S.INLET_PRESSURE:
            T[name] = {"type": "inletOutlet", "inletValue": uniform(b.temperature), "value": uniform(b.temperature)}
        elif t in (S.OUTLET_PRESSURE, S.OUTLET_OUTFLOW):
            T[name] = {"type": "inletOutlet", "inletValue": uniform(t0), "value": uniform(t0)}
        else:     # walls, the ground and anything unassigned
            area = sum(info.patches[q].area for q in b.patches if q in info.patches) if b is not None else 0.0
            T[name] = _wall_temperature(b, t0, area)
            alphat[name] = {"type": "compressible::alphatJayatillekeWallFunction", "Prt": 0.85,
                            "value": uniform(0)}
        if pinfo is not None and pinfo.kind == "domain" and name != FAR_FIELD_PATCH and kind != "symmetry":
            T[name] = {"type": "zeroGradient"}
    # potentialFoam starts the flow from the same pressure conditions in kinematic form
    # (pipeline.solve_steps runs it with -pName pPot)
    # (a sealed enclosure has nothing to start: no pPot, and the step is skipped)
    if case.external is not None or any(b.bc_type in S.INLET_TYPES for b in case.boundaries):
        p_pot = {name: {k: v for k, v in d.items() if k != "_pa"} for name, d in p.items()}
        for d in p_pot.values():
            if d["type"] == "freestreamPressure":
                d.update({"freestreamValue": uniform(0), "value": uniform(0)})
        write(os.path.join(d0, "pPot"), "volScalarField", "pPot",
              {"dimensions": Raw("[0 2 -2 0 0 0 0]"), "internalField": uniform(0), "boundaryField": p_pot})
    for name, u in U.items():          # mass-flow inlets take the density from the solver
        if "_massFlowRate" in u:
            u.pop("volumetricFlowRate", None)
            u["massFlowRate"] = u.pop("_massFlowRate")
            u["rho"] = "rho"
    write(os.path.join(d0, "U"), "volVectorField", "U",
          {"dimensions": Raw("[0 1 -1 0 0 0 0]"),
           "internalField": uniform(u0), "boundaryField": U})
    write(os.path.join(d0, "p_rgh"), "volScalarField", "p_rgh",
          {"dimensions": Raw("[1 -1 -2 0 0 0 0]"), "internalField": uniform(P_ATM), "boundaryField": p_rgh})
    write(os.path.join(d0, "p"), "volScalarField", "p",
          {"dimensions": Raw("[1 -1 -2 0 0 0 0]"), "internalField": uniform(P_ATM), "boundaryField": p_abs})
    write(os.path.join(d0, "T"), "volScalarField", "T",
          {"dimensions": Raw("[0 0 0 1 0 0 0]"), "internalField": uniform(t0), "boundaryField": T})
    if not case.laminar:
        write(os.path.join(d0, "alphat"), "volScalarField", "alphat",
              {"dimensions": Raw("[1 -1 -1 0 0 0 0]"), "internalField": uniform(0), "boundaryField": alphat})


def _write_thermophysical(case_dir, case: S.CaseSpec):
    th = case.thermal
    mu = case.density * case.viscosity
    if th.buoyant:
        eos, eos_body = "Boussinesq", {"rho0": case.density, "T0": th.initial_temperature, "beta": th.expansion}
    else:
        eos, eos_body = "rhoConst", {"rho": case.density}
    write(os.path.join(case_dir, "constant", "thermophysicalProperties"), "dictionary", "thermophysicalProperties", {
        "thermoType": {"type": "heRhoThermo", "mixture": "pureMixture", "transport": "const", "thermo": "hConst",
                       "equationOfState": eos, "specie": "specie", "energy": "sensibleEnthalpy"},
        "mixture": {
            "specie": {"molWeight": 28.96},
            "equationOfState": eos_body,
            "thermodynamics": {"Cp": th.cp, "Hf": 0},
            "transport": {"mu": mu, "Pr": mu * th.cp / th.conductivity},
        },
    })
    write(os.path.join(case_dir, "constant", "g"), "uniformDimensionedVectorField", "g", {
        "dimensions": Raw("[0 1 -2 0 0 0 0]"),
        "value": vec(th.gravity if th.buoyant else (0, 0, 0)),
    })


def temperature_scale(case: S.CaseSpec) -> float:
    """The temperature difference that drives the case (K), for judging convergence.

    Never zero for a case with heat transfer: when only heat fluxes or heat sources drive
    it, a tiny value makes convergence judge temperatures against how much they rise over
    the run (see ``monitor._scale``), not against their distance from 0 °C."""
    if case.thermal is None:
        return 0.0
    temps = [case.thermal.initial_temperature]
    for b in case.boundaries:
        if b.bc_type in S.INLET_TYPES or b.thermal in (S.WALL_TEMPERATURE, S.CONVECTION):
            temps.append(b.temperature)
    return max(max(temps) - min(temps), 1e-6)



# --------------------------------------------------------------------------------------
# Goals
# --------------------------------------------------------------------------------------

WALL_HEAT_FLUX_FO = "heatFlow"


def _fo_name(idx: int, side: str, j: int) -> str:
    return f"goal{idx}{side}{j}"


def _surface_parts(i, side, patches, info, column, scale, sign=1, weighted=True, component=None):
    """One function object per patch; averages are combined area-weighted, sums added."""
    total_area = sum(info.patches[p].area for p in patches if p in info.patches) or 1.0
    parts = []
    for j, p in enumerate(patches):
        if p not in info.patches:
            continue
        w = info.patches[p].area / total_area if weighted else 1.0
        pi = info.patches[p]
        parts.append({"fo": _fo_name(i, side, j), "patch": p, "file": "surfaceFieldValue.dat",
                      "column": column, "scale": scale * sign * w, "component": component,
                      "region": _part_region(pi), "sampled": pi.kind == "sample"})
    return parts


def _part_region(pinfo) -> str:
    """The region a function object on this patch runs in ("" for a single-region case).
    Interfaces and picked faces on them are measured from the fluid side."""
    if not pinfo.region:
        return ""
    if pinfo.kind in ("interface", "sample") and FLUID_REGION in (pinfo.region, pinfo.neighbour):
        return FLUID_REGION
    return pinfo.region


def _goal_readers(case: S.CaseSpec, info: CaseInfo) -> list[dict]:
    """Describe where each goal's numbers appear and how to turn them into user values.

    A reader's value is the sum of its parts (each scaled) plus ``offset``. ``ref``, when
    set, is the magnitude convergence is judged against (temperatures: the driving
    temperature difference rather than the temperature itself)."""
    readers = []
    thermal = case.thermal is not None
    # Without heat transfer OpenFOAM's pressure is kinematic (p/ρ) and phi a volume flow;
    # with it pressure is absolute in Pa and phi a mass flow.
    rho = 1.0 if thermal else case.density
    p_offset = -P_ATM if thermal else 0.0
    t_ref = temperature_scale(case)
    for i, g in enumerate(case.goals):
        r = {"name": g.name, "type": g.goal_type, "quantity": g.quantity, "criterion": g.criterion,
             "unit": S.UNITS.get(g.quantity, ""), "abs": False, "parts": [], "offset": 0.0}
        if g.quantity in S.THERMAL_SURFACE_QUANTITIES and not thermal:
            raise ValueError(f"Goal “{g.name}” needs heat transfer to be switched on.")
        if g.quantity in S.SCALAR_SURFACE_QUANTITIES and case.scalar is None:
            raise ValueError(f"Goal “{g.name}” needs a tracked concentration: switch it on in the study.")
        if g.goal_type == S.GOAL_PRESSURE_DROP:
            r["unit"] = "Pa"
            r["parts"] = (_surface_parts(i, "a", g.patches, info, "areaAverage(p)", rho, 1)
                          + _surface_parts(i, "b", g.patches_b, info, "areaAverage(p)", rho, -1))
        elif g.goal_type == S.GOAL_SURFACE_AVERAGE:
            offset = 0.0
            if g.quantity == S.Q_PRESSURE:
                col, scale, offset = "areaAverage(p)", rho, p_offset
            elif g.quantity == S.Q_TOTAL_PRESSURE:
                col, scale, offset = "areaAverage(total(p))", rho, p_offset
            elif g.quantity == S.Q_TEMPERATURE:
                col, scale, offset = "areaAverage(T)", 1.0, -S.ZERO_CELSIUS
                r["ref"] = t_ref
            elif g.quantity == S.Q_BULK_TEMPERATURE:
                col, scale, offset = "weightedAverage(T)", 1.0, -S.ZERO_CELSIUS
                r["ref"] = t_ref
            elif g.quantity == S.Q_CONCENTRATION:
                col, scale = "areaAverage(C)", 1.0
            elif g.quantity == S.Q_BULK_CONCENTRATION:
                col, scale = "weightedAverage(C)", 1.0
            elif g.quantity == S.Q_HEAT_FLOW:
                col, scale = None, 1.0
                # one wallHeatFlux function object serves every goal: each registers a field
                # called wallHeatFlux, and a second one would clash with the first
                r["parts"] = []
                for p in g.patches:
                    pi = info.patches.get(p)
                    if pi is None:
                        continue
                    reg = _part_region(pi)
                    if pi.kind == "sample":
                        # picked faces on a wetted surface: integrate the wall heat flux over them
                        r["parts"].append({"fo": f"goal{i}s{len(r['parts'])}", "patch": p,
                                           "file": "surfaceFieldValue.dat", "column": "areaIntegrate(wallHeatFlux)",
                                           "scale": 1.0, "component": None, "region": reg, "sampled": True})
                    else:
                        r["parts"].append({"fo": WALL_HEAT_FLUX_FO + (f"_{reg}" if reg else ""), "patch": p,
                                           "file": "wallHeatFlux.dat", "column": "integral", "scale": 1.0,
                                           "component": None, "region": reg})
            else:
                col, scale = "areaAverage(U)", 1.0
            if col:
                r["parts"] = _surface_parts(i, "a", g.patches, info, col, scale, component=_component(g.quantity))
            r["offset"] = offset
        elif g.goal_type == S.GOAL_FLOW_RATE:
            if thermal:
                scale = 1.0 if g.quantity == S.Q_MASS_FLOW else 1.0 / case.density
            else:
                scale = rho if g.quantity == S.Q_MASS_FLOW else 1.0
            r["parts"] = _surface_parts(i, "a", g.patches, info, "sum(phi)", scale, weighted=False)
            r["abs"] = True
        elif g.goal_type == S.GOAL_FORCE:
            comp, scale = _component(g.quantity), rho if not thermal else 1.0
            if g.quantity in S.EXTERNAL_FORCE_QUANTITIES:
                ext = case.external
                if ext is None:
                    raise ValueError(f"Goal “{g.name}”: drag and lift need an external flow study.")
                comp = list(ext.direction if g.quantity in (S.Q_DRAG, S.Q_CD) else ext.lift_direction)
                if g.quantity in (S.Q_CD, S.Q_CL):
                    # coefficient = force / (½ ρ U² A); the force function object works in ρ = 1
                    if ext.reference_area <= 0 or ext.speed <= 0:
                        raise ValueError(f"Goal “{g.name}” needs a reference area and a free-stream speed.")
                    scale = 1.0 / (0.5 * ext.speed ** 2 * ext.reference_area)
                    if thermal:
                        scale /= case.density
            if g.quantity == S.Q_TORQUE:     # the moment about the goal's axis, through its point
                axis = g.axis
                n = sum(c * c for c in axis) ** 0.5 or 1.0
                comp = [c / n for c in axis]
            r["parts"] = [{"fo": _fo_name(i, "a", 0), "file": "moment.dat" if g.quantity == S.Q_TORQUE else "force.dat",
                           "column": "total", "scale": scale, "component": comp}]
        elif g.goal_type == S.GOAL_POINT:
            if g.quantity == S.Q_PRESSURE:
                fld, scale, r["offset"] = "p", rho, p_offset
            elif g.quantity == S.Q_TOTAL_PRESSURE:
                fld, scale, r["offset"] = "total(p)", rho, p_offset
            elif g.quantity == S.Q_TEMPERATURE:
                fld, scale, r["offset"] = "T", 1.0, -S.ZERO_CELSIUS
                r["ref"] = t_ref
            elif g.quantity == S.Q_CONCENTRATION:
                fld, scale = SC.FIELD, 1.0
            else:
                fld, scale = "U", 1.0
            r["parts"] = [{"fo": _fo_name(i, "a", 0), "file": fld, "column": "probe", "scale": scale,
                           "component": _component(g.quantity), "region": g.region}]
        elif g.goal_type == S.GOAL_BODY:
            if not case.conjugate:
                raise ValueError(f"Goal “{g.name}” needs conduction in solids to be switched on.")
            op = "max" if g.quantity == S.Q_MAX_TEMPERATURE else "volAverage"
            vols = info.volumes
            total = sum(v for b, v in vols.items() if b in g.bodies) or 1.0
            for j, body in enumerate(g.bodies):
                w = 1.0 if op == "max" else vols.get(body, total) / total
                r["parts"].append({"fo": _fo_name(i, "a", j), "file": "volFieldValue.dat", "column": f"{op}(T)",
                                   "scale": w, "component": None, "region": body, "operation": op})
            r["offset"] = -S.ZERO_CELSIUS
            r["ref"] = t_ref
            if op == "max":
                r["combine"] = "max"
        readers.append(r)
    return readers


def _component(q: str):
    return {S.Q_VX: 0, S.Q_FX: 0, S.Q_VY: 1, S.Q_FY: 1, S.Q_VZ: 2, S.Q_FZ: 2,
            S.Q_VELOCITY: "mag", S.Q_FORCE_MAG: "mag"}.get(q)


def _goal_function_objects(case: S.CaseSpec, info: CaseInfo) -> dict:
    fos = {}
    if any(g.quantity == S.Q_TOTAL_PRESSURE for g in case.goals):
        fos["totalPressure"] = {"type": "pressure", "libs": Raw("(fieldFunctionObjects)"), "mode": "total",
                                "result": Raw("total(p)"), "executeControl": "timeStep",
                                "writeControl": "writeTime"}
        if case.conjugate:
            fos["totalPressure"]["region"] = FLUID_REGION
    heat_patches: dict = {}
    fields_for = {"areaAverage(p)": "p", "areaAverage(total(p))": Raw("total(p)"), "areaAverage(U)": "U",
                  "sum(phi)": "phi", "areaAverage(T)": "T", "weightedAverage(T)": "T",
                  "areaIntegrate(wallHeatFlux)": "wallHeatFlux", "areaAverage(C)": SC.FIELD,
                  "weightedAverage(C)": SC.FIELD}
    for g, reader in zip(case.goals, info.goals):
        for part in reader["parts"]:
            if part["file"] == "surfaceFieldValue.dat":
                op = part["column"].split("(", 1)[0]
                fo = {
                    "type": "surfaceFieldValue", "libs": Raw("(fieldFunctionObjects)"),
                    "writeControl": "timeStep", "writeInterval": 1, "log": False, "writeFields": False,
                    "regionType": "patch", "name": part["patch"], "operation": op,
                    "fields": Raw(f"({fields_for[part['column']]})"),
                }
                if part.get("sampled"):
                    # picked faces that are part of a wetted surface: sample the fluid's boundary there
                    fo["regionType"] = "sampledSurface"
                    fo["sampledSurfaceDict"] = {"type": "meshedSurface", "surface": f"{part['patch']}.stl",
                                                "source": "boundaryFaces", "interpolate": False}
                    if "wallHeatFlux" in part["column"]:
                        heat_patches.setdefault(part["region"], {})["__interfaces__"] = None
                if op == "weightedAverage":
                    fo["weightField"] = "phi"
                if part.get("region"):
                    fo["region"] = part["region"]
                fos[part["fo"]] = fo
            elif part["file"] == "volFieldValue.dat":
                fos[part["fo"]] = {
                    "type": "volFieldValue", "libs": Raw("(fieldFunctionObjects)"), "writeControl": "timeStep",
                    "writeInterval": 1, "log": False, "writeFields": False, "region": part["region"],
                    "regionType": "all", "operation": part["operation"], "fields": Raw("(T)"),
                }
            elif part["file"] == "wallHeatFlux.dat":
                heat_patches.setdefault(part.get("region", ""), {}).setdefault(part["patch"], None)
            elif part["file"] in ("force.dat", "moment.dat"):
                fos[part["fo"]] = {
                    "type": "forces", "libs": Raw("(forces)"), "writeControl": "timeStep", "writeInterval": 1,
                    "log": False, "patches": Raw("(" + " ".join(g.patches) + ")"),
                    "CofR": vec(g.point if part["file"] == "moment.dat" else (0, 0, 0)),
                }
                if case.thermal is None:          # kinematic pressure: forces per unit density
                    fos[part["fo"]].update({"rho": "rhoInf", "rhoInf": 1.0})
            else:
                fos[part["fo"]] = {
                    "type": "probes", "libs": Raw("(sampling)"), "writeControl": "timeStep",
                    "writeInterval": 1, "log": False, "fields": Raw(f"({part['file']})"),
                    "probeLocations": Raw("(" + vec(g.point) + ")"),
                }
                if part.get("region"):
                    fos[part["fo"]]["region"] = part["region"]
    # one wallHeatFlux per region, ahead of anything that integrates the field it makes
    heat_fos = {}
    for reg, pats in heat_patches.items():
        if "__interfaces__" in pats:   # sampled faces need the flux on every wetted surface
            pats = {n: None for n in pats if n != "__interfaces__"}
            pats.update({n: None for n, pi in info.patches.items()
                         if pi.kind == "interface" and pi.region == reg})
        fo = {"type": "wallHeatFlux", "libs": Raw("(fieldFunctionObjects)"), "writeControl": "timeStep",
              "writeInterval": 1, "log": False, "writeFields": False,
              "patches": Raw("(" + " ".join(pats) + ")")}
        if reg:
            fo["region"] = reg
        heat_fos[WALL_HEAT_FLUX_FO + (f"_{reg}" if reg else "")] = fo
    fos = {**heat_fos, **fos}
    return fos


# --------------------------------------------------------------------------------------
# system/
# --------------------------------------------------------------------------------------

def control_dict(case: S.CaseSpec, info: CaseInfo) -> dict:
    """system/controlDict: iterations for a steady run, seconds with an adapting step for a
    transient one."""
    body = {
        "application": case.solver,
        "startFrom": "latestTime",
        "startTime": 0,
        "stopAt": "endTime",
        "writeFormat": "binary",
        "writePrecision": 8,
        "writeCompression": "off",
        "timeFormat": "general",
        "timePrecision": 8,
        "runTimeModifiable": True,
        # the concentration is solved before the goals read it
        "functions": {**SC.function_objects(case), **_goal_function_objects(case, info)},
    }
    if case.transient is None:
        body.update(endTime=int(case.max_iterations), deltaT=1, writeControl="timeStep",
                    writeInterval=int(case.max_iterations), purgeWrite=1)
        return body
    from . import transient

    body.update(transient.time_controls(case, info))
    body["functions"].update(transient.function_objects(case))
    body["functions"].update(PT.function_objects(case))
    return body


def _residuals(base: dict, model: T.Model) -> dict:
    key = T.residual_key(model)
    return {**base, key: 1e-6} if key else base


def _write_system(case_dir, case: S.CaseSpec, info: CaseInfo):
    model = T.model_of(case.turbulence)
    has_pressure = case.external is not None or any(b.bc_type in S.PRESSURE_TYPES for b in case.boundaries)
    write(os.path.join(case_dir, "system", "controlDict"), "dictionary", "controlDict", control_dict(case, info))
    if case.transient is not None:
        from . import transient

        transient.write_system(case_dir, case, info, has_pressure)
        write_decompose(case_dir, case.processes)
        return
    if case.thermal is not None:
        _write_thermal_system(case_dir, case, info, has_pressure)
        return
    write(os.path.join(case_dir, "system", "fvSchemes"), "dictionary", "fvSchemes", {
        "ddtSchemes": {"default": "steadyState"},
        "gradSchemes": {"default": Raw("Gauss linear"), "grad(U)": Raw("cellLimited Gauss linear 1"),
                        **T.grad_schemes(model)},
        "divSchemes": {
            "default": "none",
            "div(phi,U)": Raw("bounded Gauss linearUpwind grad(U)"),
            **T.div_schemes(model),
            **SC.div_schemes(case),
            "div((nuEff*dev2(T(grad(U)))))": Raw("Gauss linear"),
            "div(div(phi,U))": Raw("Gauss linear"),
        },
        "laplacianSchemes": {"default": Raw("Gauss linear limited corrected 0.5")},
        "interpolationSchemes": {"default": "linear"},
        "snGradSchemes": {"default": Raw("limited corrected 0.5")},
        "wallDist": {"method": "meshWave"},
    })
    simple = {
        "nNonOrthogonalCorrectors": 1,
        "consistent": True,
        "residualControl": _residuals({"p": 1e-5, "U": 1e-6}, model),
    }
    potential = {"nNonOrthogonalCorrectors": 3}
    if not has_pressure:
        simple["pRefPoint"] = vec(info.location_in_mesh)
        simple["pRefValue"] = 0
        potential.update(pRefPoint=vec(info.location_in_mesh), pRefValue=0)
    write(os.path.join(case_dir, "system", "fvSolution"), "dictionary", "fvSolution", {
        "solvers": {
            Raw('"(p|Phi)"'): {"solver": "GAMG", "smoother": "GaussSeidel", "tolerance": 1e-7, "relTol": 0.05},
            T.solver_key(model, "U"): {"solver": "smoothSolver", "smoother": "symGaussSeidel",
                                    "tolerance": 1e-8, "relTol": 0.1},
            **SC.solvers(case),
        },
        "SIMPLE": simple,
        "potentialFlow": potential,
        "relaxationFactors": {"equations": {"U": 0.9, Raw('".*"'): 0.8}},
        # Caching grad(U) is cheap and also works around a miscompiled in-place tensor
        # transpose in the conda-forge OpenFOAM v2412 build, which otherwise inflates the
        # viscous stress (laminar pipe pressure drop +21%). See tests/validate_pipe.py.
        "cache": {Raw("grad(U)"): Raw("")},
    })
    write_decompose(case_dir, case.processes)


def _write_thermal_system(case_dir, case: S.CaseSpec, info: CaseInfo, has_pressure: bool):
    """fvSchemes and fvSolution for buoyantSimpleFoam (heat transfer, optional buoyancy)."""
    model = T.model_of(case.turbulence)
    write(os.path.join(case_dir, "system", "fvSchemes"), "dictionary", "fvSchemes", {
        "ddtSchemes": {"default": "steadyState"},
        "gradSchemes": {"default": Raw("Gauss linear"), "grad(U)": Raw("cellLimited Gauss linear 1"),
                        **T.grad_schemes(model)},
        "divSchemes": {
            "default": "none",
            "div(phi,U)": Raw("bounded Gauss linearUpwind grad(U)"),
            "div(phi,h)": Raw("bounded Gauss limitedLinear 1"),
            "div(phi,K)": Raw("bounded Gauss limitedLinear 1"),
            **T.div_schemes(model),
            **SC.div_schemes(case),
            "div(((rho*nuEff)*dev2(T(grad(U)))))": Raw("Gauss linear"),
            "div(div(phi,U))": Raw("Gauss linear"),          # potentialFoam
        },
        "laplacianSchemes": {"default": Raw("Gauss linear limited corrected 0.5")},
        "interpolationSchemes": {"default": "linear"},
        "snGradSchemes": {"default": Raw("limited corrected 0.5")},
        "wallDist": {"method": "meshWave"},
    })
    simple = {
        "momentumPredictor": True,
        "nNonOrthogonalCorrectors": 1,
        "residualControl": _residuals({"p_rgh": 1e-5, "U": 1e-6, "h": 1e-7}, model),
    }
    if not has_pressure:
        simple["pRefPoint"] = vec(info.location_in_mesh)
        simple["pRefValue"] = P_ATM
    # Forced convection (no buoyancy) is one-way coupled: the energy equation can be solved
    # in full each iteration. With buoyancy, flow and heat feed each other and the energy
    # equation is held back a little. Both use the classic SIMPLE factors (U 0.7, p 0.3):
    # the tutorials' U 0.3 / p 0.7 makes a natural-convection flow take several times as
    # many iterations to spin up (tests/validate_cavity.py).
    relax = {"fields": {"rho": 1.0, "p_rgh": 0.3},
             "equations": {"U": 0.7, "h": 0.9 if case.thermal.buoyant else 1.0,
                           **({T.residual_key(model): 0.7} if model.solved else {})}}
    write(os.path.join(case_dir, "system", "fvSolution"), "dictionary", "fvSolution", {
        "solvers": {
            # p_rgh is absolute (about 1e5 Pa): an absolute tolerance of 1e-7 can sit below what
            # its residual ever reaches, and GAMG then runs to its iteration limit every time
            Raw('"(p_rgh|Phi)"'): {"solver": "GAMG", "smoother": "GaussSeidel", "tolerance": 1e-6, "relTol": 0.05,
                                   "maxIter": 100},
            # the energy equation carries heat the whole length of the part each iteration only
            # if its linear solve converges; a few smoothing sweeps move it a few cells
            "h": {"solver": "PBiCGStab", "preconditioner": "DILU", "tolerance": 1e-9, "relTol": 0.001},
            T.solver_key(model, "U"): {"solver": "smoothSolver", "smoother": "symGaussSeidel",
                                    "tolerance": 1e-8, "relTol": 0.1},
            **SC.solvers(case),
        },
        "SIMPLE": simple,
        "potentialFlow": {"nNonOrthogonalCorrectors": 3},
        "relaxationFactors": relax,
        "cache": {Raw("grad(U)"): Raw("")},     # see _write_system
    })
    write_decompose(case_dir, case.processes)


def _check(case: S.CaseSpec, info: CaseInfo):
    types = [b.bc_type for b in case.boundaries]
    natural = case.thermal is not None and case.thermal.buoyant
    heated = case.thermal is not None and (any(
        b.thermal != S.ADIABATIC for b in case.boundaries if b.bc_type == S.WALL)
        or any(sd.heat_power for sd in case.solids))
    if not any(t in S.INLET_TYPES for t in types) and not natural:
        info.warnings.append("There is no inlet condition, so nothing drives the flow.")
    if any(t in S.INLET_TYPES for t in types) and not any(t in S.PRESSURE_TYPES for t in types):
        info.warnings.append("No pressure condition is set; pressures are relative to an arbitrary point. "
                             "An Outlet Static Pressure condition is recommended.")
    if natural and not heated:
        info.warnings.append("Gravity is on but no wall is heated or cooled, so nothing drives natural "
                             "convection. Give the hot or cold walls a temperature or a heat flux.")
    if info.estimated_cells > 3_000_000:
        info.warnings.append(f"About {info.estimated_cells / 1e6:.1f} million cells are expected; "
                             "this needs a lot of memory and time. Consider a lower mesh level.")


def relax_mesh(case_dir: str) -> bool:
    """Make a failed snappyHexMesh run more forgiving: no boundary layers, looser quality
    limits. Returns False if there was nothing left to relax."""
    import re

    changed = False
    path = os.path.join(case_dir, "system", "snappyHexMeshDict")
    text = open(path, encoding="utf-8").read()
    new = re.sub(r"^addLayers\s+true;", "addLayers       false;", text, flags=re.M)
    changed |= new != text
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)
    path = os.path.join(case_dir, "system", "meshQualityDict")
    text = open(path, encoding="utf-8").read()
    new = text
    for key, value in (("maxNonOrtho", 75), ("maxBoundarySkewness", 30), ("maxInternalSkewness", 6)):
        new = re.sub(rf"^{key}\s+[\d.]+;", f"{key} {value};", new, count=1, flags=re.M)
    changed |= new != text
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)
    return changed


def processes_of(case_dir: str) -> int:
    """The process count the case was last split for (1 if unknown)."""
    import re

    try:
        text = open(os.path.join(case_dir, "system", "decomposeParDict"), encoding="utf-8").read()
        return max(1, int(re.search(r"numberOfSubdomains\s+(\d+);", text).group(1)))
    except (OSError, AttributeError, ValueError):
        return 1


def write_decompose(case_dir: str, processes: int) -> None:
    body = {"numberOfSubdomains": max(1, int(processes)), "method": "scotch"}
    write(os.path.join(case_dir, "system", "decomposeParDict"), "dictionary", "decomposeParDict", body)
    # a multi-region case splits each region by its own dictionary
    from .pipeline import regions_of

    for r in regions_of(case_dir):
        os.makedirs(os.path.join(case_dir, "system", r), exist_ok=True)
        write(os.path.join(case_dir, "system", r, "decomposeParDict"), "dictionary", "decomposeParDict", body)
