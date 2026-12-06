# SPDX-License-Identifier: LGPL-2.1-or-later
"""End-to-end GUI scenario for heat transfer: air blown through a duct over a heated chip
(forced convection), then a sealed enclosure with a warm wall (natural convection).

Run under a display (or xvfb-run) with:
    freecad tests/gui_heat.py
Environment: GWTF_FOAM (OpenFOAM location), GWTF_SHOTS (screenshot folder), GWTF_LEVEL (mesh level).
"""
import os
import time
import traceback

import FreeCAD
import FreeCADGui
import Part
from PySide import QtCore, QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/shots_heat")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "scenario.log"), "w")
V = FreeCAD.Vector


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


def edit_shot(obj, title, name):
    FreeCADGui.ActiveDocument.setEdit(obj.Name)
    shot_panel(title, name)
    FreeCADGui.Control.closeDialog()
    FreeCADGui.ActiveDocument.resetEdit()
    pump(0.3)


def duct():
    """A 160 x 40 x 20 mm duct (2 mm walls, open ends) with a 20 x 20 x 4 mm chip on its floor."""
    outer = Part.makeBox(160, 44, 24, V(0, -22, -2))
    inner = Part.makeBox(160, 40, 20, V(0, -20, 0))
    chip = Part.makeBox(20, 20, 4, V(50, -10, 0))
    return outer.cut(inner).fuse(chip).removeSplitter()


def enclosure():
    """A sealed 80 x 40 x 80 mm box with 3 mm walls."""
    return Part.makeBox(86, 46, 86, V(-3, -3, -3)).cut(Part.makeBox(80, 40, 80))


def wait_for_run(limit=2400):
    from freecad.SolidFlow.gui import run

    t0 = time.time()
    done = {"ok": None}
    if run._controller:
        run._controller.finished.connect(lambda ok, msg: done.update(ok=ok, msg=msg))
    while run.running() and time.time() - t0 < limit:
        pump(0.5)
    pump(2)
    return round(time.time() - t0, 1), done


def faces_where(shape, pred):
    return tuple(f"Face{i + 1}" for i, f in enumerate(shape.Faces) if pred(f))


def forced(doc):
    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.gui import run
    from freecad.SolidFlow.gui.wizard import NewStudyWizard
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.objects import study as ST

    part = doc.addObject("Part::Feature", "Duct")
    part.Shape = duct()
    part.Label = "Cooling Duct"
    doc.recompute()
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")

    wiz = NewStudyWizard(doc)
    wiz.show()
    pump(0.5)
    wiz.next()
    wiz.ana.heat.setChecked(True)
    pump(0.3)
    shot_widget(wiz, "01_wizard_analysis")
    wiz.next()
    wiz.flu.material.setCurrentText("Air, 20 °C, 1 atm")
    wiz.flu._touched = True
    wiz.next()
    shot_widget(wiz, "02_wizard_summary")
    study = wiz.create()
    wiz.close()
    log("study", study.Label, "heat", study.HeatTransfer, "fluid", study.Fluid.Label)

    sh = part.Shape
    inlet = ST.make_lid(study, [(part, faces_where(sh, lambda f: f.Surface.__class__.__name__ == "Plane"
                                                    and f.CenterOfMass.x < 1))], "Lid: Inlet")
    outlet = ST.make_lid(study, [(part, faces_where(sh, lambda f: f.Surface.__class__.__name__ == "Plane"
                                                     and f.CenterOfMass.x > 159))], "Lid: Outlet")
    doc.recompute()
    log("leak", study.FluidVolume.Sealed, study.FluidVolume.Status)
    study.FluidVolume.ViewObject.Visibility = False

    bc_in = ST.make_condition(study, S.INLET_VELOCITY, [(inlet, ("",))])
    bc_in.Velocity = FreeCAD.Units.Quantity("2 m/s")
    bc_in.Temperature = 25.0
    bc_in.Label = bc_in.Proxy.summary(bc_in)
    bc_out = ST.make_condition(study, S.OUTLET_PRESSURE, [(outlet, ("",))])
    bc_out.Label = bc_out.Proxy.summary(bc_out)
    chip_faces = faces_where(sh, lambda f: 49.9 < f.CenterOfMass.x < 70.1 and f.CenterOfMass.z > 0.1
                             and f.BoundBox.ZMax <= 4.01 and abs(f.CenterOfMass.y) <= 10.01)
    log("chip faces", chip_faces)
    chip = ST.make_condition(study, S.WALL, [(part, chip_faces)])
    chip.Thermal = S.HEAT_POWER
    chip.HeatPower = FreeCAD.Units.Quantity("1 W")
    chip.Label = chip.Proxy.summary(chip)
    log("conditions", [c.Label for c in ST.conditions(study)])

    g_chip = ST.make_goal(study, S.GOAL_SURFACE_AVERAGE, "Chip temperature")
    g_chip.Quantity = S.Q_TEMPERATURE
    g_chip.References = [(part, chip_faces)]
    g_out = ST.make_goal(study, S.GOAL_SURFACE_AVERAGE, "Outlet temperature")
    g_out.Quantity = S.Q_BULK_TEMPERATURE
    g_out.References = [(outlet, ("",))]
    g_q = ST.make_goal(study, S.GOAL_SURFACE_AVERAGE, "Heat from chip")
    g_q.Quantity = S.Q_HEAT_FLOW
    g_q.References = [(part, chip_faces)]
    g_q.UseForConvergence = False
    g_dp = ST.make_goal(study, S.GOAL_PRESSURE_DROP, "Pressure drop")
    g_dp.References = [(inlet, ("",))]
    g_dp.ReferencesB = [(outlet, ("",))]
    study.Mesh.Level = int(os.environ.get("GWTF_LEVEL", "2"))
    doc.recompute()
    shot_window("03_setup")

    edit_shot(study, "Study", "04_study_panel")
    edit_shot(study.Fluid, "Fluid", "05_fluid_panel")
    edit_shot(bc_in, "Boundary Condition", "06_inlet_panel")
    edit_shot(chip, "Boundary Condition", "07_chip_panel")
    edit_shot(g_chip, "Goal", "08_goal_panel")

    run.run_study(study)
    secs, done = wait_for_run()
    log("run seconds", secs, "state", study.State, "cells", study.LastCellCount, "iterations",
        study.LastIterations, done)
    for g in ST.goals(study):
        log("goal", g.Label, round(g.Value, 4), g.Unit, g.Converged, g.Fluctuation)
    shot_window("09_after_run")
    run.close_monitor()

    cut = middle_cut(study)
    cut.Quantity = "Temperature"
    doc.recompute()
    part.ViewObject.Transparency = 70
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("10_cut_temperature")
    log("cut", cut.Label, cut.Status, getattr(cut.ViewObject.Proxy, "range", None))
    cut.ViewObject.Visibility = False

    sp = RS.make_surface_plot(study)
    sp.Quantity = "Temperature"
    sp.Surfaces = "Picked faces"
    sp.References = [(part, chip_faces)]
    log("surface plot", sp.Proxy.refresh(sp), sp.Status)
    doc.recompute()
    sp.ViewObject.Visibility = True
    part.ViewObject.Transparency = 85
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("11_surface_temperature")
    log("surface range", getattr(sp.ViewObject.Proxy, "range", None))
    edit_shot(sp, "Surface Plot", "11b_surface_panel")
    sp.ViewObject.Visibility = False

    pr = RS.make_probes(study, [V(30, 0, 10), V(60, 0, 8), V(100, 0, 10), V(150, 0, 10)])
    log("probes", pr.Proxy.refresh(pr), pr.Status, RS.Probes.table(pr))
    edit_shot(pr, "Point Probes", "12_probes_panel")
    xy = RS.make_xy_plot(study, V(0, 0, 6), V(160, 0, 6))
    xy.Quantity = "Temperature"
    log("xy", xy.Proxy.refresh(xy), xy.Status)
    edit_shot(xy, "XY Plot", "13_xyplot_panel")

    from freecad.SolidFlow.gui.dialogs.goaltable import _dialogs, show_goal_table

    show_goal_table(study)
    pump(0.5)
    shot_widget(_dialogs[study.Name], "14_goal_table")
    _dialogs[study.Name].close()

    from freecad.SolidFlow.gui.report import export_report

    path = export_report(study, os.path.join(SHOTS, "report_heat.pdf"))
    log("report", path, os.path.getsize(path) if path and os.path.exists(path) else None)
    return study


def natural(doc):
    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.gui import run
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.objects import study as ST

    part = doc.addObject("Part::Feature", "Enclosure")
    part.Shape = enclosure()
    part.Label = "Sealed Enclosure"
    for o in doc.Objects:
        if o is not part and getattr(o, "ViewObject", None) is not None:
            o.ViewObject.Visibility = False
    doc.recompute()
    study = ST.make_study(doc, [part], "Natural convection", ST.REGIMES[1], "Air, 20 °C, 1 atm",
                          heat_transfer=True, gravity="-Z")
    doc.recompute()
    log("enclosure", study.FluidVolume.Sealed, study.FluidVolume.Status)
    sh = part.Shape
    hot = ST.make_condition(study, S.WALL, [(part, faces_where(sh, lambda f: abs(f.CenterOfMass.x) < 0.01))])
    hot.Thermal = S.WALL_TEMPERATURE
    hot.Temperature = 40.0
    hot.Label = hot.Proxy.summary(hot)
    cold = ST.make_condition(study, S.WALL, [(part, faces_where(sh, lambda f: abs(f.CenterOfMass.x - 80) < 0.01))])
    cold.Thermal = S.CONVECTION
    cold.Temperature = 0.0
    cold.HeatTransferCoefficient = FreeCAD.Units.Quantity("25 W/m^2/K")
    cold.Label = cold.Proxy.summary(cold)
    g = ST.make_goal(study, S.GOAL_SURFACE_AVERAGE, "Heat from hot wall")
    g.Quantity = S.Q_HEAT_FLOW
    g.References = hot.References
    study.Mesh.Level = 2
    doc.recompute()
    log("natural conditions", [c.Label for c in ST.conditions(study)])
    edit_shot(cold, "Boundary Condition", "15_convection_panel")

    run.run_study(study)
    secs, done = wait_for_run()
    log("natural run seconds", secs, "state", study.State, "cells", study.LastCellCount, "iterations",
        study.LastIterations, done)
    for gg in ST.goals(study):
        log("goal", gg.Label, round(gg.Value, 4), gg.Unit, gg.Converged, gg.Fluctuation)
    run.close_monitor()
    cut = middle_cut(study)
    cut.Quantity = "Temperature"
    cut.Vectors = True
    doc.recompute()
    part.ViewObject.Transparency = 80
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewFront()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("16_natural_cut")
    log("natural cut", cut.Status, getattr(cut.ViewObject.Proxy, "range", None))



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

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    pump(1)
    doc = FreeCAD.newDocument("Cooling")
    forced(doc)
    if os.environ.get("GWTF_NATURAL", "1") == "1":
        natural(doc)
    doc.saveAs(os.path.join(SHOTS, "cooling.FCStd"))
    log("saved")


def go():
    try:
        main()
    except Exception:
        log(traceback.format_exc())
    LOG.close()
    os._exit(0)


QtCore.QTimer.singleShot(1500, go)
