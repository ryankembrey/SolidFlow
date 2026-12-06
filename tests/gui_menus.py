# SPDX-License-Identifier: LGPL-2.1-or-later
"""The 3D view and tree as places to work: SF_ command names, Solid Flow's own right-click
menus in the tree and the 3D view, the playback bar (play, pause, speed, scrubbing a
transient study), Play/Pause Flow, double-click to edit, and hover descriptions.

Run with:  GWTF_SHOTS=/tmp/menus xvfb-run -a -s "-screen 0 1400x950x24" freecad tests/gui_menus.py
"""
import os
import time
import traceback

import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/menus")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "menus.log"), "w")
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
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, name))


def texts(menu):
    out = []
    for a in menu.actions():
        if a.isSeparator():
            continue
        out.append(a.text().replace("&", ""))
        if a.menu() is not None:
            out += ["  " + t for t in texts(a.menu())]
    return out


def popup_then(fn, delay=400):
    """Run fn(menu) on the popup that opens next (a menu's exec_ blocks), then close it."""
    seen = {}

    def look():
        m = QtWidgets.QApplication.activePopupWidget()
        if m is None:
            QtCore.QTimer.singleShot(100, look)
            return
        try:
            seen["texts"] = texts(m)
            fn(m)
        finally:
            m.close()
    QtCore.QTimer.singleShot(delay, look)
    return seen


def tree_widget():
    for w in FreeCADGui.getMainWindow().findChildren(QtWidgets.QTreeWidget):
        if "TreeWidget" in w.metaObject().className() and w.isVisible():
            return w
    return None


def find_item(tree, label):
    it = QtWidgets.QTreeWidgetItemIterator(tree)
    while it.value():
        if it.value().text(0) == label:
            return it.value()
        it += 1
    return None


def main():
    from freecad.SolidFlow import settings
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.gui import commands, contextmenu, hud, menus, run, viewport
    from freecad.SolidFlow.gui.example import make_example
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.objects import study as ST

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    mw = FreeCADGui.getMainWindow()
    mw.resize(1400, 950)
    pump(1)

    # -- names ------------------------------------------------------------------------------
    listed = FreeCADGui.listCommands()
    check(all(n.startswith("SF_") for n in commands.COMMANDS), "every command is named SF_…")
    check(not [n for n in listed if n.startswith("GWTF_")], "no GWTF_ command is left")
    check("SF_PlayPause" in listed and "SF_PlayPause" in commands.MENU,
          "Play / Pause Flow is a command in the Flow menu")
    on_bars = [c for cmds in commands.TOOLBARS.values() for c in cmds if c != "Separator"]
    grouped = [m for _n, _t, _tip, ms in commands.GROUPS for m in ms]
    check(len(on_bars) <= 18 and all(g in listed for g, *_ in commands.GROUPS)
          and all(c in listed for c in on_bars) and set(grouped) <= set(listed),
          f"the toolbars are kept short: {len(on_bars)} buttons, groups behind drop-downs")

    # -- a solved tee ------------------------------------------------------------------------
    study = make_example()
    pump(1)
    FreeCADGui.Control.closeDialog()
    doc = study.Document
    study.Mesh.Level = 1
    study.MaxIterations = 150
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
    check(study.State == "Solved", f"the tee solves: {study.State}")
    for o in doc.Objects:
        if hasattr(o, "DataFile") and o.ViewObject:
            o.ViewObject.Visibility = False
    bc = next(o for o in ST.conditions(study) if o.ConditionType == "Inlet velocity") \
        if any(getattr(o, "ConditionType", "") == "Inlet velocity" for o in ST.conditions(study)) \
        else ST.conditions(study)[0]
    lid = next(o for o in doc.Objects if o.Label == "Lid: Inlet")
    goal = ST.goals(study)[0] if ST.goals(study) else None

    # -- the menus each kind gets ------------------------------------------------------------
    def menu_for(objs, faces=False):
        m = QtWidgets.QMenu()
        ok = menus.fill(m, objs, faces)
        return ok, texts(m)

    ok, t = menu_for([study])
    log("study menu:", t)
    check(ok and t[0].startswith("Edit Study") and any("Run" in x for x in t) and "Add" in t,
          "the study's menu: Edit, Run, Add…")
    ok, t = menu_for([bc])
    log("condition menu:", t)
    check(ok and t[0].startswith("Edit") and any("Change To" in x for x in t), "a condition's menu: Edit, Change To…")
    ok, t = menu_for([lid])
    log("lid menu:", t)
    check(ok and t[0].startswith("Edit"), "a lid's menu starts with Edit")
    if goal is not None:
        ok, t = menu_for([goal])
        check(ok and t[0].startswith("Edit"), "a goal's menu starts with Edit")
    ok, t = menu_for([])
    log("empty menu:", t)
    check(ok and any("Run" in x for x in t) and any("Results" in x for x in t),
          "empty space: Check, Run, Results")
    tee = doc.getObject("Tee")
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(doc.Name, tee.Name, "Face1")
    ok, t = menu_for(FreeCADGui.Selection.getSelection(), faces=True)
    log("faces menu:", t)
    check(ok and any("Inlet" in x for x in t) and any("Goal" in x for x in t), "picked faces: Inlet, Outlet, Wall, Goal…")
    FreeCADGui.Selection.clearSelection()

    # -- the tree: a menu of Solid Flow's own ----------------------------------------------
    tree = tree_widget()
    check(tree is not None, "the tree is found")
    item = find_item(tree, bc.Label) if tree else None
    check(item is not None, f"the condition is in the tree: {bc.Label}")
    if item is not None:
        tree.scrollToItem(item)
        pump(0.2)
        pos = tree.visualItemRect(item).center()
        seen = popup_then(lambda m: shot("tree_menu.png"))
        ev = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Mouse, pos, tree.viewport().mapToGlobal(pos))
        QtWidgets.QApplication.sendEvent(tree.viewport(), ev)
        pump(0.3)
        got = seen.get("texts", [])
        log("tree menu:", got)
        check(bool(got) and got[0].startswith("Edit") and not any("Recompute" in x for x in got),
              "a Solid Flow item's tree menu is Solid Flow's own (no Recompute, Expand…)")
        check(FreeCADGui.Selection.getSelection() == [bc], "right-click selects the item it is on")
    FreeCADGui.Selection.clearSelection()

    # -- the 3D view: Solid Flow's entries on top of FreeCAD's menu --------------------------
    real = contextmenu.under_cursor
    contextmenu.under_cursor = lambda: bc
    try:
        contextmenu.view_context()
        m = QtWidgets.QMenu(mw)
        m.addAction("FreeCAD's own entry")
        m.popup(mw.mapToGlobal(QtCore.QPoint(500, 400)))
        pump(0.3)
        t = texts(m)
        log("view menu:", t)
        check(t and t[0].startswith("Edit") and t[-1] == "FreeCAD's own entry",
              "the 3D view's menu: the condition's entries first, then FreeCAD's")
        m.close()
    finally:
        contextmenu.under_cursor = real

    # -- faces stand for what is set on them ------------------------------------------------
    check(viewport.owner_of_face(tee, "Face999") is None, "a face nothing is set on stands for nothing")
    check(viewport.condition_on_lid(lid) is bc, "a lid stands for the condition set on it")
    tip = viewport.describe(bc)
    log("tooltip:", tip)
    check(bc.Label in tip and "Double-click" in tip, "hovering a condition says what it is")

    # -- double-click to edit ---------------------------------------------------------------
    from freecad.SolidFlow.results import legend

    view = FreeCADGui.ActiveDocument.ActiveView
    gv = legend._active_graphics_view()
    real_target = viewport.target_under_cursor
    viewport.target_under_cursor = lambda: bc
    try:
        vp_widget = gv.viewport()
        p = QtCore.QPointF(vp_widget.width() / 2, vp_widget.height() / 2)
        ev = QtGui.QMouseEvent(QtCore.QEvent.MouseButtonDblClick, p, vp_widget.mapToGlobal(p.toPoint()),
                               QtCore.Qt.LeftButton, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
        QtWidgets.QApplication.sendEvent(vp_widget, ev)
        pump(0.5)
        dlg = FreeCADGui.Control.activeDialog()
        edited = FreeCADGui.ActiveDocument.getInEdit()
        check(dlg and edited is not None and edited.Object is bc, "double-click on a condition opens its panel")
        FreeCADGui.Control.closeDialog()
        FreeCADGui.ActiveDocument.resetEdit()
        pump(0.3)
        check(study.State == "Solved", f"looking at a condition leaves the results up to date: {study.State}")
    finally:
        viewport.target_under_cursor = real_target

    # -- the playback bar --------------------------------------------------------------------
    check(hud.bar() is None, "no playback bar without trajectories")
    tr = RS.make_trajectories(study, [lid])
    tr.Count = 40
    tr.Style = "Spheres"
    tr.Animate = True
    tr.Proxy.refresh(tr)
    tee.ViewObject.Transparency = 75
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    pump(1.2)
    bar = hud.bar()
    vp = tr.ViewObject.Proxy
    if bar is None:
        try:
            hud._hud._refresh()
        except Exception:  # noqa: BLE001
            log(traceback.format_exc())
        log("graphics view:", legend._active_graphics_view(), "shown:", commands.shown_trajectories())
    check(bar is not None, "the playback bar shows with trajectories in view")
    check(vp.playing, "the markers play")
    if bar is not None:
        r = bar.geometry()
        host = bar.parentWidget().rect()
        check(abs(r.center().x() - host.center().x()) <= 2 and host.bottom() - r.bottom() < 40,
              f"the bar sits at the foot of the view, centred: {r} in {host}")
        check(not bar.slider.isVisible(), "a steady study has no time scrubber")
        shot("playback_bar.png")
        bar.grab().save(os.path.join(SHOTS, "playback_bar_close.png"))

        bar.play.click()
        pump(0.3)
        c0 = vp._clock
        pump(0.6)
        check(not vp.playing and abs(vp._clock - c0) < 1e-9, "pause: the markers stand still")
        pump(0.6)
        check(bar.play.property("playing") is False, "the button shows Play while paused")
        bar.play.click()
        pump(0.3)
        c1 = vp._clock
        pump(0.6)
        check(vp.playing and vp._clock > c1, "play: the markers move again")
        anim = vp._anim
        t_full = time.time()
        while not anim.full and time.time() - t_full < 20:
            pump(0.2)
        check(anim.frames >= 24 and anim.full,
              f"one cycle is kept after {time.time() - t_full:.1f} s: {len(anim.kept)} of {anim.frames} frames")
        ticks, t3 = 0, time.time()
        real_frame = anim.frame

        def counting(sec):
            nonlocal ticks
            ticks += 1
            return real_frame(sec)
        anim.frame = counting
        drawn_before = len(anim.kept)
        pump(1.0)
        anim.frame = real_frame
        rate = ticks / (time.time() - t3)
        log(f"kept playback: {rate:.0f} ticks a second")
        check(len(anim.kept) == drawn_before and rate > 25, f"playing from kept frames, {rate:.0f} a second")
        bar.set_speed(0.25)
        pump(0.3)
        check(vp._anim.frames > 80 or vp._anim.frames == vp._anim.frames_for(0.25),
              f"¼× speed keeps more frames: {vp._anim.frames}")
        bar.set_speed(1.0)
        bar.set_speed(2.0)
        c2 = vp._clock
        t2 = time.monotonic()
        pump(1.0)
        rate = (vp._clock - c2) / (time.monotonic() - t2)
        check(abs(vp.speed_factor - 2.0) < 1e-9 and 1.4 < rate < 2.4, f"2× speed: the clock runs at {rate:.2f}")
        bar.set_speed(1.0)

    # a new number of trajectories shows at once (the data file keeps its name)
    before = len(vp._anim.paths)
    tr.Count = 25
    tr.Proxy.refresh(tr)
    pump(0.5)
    check(vp._anim is not None and len(vp._anim.paths) == 25 != before,
          f"Update with a new number redraws: {before} -> {len(vp._anim.paths) if vp._anim else None}")
    vp = tr.ViewObject.Proxy

    FreeCADGui.runCommand("SF_PlayPause")
    pump(0.3)
    check(not vp.playing, "SF_PlayPause pauses")
    ok, t = menu_for([])
    check(any("Play Flow" in x for x in t), "empty space offers Play Flow while paused")
    FreeCADGui.runCommand("SF_PlayPause")
    pump(0.3)
    check(vp.playing, "SF_PlayPause plays again")
    ok, t = menu_for([tr])
    log("trajectories menu:", t)
    check(any(x == "Pause" for x in t) and any("Export Animation" in x for x in t),
          "a playing plot's menu: Pause, Export Animation")

    # -- scrubbing a transient study's saved moments ----------------------------------------
    # The tee is steady: give it saved moments to show the scrubber, and record what the bar
    # asks for instead of sampling moments the tee does not have.
    import freecad.SolidFlow.objects.study as STm

    real_show, real_transient = STm.show_result_time, STm.is_transient
    STm.show_result_time = lambda s, refresh=False: None
    STm.is_transient = lambda s: True
    try:
        ST.set_enum(study, "ResultTime", [ST.LATEST, "0.1", "0.2", "0.3"], ST.LATEST)
        pump(1.0)
        bar = hud.bar()
        log("saved moments:", hud._transient_times(study))
        check(bar is not None and bar.slider.isVisible() and bar.slider.maximum() == 2,
              "a transient study gets a time scrubber over its saved moments")
        if bar is not None:
            check(bar.time.text() == "t = 0.3 s", f"it starts at the latest: {bar.time.text()}")
            shot("playback_bar_transient.png")
            bar.grab().save(os.path.join(SHOTS, "playback_bar_transient_close.png"))
            bar.step(-1)
            pump(0.4)
            check(study.ResultTime == "0.2" and bar.time.text() == "t = 0.2 s", f"step back: {study.ResultTime}")
            bar.slider.setValue(0)              # a click on the groove, the wheel, the keys
            pump(0.6)
            check(study.ResultTime == "0.1", f"sliding: {study.ResultTime}")
            bar.step(5)
            pump(0.4)
            check(study.ResultTime == ST.LATEST, f"stepping past the end stops at the latest: {study.ResultTime}")
            check(not bar.forward.isEnabled() and bar.back.isEnabled(), "at the latest only back is offered")
    finally:
        STm.show_result_time, STm.is_transient = real_show, real_transient
        ST.set_enum(study, "ResultTime", [ST.LATEST], ST.LATEST)

    tr.ViewObject.Visibility = False
    pump(1.0)
    check(hud.bar() is None, "hiding the trajectories hides the bar")

    # -- a face stands for the condition set on it -----------------------------------------
    from freecad.SolidFlow.foam import spec as S

    wall = ST.make_condition(study, S.WALL, [(tee, ("Face1",))])
    doc.recompute()
    check(viewport.owner_of_face(tee, "Face1") is wall, "a face with a wall on it stands for the wall")
    check(viewport.owner_of_face(tee, "Face2") is not wall, "another face does not")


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
