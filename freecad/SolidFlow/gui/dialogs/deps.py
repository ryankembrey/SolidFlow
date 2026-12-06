# SPDX-License-Identifier: LGPL-2.1-or-later
"""Dependency check and setup dialog.

Shown the first time the workbench is opened, and again whenever something the
workbench needs is missing. It reports each dependency, can install OpenFOAM
without administrator rights (Linux x86-64), lets the user point at an existing
installation, and shows package-manager commands for their system.
"""

from __future__ import annotations

import os

import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from ... import settings
from ...deps import installer as I
from ...deps import instructions as INS
from ...foam import environment as E
from ...foam import selftest as T
from ...objects.base import icon
from ..panels import parts


def quick_status() -> tuple[bool, str]:
    """Cheap check used when the workbench is activated (no OpenFOAM run)."""
    inst = settings.install()
    if inst is None:
        return False, "OpenFOAM was not found."
    if not settings.selftest_passed(inst):
        return False, "The OpenFOAM installation has not passed the accuracy check yet."
    return True, inst.label


class Worker(QtCore.QThread):
    line = QtCore.Signal(str)
    done = QtCore.Signal(bool, str)

    def __init__(self, job):
        super().__init__()
        self.job = job

    def run(self):
        try:
            ok, msg = self.job(self.line.emit)
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, str(exc)
        self.done.emit(ok, msg)


def _install_job(emit):
    if I.windows():
        inst = I.install_windows(emit)
        if inst.error or inst.missing_tools():
            return False, inst.error or "Tools are missing: " + ", ".join(inst.missing_tools())
        if not inst.has_mpi():
            emit("Parallel runs need Microsoft MPI (administrator rights to install): " + I.MSMPI_URL)
        emit("Checking the installation gives correct results…")
        res = T.run(inst)
        settings.save_install(inst)
        settings.set_selftest(inst, res.ok)
        return res.ok, res.message
    emit("Getting the package manager (micromamba)…")
    I.fetch_micromamba(emit)
    emit(f"Installing OpenFOAM ({I.DOWNLOAD_SIZE_TEXT}). This can take several minutes…")
    rc = I.run_create(emit)
    if rc != 0:
        return False, "The installation failed; see the messages above."
    for fix in I.repair():
        emit("Fixed: " + fix)
    inst = E.load("conda", E.managed_prefix())
    if inst.error or inst.missing_tools():
        return False, inst.error or "Tools are missing: " + ", ".join(inst.missing_tools())
    emit("Checking the installation gives correct results…")
    res = T.run(inst)
    settings.save_install(inst)
    settings.set_selftest(inst, res.ok)
    return res.ok, res.message


class DependencyDialog(QtWidgets.QDialog):
    def __init__(self, blocking=False, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        parts.raised_edge(self)      # stands out on desktops that draw no window shadow
        self.setWindowTitle("Solid Flow — Setup")
        self.setWindowIcon(QtGui.QIcon(icon("Workbench")))
        self.setMinimumWidth(700)
        self.worker = None
        lay = QtWidgets.QVBoxLayout(self)

        intro = QtWidgets.QLabel("Solid Flow uses OpenFOAM to solve the flow. This is what it needs:")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.table = QtWidgets.QTreeWidget()
        self.table.setColumnCount(3)
        self.table.setHeaderLabels(["Component", "Status", "Details"])
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        self.table.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        self.table.header().setStretchLastSection(True)
        lay.addWidget(self.table)

        # -- choose / install ----------------------------------------------------------
        box = parts.Group("OpenFOAM installation", "The OpenFOAM the workbench uses")
        self.found = QtWidgets.QComboBox()
        self.found.setToolTip("Installations found on this computer")
        self.use_btn = QtWidgets.QPushButton("Use This")
        self.use_btn.setToolTip("Use the selected installation and check it")
        self.browse_btn = QtWidgets.QPushButton("Browse…")
        self.browse_btn.setToolTip("Point at an OpenFOAM folder, its etc/bashrc file, a conda environment, "
                                   "or the folder OpenCFD's Windows installer put OpenFOAM in")
        box.wide(parts.hbox(self.found, self.use_btn, self.browse_btn, stretch=0))
        self.install_btn = QtWidgets.QPushButton("Install OpenFOAM for Me")
        self.install_btn.setToolTip(f"Download and install {I.version_text()} into FreeCAD's data folder. "
                                    "No administrator rights needed.")
        self.install_note = QtWidgets.QLabel(f"{I.size_text()[:1].upper()}{I.size_text()[1:]}; stays inside FreeCAD's data folder.")
        self.install_note.setWordWrap(True)
        box.wide(parts.hbox(self.install_btn, self.install_note, stretch=1))
        if not I.supported():
            self.install_btn.setEnabled(False)
            self.install_note.setText("Automatic installation is available on Windows and Linux (x86-64). "
                                      "Use the instructions below.")
        self.progress = QtWidgets.QPlainTextEdit()
        self.progress.setReadOnly(True)
        self.progress.setMaximumBlockCount(400)
        self.progress.setVisible(False)
        self.progress.setMinimumHeight(90)
        box.wide(self.progress, "What the installer is doing")
        lay.addWidget(box)

        # -- package manager ---------------------------------------------------------
        title, text = INS.instructions()
        pm = parts.Group(f"Or install it yourself — {title}",
                         "Commands to install OpenFOAM yourself, in a terminal")
        self.commands = QtWidgets.QPlainTextEdit(text)
        self.commands.setReadOnly(True)
        self.commands.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)     # a wrapped command would be cut off
        self.commands.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont))
        lines = max(2, text.count("\n") + 1)
        doc_margin = 2 * self.commands.document().documentMargin()
        self.commands.setFixedHeight(int(lines * self.commands.fontMetrics().lineSpacing() + doc_margin
                                         + 2 * self.commands.frameWidth() + 6))
        self.commands.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        pm.wide(self.commands, "Paste these into a terminal")
        copy = QtWidgets.QPushButton("Copy Commands")
        copy.setToolTip("Copy the commands to paste into a terminal")
        copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(self.commands.toPlainText()))
        guide = QtWidgets.QPushButton("Open Installation Guide")
        guide.setToolTip(INS.GUIDE_URL)
        guide.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(INS.GUIDE_URL)))
        pm.wide(parts.hbox(copy, guide, QtWidgets.QWidget(), stretch=2))
        pm.note("After installing, click Check Again.")
        lay.addWidget(pm)
        lay.addStretch(1)

        # -- buttons -------------------------------------------------------------------
        bottom = QtWidgets.QHBoxLayout()
        self.selftest_btn = QtWidgets.QPushButton("Run Accuracy Check")
        self.selftest_btn.setToolTip("Solve a small laminar duct and compare with the exact answer (a few seconds)")
        self.recheck_btn = QtWidgets.QPushButton("Check Again")
        self.recheck_btn.setToolTip("Look for installations again")
        bottom.addWidget(self.selftest_btn)
        bottom.addWidget(self.recheck_btn)
        bottom.addStretch(1)
        close = QtWidgets.QPushButton("Close")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        lay.addLayout(bottom)

        self.use_btn.clicked.connect(self.use_selected)
        self.browse_btn.clicked.connect(self.browse)
        self.install_btn.clicked.connect(self.install)
        self.recheck_btn.clicked.connect(lambda: self.refresh(rediscover=True))
        self.selftest_btn.clicked.connect(self.selftest)
        QtCore.QTimer.singleShot(0, self._first_refresh)

    def _first_refresh(self):
        self.refresh(rediscover=True)
        self.adjustSize()

    # -- status table --------------------------------------------------------------------
    def _row(self, name, ok, status, detail):
        it = QtWidgets.QTreeWidgetItem([name, status, detail])
        style = QtWidgets.QApplication.style()
        ic = {True: QtWidgets.QStyle.SP_DialogApplyButton, False: QtWidgets.QStyle.SP_MessageBoxCritical,
              None: QtWidgets.QStyle.SP_MessageBoxWarning}[ok]
        it.setIcon(1, style.standardIcon(ic))
        it.setToolTip(2, detail)
        self.table.addTopLevelItem(it)
        self._fit_table()

    def _fit_table(self):
        """Size the table to its rows so the dialog has no empty block under it."""
        n = self.table.topLevelItemCount()
        row = max(self.table.sizeHintForRow(0) if n else 0, self.table.fontMetrics().height() + 8,
                  self.table.iconSize().height() + 6)
        h = self.table.header().sizeHint().height() + max(n, 3) * row + 2 * self.table.frameWidth() + 4
        self.table.setFixedHeight(h)

    def refresh(self, rediscover=False):
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            inst = settings.install(refresh=rediscover)
            if rediscover:
                self.candidates = E.discover()
                same = (lambda c: inst is not None and c.kind == inst.kind
                        and os.path.realpath(c.location or "") == os.path.realpath(inst.location or ""))
                if inst is not None and not any(same(c) for c in self.candidates):
                    self.candidates.insert(0, inst)
                self.found.clear()
                for c in self.candidates:
                    tag = "  (in use)" if same(c) else ("" if c.supported and not c.error else "  (not supported)")
                    self.found.addItem(c.label + tag)
                    if same(c):
                        self.found.setCurrentIndex(self.found.count() - 1)
                if not self.candidates:
                    self.found.addItem("No OpenFOAM installation found")
                self.found.setEnabled(bool(self.candidates))
                self.use_btn.setEnabled(bool(self.candidates))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.table.clear()
        if inst is None:
            foundation = [c for c in getattr(self, "candidates", []) if c.flavour == "openfoam.org"]
            detail = ("Found the OpenFOAM Foundation release (openfoam.org), which uses different solvers. "
                      "Install the OpenCFD release (openfoam.com)." if foundation else
                      "Install it below, or point at an existing installation.")
            self._row("OpenFOAM (openfoam.com, v2306 or newer)", False, "Not found", detail)
            self._row("Parallel runs (MPI)", None, "Unknown", "Needs OpenFOAM first")
            self._row("Accuracy check", None, "Not run", "Needs OpenFOAM first")
        else:
            tested = "" if inst.tested else " — this version is newer or older than the ones tested (v2412–v2512)"
            self._row("OpenFOAM", True, inst.project_version, inst.label + tested)
            no_mpi = ("Studies will run on one core. Install Microsoft MPI for more: " + I.MSMPI_URL
                      if inst.kind == "mingw" else "Studies will run on one core")
            self._row("Parallel runs (MPI)", True if inst.has_mpi() else None,
                      "Available" if inst.has_mpi() else "Not available",
                      f"Up to {os.cpu_count()} cores" if inst.has_mpi() else no_mpi)
            passed = settings.selftest_passed(inst)
            self._row("Accuracy check", True if passed else None, "Passed" if passed else "Not run",
                      "A laminar duct matches the exact solution" if passed else "Click Run Accuracy Check")
        E.find_paraview.cache_clear()
        pv = E.find_paraview()
        self._row("ParaView (optional)", True if pv else None, "Found" if pv else "Not found",
                  pv or "Only needed for Open in ParaView")
        self.selftest_btn.setEnabled(inst is not None)

    # -- actions -------------------------------------------------------------------------
    def use_selected(self):
        i = self.found.currentIndex()
        if i < 0 or i >= len(getattr(self, "candidates", [])):
            return
        inst = self.candidates[i]
        if inst.error or not inst.supported:
            QtWidgets.QMessageBox.warning(self, "Not supported",
                                          inst.error or "Solid Flow needs the OpenCFD release of OpenFOAM "
                                                        "(openfoam.com), version v2306 or newer.")
            return
        settings.save_install(inst)
        self.selftest()

    def browse(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "OpenFOAM folder or conda environment")
        if not path:
            return
        found = E.kind_of_path(path)
        if not found:
            QtWidgets.QMessageBox.warning(self, "Not OpenFOAM", "No OpenFOAM installation was found in that folder "
                                                                "(looked for etc/bashrc or a conda environment).")
            return
        inst = E.load(*found)
        if inst.error or not inst.supported:
            QtWidgets.QMessageBox.warning(self, "Not supported", inst.error or
                                          f"{inst.label} is not supported. Use OpenCFD OpenFOAM v2306 or newer.")
            return
        settings.save_install(inst)
        self.selftest()

    def _start(self, job, done):
        self.progress.setVisible(True)
        self.progress.clear()
        for b in (self.install_btn, self.use_btn, self.browse_btn, self.selftest_btn, self.recheck_btn):
            b.setEnabled(False)
        self.worker = Worker(job)
        self.worker.line.connect(self.progress.appendPlainText)
        self.worker.done.connect(done)
        self.worker.start()

    def _finish(self, ok, msg):
        self.progress.appendPlainText(msg)
        for b in (self.install_btn, self.use_btn, self.browse_btn, self.selftest_btn, self.recheck_btn):
            b.setEnabled(True)
        if not I.supported():
            self.install_btn.setEnabled(False)
        self.refresh(rediscover=True)
        if not ok:
            QtWidgets.QMessageBox.warning(self, "Solid Flow", msg)

    def install(self):
        if QtWidgets.QMessageBox.question(
                self, "Install OpenFOAM",
                f"Download and install {I.version_text()} ({I.size_text()})?\n\n"
                f"It goes into {E.managed_prefix()} and does not need administrator rights.") \
                != QtWidgets.QMessageBox.Yes:
            return
        self._start(_install_job, self._finish)

    def selftest(self):
        inst = settings.install()
        if inst is None:
            return

        def job(emit):
            emit(f"Checking {inst.label}…")
            res = T.run(inst)
            settings.set_selftest(inst, res.ok)
            return res.ok, res.message

        self._start(job, self._finish)


def check_on_activation():
    """Show the setup dialog when something the workbench needs is missing."""
    if not settings.check_at_start():
        return
    ok, _ = quick_status()
    if not ok:
        DependencyDialog().show()
