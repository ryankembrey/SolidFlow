# SPDX-License-Identifier: LGPL-2.1-or-later
"""Point probes panel: place points (by clicking a cut plot or typing), read every quantity there."""

from __future__ import annotations

import csv
import io

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from ...objects.results import Probes, result_quantities
from ...objects.study import study_of
from ...results import fields as F
from .base import FRESH, TaskPanel, pick_point
from .parts import ADD_SVG, CLEAR_SVG, Status, combo, hbox, icon_button, pick_button, push_button

COORDS = ["X [mm]", "Y [mm]", "Z [mm]"]


class ProbesPanel(TaskPanel):
    TITLE = "Point Probes"
    ICON = "Probes"

    TABLE_TIP = "Coordinates can be edited. Values are filled in after sampling."
    PICK_TIP = ("Click on a cut plot (or any surface) in the 3D view to put a probe there; click the "
                "button again to stop. Clicking a cut plot puts the probe in the fluid, not on a wall.")
    ADD_TIP = "Add a probe at the centre of the fluid, then edit its coordinates"
    REMOVE_TIP = "Remove the highlighted probes"
    LABEL_TIP = "Quantity written next to each probe in the 3D view"
    SHOW_TIP = "Write each probe's value beside it in the 3D view"
    COPY_TIP = "Copy the table, to paste into a spreadsheet or report"
    SAVE_TIP = "Save the table as a CSV file"

    def build(self):
        g = self.group("Points", "Where the values are read")
        self.qs = result_quantities(self.obj)
        self.pick = pick_button(self.PICK_TIP)
        self.add = icon_button(ADD_SVG, self.ADD_TIP)
        self.remove = icon_button(CLEAR_SVG, self.REMOVE_TIP)
        g.wide(hbox(self.pick, self.add, self.remove, QtWidgets.QWidget(), stretch=3))
        self.table = QtWidgets.QTableWidget(0, 1 + len(COORDS) + len(self.qs))
        self.table.setHorizontalHeaderLabels(["Point"] + COORDS + [f"{q} [{F.UNITS[q]}]" for q in self.qs])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(150)
        g.wide(self.table, self.TABLE_TIP)
        g.explain("Add a cut plot first and click on it, so the probe lands inside the fluid.")

        d = self.group("Display", "What the probes show in the 3D view")
        self.quantity = combo(result_quantities(self.obj), self.obj.Quantity, self.LABEL_TIP)
        d.row("Label", self.quantity, self.LABEL_TIP)
        self.labels = d.check("Show values in the view", self.SHOW_TIP, self.obj.ShowLabels)

        out = self.group("Export", "Take the values somewhere else")
        copy = push_button("Copy Table", self.COPY_TIP,
                           lambda: QtWidgets.QApplication.clipboard().setText(self._text("\t")))
        save = push_button("Save CSV…", self.SAVE_TIP, self._save)
        out.wide(hbox(copy, save, stretch=None))
        self.status = Status()
        out.wide(self.status)

        self._callback = None
        self._fill()
        self.pick.toggled.connect(self._pick_mode)
        self.add.clicked.connect(lambda _c=False: self._add_centre())
        self.remove.clicked.connect(lambda _c=False: self._remove())
        self.table.itemChanged.connect(self._edited)
        self.quantity.currentTextChanged.connect(self._display)
        self.labels.toggled.connect(self._display)

    def _show_status(self, text=None, kind="info"):
        text = self.obj.Status if text is None else text
        if text and not text.startswith("Up to date") and kind == "info":
            kind = "warning"
        self.status.set(text, kind)
        self.status.setVisible(bool(text))

    # -- table ------------------------------------------------------------------------
    def _fill(self):
        self.table.blockSignals(True)
        rows = Probes.table(self.obj)
        self.table.setRowCount(len(rows))
        for r, (name, x, y, z, vals) in enumerate(rows):
            items = [name, f"{x:.6g}", f"{y:.6g}", f"{z:.6g}"]
            for q in self.qs:
                items.append("—" if vals is None or q not in vals else F.table_number(vals[q]))
            for c, text in enumerate(items):
                it = QtWidgets.QTableWidgetItem(text)
                if c == 0 or c > 3:
                    it.setFlags(it.flags() & ~QtCore.Qt.ItemIsEditable)
                if c > 0:
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                if c > 3 and vals is None and self.obj.Data:
                    it.setToolTip("This point is outside the fluid")
                self.table.setItem(r, c, it)
        self.table.resizeColumnsToContents()
        self.table.blockSignals(False)
        self._show_status()

    def _points_from_table(self):
        pts = []
        for r in range(self.table.rowCount()):
            try:
                pts.append(FreeCAD.Vector(*(float(self.table.item(r, c).text()) for c in (1, 2, 3))))
            except (ValueError, AttributeError):
                raise ValueError(f"Point P{r + 1} has a coordinate that is not a number.") from None
        return pts

    def _set_points(self, pts):
        self.obj.Points = pts
        self.obj.Data = ""
        self.resample()

    def _edited(self, item):
        if 1 <= item.column() <= 3:
            try:
                self._set_points(self._points_from_table())
            except ValueError as exc:
                self._show_status(str(exc), "error")

    def _add_centre(self):
        study = study_of(self.obj)
        from ...objects.study import focus_box

        c = focus_box(study).Center if study else FreeCAD.Vector()
        self._set_points(list(self.obj.Points) + [c])

    def _remove(self):
        rows = {i.row() for i in self.table.selectedIndexes()}
        self._set_points([p for k, p in enumerate(self.obj.Points) if k not in rows])

    def resample(self):
        if self.obj.Points:
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
            try:
                self.obj.Proxy.refresh(self.obj)
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
        else:
            self.obj.Status = ""
        self._fill()

    # -- picking ----------------------------------------------------------------------
    def _pick_mode(self, on):
        view = FreeCADGui.ActiveDocument.ActiveView if FreeCADGui.ActiveDocument else None
        if view is None:
            return
        if on and self._callback is None:
            self._callback = view.addEventCallback("SoMouseButtonEvent", self._clicked)
            self._view = view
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
        if p is not None:
            self.add_point(p)

    def add_point(self, p):
        # deferred so the click finishes before OpenFOAM runs
        QtCore.QTimer.singleShot(0, lambda: self._set_points(list(self.obj.Points) + [p]))

    def on_close(self):
        self._pick_mode(False)

    # -- display and export -----------------------------------------------------------
    def _display(self, *args):
        self.obj.Quantity = self.quantity.currentText()
        self.obj.ShowLabels = self.labels.isChecked()

    def _text(self, sep):
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=sep, lineterminator="\n")
        w.writerow([self.table.horizontalHeaderItem(c).text() for c in range(self.table.columnCount())])
        for r in range(self.table.rowCount()):
            w.writerow([self.table.item(r, c).text() for c in range(self.table.columnCount())])
        return buf.getvalue()

    def _save(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(None, "Save probe values", f"{self.obj.Label}.csv",
                                                        "CSV files (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(self._text(","))

    def apply(self):
        self._display()
        self.obj.Points = self._points_from_table()

    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Close

    def reject(self):
        # "Close" keeps everything: points were applied as they were edited. A probe object
        # that was just added and never got a point is taken away again.
        if not self.obj.Points:
            return super().reject()
        self._display()
        self._cleanup()
        self.doc.commitTransaction()
        FreeCADGui.Control.closeDialog()
        FreeCADGui.ActiveDocument.resetEdit()
        FRESH.discard(self.obj.Name)
        self.doc.recompute()
        return True

