# SPDX-License-Identifier: LGPL-2.1-or-later
"""Cut plot panel: choose a plane, slide it through the part, style the plot."""

from __future__ import annotations

import FreeCAD
from PySide import QtCore, QtWidgets

from ...objects.study import focus_box, is_external, study_of
from .base import accept_geometry
from .parts import combo, spin
from .results import ResultPanel

PLANES = {"XY (top)": FreeCAD.Vector(0, 0, 1), "XZ (front)": FreeCAD.Vector(0, 1, 0),
          "YZ (right)": FreeCAD.Vector(1, 0, 0)}


class CutPlotPanel(ResultPanel):
    TITLE = "Cut Plot"
    ICON = "CutPlot"

    ORIENT_TIP = "Orientation of the cut plane"
    FACE_TIP = ("A flat face to cut along, or parallel to: the plane takes its direction and goes "
                "through it. Then slide it with Position.")
    POS_TIP = "Slide the plane through the fluid; the plot updates when you let go"
    CONT_TIP = "Draw lines of equal value; the number sets how many"
    VEC_TIP = "Arrows showing the flow direction within the plane; the number is roughly how many"
    MESH_TIP = "Draw the outline of every mesh cell the plane cuts through"

    def build(self):
        g = self.group("Plane", "Where the plot cuts through the fluid")
        self.orient = combo(list(PLANES) + ["Custom"], None, self.ORIENT_TIP)
        current = next((k for k, v in PLANES.items() if (v - self.obj.Normal.normalize()).Length < 1e-6), "Custom")
        self.orient.setCurrentText(current)
        g.row("Orientation", self.orient, self.ORIENT_TIP)
        self.face = self.field(g, "Along a face", "PlaneFace", "face", "Click a flat face",
                               self._accept_face, self.FACE_TIP, empty="None")
        self.offset = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.offset.setRange(0, 1000)
        g.row("Position", self.offset, self.POS_TIP)
        self.offset_text = g.note("")

        self.display_group()
        lines = self.group("Lines", "Lines and arrows drawn over the colours")
        self.ncont = spin(self.obj.ContourCount, 2, 60, self.CONT_TIP)
        self.contours = lines.check_row("Contour lines", self.ncont, self.CONT_TIP, self.obj.Contours).check
        self.nvec = spin(self.obj.VectorCount, 20, 5000, self.VEC_TIP, 50)
        self.vectors = lines.check_row("Velocity arrows", self.nvec, self.VEC_TIP, self.obj.Vectors).check
        self.mesh = lines.check("Mesh cells", self.MESH_TIP, self.obj.ShowMesh)
        self.status_line(lines)

        self._bounds()
        self.orient.currentTextChanged.connect(self._orient_changed)
        self.offset.sliderReleased.connect(self._plane_changed)
        self.offset.valueChanged.connect(self._offset_text)
        for wdg in (self.contours, self.vectors, self.mesh):
            wdg.toggled.connect(self.live)
        self.ncont.valueChanged.connect(self.live)
        self.nvec.valueChanged.connect(self.live)
        self._set_slider_from_origin()
        if not self.obj.DataFile:
            QtCore.QTimer.singleShot(0, self.resample)

    def _accept_face(self, sel):
        r = accept_geometry(("face",), "a flat face")(sel)
        if r is None or isinstance(r, str):
            return r
        (name, sub), text = r
        try:
            face = self.doc.getObject(name).Shape.getElement(sub)
            plane = face.Surface
            if "Plane" not in type(plane).__name__:
                return "That face isn't flat: pick a flat one."
        except Exception:  # noqa: BLE001
            return "That face can't be read."
        return (name, sub), text

    def picks_changed(self):
        if not self.face.items:
            return
        (name, sub), _t = self.face.items[0]
        face = self.doc.getObject(name).Shape.getElement(sub)
        u0, u1, v0, v1 = face.ParameterRange
        n = face.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1)).normalize()
        match = next((k for k, v in PLANES.items() if abs(abs(v.dot(n)) - 1) < 1e-6), "Custom")
        if match != "Custom":
            n = PLANES[match]
        self.obj.Normal = n
        # a face on the outside of the fluid (an end face) would cut nothing: just inside it
        lo, hi, _n = self._range_for(n)
        d = face.CenterOfMass.dot(n)
        inset = 0.01 * (hi - lo)
        d = min(max(d, lo + inset), hi - inset)
        self.obj.Origin = face.CenterOfMass + n * (d - face.CenterOfMass.dot(n))
        self.orient.blockSignals(True)
        self.orient.setCurrentText(match)
        self.orient.blockSignals(False)
        self._set_slider_from_origin()
        self.resample()

    def _bounds(self):
        study = study_of(self.obj)
        fv = study.FluidVolume if study else None
        self.bb = fv.Shape.BoundBox if fv and not fv.Shape.isNull() else FreeCAD.BoundBox(-50, -50, -50, 50, 50, 50)
        if study is not None and is_external(study):
            # around the bodies (the whole wind tunnel would make the slider too coarse)
            bb = focus_box(study)
            if bb.isValid():
                grown = FreeCAD.BoundBox(bb)
                grown.enlarge(0.5 * bb.DiagonalLength)
                self.bb = grown.intersected(self.bb) if grown.intersect(self.bb) else bb

    def _normal(self):
        name = self.orient.currentText()
        return PLANES.get(name, self.obj.Normal)

    def _range(self):
        return self._range_for(self._normal())

    def _range_for(self, n):
        n = FreeCAD.Vector(n).normalize()
        corners = [FreeCAD.Vector(x, y, z) for x in (self.bb.XMin, self.bb.XMax)
                   for y in (self.bb.YMin, self.bb.YMax) for z in (self.bb.ZMin, self.bb.ZMax)]
        d = [c.dot(n) for c in corners]
        return min(d), max(d), n

    def _set_slider_from_origin(self):
        lo, hi, n = self._range()
        d = self.obj.Origin.dot(n)
        self.offset.blockSignals(True)
        self.offset.setValue(int(round((d - lo) / (hi - lo or 1) * 1000)))
        self.offset.blockSignals(False)
        self._offset_text()

    def _offset_text(self, *args):
        lo, hi, n = self._range()
        d = lo + (hi - lo) * self.offset.value() / 1000.0
        self.offset_text.setText(f"{d:.4g} mm along the normal")

    def _orient_changed(self, *args):
        self.face.set_items([])
        self.offset.setValue(500)
        self._plane_changed()

    def _plane_changed(self):
        lo, hi, n = self._range()
        d = lo + (hi - lo) * self.offset.value() / 1000.0
        c = self.bb.Center
        self.obj.Normal = n
        self.obj.Origin = c + n * (d - c.dot(n))
        self.resample()

    def live(self, *args):
        super().live()
        o = self.obj
        o.Contours = self.contours.isChecked()
        o.ContourCount = self.ncont.value()
        o.Vectors = self.vectors.isChecked()
        o.VectorCount = self.nvec.value()
        o.ShowMesh = self.mesh.isChecked()
