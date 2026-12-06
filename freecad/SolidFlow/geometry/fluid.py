# SPDX-License-Identifier: LGPL-2.1-or-later
"""Fluid volume extraction for internal flow.

The designer picks the openings of a part ("lids"). We cap each opening with a
virtual face, split a box around everything by the solids and the caps, and keep
the pieces of the box that are neither solid material nor connected to the
outside. Those pieces are the sealed fluid cavity. Nothing in the user's model
is changed.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import FreeCAD
import Part

TOL = 1e-6  # relative tolerance factor (times model size)


# --------------------------------------------------------------------------------------
# Lids
# --------------------------------------------------------------------------------------

def caps_from_face(face: Part.Face) -> list[Part.Face]:
    """A picked face becomes the caps of the opening it surrounds, or itself if it
    surrounds none.

    Picking the flat end face of a pipe (an annulus) therefore caps the bore, which is
    what a designer means when they point at "the end of the pipe". A flat face that goes
    round an opening without closing on it (the U-shaped end of a channel, the rim of a
    pocket cut through a side) caps the mouth: the opening between its arms.
    """
    caps = opening_of(face)
    return caps if caps else [face.copy()]


def opening_of(face: Part.Face) -> list[Part.Face]:
    """The caps of the opening *face* goes round: its holes, or for a flat face, the gaps
    between its arms (what its convex outline covers that the face doesn't). [] if none."""
    if len(face.Wires) > 1:
        caps = []
        outer = face.OuterWire
        for w in face.Wires:
            if w.isSame(outer):
                continue
            try:
                caps.append(_face_from_wire(w))
            except Exception:  # noqa: BLE001 - a hole that can't be capped is left open
                continue
        return caps
    return plane_gaps([face])


def coplanar_groups(faces) -> list[list[Part.Face]]:
    """The flat ones of *faces*, grouped by the plane they lie in."""
    planes = []          # [(normal, offset, [faces])]
    for face in faces:
        if not _is_plane(face):
            continue
        try:
            u0, u1, v0, v1 = face.ParameterRange
            n = face.normalAt(u0, v0).normalize()
            d = n.dot(face.valueAt(u0, v0))
        except Exception:  # noqa: BLE001
            continue
        tol = max(face.BoundBox.DiagonalLength * 1e-6, 1e-7)
        for pn, pd, group in planes:
            if abs(abs(pn.dot(n)) - 1) < 1e-9 and abs(pd - (d if pn.dot(n) > 0 else -d)) < tol:
                group.append(face)
                break
        else:
            planes.append((n, d, [face]))
    return [g for _n, _d, g in planes]


def _is_plane(face) -> bool:
    return "Plane" in type(face.Surface).__name__


def plane_gaps(faces: list[Part.Face]) -> list[Part.Face]:
    """The gaps of flat, coplanar *faces*: what their convex outline covers that they
    don't. For a U-shaped face, the mouth of the U; for an annulus, its bore; for two
    feet of a bridge, the ground between them. Pieces too small to matter are dropped."""
    if not faces or not all(_is_plane(f) for f in faces):
        return []
    f0 = faces[0]
    try:
        u0, u1, v0, v1 = f0.ParameterRange
        origin = f0.valueAt(u0, v0)
        n = f0.normalAt(u0, v0).normalize()
    except Exception:  # noqa: BLE001
        return []
    ex = (f0.valueAt(u1, v0) - origin)
    if ex.Length < 1e-12:
        ex = FreeCAD.Vector(1, 0, 0) if abs(n.x) < 0.9 else FreeCAD.Vector(0, 1, 0)
    ex = (ex - n * ex.dot(n)).normalize()
    ey = n.cross(ex)
    pts2 = []
    for f in faces:
        for e in f.Edges:
            try:
                for p in e.discretize(Deflection=max(e.Length / 400.0, 1e-4)):
                    d = p - origin
                    pts2.append((d.dot(ex), d.dot(ey)))
            except Exception:  # noqa: BLE001
                continue
    hull = _convex_hull(pts2)
    if len(hull) < 3:
        return []
    poly = [origin + ex * x + ey * y for x, y in hull]
    try:
        outline = Part.Face(Part.makePolygon(poly + [poly[0]]))
        area = sum(f.Area for f in faces)
        if outline.Area <= area * (1 + 1e-6):
            return []
        rest = outline.cut(Part.makeCompound(faces) if len(faces) > 1 else faces[0])
    except Exception:  # noqa: BLE001 - outlines that can't be cut give no gaps
        return []
    keep = max(outline.Area * 1e-4, 1e-9)
    return [g for g in rest.Faces if g.Area > keep]


def _convex_hull(points):
    """The convex hull of 2D points, counter-clockwise (Andrew's monotone chain)."""
    pts = sorted(set((round(x, 9), round(y, 9)) for x, y in points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def caps_from_edges(edges: list[Part.Edge]) -> list[Part.Face]:
    caps = []
    for group in Part.sortEdges(edges):
        wire = Part.Wire(group)
        if not wire.isClosed():
            raise ValueError("The picked edges do not form a closed loop around the opening.")
        caps.append(_face_from_wire(wire))
    return caps


def _face_from_wire(wire: Part.Wire) -> Part.Face:
    try:
        face = Part.Face(wire)
        if face.isValid() and face.Area > 0:
            return face
    except Part.OCCError:
        pass
    # Non-planar opening: fall back to a filled surface.
    return Part.makeFilledFace(wire.Edges)


def caps_from_subelements(shape: Part.Shape, subnames: list[str]) -> list[Part.Face]:
    faces, edges = [], []
    for name in subnames:
        sub = shape.getElement(name)
        if isinstance(sub, Part.Face):
            faces.append(sub)
        elif isinstance(sub, Part.Edge):
            edges.append(sub)
    caps = []
    for f in faces:
        caps.extend(caps_from_face(f))
    if edges:
        caps.extend(caps_from_edges(edges))
    return caps


# --------------------------------------------------------------------------------------
# Fluid extraction
# --------------------------------------------------------------------------------------

@dataclass
class FluidResult:
    shape: Part.Shape | None
    sealed: bool
    message: str
    cavities: int = 0
    trapped: list = field(default_factory=list)   # cavities with no lid (ignored)
    closed: list = field(default_factory=list)    # openings closed as walls (caps)


def _model_size(shapes) -> float:
    bb = FreeCAD.BoundBox()
    for s in shapes:
        bb.add(s.BoundBox)
    return max(bb.DiagonalLength, 1e-9)


def interior_point(solid: Part.Shape, clearance: bool = False, n: int = 9):
    """A point inside *solid*. With ``clearance`` the point is as far from walls as we can find."""
    bb = solid.BoundBox
    tol = _model_size([solid]) * TOL
    com = solid.CenterOfMass if hasattr(solid, "CenterOfMass") else bb.Center
    candidates = []
    if solid.isInside(com, tol, False):
        candidates.append(com)
    steps = [(i + 0.5) / n for i in range(n)]
    for fx, fy, fz in itertools.product(steps, steps, steps):
        p = FreeCAD.Vector(bb.XMin + fx * bb.XLength, bb.YMin + fy * bb.YLength, bb.ZMin + fz * bb.ZLength)
        if solid.isInside(p, tol, False):
            candidates.append(p)
            if not clearance and len(candidates) > 0:
                break
    if not candidates:
        return None
    if not clearance:
        return candidates[0]
    shell = Part.Compound(solid.Faces)
    best, best_d = None, -1.0
    stride = max(1, len(candidates) // 80)
    for p in candidates[::stride]:
        d = shell.distToShape(Part.Vertex(p))[0]
        if d > best_d:
            best, best_d = p, d
    return best, best_d


def _touches_box(shape: Part.Shape, box: FreeCAD.BoundBox, tol: float) -> bool:
    b = shape.BoundBox
    return (
        b.XMin <= box.XMin + tol or b.YMin <= box.YMin + tol or b.ZMin <= box.ZMin + tol
        or b.XMax >= box.XMax - tol or b.YMax >= box.YMax - tol or b.ZMax >= box.ZMax - tol
    )


def _face_on_any(face: Part.Face, targets: list[Part.Face], tol: float) -> int:
    """Index of the target face that *face* lies on, or -1."""
    try:
        u0, u1, v0, v1 = face.ParameterRange
        p = face.valueAt((u0 + u1) / 2, (v0 + v1) / 2)
        if not face.isInside(p, tol, True):
            p = _point_on_face(face)
    except Exception:
        p = _point_on_face(face)
    vp = Part.Vertex(p)
    for i, t in enumerate(targets):
        bb = FreeCAD.BoundBox(t.BoundBox)
        bb.enlarge(tol * 10)
        if not bb.isInside(p):
            continue
        if t.distToShape(vp)[0] <= tol * 10:
            return i
    return -1


def touches_fluid(fluid: Part.Shape, face: Part.Face) -> bool:
    """True if some face of *fluid* lies on *face*: the fluid is against it."""
    size = _model_size([fluid])
    tol = size * TOL
    return any(_face_on_any(f, [face], tol) >= 0 for f in fluid.Faces)


def _point_on_face(face: Part.Face):
    """A point strictly inside a face (not on its boundary)."""
    mesh = face.tessellate(face.BoundBox.DiagonalLength / 20 or 0.1)
    pts, tris = mesh
    if tris:
        a, b, c = (pts[i] for i in tris[0])
        return (a + b + c) * (1.0 / 3.0)
    return face.CenterOfMass


def _split(solids, caps, tol, size):
    """Split a box round everything by *solids* and *caps*: the pieces, the generalFuse
    map, the box, or an error message."""
    box_bb = FreeCAD.BoundBox()
    for s in list(solids) + list(caps):
        box_bb.add(s.BoundBox)
    box_bb.enlarge(size * 0.05)
    box = Part.makeBox(box_bb.XLength, box_bb.YLength, box_bb.ZLength,
                       FreeCAD.Vector(box_bb.XMin, box_bb.YMin, box_bb.ZMin))
    try:
        pieces, mapping = box.generalFuse(list(solids) + list(caps), tol)
    except Part.OCCError as exc:
        return None, None, box_bb, f"The geometry could not be split ({exc}). Check the part is a valid solid."
    return pieces, mapping, box_bb, ""


def _kind(piece, solids, box_bb, tol) -> str:
    """"outside" (joined to the box round everything), "solid" (part material) or "cavity"."""
    if _touches_box(piece, box_bb, tol):
        return "outside"
    p = interior_point(piece)
    if p is None:
        return "none"
    if any(s.isInside(p, tol, False) for s in solids):
        return "solid"
    return "cavity"


def build_fluid(solids: list[Part.Shape], caps: list[Part.Face], close_openings: bool = False,
                touch: list[Part.Face] = ()) -> FluidResult:
    """Return the sealed fluid region bounded by *solids* and *caps*.

    With *close_openings*, an opening of the part that has no lid is closed with a wall,
    so only the openings with lids (the inlets and outlets) need picking. The region
    returned is then the one the lids, or the faces in *touch* (faces of the part an
    inlet or outlet is on), open onto."""
    if not solids:
        return FluidResult(None, False, "Select the part (or parts) that hold the fluid.")
    touch = list(touch)
    res = _build(solids, caps, required=(list(caps) + touch) if touch else None)
    if res.sealed or not close_openings or not (caps or touch):
        return res
    extra = opening_caps(solids, caps)
    if not extra:
        return res
    closed = _build(solids, list(caps) + extra, required=list(caps) + touch)
    if not closed.sealed:
        return res
    closed.closed = extra
    n = len(extra)
    closed.message += (f" {n} other openings were closed as walls." if n > 1
                       else " 1 other opening was closed as a wall.")
    return closed


def _build(solids, caps, required=None) -> FluidResult:
    size = _model_size(solids + caps)
    tol = size * TOL
    pieces, _map, box_bb, error = _split(solids, caps, tol, size)
    if pieces is None:
        return FluidResult(None, False, error)
    cavities = [p for p in pieces.Solids if _kind(p, solids, box_bb, tol) == "cavity"]

    if not cavities:
        return FluidResult(
            None, False,
            "No sealed fluid region was found. The fluid leaks to the outside: check that every "
            "opening has a lid and that the part has no gaps.",
        )

    lid_faces = required if required is not None else caps

    def touches(c, faces):
        return any(_face_on_any(f, faces, tol) >= 0 for f in c.Faces)

    with_lids = [c for c in cavities if touches(c, lid_faces)] if lid_faces else cavities
    if required is not None:
        # cavities closed in by the added walls only (inside a bolt hole) are not fluid
        trapped = [c for c in cavities if c not in with_lids and not touches(c, caps)]
    else:
        trapped = [c for c in cavities if c not in with_lids]
    if not with_lids:
        return FluidResult(
            None, False,
            "The part has a sealed cavity, but none of the inlet or outlet faces or lids touch it. "
            "An inlet or outlet must be on a face the fluid touches; a lid must cover an opening of "
            "the cavity the fluid flows through.",
            len(cavities), trapped,
        )
    with_lids.sort(key=lambda c: c.Volume, reverse=True)
    fluid = with_lids[0]
    msg = f"Sealed fluid region found: {fluid.Volume / 1000.0:.4g} cm³."
    if len(with_lids) > 1:
        msg += f" {len(with_lids) - 1} smaller region(s) touching lids were ignored."
    if trapped:
        msg += f" {len(trapped)} trapped cavity(ies) with no lid were ignored."
    try:
        fluid = fluid.removeSplitter()
    except Exception:
        pass
    return FluidResult(fluid, True, msg, len(cavities), trapped)


def hole_caps(solids) -> list[Part.Face]:
    """Caps for every opening the faces of *solids* go round: the gaps of each set of
    coplanar flat faces (holes in them, mouths of U-shaped faces, the space between the
    feet of a bridge) and the holes in curved faces (a port in a pipe wall)."""
    out = []
    for solid in solids:
        mine = []
        for face in solid.Faces:
            if not _is_plane(face) and len(face.Wires) > 1:
                mine.extend(opening_of(face))
        for group in coplanar_groups(solid.Faces):
            mine.extend(plane_gaps(group))
        out.extend(c for c in mine if c is not None and c.isValid() and c.Area > 0
                   and not _through_material(c, solid))
    return out


def _through_material(cap: Part.Face, solid: Part.Shape) -> bool:
    """Whether *cap* passes through the part's material. An opening is spanned by empty
    space; the outline of faces that only share a plane (four lugs round a barrel, the
    flange faces of separate ports) crosses walls on its way and is no opening."""
    try:
        inside = cap.common(solid)
    except Part.OCCError:
        return False
    return sum(f.Area for f in inside.Faces) > cap.Area * 1e-3


def opening_caps(solids, caps) -> list[Part.Face]:
    """Caps for the openings of the part that have no lid: holes that join the inside of
    the part to the outside. A hole between two parts of the inside (a perforated plate
    in a duct) is left open, and so is one the lids already cover."""
    size = _model_size(list(solids) + list(caps))
    tol = size * TOL
    candidates = [c for c in hole_caps(solids) if _face_on_any(c, list(caps), tol) < 0] if caps \
        else hole_caps(solids)
    if not candidates:
        return []
    pieces, mapping, box_bb, _error = _split(solids, list(caps) + candidates, tol, size)
    if pieces is None:
        return []
    solids_of = list(pieces.Solids)
    kinds = [_kind(p, solids, box_bb, tol) for p in solids_of]
    by_hash: dict = {}
    for i, p in enumerate(solids_of):
        by_hash.setdefault(p.hashCode(), []).append(i)

    def index_of(sol):
        for i in by_hash.get(sol.hashCode(), []):
            if solids_of[i].isSame(sol):
                return i
        return -1

    first = 1 + len(solids) + len(caps)        # the map lists the box, the solids, the lids...
    out = []
    for k, cap in enumerate(candidates):
        sides = set()
        for piece in mapping[first + k] if first + k < len(mapping) else []:
            for f in piece.Faces:
                for sol in pieces.ancestorsOfType(f, Part.Solid):
                    i = index_of(sol)
                    if i >= 0:
                        sides.add(kinds[i])
        if "outside" in sides and "cavity" in sides:
            out.append(cap)
    return out


# --------------------------------------------------------------------------------------
# Patches
# --------------------------------------------------------------------------------------

def assign_patches(fluid: Part.Shape, named_faces: dict[str, list[Part.Face]],
                   default: str = "walls") -> dict[str, list[Part.Face]]:
    """Group the faces of *fluid* by the named face sets they lie on.

    *named_faces* maps a patch name to faces (lid caps, or wall faces picked on the
    part). Fluid faces that match nothing go to *default*.
    """
    size = _model_size([fluid])
    tol = size * TOL
    names = list(named_faces)
    flat, owner = [], []
    for n in names:
        for f in named_faces[n]:
            flat.append(f)
            owner.append(n)
    patches: dict[str, list[Part.Face]] = {n: [] for n in names}
    patches[default] = []
    for face in fluid.Faces:
        i = _face_on_any(face, flat, tol) if flat else -1
        patches[owner[i] if i >= 0 else default].append(face)
    return {k: v for k, v in patches.items() if v}


# --------------------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------------------

def tessellation_tolerance(shape: Part.Shape) -> float:
    return max(shape.BoundBox.DiagonalLength * 2e-4, 1e-4)


def write_stl(path: str, name: str, faces: list[Part.Face], scale: float, deflection: float) -> int:
    """Write *faces* as one ASCII STL solid named *name*. Returns the triangle count."""
    count = 0
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(f"solid {name}\n")
        for face in faces:
            pts, tris = face.tessellate(deflection)
            for a, b, c in tris:
                pa, pb, pc = pts[a], pts[b], pts[c]
                n = (pb - pa).cross(pc - pa)
                if n.Length <= 0:
                    continue
                n.normalize()
                f.write(f"  facet normal {n.x:.6e} {n.y:.6e} {n.z:.6e}\n    outer loop\n")
                for p in (pa, pb, pc):
                    f.write(f"      vertex {p.x * scale:.9e} {p.y * scale:.9e} {p.z * scale:.9e}\n")
                f.write("    endloop\n  endfacet\n")
                count += 1
        f.write(f"endsolid {name}\n")
    return count


def feature_edges(shape: Part.Shape, angle_deg: float = 30.0) -> list[Part.Edge]:
    """Edges of a solid where the surface turns by more than *angle_deg*.

    Seam edges of closed surfaces (the line along a cylinder) and smooth (tangent)
    joins are skipped, so snappyHexMesh only snaps to real corners.
    """
    out = []
    cos_lim = math.cos(math.radians(angle_deg))
    for e in shape.Edges:
        if e.Length <= 0:
            continue
        faces = shape.ancestorsOfType(e, Part.Face)
        if len(faces) < 2:
            continue
        f1, f2 = faces[0], faces[1]
        if f1.isSame(f2):
            continue
        p = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
        try:
            n1 = f1.normalAt(*f1.Surface.parameter(p))
            n2 = f2.normalAt(*f2.Surface.parameter(p))
        except Exception:
            out.append(e)
            continue
        if n1.dot(n2) < cos_lim:
            out.append(e)
    return out


def write_emesh(path: str, edges: list[Part.Edge], scale: float, deflection: float) -> int:
    """Write feature edges in OpenFOAM's featureEdgeMesh (.eMesh) format."""
    points, lines = [], []
    for e in edges:
        pts = e.discretize(Deflection=deflection) if e.Length > 0 else []
        if len(pts) < 2:
            continue
        start = len(points)
        points.extend(pts)
        lines.extend((start + i, start + i + 1) for i in range(len(pts) - 1))
    from ..foam.dictionaries import HEADER

    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(HEADER)
        f.write("FoamFile\n{\n    version 2.0;\n    format ascii;\n    class featureEdgeMesh;\n"
                "    object fluid.eMesh;\n}\n\n")
        f.write(f"{len(points)}\n(\n")
        for p in points:
            f.write(f"({p.x * scale:.9e} {p.y * scale:.9e} {p.z * scale:.9e})\n")
        f.write(")\n\n")
        f.write(f"{len(lines)}\n(\n")
        for a, b in lines:
            f.write(f"({a} {b})\n")
        f.write(")\n")
    return len(lines)
