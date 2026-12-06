# SPDX-License-Identifier: LGPL-2.1-or-later
"""Compare studies side by side: every goal of every study against a baseline, with a bar
chart of the goal picked in the table. Goals are matched across cloned studies by the key
they share, so renaming a goal in one copy does not break the comparison."""

from __future__ import annotations

import csv
import io

import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from ...objects.base import icon
from ..panels import parts
from ...objects.study import goals, studies
from ...results.fields import format_value
from ..chart import BarChart

_dialog = None


def rows_for(study_list):
    """[(key, label, unit, [value or None per study])] for every goal in any of the studies."""
    order, info = [], {}
    for k, s in enumerate(study_list):
        for g in goals(s):
            key = getattr(g, "Key", "") or g.Name
            if key not in info:
                info[key] = {"label": g.Label, "unit": g.Unit, "values": [None] * len(study_list)}
                order.append(key)
            if getattr(g, "HasValue", False) or g.Unit:
                info[key]["values"][k] = g.Value
                info[key]["unit"] = info[key]["unit"] or g.Unit
    return [(key, info[key]["label"], info[key]["unit"], info[key]["values"]) for key in order]


class CompareDialog(QtWidgets.QDialog):
    def __init__(self, doc):
        super().__init__(FreeCADGui.getMainWindow())
        parts.raised_edge(self)      # stands out on desktops that draw no window shadow
        self.doc = doc
        self.setWindowTitle("Compare Studies")
        self.setWindowIcon(QtGui.QIcon(icon("Compare")))
        lay = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        left = parts.Group("Studies", "Which studies are compared, and against which")
        left.setMaximumWidth(260)
        self.list = QtWidgets.QListWidget()
        left.wide(self.list, "Tick the studies to compare")
        base_tip = "Differences are given relative to this study"
        self.base = parts.combo([], None, base_tip)
        left.row("Baseline", self.base, base_tip)
        top.addWidget(left)
        right = QtWidgets.QVBoxLayout()
        self.table = QtWidgets.QTableWidget(0, 0)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        right.addWidget(self.table, 1)
        self.chart = BarChart()
        right.addWidget(self.chart, 1)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        right.addWidget(self.note)
        top.addLayout(right, 1)
        lay.addLayout(top, 1)
        buttons = QtWidgets.QHBoxLayout()
        self.run_btn = QtWidgets.QPushButton("Run Studies Not Up to Date")
        self.run_btn.setToolTip("Run, one after the other, every ticked study that has not been run or has "
                                "changed since it was")
        copy = QtWidgets.QPushButton("Copy")
        copy.setToolTip("Copy the table, to paste into a spreadsheet or report")
        save = QtWidgets.QPushButton("Save CSV…")
        save.setToolTip("Save the table as a CSV file")
        close = QtWidgets.QPushButton("Close")
        close.setDefault(True)
        buttons.addWidget(self.run_btn)
        buttons.addStretch(1)
        buttons.addWidget(copy)
        buttons.addWidget(save)
        buttons.addWidget(close)
        lay.addLayout(buttons)
        self.resize(900, 560)

        for s in studies(doc):
            it = QtWidgets.QListWidgetItem(QtGui.QIcon(icon("Study")), s.Label)
            it.setData(QtCore.Qt.UserRole, s.Name)
            it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.Checked)
            self.list.addItem(it)
        self.list.itemChanged.connect(self.fill)
        self.base.currentIndexChanged.connect(self.fill)
        self.table.itemSelectionChanged.connect(self._chart)
        self.run_btn.clicked.connect(self.run_stale)
        copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(self._text("\t")))
        save.clicked.connect(self._save)
        close.clicked.connect(self.close)
        self.fill()

    def chosen(self):
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() == QtCore.Qt.Checked:
                s = self.doc.getObject(it.data(QtCore.Qt.UserRole))
                if s is not None:
                    out.append(s)
        return out

    def fill(self, *args):
        chosen = self.chosen()
        base_name = self.base.currentData()
        self.base.blockSignals(True)
        self.base.clear()
        for s in chosen:
            self.base.addItem(s.Label, s.Name)
        i = self.base.findData(base_name)
        self.base.setCurrentIndex(max(i, 0))
        self.base.blockSignals(False)
        bi = max(self.base.currentIndex(), 0)
        self.studies = chosen
        self.rows = rows_for(chosen)
        heads = ["Goal"]
        for k, s in enumerate(chosen):
            heads.append(s.Label if k == bi else f"{s.Label}")
            if k != bi:
                heads.append("Change")
        self.table.setColumnCount(len(heads))
        self.table.setHorizontalHeaderLabels(heads)
        self.table.setRowCount(len(self.rows))
        for r, (_, label, unit, vals) in enumerate(self.rows):
            cells = [label]
            base = vals[bi] if chosen else None
            for k, v in enumerate(vals):
                cells.append(format_value(v, unit) if v is not None else "—")
                if k != bi:
                    if v is not None and base not in (None, 0):
                        cells.append(f"{100 * (v - base) / abs(base):+.1f} %")
                    else:
                        cells.append("")
            for c, t in enumerate(cells):
                it = QtWidgets.QTableWidgetItem(t)
                if c:
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                self.table.setItem(r, c, it)
        self.table.resizeColumnsToContents()
        stale = [s.Label for s in chosen if s.State != "Solved"]
        self.note.setText(("Not up to date: " + ", ".join(stale) + ". Their values are from an earlier run, or "
                           "missing.") if stale else "Every study is up to date.")
        self.run_btn.setEnabled(bool(stale))
        if self.rows and not self.table.selectedItems():
            self.table.selectRow(0)
        self._chart()

    def _chart(self):
        sel = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        r = sel[0].row() if sel else 0
        if not self.rows or r >= len(self.rows):
            self.chart.set_items([])
            return
        _, label, unit, vals = self.rows[r]
        self.chart.title = label
        self.chart.unit = unit
        self.chart.formatter = lambda v, unit=unit: format_value(v, unit) if unit else f"{v:.4g}"
        self.chart.set_items([(s.Label, v) for s, v in zip(self.studies, vals)], max(self.base.currentIndex(), 0))

    def run_stale(self):
        from .. import batch, run

        stale = [s for s in self.chosen() if s.State != "Solved"]

        def job(study):
            def write():
                prepared, info = run.write_case(study)
                return prepared, info, study.CaseFolder

            def done(job_, ok, message, info, case_dir):
                if ok and info is not None:
                    run.apply_goals(study, case_dir, info)
                    study.State = "Solved"
                    run.refresh_results(study)
                self.fill()

            return batch.Job(study.Label, study, write, done)

        runner = batch.BatchRunner([job(s) for s in stale], "Compare")
        runner.finished.connect(lambda ok: (self.fill(), self.run_btn.setEnabled(True)))
        self.run_btn.setEnabled(False)
        self._runner = runner
        runner.start()

    def _text(self, sep):
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=sep, lineterminator="\n")
        w.writerow([self.table.horizontalHeaderItem(c).text() for c in range(self.table.columnCount())])
        for r in range(self.table.rowCount()):
            w.writerow([self.table.item(r, c).text() for c in range(self.table.columnCount())])
        return buf.getvalue()

    def _save(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save comparison", "comparison.csv", "CSV files (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(self._text(","))


def show_compare(doc):
    global _dialog
    _dialog = CompareDialog(doc)
    _dialog.show()
    return _dialog
