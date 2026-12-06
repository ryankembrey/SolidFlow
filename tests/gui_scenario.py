# SPDX-License-Identifier: LGPL-2.1-or-later
"""End-to-end GUI scenario: build a tee-junction study, run it, make result plots, take screenshots.

Run under a display (or xvfb-run) with:
    freecad tests/gui_scenario.py
Environment: GWTF_FOAM (OpenFOAM location), GWTF_SHOTS (screenshot folder), GWTF_LEVEL (mesh level).
"""
import os
import time
import traceback

import FreeCAD
import FreeCADGui
import Part
from PySide import QtCore, QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/shots")
LOG = open(os.path.join(SHOTS, "scenario.log"), "w")
os.makedirs(SHOTS, exist_ok=True)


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
    mw = FreeCADGui.getMainWindow()
    mw.grab().save(os.path.join(SHOTS, name + "_window.png"))


def shot_view(name, w=1400, h=900):
    pump(0.3)
    FreeCADGui.ActiveDocument.ActiveView.saveImage(os.path.join(SHOTS, name + "_view.png"), w, h, "#ffffff")


def shot_widget(widget, name):
    pump(0.5)
    widget.grab().save(os.path.join(SHOTS, name + ".png"))


def wait_for_run(limit=1500):
    from freecad.SolidFlow.gui import run

    t0 = time.time()
    done = {"ok": None}
    if run._controller:
        run._controller.finished.connect(lambda ok, msg: done.update(ok=ok, msg=msg))
    while run.running() and time.time() - t0 < limit:
        pump(0.5)
    pump(2)
    return round(time.time() - t0, 1), done


def shot_panel(title, name):
    """The open task panel (found by its title), so the picture does not depend on dock layout."""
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


def tee():
    """A tee: main pipe along X (D 20 mm), branch along +Y (D 14 mm)."""
    R, r, Rb, rb, L, Lb = 12.0, 10.0, 9.0, 7.0, 160.0, 60.0
    V = FreeCAD.Vector
    outer = Part.makeCylinder(R, L, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeCylinder(Rb, Lb, V(L / 2, 0, 0), V(0, 1, 0)))
    inner = Part.makeCylinder(r, L, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeCylinder(rb, Lb + 1, V(L / 2, 0, 0), V(0, 1, 0)))
    return outer.cut(inner).removeSplitter()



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
    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.gui import run
    from freecad.SolidFlow.objects import study as ST

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)

    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    pump(1)
    doc = FreeCAD.newDocument("TeeJunction")
    part = doc.addObject("Part::Feature", "Tee")
    part.Shape = tee()
    part.Label = "Tee Fitting"
    doc.recompute()
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_window("01_workbench")

    # wizard pages
    from freecad.SolidFlow.gui.wizard import NewStudyWizard

    wiz = NewStudyWizard(doc)
    wiz.show()
    for k in range(4):
        shot_widget(wiz, f"02_wizard_page{k + 1}")
        if k < 3:
            wiz.next()
    study = wiz.create()
    wiz.close()
    log("study", study.Label)

    # lids on the three annular end faces
    ends = [(i, f) for i, f in enumerate(part.Shape.Faces) if f.Surface.__class__.__name__ == "Plane"]
    def find(pred):
        return [f"Face{i + 1}" for i, f in ends if pred(f.CenterOfMass)][0]
    inlet = ST.make_lid(study, [(part, (find(lambda c: c.x < 1),))], "Lid: Inlet")
    out_main = ST.make_lid(study, [(part, (find(lambda c: c.x > 159),))], "Lid: Outlet Main")
    out_branch = ST.make_lid(study, [(part, (find(lambda c: c.y > 59),))], "Lid: Outlet Branch")
    doc.recompute()
    study.FluidVolume.recompute()
    log("leak", study.FluidVolume.Sealed, study.FluidVolume.Status)

    # lid panel screenshot
    FreeCADGui.ActiveDocument.setEdit(inlet.Name)
    shot_window("03_lid_panel")
    FreeCADGui.Control.closeDialog()
    FreeCADGui.ActiveDocument.resetEdit()

    # leak check panel
    FreeCADGui.ActiveDocument.setEdit(study.FluidVolume.Name)
    pump(0.5)
    shot_window("04_leakcheck_panel")
    FreeCADGui.Control.closeDialog()
    FreeCADGui.ActiveDocument.resetEdit()
    study.FluidVolume.ViewObject.Visibility = False

    bc_in = ST.make_condition(study, S.INLET_VELOCITY, [(inlet, ("",))])
    bc_in.Velocity = FreeCAD.Units.Quantity("1.5 m/s")
    bc_in.Label = bc_in.Proxy.summary(bc_in)
    for lid in (out_main, out_branch):
        bc = ST.make_condition(study, S.OUTLET_PRESSURE, [(lid, ("",))])
        bc.Label = bc.Proxy.summary(bc)
    g1 = ST.make_goal(study, S.GOAL_PRESSURE_DROP, "Pressure Drop (inlet to main outlet)")
    g1.References = [(inlet, ("",))]
    g1.ReferencesB = [(out_main, ("",))]
    g2 = ST.make_goal(study, S.GOAL_FLOW_RATE, "Flow through branch")
    g2.Quantity = S.Q_VOLUME_FLOW
    g2.References = [(out_branch, ("",))]
    study.Mesh.Level = int(os.environ.get("GWTF_LEVEL", "2"))
    doc.recompute()
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_window("05_setup_tree")
    shot_view("05_setup_conditions")

    # condition, goal, mesh panels
    for obj, name in ((bc_in, "06_condition_panel"), (g1, "07_goal_panel"), (study.Mesh, "08_mesh_panel")):
        FreeCADGui.ActiveDocument.setEdit(obj.Name)
        pump(0.5)
        shot_window(name)
        FreeCADGui.Control.closeDialog()
        FreeCADGui.ActiveDocument.resetEdit()

    # preview mesh: shows the mesh on a cut through the middle
    run.run_study(study, mesh_only=True)
    secs, done = wait_for_run(600)
    log("preview mesh seconds", secs, "state", study.State, "cells", study.LastCellCount, done)
    from freecad.SolidFlow.objects import results as RS

    mesh_cut = next((o for o in RS.results_of(study) if o.Label == "Mesh Cut"), None)
    log("mesh cut", mesh_cut is not None and mesh_cut.Status)
    view.viewTop()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("08b_mesh_cut")
    view.viewAxonometric()
    shot_window("08c_after_preview_mesh")
    run.close_monitor()

    # run
    t0 = time.time()
    run.run_study(study)
    done = {"ok": None}
    if run._controller:
        run._controller.finished.connect(lambda ok, msg: done.update(ok=ok, msg=msg))
    last_shot = 0
    while run.running() and time.time() - t0 < 1500:
        pump(0.5)
        if time.time() - t0 > 25 and not last_shot:
            shot_window("09_monitor_running")
            last_shot = 1
    pump(3)
    log("run seconds", round(time.time() - t0, 1), "state", study.State, "cells", study.LastCellCount,
        "iterations", study.LastIterations, done)
    for g in ST.goals(study):
        log("goal", g.Label, g.Value, g.Unit, g.Converged)
    shot_window("10_after_run")

    # results
    from freecad.SolidFlow.objects import results as RS

    walls = [o for o in RS.results_of(study) if o.Label == "Surface Plot — Walls"]
    log("after the run, the plots:", [o.Label for o in RS.results_of(study)])
    log("PASS" if len(walls) == 1 and walls[0].Surfaces == "All walls" else "FAIL",
        "a run starts with pressure on all walls")
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("10b_walls_pressure")
    for w in walls:
        w.ViewObject.Visibility = False
    cp = middle_cut(study)
    view.viewTop()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    part.ViewObject.Transparency = 75
    shot_view("11_cutplot_pressure")
    cp.Quantity = "Velocity"
    cp.Vectors = True
    doc.recompute()
    shot_view("12_cutplot_velocity_vectors")
    cp.ViewObject.Visibility = False
    sp = RS.make_surface_plot(study)
    ok = sp.Proxy.refresh(sp)
    log("surface plot", ok, sp.Status)
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    part.ViewObject.Visibility = False
    shot_view("13_surface_pressure")
    sp.ViewObject.Visibility = False
    tr = RS.make_trajectories(study, [inlet])
    tr.Count = 80
    ok = tr.Proxy.refresh(tr)
    log("trajectories", ok, tr.Status)
    part.ViewObject.Visibility = True
    part.ViewObject.Transparency = 80
    shot_view("14_trajectories")
    FreeCADGui.ActiveDocument.setEdit(cp.Name)
    cp.ViewObject.Visibility = True
    pump(1)
    shot_window("15_cutplot_panel")
    FreeCADGui.Control.closeDialog()
    FreeCADGui.ActiveDocument.resetEdit()
    from freecad.SolidFlow.gui.dialogs.goaltable import show_goal_table, _dialogs

    show_goal_table(study)
    pump(0.5)
    shot_widget(_dialogs[study.Name], "16_goal_table")
    from freecad.SolidFlow.gui.dialogs.deps import DependencyDialog

    dd = DependencyDialog()
    dd.show()
    pump(2)
    shot_widget(dd, "17_dependencies")
    dd.close()
    _dialogs[study.Name].close()
    phase2(doc, study, part, inlet, view)
    phase4(doc, study, view)
    path = os.path.join(SHOTS, "tee.FCStd")
    doc.saveAs(path)
    log("saved", path)


def phase2(doc, study, part, inlet, view):
    """Isosurface, probes, XY plot, mesh lines on a cut plot, and the mesh check."""
    from freecad.SolidFlow.gui import meshcheck
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.gui.panels.isosurface import ranges_si
    from freecad.SolidFlow.objects import study as ST

    from freecad.SolidFlow.gui import run

    run.close_monitor()
    for o in RS.results_of(study):
        o.ViewObject.Visibility = False
    part.ViewObject.Visibility = True
    part.ViewObject.Transparency = 80

    r = ranges_si(study)
    log("ranges", {k: tuple(round(x, 4) for x in v) for k, v in r.items()})
    iso = RS.make_isosurface(study, "Velocity", 0.9 * r["Velocity"][1])
    iso.Quantity = "Pressure"
    log("isosurface", iso.Proxy.refresh(iso), iso.Status)
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("18_isosurface")
    FreeCADGui.ActiveDocument.setEdit(iso.Name)
    pump(1)
    shot_panel("Isosurface", "19_isosurface_panel")
    FreeCADGui.Control.closeDialog()
    FreeCADGui.ActiveDocument.resetEdit()
    iso.ViewObject.Visibility = False

    cut = next(o for o in RS.results_of(study) if o.Label == "Mesh Cut")
    cut.ViewObject.Visibility = True
    cut.Quantity = "Velocity"
    doc.recompute()
    V = FreeCAD.Vector
    pr = RS.make_probes(study, [V(40, 0, 0), V(80, 0, 0), V(80, 30, 0), V(150, 5, 0), V(5, 30, 0)])
    pr.Quantity = "Velocity"
    log("probes", pr.Proxy.refresh(pr), pr.Status, [row[4] and round(row[4]["Velocity"], 3)
                                                    for row in RS.Probes.table(pr)])
    view.viewTop()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("20_probes")
    FreeCADGui.ActiveDocument.setEdit(pr.Name)
    pump(1)
    shot_panel("Point Probes", "21_probes_panel")
    FreeCADGui.Control.closeDialog()
    FreeCADGui.ActiveDocument.resetEdit()

    xy = RS.make_xy_plot(study, V(0, 0, 0), V(160, 0, 0))
    log("xy plot", xy.Proxy.refresh(xy), xy.Status, len(RS.XYPlot.series(xy)[0]))
    FreeCADGui.ActiveDocument.setEdit(xy.Name)
    pump(1)
    shot_panel("XY Plot", "22_xyplot_panel")
    FreeCADGui.Control.closeDialog()
    FreeCADGui.ActiveDocument.resetEdit()
    pr.ViewObject.Visibility = False

    # mesh check: level 2 -> 3, then adopt the finer results
    before = [g.Value for g in ST.goals(study)]
    meshcheck.start(study, ask=False)
    secs, done = wait_for_run(1500)
    log("mesh check seconds", secs, done, study.MeshCheck)
    dlg = meshcheck._dialogs.get(study.Name)
    if dlg:
        shot_widget(dlg, "23_mesh_check")
        dlg.use_finer()
        pump(1)
        log("adopted level", study.Mesh.Level, "state", study.State, "cells", study.LastCellCount,
            "goals before", [round(v, 6) for v in before], "after", [round(g.Value, 6) for g in ST.goals(study)])
        shot_widget(dlg, "24_mesh_check_adopted")
        dlg.close()
    view.viewTop()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    cut.ViewObject.Visibility = True
    shot_view("25_mesh_cut_level3")


def phase4(doc, study, view):
    """Clone, compare, continue, parameter study and report."""
    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.gui import batch, run
    from freecad.SolidFlow.gui.dialogs import compare
    from freecad.SolidFlow.gui.report import export_report
    from freecad.SolidFlow.objects import study as ST
    from freecad.SolidFlow.objects.clone import clone_study
    from freecad.SolidFlow.objects.sweep import make_sweep

    study.Mesh.Level = 2
    copy = clone_study(study, "Faster inlet")
    bc = next(c for c in ST.conditions(copy) if c.ConditionType == S.INLET_VELOCITY)
    bc.Velocity = FreeCAD.Units.Quantity("2 m/s")
    doc.recompute()
    log("clone", copy.Label, [g.Label for g in ST.goals(copy)], "lids", len(ST.lids(copy)))

    dlg = compare.show_compare(doc)
    pump(0.5)
    dlg.run_stale()                          # runs both (the original's mesh level changed too)
    t0 = time.time()
    while batch.running() and time.time() - t0 < 1500:
        pump(0.5)
    pump(1)
    dlg.fill()
    log("compare", [(s.Label, s.State) for s in dlg.studies], [(r[1], r[3]) for r in dlg.rows])
    shot_widget(dlg, "26_compare")
    dlg.close()

    run.continue_study(copy, 60)
    secs, done = wait_for_run(600)
    log("continue", secs, done, "iterations", copy.LastIterations, copy.State)

    sw = make_sweep(copy)
    FreeCADGui.ActiveDocument.setEdit(sw.Name)
    pump(1)
    panel = next(w for w in QtWidgets.QApplication.allWidgets() if w.windowTitle() == "Parameter Study")
    del panel
    from freecad.SolidFlow.gui.panels import sweep as SP

    dlgs = [o for o in __import__("gc").get_objects() if isinstance(o, SP.SweepPanel)]
    sp = dlgs[-1]
    i = sp.param.findText(next(sp.param.itemText(k) for k in range(sp.param.count())
                               if "velocity" in sp.param.itemText(k)))
    sp.param.setCurrentIndex(i)
    sp.values.setText("1, 2.5")
    sp.run()
    t0 = time.time()
    while batch.running() and time.time() - t0 < 1500:
        pump(0.5)
    pump(1)
    log("sweep", sw.Status, sw.Data[:300])
    shot_panel("Parameter Study", "27_sweep_panel")
    FreeCADGui.Control.closeDialog()
    FreeCADGui.ActiveDocument.resetEdit()
    log("velocity restored", bc.Velocity.UserString)

    path = export_report(copy, os.path.join(SHOTS, "report.pdf"))
    log("report", path, os.path.getsize(path) if path else None)


def go():
    try:
        main()
    except Exception:
        log(traceback.format_exc())
    LOG.close()
    os._exit(0)


QtCore.QTimer.singleShot(1500, go)
