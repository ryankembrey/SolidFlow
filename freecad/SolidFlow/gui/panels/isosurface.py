# SPDX-License-Identifier: LGPL-2.1-or-later
"""Isosurface panel: pick a quantity and slide its value through the range found in the fluid."""

from __future__ import annotations

from PySide import QtCore, QtWidgets

from ... import settings
from ...objects.base import is_type
from ...objects.study import study_of
from ...objects.results import result_quantities
from ...results import fields as F
from ...results import sample as Smp
from .parts import combo, dspin
from .results import ResultPanel

STEPS = 1000


def ranges_si(obj) -> dict:
    """quantity -> (min, max) in SI over the fluid of *obj*'s study (or of the study *obj*),
    or {} if they cannot be found."""
    study = obj if is_type(obj, "GWTF_Study") else study_of(obj)
    inst = settings.install()
    if not study or not study.CaseFolder or inst is None or Smp.latest_time(study.CaseFolder) is None:
        return {}
    try:
        raw = Smp.field_ranges(inst, study.CaseFolder)
    except Exception:  # noqa: BLE001 - the panel still works by typing a value
        return {}
    conv = F.conversion(study.CaseFolder, study.Fluid.Proxy.rho(study.Fluid))
    return {q: tuple(conv.from_raw(q, v) for v in r) for q, r in raw.items()}


class IsosurfacePanel(ResultPanel):
    TITLE = "Isosurface"
    ICON = "Isosurface"

    def build(self):
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.ranges = ranges_si(self.obj)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        q_tip = "The surface joins every point where this quantity has the value below"
        v_tip = "Value on the surface. Type it, or slide through the range found in the fluid."
        s_tip = "Slide through the range found in the fluid; the surface updates when you let go"
        g = self.group("Surface of constant value", "Which quantity, and at what value")
        self.iso_q = combo(result_quantities(self.obj), self.obj.IsoQuantity, q_tip)
        g.row("Quantity", self.iso_q, q_tip)
        self.value = dspin(self.obj.IsoValue, -1e12, 1e12, 4, v_tip)
        g.row("Value", self.value, v_tip)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, STEPS)
        g.wide(self.slider, s_tip)
        self.range_note = g.note("")

        self.display_group()
        t_tip = "Make the surface see-through to show what lies behind it"
        look = self.group("Surface", "How the surface looks")
        self.shaded = look.check("Shaded", "Light the surface so its shape reads", self.obj.Shaded)
        self.transp = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.transp.setRange(0, 9)
        self.transp.setValue(int(round(self.obj.Transparency * 10)))
        look.row("Transparency", self.transp, t_tip)
        self.status_line(look)

        self.iso_q.currentTextChanged.connect(self._quantity_changed)
        self.value.editingFinished.connect(self._value_typed)
        self.slider.valueChanged.connect(self._slider_moved)
        self.slider.sliderReleased.connect(self.resample)
        self.shaded.toggled.connect(self.live)
        self.transp.valueChanged.connect(self.live)
        self._show_range()
        if not self.obj.DataFile:
            QtCore.QTimer.singleShot(0, self.resample)

    # -- value and range ---------------------------------------------------------------
    def _range(self):
        return self.ranges.get(self.iso_q.currentText())

    def _unit(self):
        return F.UNITS[self.iso_q.currentText()]

    def _show_range(self):
        r = self._range()
        unit = self._unit()
        self.value.setSuffix(f" {unit}")
        self.slider.setEnabled(r is not None and r[1] > r[0])
        if r:
            self.range_note.setText(f"In the fluid: {F.format_value(r[0], unit)} to {F.format_value(r[1], unit)}")
        else:
            self.range_note.setText("Type the value (the range could not be read).")
        self._slider_from_value()

    def _slider_from_value(self):
        r = self._range()
        if not r or r[1] <= r[0]:
            return
        self.slider.blockSignals(True)
        self.slider.setValue(int(round((self.value.value() - r[0]) / (r[1] - r[0]) * STEPS)))
        self.slider.blockSignals(False)

    def _slider_moved(self, v):
        r = self._range()
        if r:
            self.value.setValue(r[0] + (r[1] - r[0]) * v / STEPS)

    def _quantity_changed(self, q):
        r = self._range()
        if r:
            # speeds: half the top speed shows the main stream; others: the middle of the range
            self.value.setValue(0.5 * r[1] if q == "Velocity" else 0.5 * (r[0] + r[1]))
        self._show_range()
        self.resample()

    def _value_typed(self):
        self._slider_from_value()
        if abs(self.value.value() - self.obj.IsoValue) > 1e-12:
            self.resample()

    def resample(self):
        self.obj.IsoQuantity = self.iso_q.currentText()
        self.obj.IsoValue = self.value.value()
        super().resample()

    def live(self, *args):
        super().live()
        self.obj.Shaded = self.shaded.isChecked()
        self.obj.Transparency = self.transp.value() / 10.0

    def apply(self):
        self.live()
        self.obj.IsoQuantity = self.iso_q.currentText()
        self.obj.IsoValue = self.value.value()
