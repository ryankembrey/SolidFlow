# SPDX-License-Identifier: LGPL-2.1-or-later
"""3D markers for boundary conditions: tinted faces and flow arrows."""

from __future__ import annotations

import math

import FreeCAD
from pivy import coin

from ..foam import spec as S

COLOURS = {
    "inlet": (0.20, 0.45, 0.95),
    "outlet": (0.90, 0.30, 0.25),
    "wall": (0.45, 0.55, 0.45),
}
LID_COLOUR = (0.96, 0.62, 0.20)      # a lid no condition uses yet
LID_LINES = {"inlet": (0.10, 0.30, 0.80), "outlet": (0.70, 0.18, 0.14), "wall": (0.32, 0.40, 0.32),
             None: (0.85, 0.45, 0.10)}


def _role(t):
    if t in S.INLET_TYPES:
        return "inlet"
    if t in (S.OUTLET_PRESSURE, S.OUTLET_OUTFLOW):
        return "outlet"
    return "wall"


def _is_lid(o):
    try:
        return o.Proxy.TYPE == "GWTF_Lid"
    except Exception:  # noqa: BLE001
        return False


def lid_role(lid):
    """The role of the condition on *lid* ("inlet", "outlet", "wall"), or None."""
    for o in lid.InList:
        if hasattr(o, "ConditionType") and any(r is lid for r, _s in getattr(o, "References", [])):
            return _role(o.ConditionType)
    return None


def colour_lid(lid):
    """A lid takes the colour of its condition: blue for an inlet, red for an outlet."""
    vo = getattr(lid, "ViewObject", None)
    if vo is None:
        return
    role = lid_role(lid)
    try:
        vo.ShapeColor = COLOURS[role] if role else LID_COLOUR
        vo.LineColor = LID_LINES[role]
        label = getattr(vo.Proxy, "label", None)
        if label is not None:
            label.update(lid)               # its tag takes the same colour
    except Exception:  # noqa: BLE001 - the view is going away
        pass


def colour_lids(doc):
    for o in doc.Objects:
        if _is_lid(o):
            colour_lid(o)


def _faces(obj, lids=True):
    out = []
    for ref, subs in obj.References:
        if not hasattr(ref, "Shape") or ref.Shape.isNull():
            continue
        if not lids and _is_lid(ref):
            continue                         # a lid shows its condition's colour itself
        if not subs or subs == ("",) or all(not s for s in subs):
            out.extend(ref.Shape.Faces)
            continue
        for s in subs:
            if s.startswith("Face"):
                try:
                    out.append(ref.Shape.getElement(s))
                except Exception:
                    pass
    return out


class ConditionGlyph:
    def __init__(self):
        self.root = coin.SoSeparator()

    def update(self, obj):
        self.root.removeAllChildren()
        try:
            colour_lids(obj.Document)
        except Exception:  # noqa: BLE001
            pass
        try:
            faces = _faces(obj)
            tinted = _faces(obj, lids=False)
        except Exception:
            return
        if not faces:
            return
        role = _role(obj.ConditionType)
        col = COLOURS[role]
        tint = coin.SoSeparator()
        mat = coin.SoMaterial()
        mat.diffuseColor = col
        mat.transparency = 0.45
        tint.addChild(mat)
        off = coin.SoPolygonOffset()
        off.factor = -1.0
        off.units = -1.0
        tint.addChild(off)
        pts, idx = [], []
        for f in tinted:
            try:
                p, t = f.tessellate(max(f.BoundBox.DiagonalLength / 50, 0.01))
            except Exception:
                continue
            base = len(pts)
            pts.extend((v.x, v.y, v.z) for v in p)
            for a, b, c in t:
                idx += [base + a, base + b, base + c, -1]
        if pts:
            c = coin.SoCoordinate3()
            c.point.setValues(0, len(pts), pts)
            tint.addChild(c)
            fs = coin.SoIndexedFaceSet()
            fs.coordIndex.setValues(0, len(idx), idx)
            tint.addChild(fs)
            self.root.addChild(tint)
        if role in ("inlet", "outlet"):
            # drawn last and over everything, so an arrow inside or behind the part still shows
            top = _on_top()
            top.addChild(self._arrows(obj, faces, col, role))
            self.root.addChild(top)
            if tinted and labels_on():
                # a condition straight on faces of the part (no lid) carries its own tag
                face = max(tinted, key=lambda f: f.Area)
                text = obj.Label.split(" — ")[0]
                self.root.addChild(_tag(text, col, _tag_point(face)))

    def _arrows(self, obj, faces, col, role):
        """Small arrows spread over the faces, each square to the face where it stands and
        the same size on screen at any zoom (as SolidWorks draws them): pointing in at an
        inlet, out at an outlet."""
        sep = coin.SoSeparator()
        mat = coin.SoMaterial()
        mat.diffuseColor = col
        mat.emissiveColor = tuple(c * 0.35 for c in col)
        sep.addChild(mat)
        fluid = None
        try:
            from ..objects.study import study_of

            st = study_of(obj)
            if st and st.FluidVolume and not st.FluidVolume.Shape.isNull():
                fluid = st.FluidVolume.Shape
        except Exception:
            pass
        bodies = _bodies_box(obj)
        shape = arrow_shape(role == "inlet")      # one arrow, drawn at every point
        total = sum(f.Area for f in faces) or 1.0
        for f in faces:
            points = face_points(f, max(1, round(ARROWS * f.Area / total)))
            if not points:
                continue
            # which way is into the fluid, decided once per face (its normals turn together)
            c, n = _middle(f, points)
            step = max(math.sqrt(f.Area) * 0.05, 1e-3)
            if fluid is not None:
                flip = not fluid.isInside(c + n * step, 1e-6, False)
            else:
                flip = bodies is not None and _outward(c, n, step, bodies)
            for p, normal in points:
                into = -normal if flip else normal
                d = into if role == "inlet" else -into
                sep.addChild(self._arrow(p, d, shape))
        return sep

    @staticmethod
    def _arrow(point, d, shape):
        sep = coin.SoSeparator()
        tr = coin.SoTransform()
        tr.translation = (point.x, point.y, point.z)
        tr.rotation = coin.SbRotation(coin.SbVec3f(0, 1, 0), coin.SbVec3f(d.x, d.y, d.z))
        sep.addChild(tr)
        sep.addChild(_screen_scale())
        sep.addChild(shape)
        return sep


ARROWS = 24           # arrows spread over all the faces of one condition
ARROW_SIZE = 28.0     # arrow length, in pixels on screen


def _on_top():
    """A group drawn after the model, over it: FreeCAD's So3DAnnotation (which clears the
    depth buffer first, so each arrow still hides its own back), else Coin's SoAnnotation."""
    t = coin.SoType.fromName("So3DAnnotation")
    return coin.SoAnnotation() if t.isBad() else t.createInstance()


def _screen_scale():
    """A node that scales what follows so one unit is one pixel on screen, whatever the zoom
    (FreeCAD's own SoAutoZoomTranslation, as its sketcher and datums use)."""
    t = coin.SoType.fromName("SoAutoZoomTranslation")
    if t.isBad():
        return coin.SoInfo()          # not in this FreeCAD: model-sized arrows instead
    node = t.createInstance()
    node.scaleFactor = SCREEN_UNIT
    return node


SCREEN_UNIT = 0.07      # SoAutoZoomTranslation units to about one pixel


def arrow_shape(inward):
    """An arrow ARROW_SIZE long along +Y. An inlet's arrow ends at the origin (it points at
    the face from outside); an outlet's starts there (it leaves the face)."""
    L = ARROW_SIZE
    sep = coin.SoSeparator()
    hints = coin.SoShapeHints()
    hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
    hints.shapeType = coin.SoShapeHints.SOLID
    sep.addChild(hints)
    t0 = coin.SoTranslation()
    t0.translation = (0, -L if inward else 0, 0)
    sep.addChild(t0)
    shaft = L * 0.62
    t1 = coin.SoTranslation()
    t1.translation = (0, shaft / 2, 0)
    sep.addChild(t1)
    cyl = coin.SoCylinder()
    cyl.radius = L * 0.06
    cyl.height = shaft
    sep.addChild(cyl)
    t2 = coin.SoTranslation()
    t2.translation = (0, shaft / 2 + L * 0.19, 0)
    sep.addChild(t2)
    cone = coin.SoCone()
    cone.bottomRadius = L * 0.17
    cone.height = L * 0.38
    sep.addChild(cone)
    return sep


def face_points(face, count):
    """About *count* points spread evenly over *face*, with the face's normal at each: a
    grid over the face's parameters, sized by how long the face is each way, keeping the
    points that lie on the face (not in its holes)."""
    try:
        u0, u1, v0, v1 = face.ParameterRange
        um, vm = (u0 + u1) / 2, (v0 + v1) / 2
        lu = face.valueAt(u0, vm).distanceToPoint(face.valueAt(um, vm)) + \
            face.valueAt(um, vm).distanceToPoint(face.valueAt(u1, vm))
        lv = face.valueAt(um, v0).distanceToPoint(face.valueAt(um, vm)) + \
            face.valueAt(um, vm).distanceToPoint(face.valueAt(um, v1))
    except Exception:  # noqa: BLE001
        return []
    lu, lv = max(lu, 1e-9), max(lv, 1e-9)
    spacing = math.sqrt(face.Area / count)
    nu = min(40, max(1, round(lu / spacing)))
    nv = min(40, max(1, round(lv / spacing)))
    out = []
    for i in range(nu):
        u = u0 + (u1 - u0) * (i + 0.5) / nu
        for j in range(nv):
            v = v0 + (v1 - v0) * (j + 0.5) / nv
            try:
                if not face.isPartOfDomain(u, v):
                    continue
                out.append((face.valueAt(u, v), face.normalAt(u, v)))
            except Exception:  # noqa: BLE001
                continue
    if not out:                       # a small or narrow face: one arrow in its middle
        try:
            u, v = face.Surface.parameter(face.CenterOfMass)
            out.append((face.valueAt(u, v), face.normalAt(u, v)))
        except Exception:  # noqa: BLE001
            pass
    return out


def _middle(face, points):
    """A point of the face and its normal, near the middle, for orienting its arrows."""
    c = face.CenterOfMass
    return min(points, key=lambda pn: (pn[0] - c).Length)


def _bodies_box(obj):
    """The box round the study's bodies, for orienting arrows before there is a fluid region."""
    try:
        from ..objects.study import study_of

        st = study_of(obj)
        bb = FreeCAD.BoundBox()
        for s in st.FluidVolume.Solids:
            if hasattr(s, "Shape") and not s.Shape.isNull():
                bb.add(s.Shape.BoundBox)
        return bb if bb.isValid() else None
    except Exception:  # noqa: BLE001
        return None


def _outward(c, n, size, bb):
    """True if *n* at *c* points out of the part: a step along it leaves the box round the
    bodies, or goes away from the box's centre."""
    step = size * 0.05
    out_plus = not bb.isInside(c + n * step)
    out_minus = not bb.isInside(c - n * step)
    if out_plus != out_minus:
        return out_plus
    return n.dot(bb.Center - c) < 0


def arrow_node(start, d, length, colour):
    """A solid arrow from *start* along *d* (a unit FreeCAD vector), *length* long."""
    sep = coin.SoSeparator()
    mat = coin.SoMaterial()
    mat.diffuseColor = colour
    sep.addChild(mat)
    tr = coin.SoTransform()
    tr.translation = (start.x, start.y, start.z)
    tr.rotation = coin.SbRotation(coin.SbVec3f(0, 1, 0), coin.SbVec3f(d.x, d.y, d.z))
    sep.addChild(tr)
    scale = coin.SoScale()                  # arrow_shape is ARROW_SIZE long: make it *length*
    k = length / ARROW_SIZE
    scale.scaleFactor = (k, k, k)
    sep.addChild(scale)
    sep.addChild(arrow_shape(False))
    return sep


# --------------------------------------------------------------------------------------
# Lid labels
# --------------------------------------------------------------------------------------

def labels_on() -> bool:
    """Whether name tags are shown (Show Labels; on by default)."""
    try:
        from .. import settings

        return settings.params().GetBool("ShowLabels", True)
    except Exception:  # noqa: BLE001
        return True


def refresh_labels(doc):
    """Redraw every tag after Show Labels was switched."""
    if doc is None:
        return
    for o in doc.Objects:
        vp = getattr(getattr(o, "ViewObject", None), "Proxy", None)
        if vp is None:
            continue
        if getattr(vp, "label", None) is not None:
            vp.label.update(o)
        if getattr(vp, "glyph", None) is not None and hasattr(o, "ConditionType"):
            vp.glyph.update(o)


def _tag_point(face):
    """Where a tag sits on a face: most of the way from its middle to its farthest corner."""
    c = face.CenterOfMass
    corner = max(face.Vertexes, key=lambda v: (v.Point - c).Length).Point if face.Vertexes else c
    return c + (corner - c) * 0.85


def _tag(text, colour, p):
    """A framed name tag in *colour* at point *p*, drawn over the model at a fixed size."""
    group = _on_top()
    sep = coin.SoSeparator()
    tr = coin.SoTranslation()
    tr.translation = (p.x, p.y, p.z)
    sep.addChild(tr)
    t = coin.SoType.fromName("SoFrameLabel")
    if t.isBad():
        mat = coin.SoBaseColor()
        mat.rgb = colour
        sep.addChild(mat)
        txt = coin.SoText2()
        txt.string = text
        sep.addChild(txt)
    else:
        label = t.createInstance()
        label.string = text
        label.backgroundColor = colour
        label.textColor = (1.0, 1.0, 1.0)
        label.size = 9
        label.frame = True
        label.justification = coin.SoText2.LEFT
        sep.addChild(label)
    group.addChild(sep)
    return group


class LidLabel:
    """A lid's name in the 3D view beside it, the way FreeCAD labels a datum plane: a small
    framed tag in the lid's colour, the same size at any zoom, drawn over the model."""

    def __init__(self):
        self.root = coin.SoSwitch()
        self.root.whichChild = coin.SO_SWITCH_ALL
        self.group = _on_top()
        self.root.addChild(self.group)

    def set_visible(self, on):
        self.root.whichChild = coin.SO_SWITCH_ALL if on else coin.SO_SWITCH_NONE

    def update(self, lid):
        self.group.removeAllChildren()
        shape = getattr(lid, "Shape", None)
        if shape is None or shape.isNull() or not shape.Faces or not labels_on():
            return
        text = lid.Label[5:] if lid.Label.startswith("Lid: ") else lid.Label
        role = lid_role(lid)
        colour = COLOURS[role] if role else LID_COLOUR
        # the tag sits at a corner of the lid, clear of its arrows in the middle
        face = max(shape.Faces, key=lambda f: f.Area)
        self.group.addChild(_tag(text, colour, _tag_point(face)))
