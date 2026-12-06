# SPDX-License-Identifier: LGPL-2.1-or-later
"""The 3D view as a place to work, not only to look:

* double-click a Solid Flow object (a condition's arrows, a lid, a goal, a plot), or a face
  a boundary condition or goal is set on, to open its panel;
* hover over one to see what it is (``describe``, shown by :mod:`.hover`);
* right-click one to get its menu (:mod:`.contextmenu` asks ``target_under_cursor``).
"""

from __future__ import annotations

import html

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from ..objects import study as ST
from ..objects.base import type_of

KIND = {
    "GWTF_BoundaryCondition": "Boundary condition", "GWTF_Lid": "Lid", "GWTF_Goal": "Goal",
    "GWTF_PorousMedium": "Porous medium", "GWTF_RotatingRegion": "Rotating region",
    "GWTF_ParticleInjection": "Particle injection",
    "GWTF_Refinement": "Mesh refinement", "GWTF_CutPlot": "Cut plot", "GWTF_SurfacePlot": "Surface plot",
    "GWTF_Isosurface": "Isosurface", "GWTF_Trajectories": "Flow trajectories", "GWTF_Probes": "Point probes",
    "GWTF_FluidVolume": "Fluid volume", "GWTF_Mesh": "Mesh",
}
# what a face of the model can stand for, first match wins
FACE_OWNERS = ("GWTF_BoundaryCondition", "GWTF_Goal", "GWTF_Refinement")


def picked():
    """(object, sub-element) under the 3D view's cursor, or (None, "")."""
    gd = FreeCADGui.ActiveDocument
    view = gd.ActiveView if gd else None
    if view is None or not hasattr(view, "getObjectInfo"):
        return None, ""
    try:
        info = view.getObjectInfo(view.getCursorPos())
    except Exception:  # noqa: BLE001
        return None, ""
    if not info:
        return None, ""
    return gd.Document.getObject(info.get("Object", "")), info.get("Component", "") or ""


def owner_of_face(obj, sub: str):
    """The active study's boundary condition (else goal, else refinement) set on face *sub*
    of *obj*, or None."""
    if obj is None or not sub.startswith("Face"):
        return None
    from .commands import _peek_study

    study = _peek_study()
    if study is None:
        return None
    candidates = [o for o in study.Document.Objects if type_of(o) in FACE_OWNERS and ST.study_of(o) is study]
    candidates.sort(key=lambda o: FACE_OWNERS.index(type_of(o)))
    for o in candidates:
        for src, subs in getattr(o, "References", []) or []:
            if src is None:
                continue
            if _same_shape(src, obj) and any(s.split(".")[-1] == sub for s in (subs or ())):
                return o
    return None


def _same_shape(src, obj) -> bool:
    """A reference to a body names the body; the view picks its tip feature (or the other way)."""
    if src is obj:
        return True
    tip = getattr(src, "Tip", None)
    if tip is obj:
        return True
    return obj in getattr(src, "Group", []) and getattr(obj, "TypeId", "").startswith("PartDesign::")


def condition_on_lid(lid):
    """The boundary condition set on *lid*, if any: what a lid is for, to whoever clicks it."""
    study = ST.study_of(lid)
    for bc in ST.conditions(study) if study is not None else []:
        if any(src is lid for src, _subs in getattr(bc, "References", []) or []):
            return bc
    return None


def target_under_cursor():
    """The Solid Flow object under the cursor: one of its own, or what a picked face is set as."""
    obj, sub = picked()
    if obj is None:
        return None
    if type_of(obj).startswith("GWTF_"):
        return obj
    return owner_of_face(obj, sub)


def describe(obj) -> str:
    """A short rich-text tooltip for a Solid Flow object in the 3D view."""
    t = type_of(obj)
    kind = KIND.get(t, "")
    lines = [f"<b>{html.escape(obj.Label)}</b>" + (f"&nbsp;&nbsp;<span style='color:gray'>{kind}</span>"
                                                     if kind and kind != obj.Label else "")]
    detail = ""
    try:
        if hasattr(obj.Proxy, "summary"):
            detail = obj.Proxy.summary(obj)
        elif t == "GWTF_Goal":
            detail = f"{obj.GoalType}: {obj.Quantity}"
        elif hasattr(obj, "Quantity"):
            detail = str(obj.Quantity)
    except Exception:  # noqa: BLE001
        detail = ""
    if detail and detail.strip() != obj.Label.strip():
        lines.append(html.escape(detail).replace("\n", "<br>"))
    lines.append("<span style='color:gray'>Double-click to edit · right-click for more</span>")
    return "<br>".join(lines)


class DoubleClick(QtCore.QObject):
    """Double-click in the 3D view opens the panel of the Solid Flow object (or face) there."""

    def eventFilter(self, obj, ev):
        if ev.type() != QtCore.QEvent.MouseButtonDblClick:
            return False
        try:
            if ev.button() != QtCore.Qt.LeftButton or not isinstance(obj, QtWidgets.QWidget):
                return False
            if not isinstance(obj.parentWidget(), QtWidgets.QGraphicsView):
                return False
            from . import run

            if FreeCADGui.Control.activeDialog() and not run.monitor_is_open():
                return False                       # picking faces for an open panel
            target = target_under_cursor()
            if target is None or FreeCAD.ActiveDocument is None:
                return False
            if type_of(target) == "GWTF_Lid":
                target = condition_on_lid(target) or target      # the inlet, not the cap
            run.close_monitor()
            FreeCADGui.Selection.clearSelection()
            FreeCADGui.ActiveDocument.setEdit(target.Name)
            return True
        except Exception:  # noqa: BLE001 - never in the way of the view
            return False


_double: DoubleClick | None = None


def start():
    global _double
    if _double is None:
        _double = DoubleClick()
        QtWidgets.QApplication.instance().installEventFilter(_double)


def stop():
    global _double
    if _double is not None:
        QtWidgets.QApplication.instance().removeEventFilter(_double)
        _double = None
