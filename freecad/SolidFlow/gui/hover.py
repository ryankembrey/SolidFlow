# SPDX-License-Identifier: LGPL-2.1-or-later
"""The value under the cursor: hovering over a result plot shows its quantity at that point
in a tooltip and in the status bar, with no probe to make. Hovering over a condition, lid,
goal or region (or a face a condition is set on) says what it is."""

from __future__ import annotations

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from ..objects.base import type_of

PLOTS = ("GWTF_CutPlot", "GWTF_SurfacePlot", "GWTF_Isosurface", "GWTF_Trajectories")


class ValueHover(QtCore.QObject):
    def __init__(self):
        super().__init__()
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(60)             # at most ~16 looks a second
        self.timer.timeout.connect(self._look)
        self.pos = None
        self.shown = False

    def start(self):
        QtWidgets.QApplication.instance().installEventFilter(self)

    def stop(self):
        QtWidgets.QApplication.instance().removeEventFilter(self)
        self._clear()

    def eventFilter(self, obj, ev):
        if ev.type() != QtCore.QEvent.MouseMove:
            return False
        if not _enabled():
            return False
        try:
            if ev.buttons() != QtCore.Qt.NoButton or not isinstance(obj, QtWidgets.QWidget):
                return False
            parent = obj.parentWidget()
            if not isinstance(parent, QtWidgets.QGraphicsView):     # only the 3D view's surface
                return False
            p = ev.globalPosition().toPoint() if hasattr(ev, "globalPosition") else ev.globalPos()
            self.pos = p
            self.timer.start()
        except Exception:  # noqa: BLE001 - a hint, never in the way
            pass
        return False

    def _look(self):
        gd = FreeCADGui.ActiveDocument
        if gd is None or not hasattr(gd.ActiveView, "getObjectInfo"):
            return
        view = gd.ActiveView
        try:
            info = view.getObjectInfo(view.getCursorPos())
        except Exception:  # noqa: BLE001
            info = None
        doc = FreeCAD.ActiveDocument
        obj = doc.getObject(info["Object"]) if info and doc else None
        if obj is not None and type_of(obj) not in PLOTS:
            self._describe(obj, info.get("Component", "") or "")
            return
        if obj is None:
            self._clear()
            return
        from ..objects.results import value_at
        from ..results import fields as F

        point = (info["x"], info["y"], info["z"])
        v = value_at(obj, point)
        if v is None:
            self._clear()
            return
        text = f"{obj.Quantity}: {F.format_value(v, F.UNITS[obj.Quantity])}"
        QtWidgets.QToolTip.showText(self.pos, text)
        FreeCADGui.getMainWindow().statusBar().showMessage(
            f"{text}   at ({point[0]:.1f}, {point[1]:.1f}, {point[2]:.1f}) mm   ·   {obj.Label}", 4000)
        self.shown = "value"

    def _describe(self, obj, sub):
        """A condition, lid, goal or region (or a face one is set on): what it is."""
        from . import viewport

        target = obj if type_of(obj).startswith("GWTF_") else viewport.owner_of_face(obj, sub)
        if target is not None and type_of(target) == "GWTF_Lid":
            target = viewport.condition_on_lid(target) or target
        if target is None or type_of(target) not in viewport.KIND:
            self._clear()
            return
        if self.shown == target.Name:
            return                                # already showing: no flicker as the mouse moves
        QtWidgets.QToolTip.showText(self.pos, viewport.describe(target))
        self.shown = target.Name

    def _clear(self):
        if self.shown:
            QtWidgets.QToolTip.hideText()
            self.shown = False


def _enabled():
    from .. import settings

    try:
        return settings.value_hover_on()
    except Exception:  # noqa: BLE001
        return True


_hover: ValueHover | None = None


def start():
    global _hover
    if _hover is None:
        _hover = ValueHover()
        _hover.start()


def stop():
    global _hover
    if _hover is not None:
        _hover.stop()
        _hover = None
