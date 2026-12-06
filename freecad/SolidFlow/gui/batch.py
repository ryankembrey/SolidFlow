# SPDX-License-Identifier: LGPL-2.1-or-later
"""Run several cases one after the other in the Run Monitor: parameter sweeps and
"run every study" from the comparison.

Each job writes its own case (``write`` returns (prepared, info, case_dir)), is meshed and
solved, and hands its result to ``done(job, ok, message, info, case_dir)``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide import QtCore, QtWidgets

from ..foam import case_writer as W
from ..foam import pipeline as P
from ..objects import build as B
from . import run


@dataclass
class Job:
    label: str
    study: object
    write: Callable            # () -> (prepared, info, case_dir); may raise B.StudyError
    done: Callable             # (job, ok, message, info, case_dir) -> None


class BatchRunner(QtCore.QObject):
    finished = QtCore.Signal(bool)          # True if every job ran

    def __init__(self, jobs: list[Job], title: str):
        super().__init__()
        self.jobs = list(jobs)
        self.title = title
        self.index = -1
        self.cancelled = False
        self.all_ok = True

    def start(self):
        if run.running():
            QtWidgets.QMessageBox.information(None, "Solid Flow", "A study is already running.")
            self.finished.emit(False)
            return
        self.inst = run._ensure_install()
        if self.inst is None:
            self.finished.emit(False)
            return
        _active.append(self)
        self._next()

    def _next(self):
        self.index += 1
        if self.cancelled or self.index >= len(self.jobs):
            if self in _active:
                _active.remove(self)
            self.finished.emit(self.all_ok and not self.cancelled)
            return
        job = self.jobs[self.index]
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            prepared, info, case_dir = job.write()
        except Exception as exc:  # noqa: BLE001 - reported per job, the batch goes on
            QtWidgets.QApplication.restoreOverrideCursor()
            self.all_ok = False
            job.done(job, False, str(exc), None, None)
            QtCore.QTimer.singleShot(0, self._next)
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        processes = job.study.Cores or B.default_processes(info.estimated_cells)
        if not self.inst.has_mpi():
            processes = 1
        W.write_decompose(case_dir, processes)
        steps = P.mesh_steps(case_dir) + P.solve_steps(case_dir, processes)
        ctl = run.RunController(job.study, self.inst, steps, info.goals, prepared.spec.goal_tolerance,
                                case_dir=case_dir)
        run._controller = ctl
        mon = run.monitor()
        mon.attach(ctl, title=f"{self.title}: {job.label} ({self.index + 1} of {len(self.jobs)})")
        ctl.finished.connect(lambda ok, msg: self._done(job, ok, msg, info, case_dir))
        ctl.start()

    def _done(self, job, ok, message, info, case_dir):
        ctl = run._controller
        run._controller = None
        if message == "Cancelled.":
            self.cancelled = True
        if not ok:
            self.all_ok = False
        try:
            job.done(job, ok, message, info, case_dir)
        finally:
            mon = run.monitor()
            mon.finish(ok, message or ("Done." if ok else "Stopped."))
            if ctl is not None and ctl.notes:
                mon.note(" ".join(ctl.notes))
            QtCore.QTimer.singleShot(200, self._next)


_active: list = []        # keeps running batches alive


def running() -> bool:
    return bool(_active)
