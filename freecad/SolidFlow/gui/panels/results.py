# SPDX-License-Identifier: LGPL-2.1-or-later
"""Shared display controls for result plots (quantity, colours, range)."""

from __future__ import annotations

from PySide import QtCore, QtWidgets

from ...objects.results import result_quantities
from ...results import fields as F
from .base import TaskPanel
from .parts import Status, combo, dspin, spin


class ResultPanel(TaskPanel):
    TITLE = "Result"

    QUANTITY_TIP = "Quantity shown in colour"
    CMAP_TIP = "Colour map. Cool to Warm suits values either side of zero."
    BANDS_TIP = "Smooth gradient, or a number of flat colour bands"
    AUTO_TIP = "Untick to fix the colour range, e.g. to compare two plots"
    MIN_TIP = "Low end of the colour range (SI units)"
    MAX_TIP = "High end of the colour range (SI units)"

    def display_group(self):
        g = self.group("Display", "How the plot is coloured")
        self.quantity = combo(result_quantities(self.obj), self.obj.Quantity, self.QUANTITY_TIP)
        g.row("Quantity", self.quantity, self.QUANTITY_TIP)
        self.cmap = combo(F.COLORMAP_NAMES, self.obj.ColorMap, self.CMAP_TIP)
        g.row("Colours", self.cmap, self.CMAP_TIP)
        self.bands = spin(self.obj.Bands, 0, 32, self.BANDS_TIP, special="Smooth")
        g.row("Bands", self.bands, self.BANDS_TIP)
        self.auto = g.check("Fit range to the data", self.AUTO_TIP, self.obj.AutoRange)
        self.vmin = dspin(self.obj.Minimum, -1e12, 1e12, 4, self.MIN_TIP)
        self.vmax = dspin(self.obj.Maximum, -1e12, 1e12, 4, self.MAX_TIP)
        g.row("Minimum", self.vmin, self.MIN_TIP)
        g.row("Maximum", self.vmax, self.MAX_TIP)
        for w in (self.quantity, self.cmap):
            w.currentTextChanged.connect(self.live)
        self.bands.valueChanged.connect(self.live)
        self.auto.toggled.connect(self._auto_toggled)
        self.vmin.editingFinished.connect(self.live)
        self.vmax.editingFinished.connect(self.live)
        self._auto_toggled(self.auto.isChecked())
        self._sync_range()
        return g

    def _auto_toggled(self, on):
        self.vmin.setEnabled(not on)
        self.vmax.setEnabled(not on)
        if getattr(self, "form", None) is not None:   # not while the panel is still being built
            self.live()

    def live(self, *args):
        o = self.obj
        o.Quantity = self.quantity.currentText()
        o.ColorMap = self.cmap.currentText()
        o.Bands = self.bands.value()
        o.AutoRange = self.auto.isChecked()
        if not o.AutoRange:
            o.Minimum = self.vmin.value()
            o.Maximum = self.vmax.value()
        self._sync_range()

    def _sync_range(self):
        """With "fit to data" on, show the range actually in use (a starting point for edits)."""
        if not self.auto.isChecked():
            return
        vp = getattr(self.obj.ViewObject, "Proxy", None) if self.obj.ViewObject else None
        rng = getattr(vp, "range", None)
        if rng:
            for box, v in zip((self.vmin, self.vmax), rng):
                box.blockSignals(True)
                box.setValue(v)
                box.blockSignals(False)

    def status_line(self, group):
        """The plot's status (what it shows, or why it shows nothing), under *group*."""
        self.status = Status()
        group.wide(self.status)
        self._show_status()
        return self.status

    def _show_status(self):
        text = self.obj.Status
        self.status.set(text, "info" if text.startswith("Up to date") else "warning")
        self.status.setVisible(bool(text))

    def resample(self):
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.obj.Proxy.refresh(self.obj)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._show_status()

    def apply(self):
        self.live()
