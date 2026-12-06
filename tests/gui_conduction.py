# SPDX-License-Identifier: LGPL-2.1-or-later
"""End-to-end GUI scenario for conduction in solids: air blown through a plastic duct over an
aluminium heat sink that makes 5 W, then a sealed plastic box with a 2 W block inside, cooled
by natural convection (conjugate heat transfer).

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

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/shots_cht")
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
    """A 100 x 30 x 20 mm duct (2 mm walls, open ends)."""
    outer = Part.makeBox(100, 34, 24, V(0, -17, -2))
    inner = Part.makeBox(100, 30, 20, V(0, -15, 0))
    return outer.cut(inner)


def heat_sink():
    """A 30 x 20 x 3 mm base with three 2 mm fins, 9 mm tall, sitting on the duct floor."""
    base = Part.makeBox(30, 20, 3, V(35, -10, 0))
    fins = [Part.makeBox(30, 2, 9, V(35, y, 3)) for y in (-10, -1, 8)]
    return base.fuse(fins).removeSplitter()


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
    from freecad.SolidFlow.gui.wizard import NewStudyWizard
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.objects import study as ST

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    pump(1)
    doc = FreeCAD.newDocument("HeatSink")
    part = doc.addObject("Part::Feature", "Duct")
    part.Shape = duct()
    part.Label = "Duct"
    sink = doc.addObject("Part::Feature", "Sink")
    sink.Shape = heat_sink()
    sink.Label = "Heat Sink"
    doc.recompute()
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")

    wiz = NewStudyWizard(doc)
    wiz.show()
    pump(0.5)
    wiz.next()
    wiz.ana.heat.setChecked(True)
    wiz.ana.conduction.setChecked(True)
    wiz.ana.material.setCurrentText("ABS")
    pump(0.3)
    shot_widget(wiz, "01_wizard_analysis")
    wiz.next()
    wiz.flu.material.setCurrentText("Air, 20 °C, 1 atm")
    wiz.flu._touched = True
    wiz.next()
    shot_widget(wiz, "02_wizard_summary")
    study = wiz.create()
    wiz.close()
    solids = ST.solid_bodies(study)
    log("study", study.Label, "conduction", study.SolidConduction, "solids", [s.Label for s in solids])
    study.InitialTemperature = 25.0          # the room the air comes from
    sb = next(s for s in solids if s.Body == sink)
    sb.Material = "Aluminium 6061"
    sb.HeatPower = FreeCAD.Units.Quantity("5 W")
    log("solids", [s.Label for s in solids])

    sh = part.Shape
    inlet = ST.make_lid(study, [(part, faces_where(sh, lambda f: f.Surface.__class__.__name__ == "Plane"
                                                    and f.CenterOfMass.x < 1))], "Lid: Inlet")
    outlet = ST.make_lid(study, [(part, faces_where(sh, lambda f: f.Surface.__class__.__name__ == "Plane"
                                                     and f.CenterOfMass.x > 99))], "Lid: Outlet")
    doc.recompute()
    log("leak", study.FluidVolume.Sealed, study.FluidVolume.Status)
    study.FluidVolume.ViewObject.Visibility = False
    bc_in = ST.make_condition(study, S.INLET_VELOCITY, [(inlet, ("",))])
    bc_in.Velocity = FreeCAD.Units.Quantity("3 m/s")
    bc_in.Temperature = 25.0
    bc_in.Label = bc_in.Proxy.summary(bc_in)
    bc_out = ST.make_condition(study, S.OUTLET_PRESSURE, [(outlet, ("",))])
    bc_out.Label = bc_out.Proxy.summary(bc_out)
    g_max = ST.make_goal(study, S.GOAL_BODY, "Heat sink, hottest")
    g_max.Quantity = S.Q_MAX_TEMPERATURE
    g_max.Bodies = [sink]
    g_out = ST.make_goal(study, S.GOAL_SURFACE_AVERAGE, "Outlet temperature")
    g_out.Quantity = S.Q_BULK_TEMPERATURE
    g_out.References = [(outlet, ("",))]
    g_dp = ST.make_goal(study, S.GOAL_PRESSURE_DROP, "Pressure drop")
    g_dp.References = [(inlet, ("",))]
    g_dp.ReferencesB = [(outlet, ("",))]
    study.Mesh.Level = int(os.environ.get("GWTF_LEVEL", "2"))
    doc.recompute()
    shot_window("03_setup")
    edit_shot(study, "Study", "04_study_panel")
    edit_shot(sb, "Solid Body", "05_solid_panel")
    edit_shot(g_max, "Goal", "06_goal_panel")

    run.run_study(study)
    secs, done = wait_for_run()
    log("run seconds", secs, "state", study.State, "cells", study.LastCellCount, "iterations",
        study.LastIterations, done)
    for g in ST.goals(study):
        log("goal", g.Label, round(g.Value, 4), g.Unit, g.Converged, g.Fluctuation)
    shot_window("07_after_run")
    run.close_monitor()

    cut = middle_cut(study)
    cut.Quantity = "Temperature"
    doc.recompute()
    log("cut", cut.Label, cut.Status, getattr(cut.ViewObject.Proxy, "range", None))
    part.ViewObject.Transparency = 75
    sink.ViewObject.Visibility = False
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("08_cut_temperature")
    cut.Quantity = "Velocity"
    doc.recompute()
    shot_view("09_cut_velocity")
    cut.ViewObject.Visibility = False

    sp = RS.make_surface_plot(study)
    sp.Quantity = "Temperature"
    log("surface plot", sp.Proxy.refresh(sp), sp.Status)
    doc.recompute()
    part.ViewObject.Visibility = False
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("10_surface_temperature")
    log("surface range", getattr(sp.ViewObject.Proxy, "range", None))
    sp.ViewObject.Visibility = False

    pr = RS.make_probes(study, [V(20, 0, 10), V(50, 0, 1.5), V(50, 0, 10), V(90, 0, 10)])
    log("probes", pr.Proxy.refresh(pr), pr.Status, RS.Probes.table(pr))
    edit_shot(pr, "Point Probes", "11_probes_panel")
    xy = RS.make_xy_plot(study, V(0, 0, 5), V(100, 0, 5))
    xy.Quantity = "Temperature"
    log("xy", xy.Proxy.refresh(xy), xy.Status)
    edit_shot(xy, "XY Plot", "12_xyplot_panel")
    tr = RS.make_trajectories(study, [inlet])
    tr.Quantity = "Temperature"
    log("trajectories", tr.Proxy.refresh(tr), tr.Status)
    iso = RS.make_isosurface(study, "Temperature", 30.0)
    log("isosurface", iso.Proxy.refresh(iso), iso.Status)

    from freecad.SolidFlow.gui.dialogs.goaltable import _dialogs, show_goal_table

    show_goal_table(study)
    pump(0.5)
    shot_widget(_dialogs[study.Name], "13_goal_table")
    _dialogs[study.Name].close()
    from freecad.SolidFlow.gui.report import export_report

    path = export_report(study, os.path.join(SHOTS, "report_cht.pdf"))
    log("report", path, os.path.getsize(path) if path and os.path.exists(path) else None)
    if os.environ.get("GWTF_NATURAL", "1") == "1":
        natural(doc)
    doc.saveAs(os.path.join(SHOTS, "heatsink.FCStd"))
    log("saved")


def natural(doc):
    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.gui import run
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.objects import study as ST

    for o in doc.Objects:
        if getattr(o, "ViewObject", None) is not None:
            o.ViewObject.Visibility = False
    box = doc.addObject("Part::Feature", "Box")
    box.Shape = Part.makeBox(66, 46, 66, V(-3, -3, -3)).cut(Part.makeBox(60, 40, 60))
    box.Label = "Enclosure"
    block = doc.addObject("Part::Feature", "Block")
    block.Shape = Part.makeBox(16, 16, 24, V(22, 12, 0))
    block.Label = "Power Block"
    doc.recompute()
    study = ST.make_study(doc, [box, block], "Sealed box", ST.REGIMES[1], "Air, 20 °C, 1 atm",
                          heat_transfer=True, gravity="-Z", conduction=True, solid_material="ABS")
    sb = next(s for s in ST.solid_bodies(study) if s.Body == block)
    sb.Material = "Aluminium 6061"
    sb.HeatPower = FreeCAD.Units.Quantity("2 W")
    outside = faces_where(box.Shape, lambda f: any(abs(c - lim) < 1e-6 for c, lim in (
        (f.BoundBox.XMin, -3), (f.BoundBox.XMax, 63), (f.BoundBox.YMin, -3), (f.BoundBox.YMax, 43),
        (f.BoundBox.ZMin, -3), (f.BoundBox.ZMax, 63))) and (f.BoundBox.XLength < 1e-6 or f.BoundBox.YLength
                                                              < 1e-6 or f.BoundBox.ZLength < 1e-6))
    cool = ST.make_condition(study, S.WALL, [(box, outside)])
    cool.Thermal = S.CONVECTION
    cool.Temperature = 20.0
    cool.HeatTransferCoefficient = FreeCAD.Units.Quantity("10 W/m^2/K")
    cool.Label = cool.Proxy.summary(cool)
    g = ST.make_goal(study, S.GOAL_BODY, "Block, hottest")
    g.Quantity = S.Q_MAX_TEMPERATURE
    g.Bodies = [block]
    study.Mesh.Level = 2
    doc.recompute()
    log("natural", study.FluidVolume.Sealed, study.FluidVolume.Status, "outside faces", outside,
        [c.Label for c in ST.conditions(study)])
    run.run_study(study)
    secs, done = wait_for_run()
    log("natural run seconds", secs, "state", study.State, "cells", study.LastCellCount, "iterations",
        study.LastIterations, done)
    for gg in ST.goals(study):
        log("goal", gg.Label, round(gg.Value, 4), gg.Unit, gg.Converged, gg.Fluctuation)
    run.close_monitor()
    cut = middle_cut(study)
    cut.Quantity = "Temperature"
    cut.Normal = FreeCAD.Vector(0, 1, 0)
    cut.Origin = FreeCAD.Vector(30, 20, 30)
    cut.Proxy.refresh(cut)
    cut.Vectors = True
    doc.recompute()
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewFront()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot_view("14_natural_cut")
    log("natural cut", cut.Status, getattr(cut.ViewObject.Proxy, "range", None))


def go():
    try:
        main()
    except Exception:
        log(traceback.format_exc())
    LOG.close()
    os._exit(0)


QtCore.QTimer.singleShot(1500, go)
