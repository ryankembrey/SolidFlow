# SPDX-License-Identifier: LGPL-2.1-or-later
"""A tee with lids on two ends and an inlet and an outlet picked on the lids: the lids turn
blue and red, the third opening is closed as a wall, the arrows point with the flow and draw
over the part, and the study runs. A condition is used on exactly the faces picked: one on a
face the fluid doesn't touch is kept there, with a warning in the panel.

Run with:  GWTF_SHOTS=/tmp/openings xvfb-run -a freecad tests/gui_openings.py
"""
import os
import time
import traceback

import FreeCAD
import FreeCADGui
import Part
from PySide import QtCore, QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/openings")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "openings.log"), "w")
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


def panel_of(base, obj):
    import gc

    return next(o for o in gc.get_objects() if isinstance(o, base.TaskPanel) and not o._closing and o.obj is obj)


def arrow_dirs(bc):
    """The direction each arrow of *bc* points in, from its transform."""
    from pivy import coin

    out = []
    sa = coin.SoSearchAction()
    sa.setType(coin.SoTransform.getClassTypeId())
    sa.setInterest(coin.SoSearchAction.ALL)
    sa.apply(bc.ViewObject.Proxy.glyph.root)
    for path in sa.getPaths():
        tr = path.getTail()
        v = tr.rotation.getValue().multVec(coin.SbVec3f(0, 1, 0))
        out.append(FreeCAD.Vector(*v.getValue()))
    return out


def main():
    from freecad.SolidFlow import settings
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.gui import glyphs, run
    from freecad.SolidFlow.gui.panels import base
    from freecad.SolidFlow.gui.panels.base import Sel
    from freecad.SolidFlow.objects import build as B
    from freecad.SolidFlow.objects import study as ST

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    FreeCADGui.getMainWindow().resize(1500, 1000)
    pump(1)
    doc = FreeCAD.newDocument("Openings")
    part = doc.addObject("Part::Feature", "Tee")
    part.Shape = tee()
    part.Label = "Tee Fitting"
    doc.recompute()
    study = ST.make_study(doc, [part], "Study 1")
    doc.recompute()

    def end(pred):
        return [f"Face{i + 1}" for i, f in enumerate(part.Shape.Faces)
                if f.Surface.__class__.__name__ == "Plane" and pred(f.CenterOfMass)][0]

    from pivy import coin

    lids = {}
    for role, face in (("inlet", end(lambda c: c.x < 1)), ("outlet", end(lambda c: c.x > 159))):
        lid = ST.make_lid(study, [(part, (face,))], f"Lid: {role.title()}")
        lid.recompute()
        lids[role] = lid
        sa = coin.SoSearchAction()
        sa.setType(coin.SoType.fromName("SoFrameLabel"))
        sa.apply(lid.ViewObject.RootNode)
        check(sa.getPath() is not None, f"{role}: the lid is labelled in the 3D view")

    # Cancel after Add keeps none of them
    bc = ST.make_condition(study, S.INLET_MASS_FLOW, [])
    base.FRESH.add(bc.Name)
    FreeCADGui.ActiveDocument.setEdit(bc.Name)
    pump(0.5)
    p = panel_of(base, bc)
    p.route(Sel(lids["inlet"]))
    p.add_another()
    p.route(Sel(lids["outlet"]))
    p.reject()
    pump(0.3)
    check(not ST.conditions(study), f"Cancel after Add keeps no condition ({[c.Label for c in ST.conditions(study)]})")

    # one panel: the inlet, Add, then the outlet (set up for it), OK
    bc = ST.make_condition(study, S.INLET_MASS_FLOW, [])
    base.FRESH.add(bc.Name)
    FreeCADGui.ActiveDocument.setEdit(bc.Name)
    pump(0.5)
    p = panel_of(base, bc)
    p.route(Sel(lids["inlet"]))
    from freecad.SolidFlow.gui.panels.parts import set_quantity
    set_quantity(p.mass, FreeCAD.Units.Quantity("0.05 kg/s"))
    pump(0.3)
    dirs = arrow_dirs(bc)
    want = FreeCAD.Vector(1, 0, 0)                  # the flow goes along +X, in at x=0, out at x=160
    check(dirs and all(d.dot(want) > 0.99 for d in dirs), f"inlet: the preview arrows point with the flow ({len(dirs)})")
    check(len(dirs) >= 6, f"inlet: arrows spread over the face ({len(dirs)})")
    p.add_another()
    pump(0.3)
    check(p.type.currentText() == S.OUTLET_PRESSURE and not p.refs.items and p.active_box is p.refs,
          "Add: the next one is an outlet, with its faces box empty and active")
    check(p.added_list.count() == 1, f"Add: the list shows the inlet ({p.added_list.count()})")
    p.route(Sel(lids["outlet"]))
    pump(0.3)
    check(arrow_dirs(p.obj) and all(d.dot(want) > 0.99 for d in arrow_dirs(p.obj)), "outlet: the arrows point out")
    shot_panel = p.form.grab()
    shot_panel.save(os.path.join(SHOTS, "condition_add.png"))
    check(p.accept(), "OK keeps both")
    pump(0.3)
    made = {}
    for c in ST.conditions(study):
        made["inlet" if c.ConditionType in S.INLET_TYPES else "outlet"] = c
    check(set(made) == {"inlet", "outlet"}, f"two conditions made in one panel: {[c.Label for c in ST.conditions(study)]}")
    for role in ("inlet", "outlet"):
        bc = made[role]
        lid = lids[role]
        check(bc.References and bc.References[0][0] is lid, f"{role}: the condition is on the lid picked")
        col = tuple(round(c, 2) for c in lid.ViewObject.ShapeColor[:3])
        check(col == tuple(round(c, 2) for c in glyphs.COLOURS[role]), f"{role}: the lid is coloured {col}")
        sa = coin.SoSearchAction()
        sa.setType(coin.SoType.fromName("SoFrameLabel"))
        sa.apply(lid.ViewObject.RootNode)
        tag = sa.getPath().getTail() if sa.getPath() else None
        tag_col = tuple(round(c, 2) for c in tag.backgroundColor.getValue().getValue()) if tag else None
        check(tag_col == tuple(round(c, 2) for c in glyphs.COLOURS[role]), f"{role}: its tag is coloured {tag_col}")
        sa = coin.SoSearchAction()
        sa.setType(coin.SoType.fromName("So3DAnnotation"))
        sa.apply(bc.ViewObject.Proxy.glyph.root)
        check(sa.getPath() is not None, f"{role}: the arrows are drawn over the part")

    fv = study.FluidVolume
    fv.recompute()
    check(fv.Sealed and "1 other opening was closed as a wall" in fv.Status, f"the branch is closed: {fv.Status}")
    fv.CloseOpenings = False
    fv.recompute()
    check(not fv.Sealed, "with Close other openings off, the tee leaks")
    fv.CloseOpenings = True
    fv.recompute()
    # a condition on a face the fluid doesn't touch (the pipe wall's end ring) stays there
    ring = end(lambda c: abs(c.y - 60) < 1e-6)
    bc = ST.make_condition(study, S.INLET_VELOCITY, [])
    base.FRESH.add(bc.Name)
    FreeCADGui.ActiveDocument.setEdit(bc.Name)
    pump(0.5)
    p = panel_of(base, bc)
    p.route(Sel(part, ring))
    pump(0.3)
    check(p.refs.items and p.refs.items[0][0] == (part.Name, ring), "a face is used as picked, not turned into a lid")
    check("doesn't touch" in p.warning.value(), f"the panel says the fluid doesn't touch it: {p.warning.value()!r}")
    p.reject()
    pump(0.3)
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    pump(0.5)
    pump(0.5)
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, "arrows_iso.png"))
    view.viewRear()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    pump(0.5)
    view.saveImage(os.path.join(SHOTS, "arrows_rear.png"), 1000, 700, "#ffffff")
    view.viewIsometric()
    try:
        B.prepare(study)
        check(True, "the study prepares with no lid made by hand")
    except Exception as exc:  # noqa: BLE001
        check(False, f"the study prepares: {exc}")
    g = ST.make_goal(study, S.GOAL_PRESSURE_DROP, "Pressure drop")
    g.References = [made["inlet"].References[0]]
    g.ReferencesB = [made["outlet"].References[0]]
    study.Mesh.Level = 1
    study.MaxIterations = 150
    doc.recompute()
    run.run_study(study)
    t0 = time.time()
    while run.running() and time.time() - t0 < 900:
        pump(0.5)
    pump(2)
    check(study.State == "Solved", f"the study runs: {study.State}")
    # deleting the outlet condition gives its lid the colour of a lid with no condition
    lid = made["outlet"].References[0][0]
    doc.removeObject(made["outlet"].Name)
    glyphs.colour_lids(doc)
    col = tuple(round(c, 2) for c in lid.ViewObject.ShapeColor[:3])
    check(col == tuple(round(c, 2) for c in glyphs.LID_COLOUR), f"a lid with no condition is orange again {col}")
    bridge(base, Sel, ST, S, B, run, glyphs)
    slab(base, Sel, ST, S, run)
    log("FAILS", len(FAILS))
    for f in FAILS:
        log("  ", f)


def bridge(base, Sel, ST, S, B, run, glyphs):
    """A channel under a block, open at both ends and along the bottom: lids on the two
    U-shaped end faces, the bottom closed as a wall."""
    V = FreeCAD.Vector
    doc = FreeCAD.newDocument("Bridge")
    part = doc.addObject("Part::Feature", "Bridge")
    part.Shape = Part.makeBox(100, 60, 40).cut(Part.makeBox(100, 30, 25, V(0, 15, 0))).removeSplitter()
    doc.recompute()
    study = ST.make_study(doc, [part], "Study 1")
    doc.recompute()

    def face(pred):
        return [f"Face{i + 1}" for i, f in enumerate(part.Shape.Faces)
                if f.Surface.__class__.__name__ == "Plane" and pred(f.CenterOfMass)][0]

    made = {}
    for role, t, sub in (("inlet", S.INLET_VELOCITY, face(lambda c: c.x < 1e-6)),
                         ("outlet", S.OUTLET_PRESSURE, face(lambda c: c.x > 100 - 1e-6))):
        lid = ST.make_lid(study, [(part, (sub,))], f"Lid: {role.title()}")
        lid.recompute()
        check(abs(lid.Shape.Area - 30 * 25) < 1, f"bridge {role}: the U-shaped end face caps the mouth "
                                                  f"({lid.Shape.Area:.0f} mm²)")
        bc = ST.make_condition(study, t, [])
        base.FRESH.add(bc.Name)
        FreeCADGui.ActiveDocument.setEdit(bc.Name)
        pump(0.5)
        p = panel_of(base, bc)
        p.route(Sel(lid))
        check(p.accept(), f"bridge {role}: OK")
        pump(0.3)
        made[role] = bc
    fv = study.FluidVolume
    fv.recompute()
    check(fv.Sealed and "1 other opening was closed" in fv.Status, f"bridge: sealed, the bottom closed: {fv.Status}")
    g = ST.make_goal(study, S.GOAL_PRESSURE_DROP, "Pressure drop")
    g.References = [made["inlet"].References[0]]
    g.ReferencesB = [made["outlet"].References[0]]
    study.Mesh.Level = 1
    study.MaxIterations = 150
    doc.recompute()
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    pump(0.8)
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, "bridge.png"))
    run.run_study(study)
    t0 = time.time()
    while run.running() and time.time() - t0 < 900:
        pump(0.5)
    pump(2)
    check(study.State == "Solved", f"bridge: the study runs: {study.State}")


def slab(base, Sel, ST, S, run):
    """The fluid modelled as the body: a bent slab of water with a hole in it, the inlet and
    outlet picked on its two end faces. The bodies are taken as the fluid by themselves."""
    V = FreeCAD.Vector
    doc = FreeCAD.newDocument("Slab")
    part = doc.addObject("Part::Feature", "Water")
    plate = Part.makeBox(100, 60, 10).cut(Part.makeBox(30, 20, 10, V(35, 15, 0)))
    part.Shape = plate.fuse(Part.makeBox(100, 10, 50, V(0, 50, 10))).removeSplitter()
    doc.recompute()
    study = ST.make_study(doc, [part], "Study 1")
    doc.recompute()

    def face(pred):
        return [f"Face{i + 1}" for i, f in enumerate(part.Shape.Faces)
                if f.Surface.__class__.__name__ == "Plane" and pred(f.CenterOfMass)][0]

    made = {}
    for role, t, sub in (("inlet", S.INLET_VELOCITY, face(lambda c: c.y < 1e-6)),
                         ("outlet", S.OUTLET_PRESSURE, face(lambda c: c.z > 60 - 1e-6))):
        bc = ST.make_condition(study, t, [])
        base.FRESH.add(bc.Name)
        FreeCADGui.ActiveDocument.setEdit(bc.Name)
        pump(0.5)
        p = panel_of(base, bc)
        p.route(Sel(part, sub))
        check(p.accept(), f"slab {role}: OK")
        pump(0.3)
        check(bc.References[0] == (part, (sub,)), f"slab {role}: on the face picked")
        made[role] = bc
    fv = study.FluidVolume
    fv.recompute()
    check(fv.Sealed and fv.BodiesAreFluid, f"slab: the body is taken as the fluid: {fv.Status}")
    g = ST.make_goal(study, S.GOAL_PRESSURE_DROP, "Pressure drop")
    g.References = made["inlet"].References
    g.ReferencesB = made["outlet"].References
    study.Mesh.Level = 1
    study.MaxIterations = 150
    doc.recompute()
    run.run_study(study)
    t0 = time.time()
    while run.running() and time.time() - t0 < 900:
        pump(0.5)
    pump(2)
    check(study.State == "Solved", f"slab: the study runs: {study.State}")
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    pump(0.8)
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, "slab.png"))


def go():
    try:
        main()
    except Exception:  # noqa: BLE001
        log(traceback.format_exc())
    LOG.close()
    os._exit(0)


QtCore.QTimer.singleShot(1500, go)
