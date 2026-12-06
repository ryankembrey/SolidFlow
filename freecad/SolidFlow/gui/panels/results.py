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
        try:
            self.status.set(text, "info" if text.startswith("Up to date") else "warning")
            self.status.setVisible(bool(text))
        except RuntimeError:     # the panel has closed
            pass

    BUSY = "Updating…"

    def resample(self):
        proxy = self.obj.Proxy
        if hasattr(proxy, "job"):
            _background(self, proxy)
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            proxy.refresh(self.obj)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._show_status()

    def busy(self) -> bool:
        """Whether this panel's plot is being sampled in the background."""
        return self.obj.Name in _RUNNING

    def _show_busy(self):
        try:
            self.status.set(self.BUSY, "info")
            self.status.setVisible(True)
        except RuntimeError:     # the panel has closed
            pass

    def apply(self):
        self.live()


# --------------------------------------------------------------------------------------
# Sampling off the GUI thread
# --------------------------------------------------------------------------------------

_RUNNING: dict = {}      # plot name -> [thread, box, timer, panel, again]


def _background(panel, proxy):
    """Sample *panel*'s plot in a thread, keeping the window live, then draw it. A request
    while one runs is kept and run once it ends, with the settings as they are then."""
    import threading

    from ...objects import results as R

    obj = panel.obj
    job = _RUNNING.get(obj.Name)
    if job is not None:
        job[3], job[4] = panel, True
        return
    ctx = R.prepare_refresh(proxy, obj)
    if ctx is None:
        panel._show_status()
        return
    study, inst = ctx
    try:
        work = proxy.job(obj, inst, study.CaseFolder)
    except Exception as exc:  # noqa: BLE001 - shown on the object
        R.finish_refresh(proxy, obj, study, error=exc)
        panel._show_status()
        return
    box = {}

    def run():
        try:
            box["result"] = work()
        except Exception as exc:  # noqa: BLE001 - shown on the object
            box["error"] = exc

    thread = threading.Thread(target=run, name=f"SolidFlow {obj.Name}", daemon=True)
    timer = QtCore.QTimer()
    timer.setInterval(100)
    _RUNNING[obj.Name] = job = [thread, box, timer, panel, False]

    def poll():
        if thread.is_alive():
            return
        timer.stop()
        _RUNNING.pop(obj.Name, None)
        try:
            alive = obj.Document is not None and obj.Document.getObject(obj.Name) is obj
        except Exception:  # noqa: BLE001 - deleted while sampling
            alive = False
        if not alive:
            return
        R.finish_refresh(proxy, obj, study, box.get("result"), box.get("error"))
        target = job[3]
        try:
            target._show_status()
            target._sync_range()
        except (RuntimeError, AttributeError):    # the panel has closed
            pass
        if job[4]:
            _background(target, proxy)

    timer.timeout.connect(poll)
    panel._show_busy()
    thread.start()
    timer.start()
