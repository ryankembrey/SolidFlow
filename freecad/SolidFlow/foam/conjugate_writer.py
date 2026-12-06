# SPDX-License-Identifier: LGPL-2.1-or-later
"""Write a conjugate heat transfer case: heat flows through the fluid and conducts
through the solid bodies, solved together by ``chtMultiRegionSimpleFoam``.

The mesh covers every region at once (``snappyHexMesh`` with one point inside each), then
``splitMeshRegions -cellZones`` cuts it into a mesh per region, joined by coupled
``<a>_to_<b>`` patches on which temperature and heat flux match. The fluid region is
written exactly as a single-region heat transfer case (``case_writer``), in the region's
own folders; each solid gets its temperature and its conductivity.
"""

from __future__ import annotations

import os
import shutil

from . import case_writer as W
from . import spec as S
from .dictionaries import Raw, uniform, vec, write

FLUID = W.FLUID_REGION


def _reset_regions(case_dir: str):
    """Remove region folders left by an earlier conjugate (or single-region) case."""
    for top in ("constant", "system", "0.orig"):
        base = os.path.join(case_dir, top)
        if not os.path.isdir(base):
            continue
        for d in os.listdir(base):
            full = os.path.join(base, d)
            if os.path.isdir(full) and d not in ("triSurface", "polyMesh"):
                shutil.rmtree(full)
    for f in ("regionProperties", "cellToRegion", "thermophysicalProperties", "turbulenceProperties",
              "transportProperties", "g"):
        path = os.path.join(case_dir, "constant", f)
        if os.path.exists(path):
            os.remove(path)


def solid_sizing(base: float, shapes: dict, surface_level: int) -> float:
    """Shrink the base cell so the thinnest body is about three surface cells thick.

    A body thinner than a cell is lost by the mesher (or left with cells that are not
    connected), so its thickness, estimated as 2V/A (exact for a plate), caps the size."""
    for name, shp in shapes.items():
        if name == FLUID or shp.Area <= 0:
            continue
        t = 2.0 * shp.Volume / shp.Area * W.SCALE
        base = min(base, 2 ** surface_level * t / 3.0)
    return base


def write_conjugate(case_dir: str, case: S.CaseSpec, fluid, solids: dict, named: dict,
                    location=None) -> W.CaseInfo:
    """*fluid*: the fluid region (mm). *solids*: region name -> body shape. *named*: patch
    name -> faces that keep a surface of their own (lids, picked faces)."""
    from ..geometry import conjugate as C
    from ..geometry import fluid as G

    os.makedirs(case_dir, exist_ok=True)
    for sub in ("system", "constant", "0.orig", "logs"):
        os.makedirs(os.path.join(case_dir, sub), exist_ok=True)
    _reset_regions(case_dir)
    tri = os.path.join(case_dir, "constant", "triSurface")
    if os.path.isdir(tri):
        shutil.rmtree(tri)
    os.makedirs(tri)

    regions = C.split(fluid, solids, named, FLUID)
    kinds = W.patch_kinds(case)
    level = max(1, min(5, int(case.mesh.level)))
    lv = W.MESH_LEVELS[level]
    fluid_shape = regions.shapes[FLUID]
    fluid_outer = {s.name: s.faces for s in regions.surfaces if s.regions == (FLUID,)}
    bc_patches = {p for b in case.boundaries if b.bc_type not in (S.WALL, S.SLIP_WALL) for p in b.patches}
    base, passage = W.sizing(fluid_shape, fluid_outer, bc_patches, level)
    base = solid_sizing(base, regions.shapes, lv["surface"])

    info = W.CaseInfo(case_dir, base, 0, (0, 0, 0))
    info.thermal, info.density = True, case.density
    info.regions = {FLUID: "fluid", **{sd.name: "solid" for sd in case.solids}}
    info.solid_labels = {sd.name: sd.label or sd.name for sd in case.solids}
    every = list(regions.shapes.values())
    import Part

    whole = Part.makeCompound(every)
    deflection = min(G.tessellation_tolerance(whole), base / W.SCALE / 20)
    for srf in regions.surfaces:
        G.write_stl(os.path.join(tri, f"{srf.name}.stl"), srf.name, srf.faces, W.SCALE, deflection)
        area = sum(f.Area for f in srf.faces) * W.SCALE ** 2
        if srf.interface:
            kind, reg, nb = "interface", srf.regions[0], srf.regions[1]
        else:
            reg, nb = srf.regions[0], ""
            kind = kinds.get(srf.name, "wall") if reg == FLUID else "wall"
        info.patches[srf.name] = W.PatchInfo(srf.name, kind, area, W._face_set_dh(srf.faces) * W.SCALE, reg, nb)
    for name, (faces, regs) in regions.samples.items():
        if name in info.patches:          # the picked set also has faces on a body's outside
            name = f"{name}_wetted"
        G.write_stl(os.path.join(tri, f"{name}.stl"), name, faces, W.SCALE, deflection)
        area = sum(f.Area for f in faces) * W.SCALE ** 2
        info.patches[name] = W.PatchInfo(name, "sample", area, W._face_set_dh(faces) * W.SCALE, regs[0], regs[1])
    info.volumes = {sd.name: regions.shapes[sd.name].Volume * W.SCALE ** 3 for sd in case.solids}
    G.write_emesh(os.path.join(tri, "fluid.eMesh"), G.feature_edges(whole), W.SCALE, deflection)

    nudge = (0.1234567, 0.0987654, 0.0567891)
    locations = {}
    for name, pt in regions.points.items():
        if name == FLUID and location is not None:
            pt = location
        locations[name] = tuple(c * W.SCALE + base * f for c, f in zip(pt, nudge))
    info.location_in_mesh = locations[FLUID]
    vol = sum(s.Volume for s in every) * W.SCALE ** 3
    area = sum(s.Area for s in every) * W.SCALE ** 2
    info.estimated_cells = W.estimate_cells(vol, area, base, lv["surface"])

    W._write_block_mesh(case_dir, whole.BoundBox, base)
    W._write_snappy(case_dir, case, info, lv, level, locations=locations)
    W._write_mesh_quality(case_dir)
    info.u_ref = W._reference_velocity(case, info)

    # -- constant -----------------------------------------------------------------------
    solids_list = " ".join(sd.name for sd in case.solids)
    write(os.path.join(case_dir, "constant", "regionProperties"), "dictionary", "regionProperties", {
        "regions": Raw(f"(\n    fluid ({FLUID})\n    solid ({solids_list})\n)"),
    })
    fluid_const = os.path.join(case_dir, "constant", FLUID)
    os.makedirs(fluid_const, exist_ok=True)
    W._write_constant(case_dir, case)          # writes thermophysicalProperties, g and turbulence
    for f in ("thermophysicalProperties", "turbulenceProperties", "transportProperties"):
        src = os.path.join(case_dir, "constant", f)
        if os.path.exists(src):
            shutil.move(src, os.path.join(fluid_const, f))
    for sd in case.solids:
        d = os.path.join(case_dir, "constant", sd.name)
        os.makedirs(d, exist_ok=True)
        write(os.path.join(d, "thermophysicalProperties"), "dictionary", "thermophysicalProperties", {
            "thermoType": {"type": "heSolidThermo", "mixture": "pureMixture", "transport": "constIso",
                           "thermo": "hConst", "equationOfState": "rhoConst", "specie": "specie",
                           "energy": "sensibleEnthalpy"},
            "mixture": {"specie": {"molWeight": 50}, "transport": {"kappa": sd.conductivity},
                        "thermodynamics": {"Hf": 0, "Sf": 0, "Cp": sd.cp},
                        "equationOfState": {"rho": sd.density}},
        })
        if sd.heat_power:
            write(os.path.join(d, "fvOptions"), "dictionary", "fvOptions", {
                "heatSource": {"type": "scalarSemiImplicitSource", "selectionMode": "all",
                               "volumeMode": "absolute", "sources": {"h": Raw(f"({sd.heat_power!r} 0)")}},
            })

    # -- fields ------------------------------------------------------------------------
    d0 = os.path.join(case_dir, "0.orig")
    if os.path.isdir(d0):
        shutil.rmtree(d0)
    os.makedirs(d0)
    fluid_info = W.CaseInfo(case_dir, base, 0, info.location_in_mesh, u_ref=info.u_ref)
    fluid_info.patches = {n: p for n, p in info.patches.items()
                          if p.region == FLUID or p.neighbour == FLUID}
    fluid_info.patches = {n: p for n, p in fluid_info.patches.items() if p.kind != "sample"}
    W._write_fields(case_dir, case, fluid_info, passage, d0=os.path.join(d0, FLUID))
    t0 = case.thermal.initial_temperature
    cond = W._condition_of(case)
    for sd in case.solids:
        T, p = {}, {}
        for n, pi in info.patches.items():
            if pi.kind == "interface" and sd.name in (pi.region, pi.neighbour):
                other = pi.neighbour if pi.region == sd.name else pi.region
                name = f"{sd.name}_to_{other}"
                T[name] = W.coupled_temperature("solidThermo", t0)
            elif pi.kind not in ("sample", "interface") and pi.region == sd.name:
                name = n
                b = cond.get(n)
                if b is not None and b.bc_type == S.SYMMETRY:
                    T[name] = {"type": "symmetry"}
                else:
                    area = sum(info.patches[q].area for q in b.patches if q in info.patches) if b else 0.0
                    T[name] = W._wall_temperature(b, t0, area, "solidThermo")
            else:
                continue
            p[name] = ({"type": "symmetry"} if T[name]["type"] == "symmetry"
                       else {"type": "calculated", "value": uniform(W.P_ATM)})
        ds = os.path.join(d0, sd.name)
        os.makedirs(ds, exist_ok=True)
        write(os.path.join(ds, "T"), "volScalarField", "T",
              {"dimensions": Raw("[0 0 0 1 0 0 0]"), "internalField": uniform(t0), "boundaryField": T})
        write(os.path.join(ds, "p"), "volScalarField", "p",
              {"dimensions": Raw("[1 -1 -2 0 0 0 0]"), "internalField": uniform(W.P_ATM), "boundaryField": p})

    # -- system -----------------------------------------------------------------------
    info.goals = W._goal_readers(case, info)
    W._write_system(case_dir, case, info)       # controlDict, decomposeParDict, fluid schemes
    sysd = os.path.join(case_dir, "system")
    fluid_sys = os.path.join(sysd, FLUID)
    os.makedirs(fluid_sys, exist_ok=True)
    for f in ("fvSchemes", "fvSolution"):
        shutil.move(os.path.join(sysd, f), os.path.join(fluid_sys, f))
    # the top level still needs both files, with the sections every region would look up
    write(os.path.join(sysd, "fvSchemes"), "dictionary", "fvSchemes", {
        k: {} for k in ("ddtSchemes", "gradSchemes", "divSchemes", "laplacianSchemes",
                        "interpolationSchemes", "snGradSchemes")})
    write(os.path.join(sysd, "fvSolution"), "dictionary", "fvSolution", {})
    for sd in case.solids:
        d = os.path.join(sysd, sd.name)
        os.makedirs(d, exist_ok=True)
        write(os.path.join(d, "fvSchemes"), "dictionary", "fvSchemes", {
            "ddtSchemes": {"default": "steadyState"},
            "gradSchemes": {"default": Raw("Gauss linear")},
            "divSchemes": {"default": "none"},
            "laplacianSchemes": {"default": Raw("Gauss linear limited corrected 0.5")},
            "interpolationSchemes": {"default": "linear"},
            "snGradSchemes": {"default": Raw("limited corrected 0.5")},
        })
        write(os.path.join(d, "fvSolution"), "dictionary", "fvSolution", {
            "solvers": {"h": {"solver": "PCG", "preconditioner": "DIC", "tolerance": 1e-9, "relTol": 0.01}},
            "SIMPLE": {"nNonOrthogonalCorrectors": 1, "residualControl": {"h": 1e-8}},
            "relaxationFactors": {"equations": {"h": 1.0}},
        })
    W.write_decompose(case_dir, case.processes)
    _check(case, info, regions)
    info.save()
    return info


def _check(case: S.CaseSpec, info: W.CaseInfo, regions):
    W._check(case, info)
    for b in case.boundaries:
        if b.bc_type == S.WALL and b.thermal != S.ADIABATIC:
            wetted = [p for p in b.patches if info.patches.get(p) and info.patches[p].kind in ("interface", "sample")]
            if wetted:
                info.warnings.append(f"“{b.name}” heats or cools faces the fluid touches, but with conduction in "
                                     "solids those faces pass heat between body and fluid by themselves, so its "
                                     "heat setting is not used there. Put it on the outside faces of the body, "
                                     "or give the body a heat power.")
    for sd in case.solids:
        if sd.name not in regions.shapes:
            info.warnings.append(f"Body “{sd.label}” has no volume of its own and is left out.")
