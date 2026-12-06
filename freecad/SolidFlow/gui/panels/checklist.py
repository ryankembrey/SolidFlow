# SPDX-License-Identifier: LGPL-2.1-or-later
"""Study checklist: what the study has and what it still needs, each with a button to fix it.

Run opens it when the study can't start (instead of a message box), or when there are notes
to read first; Check Study opens it any time.
"""

from __future__ import annotations

import FreeCADGui
from PySide import QtCore, QtWidgets

from ...foam import spec as S
from ...objects import check as C
from ...objects import study as ST
from .base import FRESH, TaskPanel
from .parts import push_button

ICONS = {C.OK: QtWidgets.QStyle.SP_DialogApplyButton, C.WARN: QtWidgets.QStyle.SP_MessageBoxWarning,
         C.ERROR: QtWidgets.QStyle.SP_MessageBoxCritical, C.INFO: QtWidgets.QStyle.SP_MessageBoxInformation}

CHECK_TIP = "Look at the study again (rebuilds the fluid region and prepares the case)"
RUN_TIP = "Run the study now"


class ChecklistPanel(TaskPanel):
    UNDO = False
    TITLE = "Study Checklist"
    ICON = "Study"

    def __init__(self, study, mesh_only=False, notes=()):
        self.mesh_only = mesh_only
        self.notes = list(notes)
        super().__init__(study, title="Study Checklist")

    def build(self):
        self.box = self.group("Study", "What the study has, and what it still needs")
        self.rows = QtWidgets.QWidget()
        self.rows_layout = QtWidgets.QVBoxLayout(self.rows)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(6)
        self.box.wide(self.rows)
        self.again = push_button("Check Again", CHECK_TIP, self.refresh)
        self.run_btn = push_button("Mesh" if self.mesh_only else "Run", RUN_TIP, self._run)
        bar = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(bar)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.again)
        lay.addStretch(1)
        lay.addWidget(self.run_btn)
        self.box.wide(bar)
        QtCore.QTimer.singleShot(0, self.refresh)

    def refresh(self):
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            items = C.checks(self.obj, deep=True)
            ready = next((i for i, c in enumerate(items) if c.title == "Ready to run"), len(items))
            for n in self.notes:           # notes from writing the case (mesh size and the like)
                items.insert(ready, C.Check("Note", C.WARN, n))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        while self.rows_layout.count():
            w = self.rows_layout.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        for item in items:
            self.rows_layout.addWidget(self._row(item))
        blocked = C.blocking(items)
        notes = any(c.state == C.WARN for c in items)
        self.run_btn.setEnabled(not blocked)
        self.run_btn.setText(("Mesh" if self.mesh_only else "Run") + (" Anyway" if notes and not blocked else ""))
        self.show_error("Fix the items marked with a red cross before running." if blocked else "")
        self.items = items

    def _row(self, item):
        row = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        mark = QtWidgets.QLabel()
        mark.setPixmap(row.style().standardIcon(ICONS[item.state]).pixmap(16, 16))
        mark.setAlignment(QtCore.Qt.AlignTop)
        mark.setToolTip({C.OK: "Done", C.WARN: "Worth a look", C.ERROR: "Needed before running",
                         C.INFO: "For information"}[item.state])
        lay.addWidget(mark)
        text = QtWidgets.QLabel(f"<b>{item.title}</b><br>{_html(item.detail)}")
        text.setWordWrap(True)
        text.setTextFormat(QtCore.Qt.RichText)
        text.setToolTip(item.detail or item.title)
        lay.addWidget(text, 1)
        if item.fix and item.action != "run":       # the Run button below does that
            b = push_button(item.fix, f"{item.fix}: {item.title.lower()}", lambda _c=False, it=item: self._act(it))
            b.setSizePolicy(QtWidgets.QSizePolicy.Maximum, QtWidgets.QSizePolicy.Fixed)
            lay.addWidget(b, 0, QtCore.Qt.AlignTop)
        return row

    # -- fixes ------------------------------------------------------------------------
    def _act(self, item):
        study = self.obj
        if item.action == "run":
            self._run()
            return
        self.accept()
        doc = study.Document
        if item.action == "edit" and item.obj is not None:
            FreeCADGui.ActiveDocument.setEdit(item.obj.Name)
        elif item.action in ("inlet", "outlet"):
            doc.openTransaction("Add " + item.action)
            bc = ST.make_condition(study, S.INLET_VELOCITY if item.action == "inlet" else S.OUTLET_PRESSURE, [])
            doc.commitTransaction()
            FRESH.add(bc.Name)
            FreeCADGui.ActiveDocument.setEdit(bc.Name)
        elif item.action == "goal":
            doc.openTransaction("Add goal")
            g = ST.default_goal(study) or ST.make_goal(study, S.GOAL_SURFACE_AVERAGE)
            doc.commitTransaction()
            FRESH.add(g.Name)
            FreeCADGui.ActiveDocument.setEdit(g.Name)

    def _run(self):
        from .. import run

        study, mesh_only = self.obj, self.mesh_only
        self.accept()
        QtCore.QTimer.singleShot(0, lambda: run.run_study(study, mesh_only=mesh_only, force=True))


def _html(text):
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def show(study, mesh_only=False, notes=()):
    """Open the checklist for *study* (putting the run monitor or a finished panel away)."""
    from .. import run

    run.close_monitor()
    if FreeCADGui.Control.activeDialog():
        return False                 # another panel is open: the caller says it another way
    FreeCADGui.Control.showDialog(ChecklistPanel(study, mesh_only, notes))
    return True
