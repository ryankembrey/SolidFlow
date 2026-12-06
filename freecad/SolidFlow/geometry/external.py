# SPDX-License-Identifier: LGPL-2.1-or-later
"""Geometry for external flow: the wind-tunnel box around the bodies, bodies cut to fit
it, and their frontal area.

Everything here works in millimetres, like the FreeCAD document.
"""

from __future__ import annotations

import math

import FreeCAD
import numpy as np
import Part

from ..foam import spec as S

V = FreeCAD.Vector

# Default domain size, in body lengths beyond the bodies. Wide enough that the walls of
# the box change drag by well under a percent at ordinary Reynolds numbers.
UPSTREAM, DOWNSTREAM, LATERAL = 5.0, 12.0, 5.0

AXES = {"XMin": (0, -1), "XMax": (0, 1), "YMin": (1, -1), "YMax": (1, 1), "ZMin": (2, -1), "ZMax": (2, 1)}


def body_length(bb) -> float:
    """The size the domain is scaled by: the largest extent of the bodies."""
    return max(bb.XLength, bb.YLength, bb.ZLength, 1e-6)


def default_domain(bb, direction, faces: dict | None = None, upstream=UPSTREAM, downstream=DOWNSTREAM,
                   lateral=LATERAL) -> tuple:
    """(min, max) corners in mm of a domain around bounding box *bb* for flow along *direction*.

    Faces that are not far field (a symmetry plane, a ground) sit on the bodies' bounding box,
    as for a half model cut on that plane or a car standing on the ground.
    """
    faces = faces or {}
    d = _unit(direction)
    L = body_length(bb)
    lo = [bb.XMin, bb.YMin, bb.ZMin]
    hi = [bb.XMax, bb.YMax, bb.ZMax]
    for i in range(3):
        # the face the flow enters gets the upstream length, the one it leaves the downstream length
        before = lateral + (upstream - lateral) * max(d[i], 0) + (downstream - lateral) * max(-d[i], 0)
        after = lateral + (downstream - lateral) * max(d[i], 0) + (upstream - lateral) * max(-d[i], 0)
        name_lo, name_hi = ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax")[2 * i:2 * i + 2]
        if faces.get(name_lo, S.FAR_FIELD) == S.FAR_FIELD:
            lo[i] -= before * L
        if faces.get(name_hi, S.FAR_FIELD) == S.FAR_FIELD:
            hi[i] += after * L
    return V(*lo), V(*hi)


def lift_direction(direction) -> tuple:
    """Perpendicular to the flow, as close to +Z as possible (+Y when the flow is vertical)."""
    d = np.array(_unit(direction))
    up = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else np.array([0.0, 1.0, 0.0])
    l = up - up.dot(d) * d
    return tuple(float(c) for c in l / np.linalg.norm(l))


def _unit(v) -> tuple:
    v = np.asarray([v[0], v[1], v[2]], dtype=float)
    n = np.linalg.norm(v)
    if n == 0:
        raise ValueError("The flow direction has zero length.")
    return tuple(v / n)


def _box(dmin, dmax):
    return Part.makeBox(dmax.x - dmin.x, dmax.y - dmin.y, dmax.z - dmin.z, dmin)


def check_inside(bodies_bb, dmin, dmax, faces: dict):
    """Raise ValueError if a body pokes through a far-field face of the domain."""
    lo = (bodies_bb.XMin, bodies_bb.YMin, bodies_bb.ZMin)
    hi = (bodies_bb.XMax, bodies_bb.YMax, bodies_bb.ZMax)
    dl, dh = (dmin.x, dmin.y, dmin.z), (dmax.x, dmax.y, dmax.z)
    for name, (i, side) in AXES.items():
        if faces.get(name, S.FAR_FIELD) != S.FAR_FIELD:
            continue
        if (side < 0 and lo[i] <= dl[i]) or (side > 0 and hi[i] >= dh[i]):
            raise ValueError(f"The bodies reach the {name} face of the domain, which is far field. Make the "
                             f"domain bigger, or make that face a symmetry plane or wall.")
    if any(dh[i] <= dl[i] for i in range(3)):
        raise ValueError("The domain has no volume.")


def fit_bodies(solids, dmin, dmax, faces: dict, margin: float) -> list:
    """The bodies as the mesher should see them.

    Parts outside a symmetry plane or wall are cut away, but each body is kept running
    *margin* mm past such a plane, so its surface crosses the domain boundary cleanly
    instead of lying on it (snappyHexMesh copes badly with coincident surfaces). A half
    model whose cut face lies exactly on the plane is extruded through it for the same reason.
    """
    lo = [dmin.x, dmin.y, dmin.z]
    hi = [dmax.x, dmax.y, dmax.z]
    planes = []
    for name, (i, side) in AXES.items():
        if faces.get(name, S.FAR_FIELD) != S.FAR_FIELD:
            planes.append((i, side, (lo if side < 0 else hi)[i]))
            if side < 0:
                lo[i] -= margin
            else:
                hi[i] += margin
    clip = _box(V(*lo), V(*hi))
    out = []
    for solid in solids:
        body = solid.common(clip)
        if body.isNull() or body.Volume <= 0:
            continue
        prisms = []
        for f in body.Faces:
            for i, side, coord in planes:
                if _on_plane(f, i, coord):
                    n = V(0, 0, 0)
                    n[i] = side
                    prisms.append(f.extrude(n * margin))
        if prisms:
            body = body.fuse(prisms).removeSplitter()
        out.extend(body.Solids)
    return out


def _on_plane(face, axis: int, coord: float, tol: float = 1e-4) -> bool:
    if face.Surface.__class__.__name__ != "Plane":
        return False
    bb = face.BoundBox
    lo = (bb.XMin, bb.YMin, bb.ZMin)[axis]
    hi = (bb.XMax, bb.YMax, bb.ZMax)[axis]
    scale = max(bb.DiagonalLength, 1.0)
    return abs(lo - coord) < tol * scale and abs(hi - coord) < tol * scale


def wetted(solids, dmin, dmax):
    """The part of the bodies inside the domain (what the flow sees)."""
    box = _box(dmin, dmax)
    parts = [s.common(box) for s in solids]
    parts = [p for p in parts if not p.isNull() and p.Volume > 0]
    if not parts:
        return None
    return Part.makeCompound(parts)


def frontal_area(shape, direction, resolution: int = 800) -> float:
    """Area (mm²) of the shadow *shape* casts along *direction*, by rasterising its triangles."""
    if shape is None or shape.isNull():
        return 0.0
    d = np.array(_unit(direction))
    a = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(d, a)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(d, e1)
    pts, tris = shape.tessellate(max(shape.BoundBox.DiagonalLength * 1e-3, 1e-4))
    if not tris:
        return 0.0
    P = np.array([[p.x, p.y, p.z] for p in pts])
    uv = np.stack([P @ e1, P @ e2], axis=1)
    lo, hi = uv.min(axis=0), uv.max(axis=0)
    span = max(hi[0] - lo[0], hi[1] - lo[1], 1e-9)
    px = span / resolution
    nx = int(math.ceil((hi[0] - lo[0]) / px)) + 1
    ny = int(math.ceil((hi[1] - lo[1]) / px)) + 1
    grid = np.zeros((ny, nx), dtype=bool)
    ij = (uv - lo) / px
    for t in tris:
        a_, b_, c_ = ij[t[0]], ij[t[1]], ij[t[2]]
        x0, x1 = int(math.floor(min(a_[0], b_[0], c_[0]))), int(math.ceil(max(a_[0], b_[0], c_[0])))
        y0, y1 = int(math.floor(min(a_[1], b_[1], c_[1]))), int(math.ceil(max(a_[1], b_[1], c_[1])))
        if x1 <= x0 or y1 <= y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        den = (b_[1] - c_[1]) * (a_[0] - c_[0]) + (c_[0] - b_[0]) * (a_[1] - c_[1])
        if abs(den) < 1e-12:
            continue
        w1 = ((b_[1] - c_[1]) * (xs - c_[0]) + (c_[0] - b_[0]) * (ys - c_[1])) / den
        w2 = ((c_[1] - a_[1]) * (xs - c_[0]) + (a_[0] - c_[0]) * (ys - c_[1])) / den
        inside = (w1 >= -1e-9) & (w2 >= -1e-9) & (1 - w1 - w2 >= -1e-9)
        grid[y0:y1, x0:x1] |= inside
    return float(grid.sum()) * px * px


def refinement_boxes(bb, direction, length: float, dmin, dmax) -> list:
    """Two nested boxes (mm) around the bodies stretching downstream: near field and wake.

    Returns [(min, max, depth)] where depth 1 sits one level below the surface level.
    """
    d = np.array(_unit(direction))
    corners = np.array([[x, y, z] for x in (bb.XMin, bb.XMax) for y in (bb.YMin, bb.YMax)
                        for z in (bb.ZMin, bb.ZMax)])
    out = []
    for depth, around, behind in ((1, 0.35, 2.0), (2, 1.0, 6.0)):
        pts = np.vstack([corners, corners + d * behind * length])
        lo = pts.min(axis=0) - around * length
        hi = pts.max(axis=0) + around * length
        lo = np.maximum(lo, [dmin.x, dmin.y, dmin.z])
        hi = np.minimum(hi, [dmax.x, dmax.y, dmax.z])
        out.append((V(*lo), V(*hi), depth))
    return out
