# SPDX-License-Identifier: LGPL-2.1-or-later
"""The 0.9 conveniences: the example study, the study checklist and its fixes, quick
inlet/outlet/wall from picked faces, names that follow the settings but keep yours, tree
badges, run progress in the status bar, the value under the cursor, Show Only / See-Through /
Show Labels / Capture Plots, and the preferences page.

Run with:  GWTF_SHOTS=/tmp/ux xvfb-run -a -s "-screen 0 1400x950x24" freecad tests/gui_ux.py
"""
import os
import time
import traceback

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/ux")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "ux.log"), "w")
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


def close_dialog():
    if FreeCADGui.Control.activeDialog():
        FreeCADGui.Control.closeDialog()
    pump(0.3)


def shot(name):
    pump(0.5)
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, name))


def panel(cls):
    import gc

    return next((o for o in gc.get_objects() if isinstance(o, cls) and not o._closing), None)


def main():
    from freecad.SolidFlow import settings
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.gui import badges, commands, glyphs, preferences, run
    from freecad.SolidFlow.gui.panels import checklist, parts
    from freecad.SolidFlow.gui.panels.condition import ConditionPanel
    from freecad.SolidFlow.objects import check as C
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.objects import study as ST

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)
    p = settings.params()
    for k in ("DefaultMeshLevel", "DefaultCores"):
        p.RemInt(k)
    p.RemBool("ValueHover")
    p.SetBool("ShowLabels", True)
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    FreeCADGui.getMainWindow().resize(1400, 950)
    pump(1)

    # -- preferences page -----------------------------------------------------------------
    page = preferences.PreferencesPage()
    page.loadSettings()
    check(page.level.currentData() == 3 and page.cores.value() == 0 and page.hover.isChecked(),
          "preferences load the defaults")
    page.form.resize(520, 400)
    page.form.show()
    pump(0.5)
    page.form.grab().save(os.path.join(SHOTS, "preferences.png"))
    page.form.hide()
    page.level.setCurrentIndex(page.level.findData(1))
    page.cores.setValue(2)
    page.speed.setValue(2.5)
    page.saveSettings()
    doc0 = FreeCAD.newDocument("Prefs")
    import Part

    box = doc0.addObject("Part::Feature", "Box")
    box.Shape = Part.makeBox(10, 10, 10)
    s0 = ST.make_study(doc0, [box], "Prefs study")
    check(s0.Mesh.Level == 1 and "Level 1" in s0.Mesh.Label and s0.Cores == 2,
          f"a new study takes the preferred mesh level and cores: {s0.Mesh.Level}, {s0.Mesh.Label}, {s0.Cores}")

    # -- checklist on a study with nothing set --------------------------------------------
    items = C.checks(s0, deep=False)
    titles = {c.title: c for c in items}
    log("checks:", [(c.title, c.state, c.action) for c in items])
    check(C.blocking(items), "an empty study is blocked")
    check(any(c.action == "inlet" for c in items) and any(c.action == "outlet" for c in items),
          "the checklist offers to add an inlet and an outlet")
    run.run_study(s0)
    pump(0.8)
    cl = panel(checklist.ChecklistPanel)
    check(cl is not None and FreeCADGui.Control.activeDialog(), "running an unready study opens the checklist")
    if cl is not None:
        check(not cl.run_btn.isEnabled(), "the checklist's Run is off while something is missing")
        inlet = next(c for c in cl.items if c.action == "inlet")
        cl._act(inlet)
        pump(0.8)
        cp = panel(ConditionPanel)
        check(cp is not None and cp.obj.ConditionType == S.INLET_VELOCITY, "the checklist's Add Inlet opens an inlet")
        shot("checklist_fix.png")
    close_dialog()
    p.SetInt("DefaultMeshLevel", 3)
    p.SetInt("DefaultCores", 0)
    FreeCAD.closeDocument(doc0.Name)
    pump(0.3)

    # -- example ---------------------------------------------------------------------------
    FreeCADGui.runCommand("SF_Example")
    pump(1.5)
    doc = FreeCAD.ActiveDocument
    study = next(o for o in doc.Objects if getattr(o, "Proxy", None).__class__.__name__ == "Study")
    conds = ST.conditions(study)
    check(doc.Name.startswith("TeeExample") and len(conds) == 3 and ST.goals(study),
          f"the example has a tee, three conditions and a goal: {[c.Label for c in conds]}")
    check(any("Inlet Velocity" in c.Label for c in conds), "conditions are named after their settings")
    outs = sorted(c.Label for c in conds if c.ConditionType == S.OUTLET_PRESSURE)
    check(outs[1] == outs[0] + " 2", f"a second outlet like the first is numbered plainly: {outs}")
    cl = panel(checklist.ChecklistPanel)
    check(cl is not None, "the example opens the checklist")
    if cl is not None:
        ready = next((c for c in cl.items if c.title == "Ready to run"), None)
        check(ready is not None and ready.state == C.OK, f"the example is ready to run: {ready}")
        check(cl.run_btn.isEnabled(), "Run is on in the checklist")
    shot("example_checklist.png")
    close_dialog()

    # -- names follow the settings unless you renamed them --------------------------------
    inlet = next(c for c in conds if c.ConditionType == S.INLET_VELOCITY)
    inlet.Velocity = FreeCAD.Units.Quantity("2 m/s")
    inlet.Proxy.relabel(inlet)
    check("2 m/s" in inlet.Label, f"the inlet's name follows its speed: {inlet.Label}")
    inlet.Label = "Cold water in"
    inlet.Velocity = FreeCAD.Units.Quantity("1 m/s")
    inlet.Proxy.relabel(inlet)
    check(inlet.Label == "Cold water in", f"a name you typed stays: {inlet.Label}")

    # -- quick conditions from picked faces ------------------------------------------------
    part = doc.getObject("Tee")
    wall_face = next(f"Face{i + 1}" for i, f in enumerate(part.Shape.Faces)
                     if "Cylinder" in type(f.Surface).__name__)
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(doc.Name, part.Name, wall_face)
    kinds = commands.selection_kinds()
    check("faces" in kinds, f"picked faces are recognised: {kinds}")
    FreeCADGui.runCommand("SF_AddWall")
    pump(0.8)
    cp = panel(ConditionPanel)
    check(cp is not None and cp.obj.ConditionType == S.WALL and cp.obj.References
          and cp.obj.References[0][1][0] == wall_face, "Wall from the right-click puts a wall on the picked face")
    shot("quick_wall.png")
    if cp is not None:
        wall = cp.obj
        FreeCADGui.Control.closeDialog()
        pump(0.3)
        doc.removeObject(wall.Name)
    FreeCADGui.Selection.clearSelection()
    close_dialog()

    # -- fit_combo -------------------------------------------------------------------------
    cb = QtWidgets.QComboBox()
    cb.addItems(["A", "A rather long item that wants room"])
    parts.fit_combo(cb)
    check(cb.minimumContentsLength() >= 20, f"combos are as wide as their longest item: {cb.minimumContentsLength()}")

    # -- run with the monitor put away -----------------------------------------------------
    study.Mesh.Level = 1
    study.MaxIterations = 150
    doc.recompute()
    run.run_study(study, force=True)
    pump(1)
    check(badges.study_badge(study) == "running", f"the study shows a running badge: {badges.study_badge(study)}")
    run.close_monitor()
    pump(3)
    bar = FreeCADGui.getMainWindow().statusBar()
    texts = []
    t0 = time.time()
    while run.running() and time.time() - t0 < 900:
        pump(0.5)
        t = bar.currentMessage()
        if t and (not texts or texts[-1] != t):
            texts.append(t)
    pump(2)
    log("status bar:", texts[:3], "…", texts[-2:])
    check(any("iteration" in t for t in texts), "the status bar follows the run while the monitor is away")
    for w in QtWidgets.QApplication.topLevelWidgets():
        if w.isVisible() and isinstance(w, QtWidgets.QDialog):
            w.close()
    run.close_monitor()
    check(study.State == "Solved", f"the example runs: {study.State}")
    check(badges.study_badge(study) == "solved", f"a solved badge: {badges.study_badge(study)}")
    path = study.ViewObject.Proxy.getIcon()
    check(path.endswith("Study_solved.png") and os.path.isfile(path), f"the tree icon carries the badge: {path}")
    study.Mesh.Level = 2
    check(study.State == "Out of date" and badges.study_badge(study) == "stale",
          "changing the mesh marks the study out of date")
    study.Mesh.Level = 1
    study.State = "Solved"

    # -- plots: value under the cursor, show only, see-through, capture -------------------
    cut = RS.make_cut_plot(study, FreeCAD.Vector(80, 0, 0), FreeCAD.Vector(0, 0, 1))
    srf = RS.make_surface_plot(study)
    for o in (cut, srf):
        o.Proxy.refresh(o)
    pump(1)
    hov = getattr(cut.ViewObject.Proxy, "hover", None)
    check(hov is not None and len(hov[0]) > 0, "a cut plot keeps its points for the cursor read-out")
    if hov is not None and len(hov[0]):
        pt = FreeCAD.Vector(*[float(x) for x in hov[0][len(hov[0]) // 2]])
        val = RS.value_at(cut, pt)
        log("value at", pt, val)
        check(val is not None, f"the value under the cursor is found: {val}")
    check(badges.plot_badge(cut) is None, f"an up-to-date plot has no badge: {cut.Status}")
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(cut)
    FreeCADGui.runCommand("SF_ShowOnlyPlot")
    pump(0.3)
    check(cut.ViewObject.Visibility and not srf.ViewObject.Visibility, "Show Only This Plot hides the others")
    before = part.ViewObject.Transparency
    FreeCADGui.runCommand("SF_SeeThrough")
    pump(0.3)
    see = part.ViewObject.Transparency
    FreeCADGui.runCommand("SF_SeeThrough")
    pump(0.3)
    check(see >= 80 and part.ViewObject.Transparency == before,
          f"See-Through makes the part clear and back: {before} → {see} → {part.ViewObject.Transparency}")
    FreeCADGui.Selection.clearSelection()
    srf.ViewObject.Visibility = True
    folder = os.path.join(SHOTS, "pictures")
    from freecad.SolidFlow.gui import capture

    capture.capture_plots(study, folder)
    pump(0.5)
    files = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    plots = [o for o in doc.Objects if o.TypeId.startswith("App::FeaturePython") and hasattr(o, "Status")
             and ST.study_of(o) is study and "Plot" in o.Label]
    check(len(files) == len(plots) >= 2 and all("  " not in f for f in files),
          f"Capture Plots saves one picture per plot: {files}")
    check(cut.ViewObject.Visibility and srf.ViewObject.Visibility, "Capture Plots puts the visibilities back")

    # -- labels -----------------------------------------------------------------------------
    lid = next(o for o in doc.Objects if o.Label == "Lid: Inlet")
    lab = lid.ViewObject.Proxy.label
    FreeCADGui.runCommand("SF_ShowLabels")
    pump(0.3)
    off = not glyphs.labels_on()
    shot("labels_off.png")
    FreeCADGui.runCommand("SF_ShowLabels")
    pump(0.3)
    check(off and glyphs.labels_on() and lab is not None, "Show Labels switches the tags off and on")
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    shot("labels_on.png")

    # -- undo names --------------------------------------------------------------------------
    names = doc.UndoNames
    log("undo:", names[:6])
    check(any(n.startswith("Add ") for n in names), f"undo steps say what they did: {names[:4]}")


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
