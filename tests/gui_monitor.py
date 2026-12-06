# SPDX-License-Identifier: LGPL-2.1-or-later
"""The run monitor in a task panel, and the colour legend dragged in the 3D view.

- A run opens the monitor as a task panel; closing it leaves the run going, and Run
  Monitor shows it again with what happened; opening another panel puts it away.
- The legend starts on the right, clear of an overlay tree on the left; dragging it with
  the left button moves it (and nothing else), and where it is put is kept.

Run with:  GWTF_SHOTS=/tmp/monitor xvfb-run -a freecad tests/gui_monitor.py
"""
import os
import time
import traceback

import FreeCAD
import FreeCADGui
import Part
from PySide import QtCore, QtGui, QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/monitor")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "monitor.log"), "w")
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


def mouse(widget, kind, x, y, button=QtCore.Qt.LeftButton):
    types = {"press": QtCore.QEvent.MouseButtonPress, "move": QtCore.QEvent.MouseMove,
             "release": QtCore.QEvent.MouseButtonRelease}
    buttons = QtCore.Qt.NoButton if kind == "release" else button
    ev = QtGui.QMouseEvent(types[kind], QtCore.QPointF(x, y), QtCore.QPointF(widget.mapToGlobal(QtCore.QPoint(int(x), int(y)))),
                           button if kind != "move" else QtCore.Qt.NoButton, buttons, QtCore.Qt.NoModifier)
    QtWidgets.QApplication.sendEvent(widget, ev)


def main():
    from freecad.SolidFlow import settings
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.gui import run
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.objects import study as ST
    from freecad.SolidFlow.results import legend

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)
    p = settings.params()
    p.RemFloat("LegendX")
    p.RemFloat("LegendY")
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    FreeCADGui.getMainWindow().resize(1400, 950)
    pump(1)
    V = FreeCAD.Vector
    doc = FreeCAD.newDocument("Monitor")
    part = doc.addObject("Part::Feature", "Pipe")
    part.Shape = Part.makeCylinder(12, 120, V(0, 0, 0), V(1, 0, 0)).cut(
        Part.makeCylinder(10, 120, V(0, 0, 0), V(1, 0, 0))).removeSplitter()
    doc.recompute()
    study = ST.make_study(doc, [part], "Study 1")

    def end(pred):
        return [f"Face{i + 1}" for i, f in enumerate(part.Shape.Faces)
                if f.Surface.__class__.__name__ == "Plane" and pred(f.CenterOfMass)][0]

    lin = ST.make_lid(study, [(part, (end(lambda c: c.x < 1),))], "Lid: Inlet")
    lout = ST.make_lid(study, [(part, (end(lambda c: c.x > 119),))], "Lid: Outlet")
    ST.make_condition(study, S.INLET_VELOCITY, [(lin, ("",))])
    ST.make_condition(study, S.OUTLET_PRESSURE, [(lout, ("",))])
    g = ST.make_goal(study, S.GOAL_PRESSURE_DROP, "Pressure drop")
    g.References = [(lin, ("",))]
    g.ReferencesB = [(lout, ("",))]
    study.Mesh.Level = 1
    study.MaxIterations = 120
    doc.recompute()
    FreeCADGui.ActiveDocument.ActiveView.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")

    run.run_study(study)
    pump(2)
    check(run.monitor_is_open() and FreeCADGui.Control.activeDialog(), "the run opens the monitor as a task panel")
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, "monitor_running.png"))
    v = run._state.view
    if v is not None:
        v.grab().save(os.path.join(SHOTS, "monitor_meshing_panel.png"))
        check(v.stop_btn.isHidden() is False and v.cancel_btn.isVisible(),
              "Finish Now and Cancel are there while it runs")
        top = v.stop_btn.mapTo(v, QtCore.QPoint(0, 0)).y()
        check(top < v.progress.mapTo(v, QtCore.QPoint(0, 0)).y() and
              abs(top - v.title.mapTo(v, QtCore.QPoint(0, 0)).y()) < v.title.height(),
              "Finish Now and Cancel sit in the header, beside the title and time")
        check(not v.findChildren(QtWidgets.QTabWidget), "no framed tab pane")
        check(len(v.tiles) == 1 and v.summary is not None, "a tile for the goal, and one for how many settled")
    run.close_monitor()
    pump(1)
    check(not run.monitor_is_open() and run.running(), "closing the monitor leaves the run going")
    run.monitor()
    pump(1)
    v = run._state.view
    if v is not None:
        t1 = time.time()
        while time.time() - t1 < 300 and not (run._state.controller and run._state.controller.progress()
                                               and len(run._state.controller.parser.iterations) > 15):
            pump(0.5)
        pump(1.5)
        v.grab().save(os.path.join(SHOTS, "monitor_solving_panel.png"))
        check(v.tiles[0].value.text() not in ("", "–") and "/" in v.count.text(),
              f"while solving: the goal's value {v.tiles[0].value.text()!r}, the count {v.count.text()!r}")
        # nothing paints the field colour (white) behind the charts: a blank corner of a chart
        # is the panel's own colour
        img = v.grab().toImage()
        ch = v.charts[0]
        corner = ch.mapTo(v, QtCore.QPoint(2, ch.height() - 2))
        panel_px = QtGui.QColor(img.pixel(v.width() - 2, v.height() - 2))
        chart_px = QtGui.QColor(img.pixel(corner.x(), corner.y()))
        log("panel colour", panel_px.name(), "chart corner", chart_px.name())
        check(abs(panel_px.lightness() - chart_px.lightness()) <= 3,
              f"the chart sits on the panel's colour: {chart_px.name()} on {panel_px.name()}")
        v.tabs.setCurrentIndex(1)
        pump(0.5)
        v.grab().save(os.path.join(SHOTS, "monitor_residuals_panel.png"))
        v.tabs.setCurrentIndex(0)
    t0 = time.time()
    while run.running() and time.time() - t0 < 900:
        pump(0.5)
    pump(2)
    for w in QtWidgets.QApplication.topLevelWidgets():       # the goal table
        if w.isVisible() and isinstance(w, QtWidgets.QDialog):
            w.close()
    check(study.State == "Solved", f"the study runs: {study.State}")
    run.monitor()
    pump(1)
    v = run._state.view
    check(run.monitor_is_open() and v is not None and "finished" in v.title.text(),
          f"Run Monitor shows it again, finished: {v.title.text() if v else None!r}")
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, "monitor_done.png"))
    # the run leaves pressure on all walls to look at, once: hidden, it is not made again
    plots = RS.results_of(study)
    check(len(plots) == 1 and plots[0].Surfaces == "All walls" and plots[0].Status.startswith("Up to date"),
          f"a run starts with pressure on all walls: {[(o.Label, o.Status) for o in plots]}")
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, "walls_after_run.png"))
    for o in plots:
        o.ViewObject.Visibility = False
    run.refresh_results(study)
    check(len(RS.results_of(study)) == 1, "with it hidden, the next run makes no new plot")
    for o in plots:
        o.ViewObject.Visibility = True
    if v is not None:
        v.grab().save(os.path.join(SHOTS, "monitor_done_panel.png"))
        check(not v.stop_btn.isVisible() and not v.cancel_btn.isVisible() and "Done" in v.stage.text(),
              f"finished: no Finish/Cancel, the stage says {v.stage.text()!r}")

    cp = RS.make_cut_plot(study, V(60, 0, 0), V(0, 0, 1))
    doc.recompute()
    FreeCADGui.ActiveDocument.setEdit(cp.Name)
    pump(1)
    check(not run.monitor_is_open() and FreeCADGui.Control.activeDialog(),
          "editing a plot puts the monitor away and opens the plot's panel")
    FreeCADGui.Control.closeDialog()
    pump(0.5)

    lg = next(iter(legend._legends.values()), None)
    check(lg is not None and lg.rect is not None, "the legend is shown")
    if lg is None:
        return
    w, h = lg.size
    check(lg.rect[0] > w / 2, f"the legend starts on the right ({lg.rect[0]:.0f} of {w})")
    vp = lg.dragger.widget if lg.dragger else None
    check(vp is not None, "the legend can be dragged in this view")
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, "legend_start.png"))
    if vp is None:
        return
    sx, sy = vp.width() / w, vp.height() / h
    cx, cy = (lg.rect[0] + 16) * sx, (lg.rect[1] + 120) * sy
    cam = FreeCADGui.ActiveDocument.ActiveView.getCameraNode()
    before_cam = tuple(cam.position.getValue().getValue())
    before = lg.rect
    mouse(vp, "press", cx, cy)
    for k in range(1, 11):
        mouse(vp, "move", cx - 60 * k, cy + 5 * k)
        pump(0.05)
    mouse(vp, "release", cx - 600, cy + 50)
    pump(0.5)
    moved = lg.rect[0] - before[0]
    check(abs(moved / sx - (-600)) < 30 / sx + 2, f"dragging moves the legend ({moved:.0f} px)")
    check(tuple(cam.position.getValue().getValue()) == before_cam, "the view doesn't turn while the legend moves")
    check(legend.position() is not None, f"where it was put is kept: {legend.position()}")
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, "legend_moved.png"))
    log("FAILS", len(FAILS))
    for f in FAILS:
        log("  ", f)
    p.RemFloat("LegendX")
    p.RemFloat("LegendY")


def go():
    try:
        main()
    except Exception:  # noqa: BLE001
        log(traceback.format_exc())
    LOG.close()
    os._exit(0)


QtCore.QTimer.singleShot(1500, go)
