# SPDX-License-Identifier: LGPL-2.1-or-later
"""The panel framework every Solid Flow task panel shares, on Solid Design's model
(Solid Design's gui/panel/base.py; parts in parts.py).

Every panel is built the same way:

    error / warning line (only when there is something to say)
    groups made with group(); rows with group.row(), group.check(), group.note(),
    and selection boxes with field() (one item) and list() (several), each with a
    tooltip

A TaskPanel:
- opens a transaction, so Cancel undoes everything (an object just added goes away);
- routes picks in the 3D view or the tree to the selection boxes: the active box
  first; a pick that fits only one other box goes there; a refusal is said under the
  box; a filled one-item box hands over to the next box needing a pick;
- draws what is in the boxes in the selection colour while it is open;
- says what is wrong in the error line instead of a message box, and keeps the
  panel open until it is fixed;
- keeps the Delete key away from FreeCAD's Delete command while it is open.
"""

from __future__ import annotations

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from ...objects.base import icon, is_type, resolve_pick, type_of
from . import parts
from .parts import (Message, SIBox, SpeedBox, Status, ViscosityBox, quantity_box,  # noqa: F401 - re-exported
                    quantity_of, set_quantity, temperature_box)

FRESH: set = set()      # objects created by a command whose panel is still open
_closed: list = []      # closed panels stay referenced (see TaskPanel._cleanup)


def remove_object(obj):
    """Delete an object and unlink it from every study list that holds it."""
    doc = obj.Document
    for parent in list(obj.InList):
        for prop in ("Items", "Lids", "Refinements", "Seeds"):
            if prop in parent.PropertiesList:
                lst = list(getattr(parent, prop))
                if obj in lst:
                    lst.remove(obj)
                    setattr(parent, prop, lst)
    doc.removeObject(obj.Name)


def pick_point(view, pos, exclude=""):
    """The 3D point under the cursor, preferring a result plot (so a click on a cut plot
    inside a see-through part lands in the fluid, not on the wall in front of it)."""
    hits = []
    try:
        hits = view.getObjectsInfo(tuple(pos)) or []
    except Exception:  # noqa: BLE001 - older FreeCAD: only the front hit
        one = view.getObjectInfo(tuple(pos))
        hits = [one] if one else []
    hits = [h for h in hits if h and h.get("Object") != exclude]
    if not hits:
        return None
    doc = FreeCAD.ActiveDocument

    def on_result(h):
        o = doc.getObject(h.get("Object", "")) if doc else None
        return o is not None and type_of(o) in ("GWTF_CutPlot", "GWTF_Isosurface", "GWTF_SurfacePlot")

    best = next((h for h in hits if on_result(h)), hits[0])
    return FreeCAD.Vector(best["x"], best["y"], best["z"])


# --------------------------------------------------------------------------------------
# Picks
# --------------------------------------------------------------------------------------

class Sel:
    """One pick: the object clicked, its sub-element ("" for a whole object)."""
    __slots__ = ("obj", "sub")

    def __init__(self, obj, sub=""):
        self.obj = obj
        self.sub = sub or ""

    def kind(self) -> str:
        for k in ("Face", "Edge", "Vertex"):
            if self.sub.startswith(k):
                return k.lower()
        return ""


def ref_text(obj, sub: str) -> str:
    """How a reference reads in a box: "Face4 · Body" (Solid Design's form), or the
    object's name for a whole object such as a lid."""
    if not sub:
        return obj.Label
    return f"{sub} · {obj.Label}"


def accept_geometry(kinds=("face", "lid"), what="a face or a lid"):
    """A box's ``accept``: faces, edges and/or lids of the user's parts. Returns
    ((object name, sub), text), a reason it is refused, or None when it doesn't fit."""
    kinds = set(kinds)

    def accept(sel: Sel):
        o = sel.obj
        if is_type(o, "GWTF_Lid"):
            if "lid" in kinds:
                return (o.Name, ""), o.Label
            return "A lid can't go here: pick %s." % what
        if type_of(o).startswith("GWTF_"):
            return None                         # the study's own objects: plots, glyphs
        k = sel.kind()
        if not k or not hasattr(o, "Shape"):
            return None
        if k not in kinds:
            return "Pick %s, not %s." % (what, "an edge" if k == "edge" else "a " + k)
        obj, sub = resolve_pick(o, sel.sub)     # faces of a PartDesign feature belong to its Body
        return (obj.Name, sub), ref_text(obj, sub)

    return accept


def accept_solid(exclude=()):
    """A box's ``accept``: any closed solid body (a PartDesign feature counts as its Body),
    except those in *exclude* (the study's own bodies)."""
    excluded = {b.Name for b in exclude}

    def accept(sel: Sel):
        o = sel.obj
        if type_of(o).startswith("GWTF_") or not hasattr(o, "Shape"):
            return None
        try:
            group = o.getParentGeoFeatureGroup()
        except Exception:  # noqa: BLE001
            group = None
        if group is not None and group.TypeId == "PartDesign::Body":
            o = group
        if o.Name in excluded:
            return "That is one of the study's own bodies: pick a separate body that outlines the region."
        shape = o.Shape
        if shape.isNull() or not shape.Solids or not shape.isClosed():
            return f"{o.Label} is not a closed solid."
        return (o.Name, ""), o.Label

    return accept


def accept_axis():
    """A box's ``accept``: a circular edge or a round face, for the axis it turns about."""
    def accept(sel: Sel):
        o = sel.obj
        k = sel.kind()
        if type_of(o).startswith("GWTF_") or k not in ("edge", "face") or not hasattr(o, "Shape"):
            return None
        obj, sub = resolve_pick(o, sel.sub)
        try:
            geo = obj.Shape.getElement(sub)
        except Exception:  # noqa: BLE001
            return None
        surf = getattr(geo, "Curve", None) if k == "edge" else getattr(geo, "Surface", None)
        if getattr(surf, "Axis", None) is None or (getattr(surf, "Center", None) is None
                                                    and getattr(surf, "Location", None) is None):
            return "Pick a circular edge or a round face: it sets the axis."
        return (obj.Name, sub), ref_text(obj, sub)

    return accept


def accept_direction():
    """A box's ``accept``: a flat face (its normal) or a straight edge, for a direction."""
    def accept(sel: Sel):
        o = sel.obj
        k = sel.kind()
        if type_of(o).startswith("GWTF_") or k not in ("edge", "face") or not hasattr(o, "Shape"):
            return None
        obj, sub = resolve_pick(o, sel.sub)
        if pick_direction(obj, sub) is None:
            return "Pick a flat face or a straight edge: it sets the direction."
        return (obj.Name, sub), ref_text(obj, sub)

    return accept


def pick_direction(obj, sub):
    """The unit direction of a flat face (its outward normal) or straight edge, else None."""
    try:
        geo = obj.Shape.getElement(sub)
    except Exception:  # noqa: BLE001
        return None
    if sub.startswith("Face"):
        if "Plane" not in type(geo.Surface).__name__:
            return None
        u0, u1, v0, v1 = geo.ParameterRange
        n = geo.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
    else:
        if "Line" not in type(geo.Curve).__name__:
            return None
        n = geo.Vertexes[-1].Point - geo.Vertexes[0].Point
    if n.Length == 0:
        return None
    n.normalize()
    return n


def accept_bodies(bodies):
    """A box's ``accept``: one of *bodies* (clicking anywhere on it)."""
    names = {b.Name for b in bodies}

    def accept(sel: Sel):
        o = sel.obj
        if type_of(o).startswith("GWTF_") or not hasattr(o, "Shape"):
            return None
        if o.Name not in names:
            try:
                group = o.getParentGeoFeatureGroup()
            except Exception:  # noqa: BLE001
                group = None
            if group is not None and group.Name in names:
                o = group
            else:
                return "That body isn't part of the study."
        return (o.Name, ""), o.Label

    return accept


def accept_lids(lids):
    names = {lid.Name for lid in lids}

    def accept(sel: Sel):
        if not is_type(sel.obj, "GWTF_Lid"):
            return None if type_of(sel.obj).startswith("GWTF_") else "Pick a lid (an opening of the study)."
        if sel.obj.Name not in names:
            return "That lid belongs to another study."
        return (sel.obj.Name, ""), sel.obj.Label

    return accept


def items_from_links(references) -> list:
    """Box items from a LinkSubList value."""
    out = []
    for obj, subs in references or []:
        subs = [s for s in (subs or ()) if s] or [""]
        for s in subs:
            out.append(((obj.Name, s), ref_text(obj, s)))
    return out


def links_from_items(doc, items) -> list:
    """A LinkSubList value from box items."""
    grouped: dict = {}
    for (name, sub), _text in items:
        o = doc.getObject(name)
        if o is None:
            continue
        grouped.setdefault(o, [])
        if sub:
            grouped[o].append(sub)
    return [(o, tuple(s) if s else ("",)) for o, s in grouped.items()]


# --------------------------------------------------------------------------------------
# Drawing what is picked
# --------------------------------------------------------------------------------------

class PickView:
    """The picks of an open panel, drawn over the model in the selection colour (faces
    tinted, edges thick), as Solid Design draws them."""

    def __init__(self):
        self.root = None
        self.view = None

    def _color(self):
        try:
            p = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/View")
            c = p.GetUnsigned("SelectionColor", 0x1CAD1CFF)
            return ((c >> 24) & 0xFF) / 255.0, ((c >> 16) & 0xFF) / 255.0, ((c >> 8) & 0xFF) / 255.0
        except Exception:  # noqa: BLE001
            return 0.11, 0.68, 0.11

    def show(self, shapes):
        self.clear()
        if not shapes or FreeCADGui.ActiveDocument is None:
            return
        from pivy import coin

        r, g, b = self._color()
        sep = coin.SoSeparator()
        pick = coin.SoPickStyle()
        pick.style = coin.SoPickStyle.UNPICKABLE
        sep.addChild(pick)
        off = coin.SoPolygonOffset()
        off.factor = -2.0
        off.units = -2.0
        sep.addChild(off)
        mat = coin.SoMaterial()
        mat.diffuseColor = (r, g, b)
        mat.emissiveColor = (r * 0.5, g * 0.5, b * 0.5)
        mat.transparency = 0.35
        sep.addChild(mat)
        for shape in shapes:
            try:
                if shape.ShapeType == "Face":
                    verts, tris = shape.tessellate(max(shape.BoundBox.DiagonalLength / 200.0, 1e-3))
                    coords = coin.SoCoordinate3()
                    coords.point.setValues(0, len(verts), [(v.x, v.y, v.z) for v in verts])
                    faces = coin.SoIndexedFaceSet()
                    idx = []
                    for t in tris:
                        idx += [t[0], t[1], t[2], -1]
                    faces.coordIndex.setValues(0, len(idx), idx)
                    s = coin.SoSeparator()
                    s.addChild(coords)
                    s.addChild(faces)
                    sep.addChild(s)
                for e in shape.Edges if shape.ShapeType in ("Face", "Edge") else []:
                    pts = e.discretize(Deflection=max(e.Length / 200.0, 1e-3))
                    s = coin.SoSeparator()
                    st = coin.SoDrawStyle()
                    st.lineWidth = 3.0 if shape.ShapeType == "Edge" else 2.0
                    lm = coin.SoMaterial()
                    lm.diffuseColor = (r, g, b)
                    lm.emissiveColor = (r, g, b)
                    coords = coin.SoCoordinate3()
                    coords.point.setValues(0, len(pts), [(p.x, p.y, p.z) for p in pts])
                    line = coin.SoLineSet()
                    line.numVertices.setValue(len(pts))
                    for child in (st, lm, coords, line):
                        s.addChild(child)
                    sep.addChild(s)
            except Exception:  # noqa: BLE001 - a shape that can't be drawn is left out
                continue
        try:
            self.view = FreeCADGui.ActiveDocument.ActiveView
            self.view.getSceneGraph().addChild(sep)
            self.root = sep
        except Exception:  # noqa: BLE001
            self.root = None

    def clear(self):
        if self.root is not None and self.view is not None:
            try:
                self.view.getSceneGraph().removeChild(self.root)
            except Exception:  # noqa: BLE001 - the view is gone
                pass
        self.root = None


class _DeleteGuard(QtCore.QObject):
    """While a panel is open, Delete never reaches FreeCAD's Delete command, which would
    delete what is selected in the tree (often the object being edited). Delete still
    edits text and removes rows from a selection list (the list takes it itself).
    A panel FreeCAD closed without OK or Cancel (another object put in edit, the
    document closed) takes the guard away at the next key."""

    KEYS = (QtCore.Qt.Key_Delete, QtCore.Qt.Key_Backspace)

    def __init__(self, panel):
        super().__init__()
        self.panel = panel

    def eventFilter(self, obj, ev):
        if ev.type() != QtCore.QEvent.ShortcutOverride:
            return False
        if not self.panel.alive():
            self.panel._cleanup()
            return False
        try:
            if ev.key() not in self.KEYS or ev.modifiers() != QtCore.Qt.NoModifier:
                return False
        except Exception:  # noqa: BLE001
            return False
        if isinstance(obj, (QtWidgets.QLineEdit, QtWidgets.QAbstractSpinBox, QtWidgets.QTextEdit,
                            QtWidgets.QPlainTextEdit, QtWidgets.QListWidget, QtWidgets.QTableWidget)):
            return False
        ev.accept()
        return True


# --------------------------------------------------------------------------------------
# The panel
# --------------------------------------------------------------------------------------

class TaskPanel:
    """Base class of every task panel. Subclasses implement ``build()`` (groups added
    with ``self.group``) and ``apply()`` (write the controls into the object; raise
    ValueError with a sentence for the user when something is missing)."""

    TITLE = "Solid Flow"
    ICON = "Study"
    UNDO = True                 # False: the panel changes nothing itself, so it is no undo step

    def __init__(self, obj, title=None):
        self.obj = obj
        self.doc = obj.Document
        self.boxes: list = []
        self.active_box = None
        self._closing = False
        self._shown = False
        # Edit ▸ Undo reads "Undo Edit Inlet Velocity — 2 m/s" (or "Add …" for a new one)
        if self.UNDO:
            self.doc.openTransaction(("Add " if obj.Name in FRESH else "Edit ") + obj.Label.replace("Lid: ", "lid "))
        self.widget, self.layout = parts.panel_form(title or self.TITLE, icon(self.ICON))
        self.error = Message("error")
        self.warning = Message("warning")
        self.layout.addWidget(self.error)
        self.layout.addWidget(self.warning)
        self.picks = PickView()
        self.build()
        self.layout.addStretch(1)
        self.form = self.widget
        self._guard = _DeleteGuard(self)
        QtWidgets.QApplication.instance().installEventFilter(self._guard)
        if self.boxes:
            FreeCADGui.Selection.addObserver(self)
        QtCore.QTimer.singleShot(0, self._after_show)

    # -- to override ------------------------------------------------------------------
    def build(self):
        raise NotImplementedError

    def apply(self):
        """Write the controls into the object."""

    def on_close(self):
        """Called once the panel closes (OK or Cancel)."""

    # -- building ---------------------------------------------------------------------
    def group(self, title, tip="", checkable=False, checked=True):
        g = parts.Group(title, tip, checkable=checkable, checked=checked)
        self.layout.addWidget(g)
        return g

    def _register(self, box):
        box.activated.connect(self.activate)
        box.changed.connect(self._boxes_changed)
        self.boxes.append(box)
        return box

    def field(self, group, label, name, what, hint, accept, tip, empty=None):
        """A one-item selection box: a row labelled *label* (None: across the group)."""
        box = self._register(parts.SelectionField(name, what, hint, accept, tip, empty))
        box.row = group.row(label, box, tip) if label else group.wide(box, tip)
        return box

    def list(self, group, name, what, hint, accept, tip, empty=None):
        """A several-item selection box, across the group."""
        box = self._register(parts.SelectionList(name, what, hint, accept, tip, empty))
        box.row = group.wide(box, tip)
        return box

    # -- boxes ------------------------------------------------------------------------
    def activate(self, box):
        if self.active_box is box:
            box.set_active(True)
            return
        for b in self.boxes:
            b.set_active(b is box)
        self.active_box = box

    def visible_boxes(self):
        return [b for b in self.boxes if b.isVisibleTo(self.widget)]

    def next_box_needing_input(self):
        for b in self.visible_boxes():
            if not b.items and b.empty is None:
                return b
        return None

    def _after_show(self):
        self._shown = True
        if self._closing:
            return
        nxt = self.next_box_needing_input()
        if nxt is not None:
            self.activate(nxt)
        self._show_picks()

    def refresh_boxes(self):
        """After rows were shown or hidden: a box that just appeared and needs a pick
        becomes the active one; if the active box went, the next one needing a pick."""
        vis = self.visible_boxes()
        if self.active_box is not None and self.active_box not in vis:
            for b in self.boxes:
                b.set_active(False)
            self.active_box = None
        if self.active_box is None:
            nxt = self.next_box_needing_input()
            if nxt is not None:
                self.activate(nxt)
        self._show_picks()

    def alive(self) -> bool:
        """Still open: FreeCAD can close a panel without OK or Cancel (another object put
        in edit, the document closed), and then only the widget's end tells."""
        if self._closing:
            return False
        try:
            return self.widget.parentWidget() is not None or self.widget.isVisible() or not self._shown
        except RuntimeError:            # the task box deleted the widget
            return False

    def addSelection(self, doc, obj_name, sub, pnt):
        if not self.alive():
            if not self._closing:
                QtCore.QTimer.singleShot(0, self._cleanup)
            return
        if doc != self.doc.Name:
            return
        obj = self.doc.getObject(obj_name)
        if obj is None:
            return
        sel = Sel(obj, sub)
        QtCore.QTimer.singleShot(0, lambda: self.route(sel))

    def setPreselection(self, doc, obj_name, sub):
        """A face hovered in the 3D view lights up its row in the boxes that hold it."""
        if not self.alive() or doc != self.doc.Name:
            return
        obj = self.doc.getObject(obj_name)
        if obj is None:
            return
        try:
            o, s = resolve_pick(obj, sub) if sub else (obj, "")
        except Exception:  # noqa: BLE001
            o, s = obj, sub
        for b in self.boxes:
            if hasattr(b, "hover_row"):
                keys = [p for p, _t in b.items]
                b.hover_row(keys.index((o.Name, s)) if (o.Name, s) in keys else -1)

    def removePreselection(self, doc, obj_name, sub):
        if not self.alive():
            return
        for b in self.boxes:
            if hasattr(b, "hover_row"):
                b.hover_row(-1)

    def route(self, sel):
        if self._closing:
            return
        box = self.active_box
        taken = filled = False
        if box is not None and box.isVisibleTo(self.widget):
            r = box.offer(sel)
            if r is True:
                taken = filled = True
            elif isinstance(r, str):
                taken = True                 # refused, and said so under the box
        if not taken:
            fits = []
            for b in self.visible_boxes():
                if b is box:
                    continue
                res = b.accept_fn(sel)
                if res is not None and not isinstance(res, str):
                    fits.append(b)
            if len(fits) == 1:
                fits[0].offer(sel)
                self.activate(fits[0])
                box = fits[0]
                filled = True
            elif box is not None and box.accept_fn(sel) is not None:
                pass
            elif box is not None:
                box.say("That can't go in this box. " + ("Click the box it's for first." if fits
                                                        else "Pick something else."))
        if filled and box is not None and not box.multiple and box.items:
            nxt = self.next_box_needing_input()
            if nxt is not None and nxt is not box:
                self.activate(nxt)
        FreeCADGui.Selection.clearSelection()

    def _boxes_changed(self):
        self.error.set("")
        self._show_picks()
        self.picks_changed()

    def picks_changed(self):
        """A box's items changed (override to preview)."""

    def _show_picks(self):
        if self._closing:
            return
        shapes = []
        for b in self.visible_boxes():
            for (name, sub), _t in b.items:
                o = self.doc.getObject(name)
                if o is None or not hasattr(o, "Shape"):
                    continue
                try:
                    if sub:
                        shapes.append(o.Shape.getElement(sub))
                    elif is_type(o, "GWTF_Lid") and not o.Shape.isNull():
                        shapes.extend(o.Shape.Faces)
                except Exception:  # noqa: BLE001 - the face is gone from the part
                    continue
        self.picks.show(shapes)

    # -- messages ---------------------------------------------------------------------
    def show_error(self, text):
        self.error.set(text)

    def show_warning(self, text):
        self.warning.set(text)

    # -- closing ----------------------------------------------------------------------
    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel

    def isAllowedAlterSelection(self):
        return True

    def isAllowedAlterView(self):
        return True

    def _cleanup(self):
        if self._closing:
            return
        self._closing = True
        try:
            QtWidgets.QApplication.instance().removeEventFilter(self._guard)
        except Exception:  # noqa: BLE001
            pass
        try:
            FreeCADGui.Selection.removeObserver(self)
        except Exception:  # noqa: BLE001
            pass
        for b in self.boxes:
            try:
                b.set_active(False)
            except RuntimeError:            # its widgets have already gone with the task box
                pass
        self.picks.clear()
        # FreeCAD's task box deletes its contents from C++; a closed panel stays
        # referenced for the session so Python never collects its widgets at the same
        # time (Solid Design saw PySide crash on that).
        _closed.append(self)
        try:
            self.on_close()
        except Exception:  # noqa: BLE001
            pass

    def accept(self):
        if self._closing:
            return True
        try:
            self.apply()
        except ValueError as exc:
            self.show_error(str(exc))
            return False
        self._cleanup()
        FRESH.discard(self.obj.Name)
        self.doc.commitTransaction()
        self.doc.recompute()
        FreeCADGui.Control.closeDialog()
        if FreeCADGui.ActiveDocument is not None:
            FreeCADGui.ActiveDocument.resetEdit()
        return True

    def reject(self):
        if self._closing:
            return True
        self._cleanup()
        self.doc.abortTransaction()
        FreeCADGui.Control.closeDialog()
        if FreeCADGui.ActiveDocument is not None:
            FreeCADGui.ActiveDocument.resetEdit()
        try:
            name = self.obj.Name
        except ReferenceError:                # undoing the panel's changes took the new object away
            return True
        if name in FRESH:                     # cancelled straight after "add": take it away again
            FRESH.discard(name)
            self.doc.openTransaction("Cancel")
            remove_object(self.obj)
            self.doc.commitTransaction()
        self.doc.recompute()
        return True
