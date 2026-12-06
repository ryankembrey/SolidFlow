# SPDX-License-Identifier: LGPL-2.1-or-later
"""End-to-end GUI scenario for external flow: a half bluff body (symmetry plane), run,
result plots, screenshots.

Run under a display (or xvfb-run) with:
    freecad tests/gui_external.py
Environment: GWTF_FOAM (OpenFOAM location), GWTF_SHOTS (screenshot folder), GWTF_LEVEL (mesh level).
"""
import os
import time
import traceback

import FreeCAD
import FreeCADGui
import Part
from PySide import QtCore, QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/shots_ext")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "scenario.log"), "w")


def log(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n")
    LOG.flush()


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.02)


def shot_window(name):
    pump(0.5)
    FreeCADGui.getMainWindow().grab().save(os.path.join(SHOTS, name + "_window.png"))


def shot_view(name, w=1400, h=900):
    pump(0.3)
    FreeCADGui.ActiveDocument.ActiveView.saveImage(os.path.join(SHOTS, name + "_view.png"), w, h, "#ffffff")


def shot_widget(widget, name):
    pump(0.5)
    widget.grab().save(os.path.join(SHOTS, name + ".png"))


def shot_panel(title, name):
    pump(0.8)
    for w in QtWidgets.QApplication.allWidgets():
        if w.windowTitle() == title and w.isVisible() and w.parentWidget() is not None:
            box = w.parentWidget()
            while box.parentWidget() is not None and box.metaObject().className() != "Gui::TaskView::TaskBox":
                box = box.parentWidget()
            target = box if box.metaObject().className() == "Gui::TaskView::TaskBox" else w
            target.grab().save(os.path.join(SHOTS, name + ".png"))
            return
    log("panel not found", title)


def half_body():
    """Half of a 100 x 40 x 30 mm bluff body with a rounded nose, cut on y = 0."""
    box = Part.makeBox(100, 40, 30, FreeCAD.Vector(0, -20, 0))
    nose = [e for e in box.Edges if abs(e.BoundBox.XMax) < 1e-6 and e.BoundBox.XLength < 1e-6]
    body = box.makeFillet(10, nose)
    return body.common(Part.makeBox(200, 50, 100, FreeCAD.Vector(-50, 0, -20)))


def wait_for_run(limit=1800):
    from freecad.SolidFlow.gui import run

    t0 = time.time()
    done = {"ok": None}
    if run._controller:
        run._controller.finished.connect(lambda ok, msg: done.update(ok=ok, msg=msg))
    while run.running() and time.time() - t0 < limit:
        pump(0.5)
    pump(2)
    return round(time.time() - t0, 1), done



def middle_cut(study):
    """A cut plot through the middle of the fluid (a run starts with a wall surface plot)."""
    from freecad.SolidFlow.gui import run as _run
    from freecad.SolidFlow.objects import results as _RS

    cp = _RS.make_cut_plot(study, *_run._middle_plane(study))
    cp.Proxy.refresh(cp)
    return cp

def main():
    from freecad.SolidFlow import settings
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.gui import run
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.objects import study as ST

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    pump(1)
    doc = FreeCAD.newDocument("BluffBody")
    part = doc.addObject("Part::Feature", "Body")
    part.Shape = half_body()
    part.Label = "Half Body"
    doc.recompute()
    view = FreeCADGui.ActiveDocument.ActiveView

    from freecad.SolidFlow.gui.wizard import NewStudyWizard

    wiz = NewStudyWizard(doc)
    wiz.show()
    pump(0.5)
    wiz.next()
    wiz.ana.kind.set_value("External")
    wiz.ana._physics()
    wiz.ana.speed.setValue(20.0)                                # m/s
    pump(0.3)
    shot_widget(wiz, "01_wizard_analysis")
    wiz.next()
    shot_widget(wiz, "02_wizard_fluid")
    wiz.next()
    shot_widget(wiz, "03_wizard_summary")
    study = wiz.create()
    wiz.close()
    log("study", study.Label, study.AnalysisType, "fluid", study.Fluid.Label,
        "goals", [(g.Label, g.Quantity) for g in ST.goals(study)])

    dom = study.Domain
    dom.YMin = "Symmetry"
    study.Mesh.Level = int(os.environ.get("GWTF_LEVEL", "2"))
    doc.recompute()
    log("domain", dom.Min, dom.Max, "frontal", dom.FrontalArea.UserString, "status", repr(dom.Status))
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_window("04_domain_tree")
    FreeCADGui.ActiveDocument.setEdit(dom.Name)
    shot_panel("Domain", "05_domain_panel")
    FreeCADGui.Control.closeDialog()
    FreeCADGui.ActiveDocument.resetEdit()

    run.run_study(study)
    secs, done = wait_for_run()
    log("run seconds", secs, "state", study.State, "cells", study.LastCellCount, "iterations",
        study.LastIterations, done)
    for g in ST.goals(study):
        log("goal", g.Label, g.Value, g.Unit, g.Converged, g.Fluctuation)
    shot_window("06_after_run")
    run.close_monitor()

    dom.ViewObject.Visibility = False
    view.viewFront()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    for o in RS.results_of(study):
        o.ViewObject.Visibility = False
    cut = middle_cut(study)
    shot_view("07_cut_pressure")
    cut.Quantity = "Velocity"
    cut.Vectors = True
    doc.recompute()
    shot_view("08_cut_velocity")
    cut.ViewObject.Visibility = False

    sp = RS.make_surface_plot(study)
    log("surface plot", sp.Proxy.refresh(sp), sp.Status)
    part.ViewObject.Visibility = False
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("09_surface_pressure")

    tr = RS.make_trajectories(study, [])
    tr.Count = 100
    log("trajectories", tr.Proxy.refresh(tr), tr.Status)
    sp.Transparency = 0.0
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("10_trajectories")

    from freecad.SolidFlow.gui.dialogs.goaltable import _dialogs, show_goal_table

    show_goal_table(study)
    pump(0.5)
    shot_widget(_dialogs[study.Name], "11_goal_table")
    doc.saveAs(os.path.join(SHOTS, "bluff.FCStd"))
    log("saved")


def go():
    try:
        main()
    except Exception:
        log(traceback.format_exc())
    LOG.close()
    os._exit(0)


QtCore.QTimer.singleShot(1500, go)
