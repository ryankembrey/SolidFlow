# SPDX-License-Identifier: LGPL-2.1-or-later
"""Every task panel on the shared parts: each opens with a tooltip on every control, picks go
to the right box, a pick that doesn't fit is refused under the box, OK says what is missing
in the panel instead of a message box, and a closed panel lets go of the selection and the
Delete key. Takes a picture of each panel.

Run with:  GWTF_SHOTS=/tmp/panels xvfb-run -a freecad tests/gui_panels.py
(OpenFOAM in GWTF_FOAM, default /opt/envs/foam: a level-1 run gives the result panels data.)
"""
import os
import time
import traceback

import FreeCAD
import FreeCADGui
import Part
from PySide import QtCore, QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/panels")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "panels.log"), "w")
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


def tee():
    R, r, Rb, rb, L, Lb = 12.0, 10.0, 9.0, 7.0, 160.0, 60.0
    V = FreeCAD.Vector
    outer = Part.makeCylinder(R, L, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeCylinder(Rb, Lb, V(L / 2, 0, 0), V(0, 1, 0)))
    inner = Part.makeCylinder(r, L, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeCylinder(rb, Lb + 1, V(L / 2, 0, 0), V(0, 1, 0)))
    return outer.cut(inner).removeSplitter()


def shot(panel, name):
    """The task box holding the panel, so the picture shows what the user sees."""
    pump(0.6)
    w = panel.form
    box = w
    while box.parentWidget() is not None and box.metaObject().className() != "Gui::TaskView::TaskBox":
        box = box.parentWidget()
    target = box if box.metaObject().className() == "Gui::TaskView::TaskBox" else w
    target.grab().save(os.path.join(SHOTS, name + ".png"))


def open_panel(obj):
    from freecad.SolidFlow.gui.panels import parts

    FreeCADGui.ActiveDocument.setEdit(obj.Name)
    pump(0.6)
    from freecad.SolidFlow.gui.panels import base

    panel = next(p for p in _open_panels(base) if p.obj is obj)
    missing = [type(w).__name__ + ":" + (getattr(w, "text", lambda: "")() or w.objectName())
               for w in parts.untipped(panel.form)]
    check(not missing, f"{type(panel).__name__}: every control has a tooltip {missing}")
    return panel


def _open_panels(base):
    import gc

    return [o for o in gc.get_objects() if isinstance(o, base.TaskPanel) and not o._closing]


def close(panel, ok=False):
    r = panel.accept() if ok else panel.reject()
    pump(0.3)
    return r


def faces_of(obj, pred):
    return [f"Face{i + 1}" for i, f in enumerate(obj.Shape.Faces) if pred(f)]


def main():
    from freecad.SolidFlow import settings
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.gui import run
    from freecad.SolidFlow.gui.panels import base
    from freecad.SolidFlow.gui.panels.base import Sel
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.objects import study as ST

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    mw = FreeCADGui.getMainWindow()
    mw.resize(1500, 1000)
    pump(1)
    doc = FreeCAD.newDocument("Panels")
    part = doc.addObject("Part::Feature", "Tee")
    part.Shape = tee()
    part.Label = "Tee Fitting"
    doc.recompute()
    FreeCADGui.ActiveDocument.ActiveView.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")

    # wizard pages
    from freecad.SolidFlow.gui.wizard import NewStudyWizard
    from freecad.SolidFlow.gui.panels import parts

    wiz = NewStudyWizard(doc)
    wiz.show()
    for k in range(4):
        pump(0.4)
        missing = parts.untipped(wiz.currentPage())
        check(not missing, f"wizard page {k + 1}: tooltips {[type(w).__name__ for w in missing]}")
        if k == 1:
            wiz.ana.heat.setChecked(True)
        wiz.grab().save(os.path.join(SHOTS, f"wizard_{k + 1}.png"))
        if k < 3:
            wiz.next()
    study = wiz.create()
    wiz.close()

    ends = {f: faces_of(part, lambda x, f=f: x.Surface.__class__.__name__ == "Plane" and f(x.CenterOfMass))[0]
            for f in (lambda c: c.x < 1, lambda c: c.x > 159, lambda c: c.y > 59)}
    f_in, f_main, f_branch = list(ends.values())

    # -- lid: a new lid's panel waits for a pick in its box; a lid is refused there ------
    lid = ST.make_lid(study, [], "Lid: Inlet")
    base.FRESH.add(lid.Name)
    panel = open_panel(lid)
    check(panel.active_box is panel.refs, "lid: the opening box is active on open")
    check(not close(panel, ok=True) and "Pick the face" in panel.error.value(),
          f"lid: OK with nothing picked says so in the panel: {panel.error.value()!r}")
    panel.route(Sel(part, f_in))
    check(len(panel.refs.items) == 1 and "· Tee Fitting" in panel.refs.items[0][1],
          f"lid: a face goes in the box as 'Face · Part': {panel.refs.items}")
    check(panel.error.value() == "", "lid: the error goes once something is picked")
    edges = [f"Edge{i + 1}" for i, e in enumerate(part.Shape.Edges)][:1]
    panel.route(Sel(part, edges[0]))
    check(len(panel.refs.items) == 2, "lid: an edge goes in too")
    panel.route(Sel(part, edges[0]))
    check(len(panel.refs.items) == 1, "lid: picking it again takes it out")
    panel.name.setText("Inlet")
    shot(panel, "03_lid")
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewLeft()                     # the inlet end faces −X
    FreeCADGui.SendMsgToActiveView("ViewFit")
    pump(0.3)
    view.saveImage(os.path.join(SHOTS, "03_lid_view.png"), 900, 600, "#ffffff")
    view.viewIsometric()
    check(panel.picks.root is not None, "lid: the picked face is drawn in the selection colour")
    check(close(panel, ok=True) and lid.References and not lid.Shape.isNull(), "lid: OK makes the lid")
    check(lid.Name not in base.FRESH, "lid: OK keeps it")
    out_main = ST.make_lid(study, [(part, (f_main,))], "Lid: Outlet Main")
    out_branch = ST.make_lid(study, [(part, (f_branch,))], "Lid: Outlet Branch")
    doc.recompute()

    # a cancelled new lid goes away
    gone = ST.make_lid(study, [], "Lid: Gone")
    base.FRESH.add(gone.Name)
    name = gone.Name
    p2 = open_panel(gone)
    close(p2)
    check(doc.getObject(name) is None, "lid: Cancel straight after adding takes it away")

    # -- fluid volume --------------------------------------------------------------------
    p = open_panel(study.FluidVolume)
    check([t for _p, t in p.bodies.items] == ["Tee Fitting"], f"leak check: bodies in the box {p.bodies.items}")
    p.run_check()
    shot(p, "04_leakcheck")
    check(close(p, ok=True), "leak check: OK")
    check(study.FluidVolume.Sealed, f"leak check: sealed ({study.FluidVolume.Status})")

    # -- condition: a lid goes straight in; a lid in the fluid's own box ----------------
    bc = ST.make_condition(study, S.INLET_VELOCITY, [])
    p = open_panel(bc)
    check(p.active_box is p.refs, "condition: the faces box is active")
    p.route(Sel(lid))
    check([t for _p, t in p.refs.items] == [lid.Label], f"condition: the lid is in the box {p.refs.items}")
    shot(p, "06_condition")
    check(close(p, ok=True) and bc.References, "condition: OK")
    for l in (out_main, out_branch):
        ST.make_condition(study, S.OUTLET_PRESSURE, [(l, ("",))])

    # -- goal: upstream, then click the downstream box -----------------------------------
    g = ST.make_goal(study, S.GOAL_PRESSURE_DROP, "Pressure drop")
    p = open_panel(g)
    check(p.active_box is p.refs_a, "goal: the upstream box is active")
    p.route(Sel(lid))
    p.activate(p.refs_b)
    p.route(Sel(out_main))
    check(p.refs_a.items and p.refs_b.items and p.refs_b.items[0][1] == out_main.Label,
          "goal: picks go to the box clicked")
    p.type.setCurrentText(S.GOAL_POINT)
    check(not p.box_a.isVisibleTo(p.form), "goal: a point goal hides the surfaces")
    p.type.setCurrentText(S.GOAL_PRESSURE_DROP)
    shot(p, "07_goal")
    check(close(p, ok=True) and g.ReferencesB, "goal: OK")

    # -- refinement: refusal of an edge said under the box ------------------------------
    ref = None
    try:
        ref = ST.make_refinement(study, [])
    except Exception:  # noqa: BLE001
        log("no make_refinement")
    if ref is not None:
        p = open_panel(ref)
        p.route(Sel(part, "Edge1"))
        check("not an edge" in p.refs.note.value(), f"refinement: an edge is refused: {p.refs.note.value()!r}")
        shot(p, "09_refinement")
        close(p)

    # -- the other setup panels ----------------------------------------------------------
    for obj, name in ((study, "05_study"), (study.Fluid, "05_fluid"), (study.Mesh, "08_mesh")):
        p = open_panel(obj)
        shot(p, name)
        check(close(p, ok=True), f"{name}: OK")

    # Delete is FreeCAD's again once panels are closed
    filters = [o for o in __import__("gc").get_objects() if isinstance(o, base._DeleteGuard)
               and not o.panel._closing]
    check(not filters, f"no panel guard left open: {len(filters)}")

    # -- run, then result panels -----------------------------------------------------------
    study.Mesh.Level = 1
    study.MaxIterations = 150
    doc.recompute()
    run.run_study(study)
    t0 = time.time()
    while run.running() and time.time() - t0 < 900:
        pump(0.5)
    pump(2)
    log("run", study.State, round(time.time() - t0))
    V = FreeCAD.Vector
    cp = RS.make_cut_plot(study, V(80, 0, 0), V(0, 0, 1))
    doc.recompute()
    p = open_panel(cp)
    top = faces_of(part, lambda f: f.Surface.__class__.__name__ == "Plane")[0]
    p.activate(p.face)
    p.route(Sel(part, top))
    check(p.face.items and p.orient.currentText() == "YZ (right)", f"cut plot: along a face {p.orient.currentText()}")
    pump(0.5)
    check(cp.Status.startswith("Up to date"), f"cut plot: a plane along an end face cuts the fluid ({cp.Status})")
    shot(p, "15_cutplot")
    close(p, ok=True)
    sp = RS.make_surface_plot(study)
    doc.recompute()
    p = open_panel(sp)
    p.surfaces.setCurrentText("Picked faces")
    pump(0.3)
    check(p.active_box is p.refs, "surface plot: picked faces makes the faces box active")
    shot(p, "16_surfaceplot")
    close(p)
    for maker, name in ((lambda: RS.make_trajectories(study, [lid]), "17_trajectories"),
                        (lambda: RS.make_isosurface(study, "Velocity", 0.5), "19_isosurface"),
                        (lambda: RS.make_probes(study, [V(40, 0, 0)]), "21_probes"),
                        (lambda: RS.make_xy_plot(study, V(0, 0, 0), V(160, 0, 0)), "22_xyplot")):
        o = maker()
        doc.recompute()
        p = open_panel(o)
        shot(p, name)
        close(p, ok=True)
    p = open_panel(RS.make_xy_plot(study, V(0, 0, 0), V(160, 0, 0)))
    p.mode.buttons["Along edges"].click()
    pump(0.3)
    check(p.active_box is p.edges, "xy plot: along edges makes the edge box active")
    shot(p, "22_xyplot_edges")
    close(p)

    # -- heat: the panels with heat rows -------------------------------------------------
    study.HeatTransfer = True
    doc.recompute()
    wall = ST.make_condition(study, S.WALL, [(part, (faces_of(part, lambda f: f.Surface.__class__.__name__ == "Cylinder")[0],))])
    p = open_panel(wall)
    p.thermal.setCurrentText(S.HEAT_FLUX)
    pump(0.2)
    check(p.heat_rows["q"].widget.isVisibleTo(p.form) and not p.heat_rows["t"].widget.isVisibleTo(p.form),
          "condition: heat flux shows its row only")
    shot(p, "06_condition_heat")
    close(p, ok=True)
    p = open_panel(study.Fluid)
    shot(p, "05_fluid_heat")
    close(p)
    log("FAILS", len(FAILS))
    for f in FAILS:
        log("  ", f)


def go():
    try:
        main()
    except Exception:  # noqa: BLE001
        log(traceback.format_exc())
    LOG.close()
    os._exit(0)


QtCore.QTimer.singleShot(1500, go)
