# SPDX-License-Identifier: LGPL-2.1-or-later
"""Goal table: the run's key numbers in one place, ready to copy into a report."""

from __future__ import annotations

import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from ...objects.base import icon
from ...objects.study import goals
from ...results.fields import format_value
from ..panels import parts

_dialogs: dict = {}
HEADERS = ["Goal", "Value", "Unit", "Fluctuation", "Settled"]


class GoalTable(QtWidgets.QDialog):
    def __init__(self, study):
        super().__init__(FreeCADGui.getMainWindow())
        parts.raised_edge(self)      # stands out on desktops that draw no window shadow
        self.study = study
        self.setWindowTitle(f"Goals — {study.Label}")
        self.setWindowIcon(QtGui.QIcon(icon("GoalTable")))
        self.resize(560, 300)
        lay = QtWidgets.QVBoxLayout(self)
        self.summary = QtWidgets.QLabel()
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.table = QtWidgets.QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.horizontalHeaderItem(3).setToolTip(
            "How much the goal still swings at the end of the run. The value is averaged over that swing.")
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        lay.addWidget(self.table)
        row = QtWidgets.QHBoxLayout()
        copy = QtWidgets.QPushButton("Copy")
        copy.setToolTip("Copy the table as tab-separated text (pastes into a spreadsheet)")
        copy.clicked.connect(self.copy)
        save = QtWidgets.QPushButton("Save CSV…")
        save.setToolTip("Save the table as a CSV file")
        save.clicked.connect(self.save)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(copy)
        row.addWidget(save)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.fill()

    def rows(self):
        out = []
        for g in goals(self.study):
            has = getattr(g, "HasValue", False) or bool(g.Unit)
            if has and g.Unit:
                text = format_value(g.Value, g.Unit)
                num, unit = text.split(" ", 1) if " " in text else (text, g.Unit)
            elif has:
                num, unit = f"{g.Value:.4g}", ""            # a coefficient: no unit
            else:
                num, unit = "—", ""
            fl = getattr(g, "Fluctuation", 0.0)
            swing = (f"± {fl:.2g} %" if fl >= 0.01 else "< 0.01 %") if has else "—"
            out.append((g.Label, num, unit, swing, "Yes" if g.Converged else ("No" if has else "—")))
        return out

    def fill(self):
        s = self.study
        self.summary.setText(f"{s.State}. {s.LastCellCount:,} cells, {s.LastIterations} iterations."
                             if s.LastCellCount else "The study has not been run yet.")
        rows = self.rows()
        self.table.setRowCount(len(rows))
        for r, vals in enumerate(rows):
            for c, v in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(v)
                if c in (1, 3, 4):
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                self.table.setItem(r, c, it)

    def copy(self):
        text = "\n".join("\t".join(r) for r in [tuple(HEADERS)] + self.rows())
        QtWidgets.QApplication.clipboard().setText(text)

    def save(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save goals", f"{self.study.Label}_goals.csv",
                                                        "CSV files (*.csv)")
        if not path:
            return
        import csv

        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(HEADERS)
            w.writerows(self.rows())


def show_goal_table(study):
    if study is None:
        return
    dlg = _dialogs.get(study.Name)
    try:
        if dlg is not None:
            dlg.fill()
            dlg.show()
            dlg.raise_()
            return
    except RuntimeError:
        pass
    dlg = GoalTable(study)
    _dialogs[study.Name] = dlg
    dlg.show()
