# SPDX-License-Identifier: LGPL-2.1-or-later
"""Regions of the fluid with their own physics: porous media and rotating regions (MRF).

A region is the fluid inside a closed body the user picks (a filter's outline, a cylinder
round an impeller), or the whole fluid (``spec.ALL_CELLS``). After meshing, ``topoSet``
gathers the cells whose centres lie inside each body into a named cell zone; the solver
then applies a porous resistance (``constant/fvOptions``) or a rotating frame
(``constant/MRFProperties``) there. Every file here is rewritten or removed on each write, so
a region taken out of the study leaves nothing behind.
"""

from __future__ import annotations

import os
import re

from . import spec as S
from .dictionaries import Raw, vec, write

SCALE = 0.001        # FreeCAD mm -> m
WHOLE_FLUID_ZONE = "allCells"     # the cell zone made when a rotating region is the whole fluid


def zone_name(label: str) -> str:
    """A cell zone name from a user label: letters, digits and underscores."""
    name = re.sub(r"\W+", "_", label).strip("_") or "zone"
    return name if name[0].isalpha() else f"z_{name}"


def zone_file(zone: str) -> str:
    return f"zone_{zone}.stl"


def write_surfaces(tri_dir: str, bodies: dict, deflection: float) -> None:
    """One closed STL per zone body (*bodies*: zone -> Part shape in mm)."""
    from ..geometry import fluid as G

    for zone, shape in bodies.items():
        if zone == S.ALL_CELLS:
            continue
        G.write_stl(os.path.join(tri_dir, zone_file(zone)), zone, list(shape.Faces), SCALE, deflection)


def cell_zone(zone: str) -> str:
    """The cell zone OpenFOAM knows a region by."""
    return WHOLE_FLUID_ZONE if zone == S.ALL_CELLS else zone


def write_topo_set(case_dir: str, zones: list[str]) -> None:
    """system/topoSetDict turning each zone's body (or the whole fluid) into a cell zone.
    Removed when there is nothing to mark."""
    path = os.path.join(case_dir, "system", "topoSetDict")
    marked = list(dict.fromkeys(zones))
    if not marked:
        if os.path.exists(path):
            os.remove(path)
        return
    actions = []
    for z in marked:
        name = cell_zone(z)
        if z == S.ALL_CELLS:
            source = "source boxToCell; box (-1e30 -1e30 -1e30) (1e30 1e30 1e30);"
        else:
            source = f"source searchableSurfaceToCell; surfaceType triSurfaceMesh; surfaceName {zone_file(z)};"
        actions.append(f"{{ name {name}_cells; type cellSet; action new; {source} }}")
        actions.append(f"{{ name {name}; type cellZoneSet; action new; source setToCellZone; set {name}_cells; }}")
    write(path, "dictionary", "topoSetDict", {"actions": Raw("(\n    " + "\n    ".join(actions) + "\n)")})


def _resistance(p: S.PorousSpec) -> dict:
    """d and f in the region's own axes: equal every way, or along *direction* with flow
    across it made ``across_factor`` times harder (a negative entry is OpenFOAM's
    'that multiple of the largest')."""
    if p.direction is None:
        d = (p.darcy,) * 3
        f = (p.forchheimer,) * 3
        rotation = "none"
    else:
        k = -abs(p.across_factor)
        d = (p.darcy, k, k) if p.darcy > 0 else (0, 0, 0)
        f = (p.forchheimer, k, k) if p.forchheimer > 0 else (0, 0, 0)
        e1 = _unit(p.direction)
        rotation = {"type": "axes", "e1": vec(e1), "e2": vec(_normal_to(e1))}
    return {"d": vec(d), "f": vec(f), "coordinateSystem": {"origin": vec((0, 0, 0)), "rotation": rotation}}


def _unit(v):
    n = sum(c * c for c in v) ** 0.5 or 1.0
    return tuple(c / n for c in v)


def _normal_to(e1):
    """Any unit vector square to *e1*."""
    a = (0.0, 0.0, 1.0) if abs(e1[2]) < 0.9 else (1.0, 0.0, 0.0)
    c = (e1[1] * a[2] - e1[2] * a[1], e1[2] * a[0] - e1[0] * a[2], e1[0] * a[1] - e1[1] * a[0])
    return _unit(c)


def write_fv_options(case_dir: str, case: S.CaseSpec, region: str = "") -> None:
    """constant/fvOptions with a Darcy-Forchheimer source per porous region."""
    path = os.path.join(case_dir, "constant", region, "fvOptions")
    if not case.porous:
        if os.path.exists(path):
            os.remove(path)
        return
    body = {}
    for p in case.porous:
        body[f"porosity_{p.zone}"] = {
            "type": "explicitPorositySource",
            "explicitPorositySourceCoeffs": {
                "selectionMode": "all" if p.zone == S.ALL_CELLS else "cellZone",
                **({} if p.zone == S.ALL_CELLS else {"cellZone": p.zone}),
                "type": "DarcyForchheimer",
                **_resistance(p),
            },
        }
    write(path, "dictionary", "fvOptions", body)


def write_mrf(case_dir: str, case: S.CaseSpec, region: str = "") -> None:
    """constant/MRFProperties with a rotating frame per rotating region."""
    path = os.path.join(case_dir, "constant", region, "MRFProperties")
    if not case.rotating:
        if os.path.exists(path):
            os.remove(path)
        return
    body = {}
    for r in case.rotating:
        body[f"MRF_{cell_zone(r.zone)}"] = {
            "cellZone": cell_zone(r.zone),
            "active": True,
            "nonRotatingPatches": Raw("(" + " ".join(r.still_patches) + ")"),
            "origin": vec(r.origin),
            "axis": vec(_unit(r.axis)),
            "omega": r.omega,
        }
    write(path, "dictionary", "MRFProperties", body)


def write_all(case_dir: str, case: S.CaseSpec, tri_dir: str, bodies: dict, deflection: float) -> None:
    """Everything zones need: surfaces, topoSetDict, fvOptions, MRFProperties."""
    # a porous region over the whole fluid needs no zone (selectionMode all); a rotating one does
    zones = [p.zone for p in case.porous if p.zone != S.ALL_CELLS] + [r.zone for r in case.rotating]
    missing = [z for z in zones if z != S.ALL_CELLS and z not in bodies]
    if missing:
        raise ValueError(f"No body was given for the region {', '.join(missing)}.")
    write_surfaces(tri_dir, {z: b for z, b in bodies.items() if z in zones}, deflection)
    write_topo_set(case_dir, zones)
    write_fv_options(case_dir, case)
    write_mrf(case_dir, case)
