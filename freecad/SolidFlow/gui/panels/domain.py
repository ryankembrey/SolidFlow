# SPDX-License-Identifier: LGPL-2.1-or-later
"""Domain panel (external flow): the free stream, the size of the box around the bodies,
what each face of the box is, and the reference area for coefficients."""

from __future__ import annotations

import FreeCAD
from PySide import QtCore, QtWidgets

from ...foam import spec as S
from ...objects.study import DIRECTIONS
from .base import TaskPanel
from .parts import combo, dspin, hbox, quantity_box, quantity_of, set_quantity

FACE_LABELS = {"XMin": "−X", "XMax": "+X", "YMin": "−Y", "YMax": "+Y", "ZMin": "−Z", "ZMax": "+Z"}


class DomainPanel(TaskPanel):
    TITLE = "Domain"
    ICON = "Domain"

    SPEED_TIP = "Speed of the oncoming flow"
    DIR_TIP = "Direction the flow travels in, from upstream towards the bodies"
    CUSTOM_TIP = "The flow direction as X, Y and Z parts (any length)"
    TURB_TIP = ("Turbulence of the oncoming flow. About 1 % for calm air or a good wind tunnel, 5 % or more "
                "in gusty or disturbed flow. Ignored for laminar flow.")
    AUTO_TIP = "Place the walls of the domain a number of body lengths from the bodies"
    FACE_TIP = ("Far field: open air or water. Symmetry: a mirror plane through a half model (the face moves "
                "onto the bodies). Wall: a floor or tunnel wall.")
    FRONTAL_TIP = "Drag and lift coefficients divide by ½ρU² times this area"
    AREA_TIP = "Reference area for the coefficients"

    def build(self):
        o = self.obj
        fs = self.group("Free stream", "The flow coming towards the bodies")
        self.speed = quantity_box(o.Speed, "m/s", self.SPEED_TIP, minimum=0)
        fs.row("Speed", self.speed, self.SPEED_TIP)
        self.direction = combo(list(DIRECTIONS) + ["Custom"], o.Direction, self.DIR_TIP)
        fs.row("Flows towards", self.direction, self.DIR_TIP)
        self.cx, self.cy, self.cz = (dspin(v, -1e6, 1e6, 4, f"{a} part of the flow direction (any length)")
                                     for v, a in zip(o.CustomDirection, "XYZ"))
        self.custom = hbox(self.cx, self.cy, self.cz, stretch=None)
        fs.row("Direction", self.custom, self.CUSTOM_TIP)
        self.turb = dspin(o.TurbulenceIntensity, 0, 20, 0, self.TURB_TIP, 1, " %")
        fs.row("Turbulence", self.turb, self.TURB_TIP)

        size = self.group("Size", "How far the domain reaches round the bodies")
        self.auto = size.check("Size from the bodies", self.AUTO_TIP, o.AutoSize)
        self.up, self.down, self.side = (
            dspin(v, 0.5, 200, 1, tip + ", in body lengths (the largest size of the bodies)", 0.5, " × length")
            for v, tip in ((o.Upstream, "Space in front of the bodies"),
                           (o.Downstream, "Space behind the bodies, for the wake"),
                           (o.Lateral, "Space beside, above and below the bodies")))
        for name, sp in (("Upstream", self.up), ("Downstream", self.down), ("Around", self.side)):
            size.row(name, sp, sp.toolTip())
        self.corners = {}
        for name, v in (("Min", o.Min), ("Max", o.Max)):
            boxes = []
            for a in "xyz":
                b = dspin(getattr(v, a), -1e9, 1e9, 2, f"{name} corner, {a.upper()}, in mm")
                self.corners[(name, a)] = b
                boxes.append(b)
            size.row(f"{name} corner, mm", hbox(*boxes, stretch=None),
                     f"The {name.lower()} corner of the domain box, used when it isn't sized from the bodies")
        self.size_note = size.note("")

        faces = self.group("Faces of the domain", "What each face of the domain box is")
        self.face_boxes = {}
        for face in S.DOMAIN_FACES:
            cb = combo(list(S.DOMAIN_FACE_KINDS), getattr(o, face), self.FACE_TIP)
            faces.row(f"{FACE_LABELS[face]} face", cb, self.FACE_TIP)
            self.face_boxes[face] = cb

        coef = self.group("Coefficients", "The area drag and lift coefficients are worked out with")
        self.use_frontal = coef.check("Use the frontal area", self.FRONTAL_TIP, o.ReferenceArea.Value == 0)
        self.area = quantity_box(o.ReferenceArea if o.ReferenceArea.Value > 0 else o.FrontalArea, "mm^2",
                                 self.AREA_TIP, minimum=0)
        coef.row("Reference area", self.area, self.AREA_TIP)
        self.lift_note = coef.note("")

        self._modes()
        self._notes()
        self.direction.currentTextChanged.connect(self.live)
        for sp in (self.cx, self.cy, self.cz, self.up, self.down, self.side, self.turb):
            sp.editingFinished.connect(self.live)
        self.speed.editingFinished.connect(self.live)
        for b in self.corners.values():
            b.editingFinished.connect(self.live)
        self.auto.toggled.connect(self.live)
        for cb in self.face_boxes.values():
            cb.currentTextChanged.connect(self.live)
        self.use_frontal.toggled.connect(self.live)
        self.area.editingFinished.connect(self.live)

    def _modes(self):
        auto = self.auto.isChecked()
        for sp in (self.up, self.down, self.side):
            sp.setEnabled(auto)
        for b in self.corners.values():
            b.setEnabled(not auto)
        self.custom.setEnabled(self.direction.currentText() == "Custom")
        self.area.setEnabled(not self.use_frontal.isChecked())

    def _notes(self):
        o = self.obj
        lo, hi = o.Min, o.Max
        self.size_note.setText(f"{hi.x - lo.x:.4g} × {hi.y - lo.y:.4g} × {hi.z - lo.z:.4g} mm")
        try:
            lv = o.Proxy.lift(o)
            self.lift_note.setText(f"Frontal area {float(o.FrontalArea.getValueAs('mm^2')):.5g} mm². Lift is measured "
                                   f"along ({lv[0]:.3g}, {lv[1]:.3g}, {lv[2]:.3g}).")
        except ValueError:
            self.lift_note.setText("")
        self.show_warning(o.Status)

    def apply(self):
        o = self.obj
        o.Speed = quantity_of(self.speed)
        o.Direction = self.direction.currentText()
        o.CustomDirection = FreeCAD.Vector(self.cx.value(), self.cy.value(), self.cz.value())
        if o.Direction == "Custom" and o.CustomDirection.Length == 0:
            raise ValueError("The custom flow direction has zero length.")
        o.TurbulenceIntensity = int(round(self.turb.value()))
        for face, cb in self.face_boxes.items():
            setattr(o, face, cb.currentText())
        o.AutoSize = self.auto.isChecked()
        o.Upstream, o.Downstream, o.Lateral = self.up.value(), self.down.value(), self.side.value()
        if not o.AutoSize:
            o.Min = FreeCAD.Vector(*(self.corners[("Min", a)].value() for a in "xyz"))
            o.Max = FreeCAD.Vector(*(self.corners[("Max", a)].value() for a in "xyz"))
        o.ReferenceArea = FreeCAD.Units.Quantity(0, FreeCAD.Units.Unit("mm^2")) if self.use_frontal.isChecked() \
            else quantity_of(self.area)
        if o.Speed.Value <= 0:
            raise ValueError("Set a free-stream speed above zero.")

    def live(self, *args):
        self._modes()
        try:
            self.apply()
        except ValueError as exc:
            self.show_error(str(exc))
            return
        self.show_error("")
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.obj.recompute()
            self.doc.recompute()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        o = self.obj
        for name, v in (("Min", o.Min), ("Max", o.Max)):
            for a in "xyz":
                b = self.corners[(name, a)]
                b.blockSignals(True)
                b.setValue(float(getattr(v, a)))
                b.blockSignals(False)
        if self.use_frontal.isChecked():
            set_quantity(self.area, o.FrontalArea)
        self._notes()
