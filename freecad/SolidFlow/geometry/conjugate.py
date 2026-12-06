# SPDX-License-Identifier: LGPL-2.1-or-later
"""Split fluid and solid bodies into the surfaces a multi-region mesh needs.

For conduction in solids (conjugate heat transfer) the mesh covers the fluid and every
solid body. Each face is either on the outside of one region (an opening, an outer wall
of a body) or shared by two regions (the wetted surface of a body, or two bodies in
contact). snappyHexMesh meshes all regions at once from one point inside each
(``locationsInMesh``); faces between regions become interfaces that
``splitMeshRegions`` turns into coupled patches named ``<a>_to_<b>``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import Part

from . import fluid as G


@dataclass
class Surface:
    name: str
    faces: list
    regions: tuple          # one region (outside) or two (an interface)

    @property
    def interface(self) -> bool:
        return len(self.regions) == 2


@dataclass
class Regions:
    surfaces: list = field(default_factory=list)
    samples: dict = field(default_factory=dict)    # picked faces on an interface: name -> (faces, regions)
    shapes: dict = field(default_factory=dict)     # region -> solid shape (after splitting)
    points: dict = field(default_factory=dict)     # region -> a point inside (mm)

    def surface(self, name):
        return next((s for s in self.surfaces if s.name == name), None)


def split(fluid: Part.Shape, solids: dict, named: dict, fluid_name: str = "fluid") -> Regions:
    """*fluid* is the fluid region, *solids* maps region names to shapes, *named* maps
    patch names to faces (lids, picked faces) that should keep their own surface."""
    names = [fluid_name] + list(solids)
    # generalFuse maps each argument to its pieces only for solids, not compounds
    shapes, shape_region = [], []
    for n, shp in zip(names, [fluid] + list(solids.values())):
        for so in (shp.Solids or [shp]):
            shapes.append(so)
            shape_region.append(n)
    size = G._model_size(shapes)
    tol = size * G.TOL
    fused, mapping = shapes[0].generalFuse(shapes[1:], tol)
    owner_of = {}
    pieces: dict = {n: [] for n in names}
    for n, m in zip(shape_region, mapping):
        for piece in m:
            if piece.ShapeType != "Solid":
                continue
            key = piece.hashCode()
            if key in owner_of:            # an overlap: the earlier region keeps it
                continue
            owner_of[key] = n
            pieces[n].append(piece)
    out = Regions()
    for n in names:
        if not pieces[n]:
            raise ValueError(f"“{n}” has no volume of its own (is it inside another body?).")
        out.shapes[n] = pieces[n][0] if len(pieces[n]) == 1 else Part.makeCompound(pieces[n])
        p = G.interior_point(out.shapes[n], clearance=True)
        if p is None:
            raise ValueError(f"Could not find a point inside “{n}”.")
        out.points[n] = tuple(p[0])

    # which regions own each face
    face_owners: dict = {}
    faces: dict = {}
    for n in names:
        for piece in pieces[n]:
            for f in piece.Faces:
                k = f.hashCode()
                faces.setdefault(k, f)
                lst = face_owners.setdefault(k, [])
                if n not in lst:
                    lst.append(n)

    flat, flat_owner = [], []
    for pname, fs in named.items():
        for f in fs:
            flat.append(f)
            flat_owner.append(pname)
    groups: dict = {}
    for k, f in faces.items():
        regs = tuple(sorted(face_owners[k], key=names.index))
        i = G._face_on_any(f, flat, tol) if flat else -1
        if len(regs) == 2:
            # The mesher names an interface after its two regions whatever the surface is
            # called, so picked faces on one are kept only for sampling (goals, plots).
            sname = f"{regs[0]}_to_{regs[1]}"
            if i >= 0:
                fs, _ = out.samples.setdefault(flat_owner[i], ([], regs))
                fs.append(f)
        elif i >= 0:
            sname = flat_owner[i]
        else:
            sname = "walls" if regs[0] == fluid_name else f"{regs[0]}_walls"
        g = groups.setdefault((sname, regs), [])
        g.append(f)
    used = set()
    for (sname, regs), fs in groups.items():
        name = sname
        if name in used:                       # a picked set on the outside of two regions
            name = f"{sname}_{regs[0]}"
        used.add(name)
        out.surfaces.append(Surface(name, fs, regs))
    return out
