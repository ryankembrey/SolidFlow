# SPDX-License-Identifier: LGPL-2.1-or-later
"""Windows installs, emulated on Linux with the real OpenFOAM behind them.

A folder laid out like OpenCFD's Windows build (msys64/home/ofuser/OpenFOAM/OpenFOAM-vNNNN,
with tool.exe in its platforms/win64MingwDPInt32Opt/bin, and Microsoft MPI's mpiexec.exe)
and a stand-in wsl.exe are made, each passing its commands on to the real OpenFOAM. Then
the accuracy check (serial and parallel), a whole study (meshing, solving, goals) saved in
a folder with spaces, sampling a cut plane, and Cancel run through each, exactly as they
would on Windows: every tool is started from the command the installation gives (a .exe
path, "mpiexec -n", or wsl.exe ... bash -c ...), so a place that started a tool any other
way fails here.

Run with:  freecadcmd tests/windows_emulated.py        (GWTF_FOAM: the real OpenFOAM)
"""
import os
import shutil
import subprocess
import sys
import time
import traceback

sys.stdout.reconfigure(encoding="utf-8")
FAILS = []
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from winfake import BASE, make_windows_build, make_wsl  # noqa: E402


def check(ok, what):
    print("PASS" if ok else "FAIL", what, flush=True)
    if not ok:
        FAILS.append(what)


def exercise(name, inst, doc_path):
    from freecad.SolidFlow import api
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.foam import selftest as T
    from freecad.SolidFlow.results import sample as Smp

    print(f"--- {name}: {inst.label}", flush=True)
    check(not inst.error and inst.supported and not inst.missing_tools(),
          f"{name}: found, supported, every tool there ({inst.error or inst.missing_tools()})")
    check(inst.has_mpi(), f"{name}: parallel runs")
    res = T.run(inst)
    check(res.ok and res.parallel_ok, f"{name}: accuracy check, serial and parallel: {res.message}")

    # a whole study, from a folder with spaces in its path
    import FreeCAD

    doc = FreeCAD.openDocument(doc_path)
    from freecad.SolidFlow.objects import study as ST

    study = ST.studies(doc)[0]
    study.Cores = 2
    t0 = time.time()
    r = api.run(study, inst=inst)
    case = study.CaseFolder
    check(E.foam_safe(case) and " " not in case, f"{name}: the case went where OpenFOAM can work: {case}")
    goals = [(g.name, round(g.value, 3) if g.value is not None else None) for g in r.goals]
    check(r.ok and goals and goals[0][1], f"{name}: the study runs on 2 cores in {time.time() - t0:.0f} s: "
                                          f"{r.message or ''} {goals}")
    try:
        vtk = Smp.cut_plane(inst, case, "gwtf_win_cut", (0.0, 0.0, 0.0), (0, 0, 1))
        check(os.path.isfile(vtk), f"{name}: a cut plane is sampled")
    except Exception as exc:  # noqa: BLE001
        check(False, f"{name}: a cut plane is sampled ({exc})")
    FreeCAD.closeDocument(doc.Name)

    # Cancel: the tool goes, wherever it runs
    cmd = inst.command(["simpleFoam"], case)
    proc = subprocess.Popen(cmd, cwd=case, env=inst.process_env(case), stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, **E.popen_options())
    time.sleep(3)
    inst.stop(proc.pid, case)
    try:
        proc.wait(15)
        gone = True
    except subprocess.TimeoutExpired:
        gone = False
    left = subprocess.run(["pgrep", "-f", "simpleFoam$"], capture_output=True, text=True).stdout.split()
    check(gone and not left, f"{name}: Cancel ends the solver ({left})")
    return goals


def main():
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.gui.example import make_example

    shutil.rmtree(BASE, ignore_errors=True)
    os.makedirs(BASE)
    real = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    check(not real.error, f"the real OpenFOAM: {real.label}")
    version = real.project_version if real.project_version.startswith("v") else f"v{real.api}"

    folder = os.path.join(BASE, "Ryan Smith", "My Documents")
    os.makedirs(folder)
    study = make_example(show=False)
    study.Mesh.Level = 1
    study.MaxIterations = 150
    study.Document.recompute()
    doc_path = os.path.join(folder, "Tee Junction.FCStd")
    study.Document.saveAs(doc_path)

    import FreeCAD

    FreeCAD.closeDocument(study.Document.Name)

    root, mpi = make_windows_build(real, version)
    os.environ["MSMPI_BIN"] = mpi
    check(E.kind_of_path(root) == ("mingw", root), "the Windows build is recognised by its folder")
    mingw = E.load("mingw", root)
    exe = mingw.command(["mpirun", "-np", "2", "simpleFoam", "-parallel"], BASE)
    check(exe[:3] == [os.path.join(mpi, "mpiexec.exe"), "-n", "2"] and exe[3].endswith("simpleFoam.exe"),
          f"parallel runs go through mpiexec: {exe[:4]}")
    a = exercise("Windows build", mingw, doc_path)

    system_root, bashrc = make_wsl(real)
    os.environ["SystemRoot"] = system_root
    check(E.wsl_exe() == os.path.join(system_root, "System32", "wsl.exe"), "wsl.exe is found in System32")
    from unittest import mock

    with mock.patch.object(E, "WINDOWS", True), mock.patch.object(E, "popen_options", lambda: {}):
        check(E.wsl_distros() == ["FakeUbuntu"], f"WSL distributions are listed: {E.wsl_distros()}")
    wsl = E.load(*E.kind_of_path(f"wsl:FakeUbuntu:{bashrc}"))
    b = exercise("WSL", wsl, doc_path)
    if a and b:
        # the same case: only where the goals were judged settled (a moment apart) differs
        check(abs(a[0][1] - b[0][1]) <= 0.01 * abs(a[0][1]), f"both give the same answer: {a[0]} / {b[0]}")


try:
    main()
except Exception:  # noqa: BLE001
    traceback.print_exc()
    FAILS.append("exception")
print("FAILS:", FAILS, flush=True)
sys.stdout.flush()       # os._exit drops what print has not written yet
os._exit(1 if FAILS else 0)
