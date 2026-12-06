# SPDX-License-Identifier: LGPL-2.1-or-later
"""Parameter study panel: pick an input and its values, run them all, chart any goal."""

from __future__ import annotations

import csv
import io
import json
import os

import FreeCADGui
from PySide import QtCore, QtWidgets

from ...foam import case_writer as W
from ...foam import monitor as M
from ...objects import build as B
from ...objects.base import clean_label
from ...objects.study import goals
from ...objects.sweep import Sweep, find_parameter, parameters, sweep_study
from ...results import fields as F
from ..chart import LineChart
from .base import FRESH, TaskPanel
from .parts import Status, combo, dspin, hbox, line_edit, push_button, spin


class SweepPanel(TaskPanel):
    TITLE = "Parameter Study"
    ICON = "Sweep"

    PARAM_TIP = ("The input to vary. Numbers in a VarSet or a spreadsheet alias can drive the geometry, so "
                 "a dimension can be swept too.")
    RANGE_TIP = "First and last value, and how many values evenly spaced between them"
    VALUES_TIP = "The values that will be solved, separated by commas. Edit freely."
    RUN_TIP = "Solve the study once for every value. The study's own results are kept."
    GOAL_TIP = "Goal on the vertical axis"
    TABLE_TIP = "Every goal's value for each input value"
    COPY_TIP = "Copy the table, to paste into a spreadsheet or report"
    SAVE_TIP = "Save the table as a CSV file"

    def build(self):
        self.study = sweep_study(self.obj)
        self.params = parameters(self.study)
        g = self.group("Vary", "Which input changes, and through which values")
        self.param = combo([], None, self.PARAM_TIP)
        for p in self.params:
            self.param.addItem(p.label + (f"  [{p.unit}]" if p.unit else ""), p.key)
        i = self.param.findData(self.obj.Parameter)
        self.param.setCurrentIndex(max(i, 0))
        g.row("Input", self.param, self.PARAM_TIP)
        self.current = g.note("")
        self.start = dspin(0, -1e12, 1e12, 4, "First value")
        self.stop = dspin(0, -1e12, 1e12, 4, "Last value")
        self.steps = spin(5, 2, 50, "Number of values from the first to the last, evenly spaced")
        g.row("Range", hbox(self.start, QtWidgets.QLabel("to"), self.stop, QtWidgets.QLabel("in"), self.steps,
                            stretch=(0, 2)), self.RANGE_TIP)
        self.values = line_edit("", self.VALUES_TIP)
        g.row("Values", self.values, self.VALUES_TIP)
        self.run_btn = push_button("Run Parameter Study", self.RUN_TIP, self.run)
        g.wide(self.run_btn)

        res = self.group("Results", "What each value gave")
        self.table = QtWidgets.QTableWidget(0, 0)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setMinimumHeight(140)
        res.wide(self.table, self.TABLE_TIP)
        self.goal = combo([], None, self.GOAL_TIP)
        res.row("Chart", self.goal, self.GOAL_TIP)
        self.chart = LineChart()
        self.chart.setMinimumHeight(200)
        self.chart.empty_text = "Run the parameter study to see how the goals change."
        res.wide(self.chart)
        copy = push_button("Copy Table", self.COPY_TIP,
                           lambda: QtWidgets.QApplication.clipboard().setText(self._text("\t")))
        save = push_button("Save CSV…", self.SAVE_TIP, self._save)
        res.wide(hbox(copy, save, stretch=None))
        self.status = Status()
        res.wide(self.status)
        self._status(self.obj.Status)

        self.param.currentIndexChanged.connect(self._param_changed)
        for wdg in (self.start, self.stop):
            wdg.editingFinished.connect(self._fill_values)
        self.steps.valueChanged.connect(self._fill_values)
        self.goal.currentIndexChanged.connect(self._draw)
        if not self.params:
            self.run_btn.setEnabled(False)
            self.current.setText("This study has nothing to vary yet.")
        else:
            self._param_changed(initial=True)
        self._show()

    def _status(self, text, kind="info"):
        if kind == "info" and " of " in text and " solved" in text and "See the table" in text:
            kind = "warning"
        self.status.set(text, kind)
        self.status.setVisible(bool(text))

    # -- inputs -----------------------------------------------------------------------
    def _parameter(self):
        key = self.param.currentData()
        return next((p for p in self.params if p.key == key), None)

    def _param_changed(self, *args, initial=False):
        p = self._parameter()
        if p is None:
            return
        v = p.get()
        unit = f" {p.unit}" if p.unit else ""
        self.current.setText(f"Now {F.table_number(v)}{unit}.")
        if initial and self.obj.Values and self.obj.Parameter == p.key:
            self.values.setText(", ".join(F.table_number(x) for x in self.obj.Values))
            self.start.setValue(self.obj.Values[0])
            self.stop.setValue(self.obj.Values[-1])
            self.steps.setValue(max(2, len(self.obj.Values)))
            return
        if p.integer:
            self.start.setValue(max(1, v - 1))
            self.stop.setValue(v + 1)
            self.steps.setValue(3)
        else:
            self.start.setValue(0.5 * v if v else 0.0)
            self.stop.setValue(1.5 * v if v else 1.0)
        self._fill_values()

    def _fill_values(self, *args):
        p = self._parameter()
        n = self.steps.value()
        a, b = self.start.value(), self.stop.value()
        vals = [a + (b - a) * k / (n - 1) for k in range(n)]
        if p is not None and p.integer:
            vals = sorted({int(round(x)) for x in vals})
        self.values.setText(", ".join(F.table_number(x) for x in vals))

    def _value_list(self):
        try:
            vals = [float(x) for x in self.values.text().replace(";", ",").split(",") if x.strip()]
        except ValueError:
            raise ValueError("The values must be numbers separated by commas.") from None
        if not vals:
            raise ValueError("Give at least one value.")
        return vals

    # -- running ----------------------------------------------------------------------
    def run(self):
        from .. import batch

        p = self._parameter()
        try:
            vals = self._value_list()
        except ValueError as exc:
            self._status(str(exc), "error")
            return
        o = self.obj
        o.Parameter, o.ParameterLabel, o.ParameterUnit, o.Values = p.key, p.label, p.unit, vals
        o.Data = ""
        study = self.study
        original = p.get()
        state_before = study.State          # the study's own results are untouched by the sweep
        base = B.case_folder(study).rstrip("/\\") + f"_sweep{os.sep}{o.Name}"
        points = []

        def make_job(i, v):
            def write():
                p.set(v)
                study.Document.recompute()
                prepared = B.prepare(study)
                folder = os.path.join(base, f"{i + 1:02d}")
                os.makedirs(folder, exist_ok=True)
                info = prepared.write(folder)
                return prepared, info, folder

            def done(job, ok, message, info, case_dir):
                point = {"value": v, "ok": bool(ok), "goals": {}, "units": {}, "message": "" if ok else message}
                if ok and info is not None:
                    for g, r in zip(goals(study), info.goals):
                        _, series = M.goal_series(case_dir, r)
                        if series:
                            point["goals"][clean_label(g.Label)] = M.settled_value(series)
                            point["units"][clean_label(g.Label)] = r["unit"]
                points.append(point)
                o.Data = json.dumps(points)
                self._show()

            unit = f" {p.unit}" if p.unit else ""
            return batch.Job(f"{p.label} = {F.table_number(v)}{unit}", study, write, done)

        runner = batch.BatchRunner([make_job(i, v) for i, v in enumerate(vals)], "Parameter study")

        def finished(all_ok):
            p.set(original)                               # leave the model as it was
            study.Document.recompute()
            study.State = state_before
            n_ok = sum(1 for x in points if x["ok"])
            o.Status = f"{n_ok} of {len(vals)} values solved." + ("" if all_ok else " See the table for the others.")
            self._status(o.Status)
            self.run_btn.setEnabled(True)
            FRESH.discard(o.Name)

        runner.finished.connect(finished)
        self.run_btn.setEnabled(False)
        self._status("Running…")
        self._runner = runner
        runner.start()

    # -- results ----------------------------------------------------------------------
    def _show(self):
        pts = Sweep.points(self.obj)
        labels = []
        for pt in pts:
            for g in pt["goals"]:
                if g not in labels:
                    labels.append(g)
        units = {g: u for pt in pts for g, u in pt.get("units", {}).items()}
        unit = self.obj.ParameterUnit
        heads = [self.obj.ParameterLabel or "Value"] + [f"{g} [{units[g]}]" if units.get(g) else g for g in labels]
        if unit:
            heads[0] += f" [{unit}]"
        self.table.setColumnCount(len(heads))
        self.table.setHorizontalHeaderLabels(heads)
        self.table.setRowCount(len(pts))
        for r, pt in enumerate(pts):
            cells = [F.table_number(pt["value"])] + [
                F.table_number(pt["goals"][g]) if g in pt["goals"] else ("failed" if not pt["ok"] else "—")
                for g in labels]
            for c, t in enumerate(cells):
                it = QtWidgets.QTableWidgetItem(t)
                it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                if not pt["ok"]:
                    it.setToolTip(pt.get("message", ""))
                self.table.setItem(r, c, it)
        self.table.resizeColumnsToContents()
        current = self.goal.currentText()
        self.goal.blockSignals(True)
        self.goal.clear()
        self.goal.addItems(labels)
        if current in labels:
            self.goal.setCurrentText(current)
        self.goal.blockSignals(False)
        self._units = units
        self._draw()

    def _draw(self, *args):
        g = self.goal.currentText()
        pts = [pt for pt in Sweep.points(self.obj) if g in pt["goals"]]
        self.chart.clear()
        self.chart.title = g or ""
        self.chart.unit = getattr(self, "_units", {}).get(g, "")
        if pts:
            pts.sort(key=lambda pt: pt["value"])
            self.chart.set_series(g, [pt["value"] for pt in pts], [pt["goals"][g] for pt in pts])
        self.chart.update()

    def _text(self, sep):
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=sep, lineterminator="\n")
        w.writerow([self.table.horizontalHeaderItem(c).text() for c in range(self.table.columnCount())])
        for r in range(self.table.rowCount()):
            w.writerow([self.table.item(r, c).text() for c in range(self.table.columnCount())])
        return buf.getvalue()

    def _save(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(None, "Save parameter study", f"{self.obj.Label}.csv",
                                                        "CSV files (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(self._text(","))

    # -- closing ----------------------------------------------------------------------
    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Close

    def reject(self):
        from .. import batch

        if batch.running():
            self.show_error("The parameter study is still running: wait for it to finish.")
            return False
        if not self.obj.Data:
            return super().reject()            # never run: nothing worth keeping
        p = find_parameter(self.study, self.param.currentData())
        if p is not None and not self.obj.Parameter:
            self.obj.Parameter = p.key
        self._cleanup()
        self.doc.commitTransaction()
        FreeCADGui.Control.closeDialog()
        FreeCADGui.ActiveDocument.resetEdit()
        FRESH.discard(self.obj.Name)
        self.doc.recompute()
        return True

