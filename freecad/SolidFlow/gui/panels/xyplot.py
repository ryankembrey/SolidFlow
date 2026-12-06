# SPDX-License-Identifier: LGPL-2.1-or-later
"""XY plot panel: a quantity along a straight line or along picked edges, as a chart."""

from __future__ import annotations

import csv
import io

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from ...objects.results import XYPlot, result_quantities
from ...results import fields as F
from ..chart import LineChart
from .base import FRESH, TaskPanel, accept_geometry, items_from_links, links_from_items, pick_point
from .parts import Status, Switch, combo, dspin, hbox, pick_button, push_button, spin


class XYPlotPanel(TaskPanel):
    TITLE = "XY Plot"
    ICON = "XYPlot"

    MODE_TIPS = {"Straight line": "Sample along a straight line from Start to End",
                 "Along edges": "Sample along picked edges, for example a sketch drawn through the part"}
    PICK_TIP = ("Click two points in the 3D view (for example on a cut plot): the first is the start, the "
                "second the end")
    EDGES_TIP = "The edges to sample along, in order along the path. Click one again to take it out."
    SAMPLES_TIP = "Number of points sampled along the line"
    QUANTITY_TIP = "Quantity on the vertical axis"
    COPY_TIP = "Copy every quantity along the line, to paste into a spreadsheet"
    SAVE_TIP = "Save every quantity along the line as a CSV file"

    def build(self):
        g = self.group("Line", "The line the values are read along")
        self.mode = Switch(list(self.MODE_TIPS), self.MODE_TIPS)
        g.wide(self.mode, "Sample along a straight line, or along edges you pick")
        self.point_boxes = {}
        self.point_rows = []
        for name, v in (("Start", self.obj.Start), ("End", self.obj.End)):
            boxes = []
            for axis in "xyz":
                b = dspin(getattr(v, axis), -1e9, 1e9, 2, f"{name} point, {axis.upper()}, in mm")
                self.point_boxes[(name, axis)] = b
                boxes.append(b)
            self.point_rows.append(g.row(f"{name}, mm", hbox(*boxes, stretch=None), f"The {name.lower()} of the line"))
        self.pick = pick_button(self.PICK_TIP)
        self.pick_note = QtWidgets.QLabel("Click the start, then the end")
        self.point_rows.append(g.row("In the view", hbox(self.pick, self.pick_note, stretch=1), self.PICK_TIP))
        self.edges = self.list(g, "Path", "edges", "Click edges in order along the path",
                               accept_geometry(("edge",), "edges"), self.EDGES_TIP)
        self.edges.set_items(items_from_links(self.obj.Path))
        self.samples = spin(self.obj.Samples, 10, 2000, self.SAMPLES_TIP, 10)
        g.row("Samples", self.samples, self.SAMPLES_TIP)

        plot = self.group("Plot", "The chart of the values along the line")
        self.quantity = combo(result_quantities(self.obj), self.obj.Quantity, self.QUANTITY_TIP)
        plot.row("Quantity", self.quantity, self.QUANTITY_TIP)
        self.chart = LineChart()
        self.chart.setMinimumHeight(220)
        self.chart.empty_text = "Set the line, and the plot appears here."
        plot.wide(self.chart)
        plot.explain("Horizontal axis: distance along the line in mm.")
        copy = push_button("Copy Data", self.COPY_TIP,
                           lambda: QtWidgets.QApplication.clipboard().setText(self._text("\t")))
        save = push_button("Save CSV…", self.SAVE_TIP, self._save)
        plot.wide(hbox(copy, save, stretch=None))
        self.status = Status()
        plot.wide(self.status)
        self._show_status(self.obj.Status)

        self.mode.set_value("Along edges" if self.obj.Path else "Straight line")
        self._mode()
        self._callback = None
        self._picked = []
        self.mode.changed.connect(self._mode_changed)
        for b in self.point_boxes.values():
            b.editingFinished.connect(self._line_changed)
        self.samples.editingFinished.connect(self._line_changed)
        self.quantity.currentTextChanged.connect(self._quantity)
        self.pick.toggled.connect(self._pick_mode)
        self._draw()
        if not self.obj.Data and (self.obj.Path or (self.obj.End - self.obj.Start).Length > 0):
            QtCore.QTimer.singleShot(0, self.resample)

    def _show_status(self, text, kind=None):
        if kind is None:
            kind = "info" if not text or text.startswith("Up to date") else "warning"
        self.status.set(text, kind)
        self.status.setVisible(bool(text))

    def _straight(self):
        return self.mode.value() == "Straight line"

    # -- line definition --------------------------------------------------------------
    def _mode(self):
        on = self._straight()
        for r in self.point_rows:
            r.set_visible(on)
        self.edges.row.set_visible(not on)
        if not on:
            self.pick.setChecked(False)
        self.refresh_boxes()

    def _mode_changed(self, *args):
        self._mode()
        self._line_changed()

    def picks_changed(self):
        self._line_changed()

    def _point(self, name):
        return FreeCAD.Vector(*(self.point_boxes[(name, a)].value() for a in "xyz"))

    def _line_changed(self, *args):
        o = self.obj
        o.Start, o.End = self._point("Start"), self._point("End")
        o.Path = links_from_items(self.doc, self.edges.items) if not self._straight() else []
        o.Samples = self.samples.value()
        o.Data = ""
        self.resample()

    def resample(self):
        o = self.obj
        if not o.Path and (o.End - o.Start).Length == 0:
            self._show_status("Set the start and end of the line.", "info")
            self._draw()
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            o.Proxy.refresh(o)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._show_status(o.Status)
        self._draw()

    # -- picking ----------------------------------------------------------------------
    def _pick_mode(self, on):
        view = FreeCADGui.ActiveDocument.ActiveView if FreeCADGui.ActiveDocument else None
        if view is None:
            return
        if on and self._callback is None:
            self._picked = []
            self._view = view
            self._callback = view.addEventCallback("SoMouseButtonEvent", self._clicked)
            self._show_status("Click the start point.", "info")
        elif not on and self._callback is not None:
            try:
                self._view.removeEventCallback("SoMouseButtonEvent", self._callback)
            except Exception:  # noqa: BLE001 - the view may be gone
                pass
            self._callback = None

    def _clicked(self, info):
        if info.get("State") != "DOWN" or info.get("Button") != "BUTTON1":
            return
        p = pick_point(self._view, info["Position"], exclude=self.obj.Name)
        if p is None:
            return
        self._picked.append(p)
        if len(self._picked) == 1:
            self._show_status("Now click the end point.", "info")
            return
        start, end = self._picked[:2]
        for name, v in (("Start", start), ("End", end)):
            for a in "xyz":
                self.point_boxes[(name, a)].setValue(float(getattr(v, a)))
        QtCore.QTimer.singleShot(0, lambda: (self.pick.setChecked(False), self._line_changed()))

    # -- chart and export -------------------------------------------------------------
    def _quantity(self, q):
        self.obj.Quantity = q
        self._draw()

    def _draw(self):
        q = self.quantity.currentText()
        xs, ys = XYPlot.series(self.obj, q)
        self.chart.title = q
        self.chart.unit = F.UNITS[q]
        self.chart.clear()
        if xs:
            self.chart.set_series(q, xs, ys)
        self.chart.update()

    def _text(self, sep):
        d = XYPlot.data(self.obj)
        qs = F.quantities("T" in (d or {}), "C" in (d or {}))
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=sep, lineterminator="\n")
        w.writerow(["Distance [mm]", "X [mm]", "Y [mm]", "Z [mm]"] + [f"{q} [{F.UNITS[q]}]" for q in qs])
        if d:
            cols = [XYPlot.series(self.obj, q)[1] for q in qs]
            for i, dist in enumerate(d["distance"]):
                pt = d["points"][i]
                w.writerow([F.table_number(dist * 1000.0)] + [F.table_number(c * 1000.0) for c in pt]
                           + [F.table_number(col[i]) for col in cols])
        return buf.getvalue()

    def _save(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(None, "Save XY plot data", f"{self.obj.Label}.csv",
                                                        "CSV files (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(self._text(","))

    # -- closing ----------------------------------------------------------------------
    def on_close(self):
        self._pick_mode(False)

    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Close

    def reject(self):
        # Close keeps the plot (it was applied as it was edited), unless it never got data
        if not self.obj.Data:
            return super().reject()
        self._cleanup()
        self.doc.commitTransaction()
        FreeCADGui.Control.closeDialog()
        FreeCADGui.ActiveDocument.resetEdit()
        FRESH.discard(self.obj.Name)
        self.doc.recompute()
        return True
