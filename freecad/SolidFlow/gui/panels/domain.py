# SPDX-License-Identifier: LGPL-2.1-or-later
"""Domain panel (external flow): the free stream, the size of the box around the bodies,
what each face of the box is, and the reference area for coefficients."""

from __future__ import annotations

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from ...foam import spec as S
from ...objects.study import DIRECTIONS, turned
from .base import TaskPanel, accept_direction, pick_direction
from .parts import AngleControl, combo, dspin, hbox, push_button, quantity_box, quantity_of, set_quantity

FACE_LABELS = {"XMin": "−X", "XMax": "+X", "YMin": "−Y", "YMax": "+Y", "ZMin": "−Z", "ZMax": "+Z"}


class DomainPanel(TaskPanel):
    TITLE = "Domain"
    ICON = "Domain"

    SPEED_TIP = "Speed of the oncoming flow"
    DIR_TIP = "Direction the flow travels in, from upstream towards the bodies"
    CUSTOM_TIP = "The flow direction as X, Y and Z parts (any length)"
    YAW_TIP = ("Turns the flow sideways round the up direction: a side wind or a car in a crosswind. "
               "Drag the dial; the arrow in the view follows.")
    AOA_TIP = ("Tilts the flow up (positive: it meets the bodies from below), as an aircraft's angle of "
               "attack. Drag the slider; the arrow in the view follows.")
    ALIGN_TIP = "Click a flat face or a straight edge in the view: the flow then travels along it"
    REVERSE_TIP = "Send the flow the opposite way"
    LOOK_TIP = "Turn the view to look along the flow, from upstream: what the oncoming flow sees"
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
        aoa = float(o.AngleOfAttack.getValueAs("deg")) if hasattr(o, "AngleOfAttack") else 0.0
        yaw = float(o.Yaw.getValueAs("deg")) if hasattr(o, "Yaw") else 0.0
        self.yaw = AngleControl(yaw, -180, 180, self.YAW_TIP, dial=True)
        fs.row("Yaw", self.yaw, self.YAW_TIP)
        self.aoa = AngleControl(aoa, -90, 90, self.AOA_TIP)
        fs.row("Angle of attack", self.aoa, self.AOA_TIP)
        self.align = self.field(fs, "Align with", "Align", "face or edge", "Click a flat face or a straight edge",
                                accept_direction(), self.ALIGN_TIP, empty="None")
        self.reverse = push_button("Reverse", self.REVERSE_TIP, self._reverse)
        self.look = push_button("View from upstream", self.LOOK_TIP, self._look)
        fs.wide(hbox(self.reverse, self.look, stretch=None), self.LOOK_TIP)
        self.wind_note = fs.note("")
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
        for c in (self.yaw, self.aoa):
            c.moved.connect(self._preview)
            c.settled.connect(self.live)
        self.align.changed.connect(self._aligned)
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

    # -- the wind direction ---------------------------------------------------------------
    def _base(self):
        """The base direction set in the panel (unit), or None while it is unusable."""
        if self.direction.currentText() != "Custom":
            return DIRECTIONS[self.direction.currentText()]
        v = FreeCAD.Vector(self.cx.value(), self.cy.value(), self.cz.value())
        if v.Length == 0:
            return None
        v.normalize()
        return (v.x, v.y, v.z)

    def _wind(self):
        base = self._base()
        return None if base is None else turned(base, self.aoa.value(), self.yaw.value())

    def _preview(self, *_args):
        """While a dial or slider moves: turn the arrow and say where the flow goes."""
        d = self._wind()
        if d is None:
            return
        vp = getattr(self.obj.ViewObject, "Proxy", None) if self.obj.ViewObject else None
        if vp is not None and hasattr(vp, "preview"):
            vp.preview(self.obj, d)
        self._wind_text(d)

    def _wind_text(self, d):
        self.wind_note.setText(f"The flow travels along ({d[0]:.3g}, {d[1]:.3g}, {d[2]:.3g}).")

    def _aligned(self, *_args):
        """A face or edge was picked: the flow travels along it, with no extra angles."""
        if not self.align.items:
            return
        (name, sub), _text = self.align.items[0]
        src = self.doc.getObject(name)
        n = pick_direction(src, sub) if src is not None else None
        if n is None:
            return
        self._set_direction(n)

    def _set_direction(self, v):
        """Make the flow travel along *v*: an axis when it is one, else a custom direction."""
        for key, axis in DIRECTIONS.items():
            if sum(a * b for a, b in zip(axis, v)) > 1 - 1e-9:
                target = key
                break
        else:
            target = "Custom"
            for box, c in zip((self.cx, self.cy, self.cz), v):
                box.blockSignals(True)
                box.setValue(round(c, 4))
                box.blockSignals(False)
        self.aoa.setValue(0)
        self.yaw.setValue(0)
        self.direction.blockSignals(True)
        self.direction.setCurrentText(target)
        self.direction.blockSignals(False)
        self.live()

    def _reverse(self):
        d = self._wind()
        if d is not None:
            self._set_direction(tuple(-c for c in d))

    def _look(self):
        d = self._wind()
        view = FreeCADGui.ActiveDocument.ActiveView if FreeCADGui.ActiveDocument else None
        if d is None or view is None or not hasattr(view, "setViewDirection"):
            return
        view.setViewDirection(d)
        _fit_bodies(view, self.obj)

    def _notes(self):
        o = self.obj
        try:
            self._wind_text(o.Proxy.direction(o))
        except ValueError:
            self.wind_note.setText("")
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
        if hasattr(o, "AngleOfAttack"):
            o.AngleOfAttack = FreeCAD.Units.Quantity(f"{self.aoa.value()!r} deg")
            o.Yaw = FreeCAD.Units.Quantity(f"{self.yaw.value()!r} deg")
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


def _fit_bodies(view, dom):
    """Frame the bodies (not the much larger domain) in *view*."""
    bb = FreeCAD.BoundBox()
    for sh in dom.Proxy.bodies(dom):
        bb.add(sh.BoundBox)
    if not bb.isValid():
        view.fitAll()
        return
    try:
        from pivy import coin

        cam = view.getCameraNode()
        w, h = view.getSize()
        box = coin.SbBox3f(bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)
        cam.viewBoundingBox(box, w / max(h, 1), 1.0)
        cam.scaleHeight(1.6)
    except Exception:  # noqa: BLE001 - an older viewer: the whole scene will do
        view.fitAll()
