# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flow trajectories in every style, still and animated: lines, lines with arrows, pipes,
arrows and spheres; markers that move along the paths at the flow's speed.

Run with:  GWTF_SHOTS=/tmp/traj xvfb-run -a freecad tests/gui_trajectories.py
"""
import os
import time
import traceback

import FreeCAD
import FreeCADGui
import Part
from PySide import QtCore, QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/traj")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "traj.log"), "w")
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


def coords(root):
    from pivy import coin

    sa = coin.SoSearchAction()
    sa.setType(coin.SoCoordinate3.getClassTypeId())
    sa.setInterest(coin.SoSearchAction.ALL)
    sa.apply(root)
    out = []
    for path in sa.getPaths():
        c = path.getTail()
        out.append([tuple(v.getValue()) for v in c.point.getValues()[:50]])
    return out


def main():
    from freecad.SolidFlow import settings
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.gui import run
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.objects import study as ST

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    FreeCADGui.getMainWindow().resize(1400, 950)
    pump(1)
    doc = FreeCAD.newDocument("Traj")
    part = doc.addObject("Part::Feature", "Tee")
    part.Shape = tee()
    doc.recompute()
    study = ST.make_study(doc, [part], "Study 1")

    def end(pred):
        return [f"Face{i + 1}" for i, f in enumerate(part.Shape.Faces)
                if f.Surface.__class__.__name__ == "Plane" and pred(f.CenterOfMass)][0]

    lin = ST.make_lid(study, [(part, (end(lambda c: c.x < 1),))], "Lid: Inlet")
    l1 = ST.make_lid(study, [(part, (end(lambda c: c.x > 159),))], "Lid: Outlet")
    l2 = ST.make_lid(study, [(part, (end(lambda c: c.y > 59),))], "Lid: Branch")
    ST.make_condition(study, S.INLET_VELOCITY, [(lin, ("",))])
    ST.make_condition(study, S.OUTLET_PRESSURE, [(l1, ("",)), (l2, ("",))])
    g = ST.make_goal(study, S.GOAL_PRESSURE_DROP, "Pressure drop")
    g.References = [(lin, ("",))]
    g.ReferencesB = [(l1, ("",))]
    study.Mesh.Level = 2
    study.MaxIterations = 200
    doc.recompute()
    run.run_study(study)
    t0 = time.time()
    while run.running() and time.time() - t0 < 900:
        pump(0.5)
    pump(2)
    for w in QtWidgets.QApplication.topLevelWidgets():
        if w.isVisible() and isinstance(w, QtWidgets.QDialog):
            w.close()
    run.close_monitor()
    check(study.State == "Solved", f"the study runs: {study.State}")
    part.ViewObject.Transparency = 75
    tr = RS.make_trajectories(study, [lin])
    tr.Count = 30
    tr.Proxy.refresh(tr)
    pump(1)
    check(bool(tr.DataFile), f"trajectories traced: {tr.Status}")
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    vp = tr.ViewObject.Proxy
    for style in ("Lines", "Lines with arrows", "Pipes", "Arrows", "Spheres"):
        tr.Style = style
        pump(0.8)
        n = len(coords(vp.root))
        check(n >= 1, f"{style}: drawn ({n} coordinate sets)")
        QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, f"style_{style}.png"))

    for style in ("Spheres", "Arrows", "Pipes", "Lines"):
        tr.Style = style
        tr.Animate = True
        pump(0.5)
        if getattr(vp, "_anim", None) is None:
            check(False, f"{style} animated: started")
            continue
        a = coords(vp._anim.root)
        t1 = time.time()
        while time.time() - t1 < 1.0:
            QtWidgets.QApplication.processEvents()
            time.sleep(0.005)
        b = coords(vp._anim.root) if getattr(vp, "_anim", None) else []
        check(a and b and a != b, f"{style} animated: the markers move")
        t2 = time.time()
        for k in range(10):
            vp._anim.frame(0.1 * k)
        per = (time.time() - t2) / 10
        check(per < 0.04, f"{style} animated: a frame takes {1000 * per:.1f} ms")
        QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, f"anim_{style}.png"))
        if style in ("Spheres", "Pipes") and os.environ.get("GWTF_FRAMES"):
            for k in range(40):                      # frames for an animated picture
                pump(0.08)
                QtWidgets.QApplication.primaryScreen().grabWindow(0).save(
                    os.path.join(SHOTS, f"frame_{style}_{k:02d}.png"))
    tr.ViewObject.Visibility = False
    pump(0.5)
    check(getattr(vp, "_timer", None) is None, "hiding the trajectories stops the animation")
    tr.ViewObject.Visibility = True
    pump(0.5)
    check(getattr(vp, "_timer", None) is not None, "showing them starts it again")

    # a new plot: the panel shows at once and the tracing runs behind it
    from freecad.SolidFlow.objects.results import make_trajectories
    from freecad.SolidFlow.objects.study import study_of as _study_of

    t0 = time.time()
    fresh = make_trajectories(_study_of(tr), list(tr.Seeds))
    FreeCADGui.ActiveDocument.setEdit(fresh.Name)
    shown = time.time() - t0
    pump(0.3)
    from freecad.SolidFlow.gui.panels import results as RP
    check(shown < 1.0 and fresh.Name in RP._RUNNING, f"a new plot's panel opens at once ({shown:.2f} s), tracing behind it")
    t0 = time.time()
    while fresh.Name in RP._RUNNING and time.time() - t0 < 60:
        pump(0.1)
    check(fresh.DataFile and fresh.Status == "Up to date", f"and its trajectories arrive ({fresh.Status})")
    FreeCADGui.Control.closeDialog()
    pump(0.3)
    fresh.Document.removeObject(fresh.Name)

    FreeCADGui.ActiveDocument.setEdit(tr.Name)
    pump(1)
    from freecad.SolidFlow.gui.panels import base, parts
    import gc

    panel = next(o for o in gc.get_objects() if isinstance(o, base.TaskPanel) and not o._closing and o.obj is tr)
    missing = parts.untipped(panel.form)
    check(not missing, f"the panel has a tooltip on every control {[type(w).__name__ for w in missing]}")
    panel.style.setCurrentText("Pipes")
    pump(0.5)
    check(tr.Style == "Pipes", "the panel changes the style live")
    from freecad.SolidFlow.objects.study import study_of

    def stamp():
        path = os.path.join(study_of(tr).CaseFolder, tr.DataFile)
        return os.path.getmtime(path) if os.path.isfile(path) else 0

    before = stamp()
    target = 75 if tr.Count != 75 else 50
    for v in (20, 40, target):                    # sliding: nothing is traced on the way
        panel.count.slider.setValue(panel.count.values.index(v))
        pump(0.1)
    check(tr.Count != target, "the number is not applied while the slider moves")
    pump(0.6)
    check(panel.busy() and panel.status.text.text() == panel.BUSY,
          "it traces in the background, saying so in the panel")
    t0 = time.time()
    while panel.busy() and time.time() - t0 < 60:
        pump(0.1)
    check(tr.Count == target and stamp() != before,
          f"once it rests the trajectories are traced again ({tr.Count})")
    i = panel.size.slider.value()
    panel.size.slider.setValue(min(i + 3, panel.size.slider.maximum()))
    pump(1.0)
    check(float(tr.Size.Value) == panel.size.value() > 0, f"the size slider sets the size ({tr.Size})")
    panel.form.grab().save(os.path.join(SHOTS, "panel.png"))
    panel.accept()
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
