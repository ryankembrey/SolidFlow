# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Run button with Windows installs, emulated (see winfake.py): the run monitor starts
every tool from the command the installation gives (a .exe path, mpiexec, wsl.exe), the
study solves from a document saved in a folder with spaces, and Cancel ends the solver.

Run with:  GWTF_SHOTS=/tmp/winrun xvfb-run -a -s "-screen 0 1400x950x24" freecad tests/gui_windows_emulated.py
"""
import os
import shutil
import subprocess
import sys
import time
import traceback

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from winfake import BASE, make_windows_build, make_wsl  # noqa: E402

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/winrun")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "winrun.log"), "w")
FAILS = []


def log(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n")
    LOG.flush()


def check(ok, what):
    log("PASS" if ok else "FAIL", what)
    if not ok:
        FAILS.append(what)


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.02)


def solvers_left():
    return subprocess.run(["pgrep", "-f", "simpleFoam$"], capture_output=True, text=True).stdout.split()


def through(name, inst, doc_path):
    from freecad.SolidFlow import settings
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.gui import run
    from freecad.SolidFlow.objects import study as ST

    settings.save_install(inst)
    settings.set_selftest(inst, True)
    doc = FreeCAD.openDocument(doc_path)
    study = ST.studies(doc)[0]
    study.Cores = 2
    started = []
    real = inst.command

    def recording(argv, cwd):
        cmd = real(argv, cwd)
        started.append(cmd)
        return cmd
    inst.command = recording
    run.run_study(study, force=True)
    t0 = time.time()
    while run.running() and time.time() - t0 < 600:
        pump(0.5)
    pump(2)
    for w in QtWidgets.QApplication.topLevelWidgets():
        if w.isVisible() and isinstance(w, QtWidgets.QDialog):
            w.close()
    check(study.State == "Solved", f"{name}: Run solves the study: {study.State}")
    check(E.foam_safe(study.CaseFolder), f"{name}: in a folder OpenFOAM can use: {study.CaseFolder}")
    progs = [os.path.basename(c[0]) for c in started]
    log(name, "started:", progs)
    if inst.kind == "mingw":
        check(progs and all(p.endswith(".exe") for p in progs) and "mpiexec.exe" in progs,
              f"{name}: every tool by its .exe, the solver through mpiexec")
    else:
        check(progs and all(p == "wsl.exe" for p in progs) and any("mpirun" in c for c in started),
              f"{name}: every tool through wsl.exe, the solver with mpirun inside")

    # Cancel part way through the solve
    study.MaxIterations = 5000
    doc.recompute()
    run.run_study(study, force=True)
    t0 = time.time()
    while time.time() - t0 < 300 and not (run._controller and run._controller.parser
                                           and len(run._controller.parser.iterations) > 5):
        pump(0.5)
    run._controller.cancel()
    pump(3)
    check(not run.running() and not solvers_left(), f"{name}: Cancel ends the solvers ({solvers_left()})")
    run.close_monitor()
    inst.command = real
    FreeCAD.closeDocument(doc.Name)


def main():
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.gui.example import make_example

    shutil.rmtree(BASE, ignore_errors=True)
    os.makedirs(BASE)
    real = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    version = real.project_version if real.project_version.startswith("v") else f"v{real.api}"
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    pump(1)
    folder = os.path.join(BASE, "Ryan Smith", "My Documents")
    os.makedirs(folder)
    study = make_example()
    pump(1)
    FreeCADGui.Control.closeDialog()
    study.Mesh.Level = 1
    study.MaxIterations = 120
    study.Document.recompute()
    doc_path = os.path.join(folder, "Tee Junction.FCStd")
    study.Document.saveAs(doc_path)
    FreeCAD.closeDocument(study.Document.Name)

    root, mpi = make_windows_build(real, version)
    os.environ["MSMPI_BIN"] = mpi
    through("Windows build", E.load("mingw", root), doc_path)
    system_root, bashrc = make_wsl(real)
    os.environ["SystemRoot"] = system_root
    through("WSL", E.load("wsl", f"FakeUbuntu:{bashrc}"), doc_path)


def go():
    try:
        main()
    except Exception:  # noqa: BLE001
        log(traceback.format_exc())
        FAILS.append("exception")
    log("FAILS:", FAILS)
    LOG.close()
    os._exit(0)


QtCore.QTimer.singleShot(1500, go)
