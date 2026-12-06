# SPDX-License-Identifier: LGPL-2.1-or-later
"""Mesh check: solve the study again one mesh level finer and compare the goals.

If the goals hardly move, the mesh is fine enough and the answer can be trusted as far
as the mesh goes. The finer run goes into its own case folder beside the study's, so
the study's results are untouched; the user can then adopt the finer results.
"""

from __future__ import annotations

import os
import shutil

import FreeCADGui
from PySide import QtCore, QtWidgets

from ..foam import case_writer as W
from ..foam import monitor as M
from ..foam import pipeline as P
from ..objects import build as B
from ..objects.study import goals
from ..results import fields as F
from . import run
from .panels import parts

# largest goal change (relative) for each verdict
FINE_ENOUGH = 0.01
USABLE = 0.05


def other_level(level: int) -> int:
    """The level to compare with: one finer, or one coarser when already at the finest."""
    return level + 1 if level < 5 else level - 1


def check_folder(study, level: int) -> str:
    return study.CaseFolder.rstrip("/\\") + f"_level{level}"


def start(study, ask=True):
    if run.running():
        QtWidgets.QMessageBox.information(None, "Solid Flow", "A study is already running.")
        return
    inst = run._ensure_install()
    if inst is None:
        return
    level = study.Mesh.Level
    other = other_level(level)
    try:
        prepared = B.prepare(study)
    except B.StudyError as exc:
        QtWidgets.QMessageBox.warning(None, "Study not ready", str(exc))
        return
    prepared.spec.mesh.level = other
    folder = check_folder(study, other)
    os.makedirs(folder, exist_ok=True)
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        info = prepared.write(folder)
    finally:
        QtWidgets.QApplication.restoreOverrideCursor()
    finer = other > level
    ratio = info.estimated_cells / max(study.LastCellCount, 1)
    text = (f"Mesh check solves {study.Label} again at mesh level {other} ({W.LEVEL_NAMES[other]}, about "
            f"{info.estimated_cells:,} cells) and compares its goals with level {level}.\n\n"
            + (f"Expect it to take roughly {max(ratio * 1.5, 1.5):.0f} times as long as the last run. "
               if finer else "Level 5 is the finest, so this compares with level 4. ")
            + "Your current results stay as they are.")
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, "Mesh Check", text,
                                QtWidgets.QMessageBox.Ok | QtWidgets.QMessageBox.Cancel)
    box.button(QtWidgets.QMessageBox.Ok).setText("Start Mesh Check")
    if ask and box.exec() != QtWidgets.QMessageBox.Ok:
        shutil.rmtree(folder, ignore_errors=True)
        return
    processes = study.Cores or B.default_processes(info.estimated_cells)
    if not inst.has_mpi():
        processes = 1
    W.write_decompose(folder, processes)
    src_map = os.path.join(study.CaseFolder, "gwtf_map.json")
    if os.path.isfile(src_map):
        shutil.copy2(src_map, os.path.join(folder, "gwtf_map.json"))
    steps = P.mesh_steps(folder) + P.solve_steps(folder, processes)
    controller = run.RunController(study, inst, steps, info.goals, prepared.spec.goal_tolerance,
                                   case_dir=folder)
    run._controller = controller
    mon = run.monitor()
    mon.attach(controller, title=f"Mesh check: {study.Label} at level {other}")
    controller.finished.connect(lambda ok, msg: _finished(study, info, folder, level, other, ok, msg))
    controller.start()


def compare(study, info, folder) -> list:
    """(goal label, unit, value at the study's level, value at the check level, relative change)."""
    rows = []
    for gobj, r in zip(goals(study), info.goals):
        _, base = M.goal_series(study.CaseFolder, r)
        _, new = M.goal_series(folder, r)
        a = M.settled_value(base) if base else None
        b = M.settled_value(new) if new else None
        change = None
        if a is not None and b is not None:
            scale = max(abs(a), abs(b))
            change = (b - a) / scale if scale > 0 else 0.0
        rows.append((gobj.Label, r["unit"], a, b, change))
    return rows


def verdict(rows, level, other) -> str:
    changes = [abs(c) for *_, c in rows if c is not None]
    if not changes:
        return "No goal could be compared. Add goals to the study and run it first."
    worst = max(changes)
    pct = f"{100 * worst:.2g} %"
    fine, coarse = max(level, other), min(level, other)
    if worst <= FINE_ENOUGH:
        return (f"The goals changed by at most {pct} between levels {coarse} and {fine}: level {coarse} is "
                f"fine enough for these goals.")
    if worst <= USABLE:
        return (f"The goals changed by up to {pct} between levels {coarse} and {fine}. Use level {fine} for "
                f"final numbers.")
    return (f"The goals changed by up to {pct} between levels {coarse} and {fine}: the answer still depends on "
            f"the mesh. Use level {fine} or finer, or add local refinement where the flow changes fastest.")


def _finished(study, info, folder, level, other, ok, message):
    mon = run.monitor()
    run._controller = None
    if not ok:
        mon.finish(False, message)
        if message != "Cancelled.":
            QtWidgets.QMessageBox.warning(None, "Mesh check stopped", message)
        return
    rows = compare(study, info, folder)
    text = verdict(rows, level, other)
    study.MeshCheck = text
    mon.finish(True, text)
    dlg = MeshCheckDialog(study, info, folder, level, other, rows, text)
    _dialogs[study.Name] = dlg
    dlg.show()


_dialogs: dict = {}


class MeshCheckDialog(QtWidgets.QDialog):
    def __init__(self, study, info, folder, level, other, rows, text):
        super().__init__(FreeCADGui.getMainWindow())
        parts.raised_edge(self)      # stands out on desktops that draw no window shadow
        self.study, self.info, self.folder, self.level, self.other = study, info, folder, level, other
        self.setWindowTitle(f"Mesh Check — {study.Label}")
        lay = QtWidgets.QVBoxLayout(self)
        self.table = QtWidgets.QTableWidget(len(rows), 4)
        self.table.setHorizontalHeaderLabels(["Goal", f"Level {level}", f"Level {other}", "Change"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        for r, (label, unit, a, b, ch) in enumerate(rows):
            cells = [label, F.format_value(a, unit) if a is not None else "—",
                     F.format_value(b, unit) if b is not None else "—",
                     f"{100 * ch:+.2g} %" if ch is not None else "—"]
            for c, t in enumerate(cells):
                it = QtWidgets.QTableWidgetItem(t)
                if c:
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                self.table.setItem(r, c, it)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self._fit_table()
        lay.addWidget(self.table)
        self.verdict = QtWidgets.QLabel(text)
        self.verdict.setWordWrap(True)
        lay.addWidget(self.verdict)
        buttons = QtWidgets.QHBoxLayout()
        self.adopt = QtWidgets.QPushButton(f"Use Level {other} Results")
        self.adopt.setToolTip(f"Switch the study to mesh level {other} and make the finer run its results")
        self.adopt.setVisible(other > level)
        copy = QtWidgets.QPushButton("Copy")
        copy.setToolTip("Copy the table, to paste into a spreadsheet or report")
        close = QtWidgets.QPushButton("Close")
        close.setDefault(True)
        buttons.addWidget(self.adopt)
        buttons.addWidget(copy)
        buttons.addStretch(1)
        buttons.addWidget(close)
        lay.addLayout(buttons)
        self.adopt.clicked.connect(self.use_finer)
        copy.clicked.connect(self._copy)
        close.clicked.connect(self.accept)
        self.setMinimumWidth(520)

    def _fit_table(self):
        """Height of the table's rows exactly, so nothing scrolls and nothing overlaps."""
        rows_h = sum(self.table.rowHeight(r) for r in range(self.table.rowCount())) or \
            self.table.verticalHeader().defaultSectionSize()
        head = max(self.table.horizontalHeader().height(), self.table.horizontalHeader().sizeHint().height())
        self.table.setFixedHeight(head + rows_h + 2 * self.table.frameWidth() + 2)

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_table()            # row heights are only final once the table is polished
        self.adjustSize()

    def _copy(self):
        lines = ["\t".join(self.table.horizontalHeaderItem(c).text() for c in range(4))]
        for r in range(self.table.rowCount()):
            lines.append("\t".join(self.table.item(r, c).text() for c in range(4)))
        lines.append(self.verdict.text())
        QtWidgets.QApplication.clipboard().setText("\n".join(lines))

    def use_finer(self):
        """Make the finer run the study's results: its case folder replaces the study's."""
        study = self.study
        target = study.CaseFolder
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            shutil.rmtree(target, ignore_errors=True)
            shutil.move(self.folder, target)
            info = W.CaseInfo.load(target)
            info.case_dir = target
            info.save()
            study.Document.openTransaction("Use finer mesh")
            study.Mesh.Level = self.other
            cm = M.parse_check_mesh(os.path.join(target, "logs", "log.checkMesh"))
            if cm["cells"]:
                study.LastCellCount = cm["cells"]
            run.apply_goals(study, target, info)
            study.State = "Solved"
            study.Document.commitTransaction()
            run.refresh_results(study)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.adopt.setEnabled(False)
        self.verdict.setText(self.verdict.text() + f"\n\nThe study now uses level {self.other}.")

