# SPDX-License-Identifier: LGPL-2.1-or-later
"""0.10 physics in the GUI: turbulence models, transient runs, time-varying inlets, Result
Time, concentration, porous media and rotating regions, torque goals.

Run with:  GWTF_SHOTS=/tmp/phys xvfb-run -a -s "-screen 0 1400x950x24" freecad tests/gui_physics.py
"""
import gc
import os
import time
import traceback

import FreeCAD
import FreeCADGui
import Part
from PySide import QtCore, QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/phys")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "physics.log"), "w", encoding="utf-8")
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


def shot(name):
    pump(0.5)
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, name))


def panel(cls):
    return next((o for o in gc.get_objects() if isinstance(o, cls) and not o._closing), None)


def close():
    if FreeCADGui.Control.activeDialog():
        FreeCADGui.Control.closeDialog()
    pump(0.3)


def main():
    from freecad.SolidFlow import settings
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.foam import turbulence as TURB
    from freecad.SolidFlow.gui import run
    from freecad.SolidFlow.gui.example import make_example
    from freecad.SolidFlow.gui.panels.condition import ConditionPanel
    from freecad.SolidFlow.gui.panels.regions import PorousPanel, RotatingPanel
    from freecad.SolidFlow.gui.panels.resulttime import ResultTimePanel
    from freecad.SolidFlow.gui.panels.study import StudyPanel
    from freecad.SolidFlow.objects import build as B
    from freecad.SolidFlow.objects import regions as R
    from freecad.SolidFlow.objects import study as ST

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    FreeCADGui.getMainWindow().resize(1400, 950)
    pump(1)
    study = make_example()
    pump(1)
    close()
    doc = study.Document

    # -- study panel: model, time, concentration --------------------------------------------
    FreeCADGui.ActiveDocument.setEdit(study.Name)
    pump(0.8)
    sp = panel(StudyPanel)
    check(sp is not None and sp.model.currentText() == "k-ω SST", "the study panel shows the turbulence model")
    les = sp.model.findText("LES (WALE)")
    check(les >= 0 and not sp.model.model().item(les).isEnabled(), "LES is offered only for transient runs")
    check(not sp.time_rows[0].label.isVisible(), "a steady study hides the time rows")
    sp.time_mode.buttons["Transient"].setChecked(True)
    pump(0.2)
    check(sp.time_rows[0].label.isVisible() and sp.model.model().item(les).isEnabled(),
          "Transient shows the time rows and offers LES")
    sp.end.setValue(0.05)
    sp.courant.setValue(2.0)
    sp.saves.setValue(5)
    sp.model.setCurrentText("k-ε realizable")
    sp.conc.setChecked(True)
    sp.conc_name.setText("Dye")
    sp.diffusivity.setText("1e-9")
    shot("study_panel.png")
    sp.accept()
    pump(0.5)
    check(study.TimeMode == "Transient" and study.EndTime == 0.05 and study.TurbulenceModel == "k-ε realizable"
          and study.TrackConcentration and study.ConcentrationName == "Dye", "the study panel saves its settings")
    check(ST.turbulence_of(study) == "realizableKE", f"the study uses realizableKE: {ST.turbulence_of(study)}")

    # -- inlet: change in time and concentration ------------------------------------------------
    inlet = next(c for c in ST.conditions(study) if c.ConditionType == S.INLET_VELOCITY)
    FreeCADGui.ActiveDocument.setEdit(inlet.Name)
    pump(0.8)
    cp = panel(ConditionPanel)
    check(cp.time_box.isVisible() and cp.conc_box.isVisible(), "an inlet of a transient study with dye shows both")
    cp.vary.setCurrentText(S.PROFILE_TABLE)
    pump(0.2)
    cp.table.set_points([(0.0, 0.2), (0.02, 1.0), (0.05, 1.0)])
    cp.concentration.setValue(100.0)
    shot("inlet_panel.png")
    cp.accept()
    pump(0.5)
    check(inlet.TimeVariation == S.PROFILE_TABLE and list(inlet.TableTimes) == [0.0, 0.02, 0.05]
          and inlet.Concentration == 100.0, "the inlet saves its table and concentration")

    # -- porous medium and rotating region -----------------------------------------------------
    plug = doc.addObject("Part::Cylinder", "PlugBody")
    plug.Radius, plug.Height = 12, 20
    plug.Placement = FreeCAD.Placement(FreeCAD.Vector(100, 0, 0), FreeCAD.Rotation(FreeCAD.Vector(0, 1, 0), 90))
    doc.recompute()
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(plug)
    FreeCADGui.runCommand("SF_Porous")
    pump(0.8)
    pp = panel(PorousPanel)
    check(pp is not None and pp.body.items and pp.body.items[0][0][0] == plug.Name,
          "Porous Medium takes the selected body")
    pp.d.setText("5e8")
    pp.f.setText("200")
    shot("porous_panel.png")
    pp.accept()
    pump(0.5)
    porous = R.porous_media(study)
    check(len(porous) == 1 and porous[0].ViscousResistance == 5e8, "the porous medium is in the study")
    check(len(ST.conditions(study)) == 3, "conditions() still lists only boundary conditions")

    FreeCADGui.Selection.clearSelection()
    FreeCADGui.runCommand("SF_Rotating")
    pump(0.8)
    rp = panel(RotatingPanel)
    check(rp is not None, "Rotating Region opens")
    if rp is not None:
        try:
            rp.apply()
            check(False, "a rotating region without an axis is refused")
        except ValueError as exc:
            check("axis" in str(exc), f"a rotating region without an axis is refused: {exc}")
        shot("rotating_panel.png")
        rp.reject()
        pump(0.5)
    check(not R.rotating_regions(study), "cancelling a new rotating region removes it")

    # -- the case these make ---------------------------------------------------------------------
    prepared = B.prepare(study)
    spec = prepared.spec
    check(spec.transient is not None and spec.transient.end_time == 0.05 and spec.solver == "pimpleFoam",
          "the case is transient (pimpleFoam)")
    check(spec.scalar is not None and spec.scalar.name == "Dye", "the case tracks Dye")
    check(len(spec.porous) == 1 and spec.porous[0].darcy == 5e8 and prepared.zones,
          "the case has the porous zone and its body")
    b = next(b for b in spec.boundaries if b.bc_type == S.INLET_VELOCITY)
    check(b.profile.kind == S.PROFILE_TABLE and abs(b.profile.factor(0.01) - 0.6) < 1e-9 and b.concentration == 100,
          "the inlet's table and concentration reach the case")
    check(TURB.model_of(spec.turbulence).key == "realizableKE", "the case uses realizable k-ε")

    # -- run it, then step through time ---------------------------------------------------------------
    study.Mesh.Level = 1
    doc.recompute()
    run.run_study(study, force=True)
    t0 = time.time()
    while run.running() and time.time() - t0 < 900:
        pump(0.5)
    pump(2)
    for w in QtWidgets.QApplication.topLevelWidgets():
        if w.isVisible() and isinstance(w, QtWidgets.QDialog):
            w.close()
    run.close_monitor()
    log("state", study.State, study.LastIterations)
    check(study.State == "Solved", f"the transient study runs: {study.State}")
    times = ST.update_result_times(study)
    check(len(times) >= 5, f"every save is offered as a result time: {times}")
    check(os.path.exists(os.path.join(study.CaseFolder, times[-1], "C")), "the dye is saved with the results")
    goals = ST.goals(study)
    check(goals and all(g.HasValue for g in goals), "goals have values after a transient run")
    FreeCADGui.runCommand("SF_ResultTime")
    pump(1)
    tp = panel(ResultTimePanel)
    check(tp is not None and tp.slider.maximum() == len(times) - 1, "Result Time opens on the saved moments")
    if tp is not None:
        tp._go(0)
        pump(3)
        check(study.ResultTime == times[0], f"the slider shows the first moment: {study.ResultTime}")
        from freecad.SolidFlow.results import sample as Smp

        check(Smp.shown_time(study.CaseFolder) == times[0], "results are sampled at that moment")
        shot("result_time.png")
        tp._go(len(times) - 1)
        pump(3)
        check(study.ResultTime == ST.LATEST, "Latest shows the end of the run")
        close()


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
