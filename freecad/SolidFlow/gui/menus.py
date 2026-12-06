# SPDX-License-Identifier: LGPL-2.1-or-later
"""Right-click menus that fit what was clicked: a study, a condition, a lid, a goal, a plot,
a region, a folder, faces or a body of the part, or empty space.

The tree's menu for Solid Flow items is replaced outright (see :mod:`.contextmenu`); in the 3D
view these entries go above FreeCAD's own view entries. Both come from :func:`fill`.
"""

from __future__ import annotations

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from ..foam import spec as S
from ..objects import regions as R
from ..objects import study as ST
from ..objects.base import icon, type_of

RESULT_TYPES = ("GWTF_CutPlot", "GWTF_SurfacePlot", "GWTF_Isosurface", "GWTF_Trajectories", "GWTF_Probes",
                "GWTF_XYPlot")
SETUP_TYPES = ("GWTF_BoundaryCondition", "GWTF_Lid", "GWTF_Goal", "GWTF_Refinement", R.POROUS_TYPE,
               R.ROTATING_TYPE)
INTERNAL_BC = list(S.BC_TYPES)
EXTERNAL_BC = [S.WALL, S.SLIP_WALL, S.SYMMETRY]


# -- building blocks ----------------------------------------------------------------------------
def _action(menu, text, icon_name=None, fn=None, tip="", checked=None, enabled=True, bold=False):
    a = QtGui.QAction(text, menu)
    if icon_name:
        a.setIcon(QtGui.QIcon(icon(icon_name)))
    if tip:
        a.setToolTip(tip)
    if checked is not None:
        a.setCheckable(True)
        a.setChecked(bool(checked))
    a.setEnabled(bool(enabled))
    if bold:
        f = a.font()
        f.setBold(True)
        a.setFont(f)
    if fn is not None:
        a.triggered.connect(lambda _c=False: _run(fn))
    menu.addAction(a)
    return a


def _run(fn):
    """Menu actions run after the menu has closed, so a panel they open gets the focus."""
    QtCore.QTimer.singleShot(0, fn)


def _command(menu, name, text=None, study=None):
    """A Solid Flow command as a menu entry: its icon, text, tip and whether it can run now.
    With *study*, that study becomes the active one first (the command acts on it)."""
    from . import commands

    cmd = commands.INSTANCES.get(name)
    if cmd is None:
        return None
    res = cmd.GetResources()

    def go():
        if study is not None:
            commands.set_active(study)
        FreeCADGui.runCommand(name)

    a = QtGui.QAction(QtGui.QIcon(res.get("Pixmap", "")), text or res.get("MenuText", name), menu)
    a.setToolTip(res.get("ToolTip", ""))
    try:
        if study is not None:
            commands.set_active(study)
        a.setEnabled(bool(cmd.IsActive()))
    except Exception:  # noqa: BLE001 - a menu never fails
        a.setEnabled(False)
    a.triggered.connect(lambda _c=False: _run(go))
    menu.addAction(a)
    return a


def _submenu(menu, title, icon_name=None):
    sub = menu.addMenu(QtGui.QIcon(icon(icon_name)) if icon_name else QtGui.QIcon(), title)
    sub.setToolTipsVisible(True)
    return sub


def _edit(obj):
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.ActiveDocument.setEdit(obj.Name)


def _toggle_visible(objs):
    on = not all(o.ViewObject.Visibility for o in objs if o.ViewObject)
    for o in objs:
        if o.ViewObject:
            o.ViewObject.Visibility = on


def _delete(objs):
    doc = objs[0].Document
    FreeCADGui.Selection.clearSelection()
    for o in objs:
        FreeCADGui.Selection.addSelection(doc.Name, o.Name)
    FreeCADGui.runCommand("Std_Delete")


def _rename(obj):
    text, ok = QtWidgets.QInputDialog.getText(FreeCADGui.getMainWindow(), "Rename", "Name:", text=obj.Label)
    if ok and text.strip():
        obj.Document.openTransaction("Rename")
        obj.Label = text.strip()
        obj.Document.commitTransaction()


def _select_refs(obj):
    """Select the faces an object applies to, in the 3D view."""
    FreeCADGui.Selection.clearSelection()
    for src, subs in getattr(obj, "References", []) or []:
        for sub in subs or ("",):
            FreeCADGui.Selection.addSelection(src.Document.Name, src.Name, sub)


def _visibility_entry(menu, objs):
    shown = all(o.ViewObject.Visibility for o in objs if o.ViewObject)
    _action(menu, "Hide" if shown else "Show", None, lambda: _toggle_visible(objs),
            "Hide or show in the 3D view (Space)")


def _tail(menu, objs, renamable=True, deletable=True):
    """Hide/Show, Rename, Delete: the end of most menus."""
    menu.addSeparator()
    _visibility_entry(menu, objs)
    if renamable and len(objs) == 1:
        _action(menu, "Rename…", None, lambda: _rename(objs[0]), "Give it a new name (F2 in the tree)")
    if deletable:
        _action(menu, "Delete", None, lambda: _delete(objs), "Delete (Del)")


# -- by kind ------------------------------------------------------------------------------------
def _study_menu(menu, study):
    from . import commands, run

    _action(menu, "Edit Study…", "Study", lambda: _edit(study), "Name, turbulence model, time, heat "
            "transfer, concentration", bold=True)
    menu.addSeparator()
    if run.running():
        _command(menu, "SF_Stop")
        _command(menu, "SF_Monitor")
    else:
        _command(menu, "SF_CheckStudy", study=study)
        _command(menu, "SF_Run", study=study)
        if run.can_continue(study):
            _command(menu, "SF_Continue", study=study)
        _command(menu, "SF_PreviewMesh", study=study)
        _command(menu, "SF_MeshCheck", study=study)
    menu.addSeparator()
    add = _submenu(menu, "Add", "BoundaryCondition")
    external = ST.is_external(study)
    for name in (() if external else ("SF_AddInlet", "SF_AddOutlet")) + ("SF_AddWall",):
        _command(add, name, study=study)
    if not external:
        _command(add, "SF_Lid", study=study)
    add.addSeparator()
    _command(add, "SF_Goal", study=study)
    _command(add, "SF_Refinement", study=study)
    if not external:
        add.addSeparator()
        _command(add, "SF_Porous", study=study)
        _command(add, "SF_Rotating", study=study)
        _command(add, "SF_Particles", study=study)
    _results_submenu(menu, study)
    menu.addSeparator()
    _command(menu, "SF_Clone", study=study)
    _command(menu, "SF_Compare", study=study)
    _command(menu, "SF_Sweep", study=study)
    if commands.active_study(quiet=True) is not study:
        _action(menu, "Set as Active Study", "Study", lambda: commands.set_active(study),
                "Toolbar commands act on this study")
    if study.CaseFolder:
        folder = study.CaseFolder
        _action(menu, "Open Case Folder", None,
                lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder)),
                "Show the OpenFOAM case in your file manager")
    _tail(menu, [study])


def _results_submenu(menu, study):
    res = _submenu(menu, "Results", "CutPlot")
    res.setEnabled(getattr(study, "State", "") == "Solved")
    for name in ("SF_CutPlot", "SF_SurfacePlot", "SF_Isosurface", "SF_Trajectories", "SF_Probes", "SF_XYPlot"):
        _command(res, name, study=study)
    res.addSeparator()
    for name in ("SF_GoalTable", "SF_Report", "SF_ResultTime", "SF_UpdateResults", "SF_ParaView"):
        _command(res, name, study=study)
    return res


def _condition_menu(menu, objs):
    bc = objs[0]
    study = ST.study_of(bc)
    _action(menu, "Edit…", "BoundaryCondition", lambda: _edit(bc), "Change the condition", bold=True)
    if len(objs) == 1:
        change = _submenu(menu, "Change To", "BoundaryCondition")
        for t in (EXTERNAL_BC if ST.is_external(study) else INTERNAL_BC):
            def to(t=t):
                bc.Document.openTransaction("Change condition type")
                bc.ConditionType = t
                bc.Proxy.relabel(bc)
                bc.Document.commitTransaction()
                bc.Document.recompute()
            _action(change, t, None, to, checked=bc.ConditionType == t)
        _action(menu, "Select Its Faces", None, lambda: _select_refs(bc), "Highlight the faces it is on")
    _tail(menu, objs)


def _lid_menu(menu, objs):
    lid = objs[0]
    study = ST.study_of(lid)
    _action(menu, "Edit…", "Lid", lambda: _edit(lid), "Change the faces or edges it covers", bold=True)
    make = _submenu(menu, "Make", "Inlet")
    for name in ("SF_AddInlet", "SF_AddOutlet", "SF_AddWall"):
        _command(make, name, study=study)
    _command(menu, "SF_LeakCheck", study=study)
    _tail(menu, objs)


def _goal_menu(menu, objs):
    goal = objs[0]
    study = ST.study_of(goal)
    _action(menu, "Edit…", "Goal", lambda: _edit(goal), "Change what is measured", bold=True)

    def toggle():
        on = not all(g.UseForConvergence for g in objs)
        for g in objs:
            g.UseForConvergence = on
    _action(menu, "Decides When the Run Is Finished", None, toggle,
            "The run stops once every goal with this ticked has settled",
            checked=all(g.UseForConvergence for g in objs))
    _command(menu, "SF_GoalTable", study=study)
    menu.addSeparator()
    _action(menu, "Delete", None, lambda: _delete(objs), "Delete (Del)")


def _plot_menu(menu, objs):
    from . import commands

    plot = objs[0]
    study = ST.study_of(plot)
    t = type_of(plot)
    _action(menu, "Edit…", plot.ViewObject.Proxy.ICON if plot.ViewObject else None, lambda: _edit(plot),
            "Change what the plot shows", bold=True)
    if len(objs) == 1 and hasattr(plot, "Quantity"):
        from ..objects.results import result_quantities

        show = _submenu(menu, "Show", None)
        for q in result_quantities(plot):
            def pick(q=q):
                plot.Quantity = q
                plot.Document.recompute()
            _action(show, q, None, pick, checked=plot.Quantity == q)
    if t == "GWTF_Trajectories":
        vp = plot.ViewObject.Proxy if plot.ViewObject else None
        if vp is not None and getattr(vp, "animated", False):
            _action(menu, "Pause" if vp.playing else "Play", "Pause" if vp.playing else "Play",
                    lambda: commands.play_pause([plot]), "Pause or play the moving markers")

        def animate():
            plot.Animate = not plot.Animate
            plot.Document.recompute()
        _action(menu, "Animate", None, animate, "Markers carried along at the flow's speed", checked=plot.Animate)
        _action(menu, "Export Animation…", "Video", lambda: commands.export_animation(plot),
                "Save the animation as a GIF or an MP4")
    menu.addSeparator()
    _action(menu, "Show Only This Plot" if len(objs) == 1 else "Show Only These Plots", None,
            lambda: commands.show_only(*objs), "Hide the study's other plots")
    _command(menu, "SF_SeeThrough", study=study)
    _command(menu, "SF_CapturePlots", study=study)
    if any(str(getattr(o, "Status", "")).startswith(("Out", "Mesh")) or "update" in str(getattr(o, "Status", "")).lower()
           for o in objs):
        _command(menu, "SF_UpdateResults", study=study)
    _tail(menu, objs)


def _region_menu(menu, objs):
    obj = objs[0]
    _action(menu, "Edit…", "Porous" if type_of(obj) == R.POROUS_TYPE else "Rotating", lambda: _edit(obj),
            "Change the region", bold=True)
    body = getattr(obj, "Body", None)
    if body is not None and body.ViewObject is not None:
        _action(menu, "Hide Its Body" if body.ViewObject.Visibility else "Show Its Body", None,
                lambda: _toggle_visible([body]), f"{body.Label}: the body that outlines the region")
    menu.addSeparator()
    if len(objs) == 1:
        _action(menu, "Rename…", None, lambda: _rename(obj), "Give it a new name")
    _action(menu, "Delete", None, lambda: _delete(objs), "Delete (Del)")


def _folder_menu(menu, folder):
    study = ST.study_of(folder)
    if study is None:
        return
    if folder is getattr(study, "Conditions", None):
        for name in ("SF_AddInlet", "SF_AddOutlet", "SF_AddWall", "SF_BoundaryCondition"):
            _command(menu, name, study=study)
        if not ST.is_external(study):
            menu.addSeparator()
            _command(menu, "SF_Porous", study=study)
            _command(menu, "SF_Rotating", study=study)
    elif folder is getattr(study, "Goals", None):
        _command(menu, "SF_Goal", study=study)
        _command(menu, "SF_GoalTable", study=study)
    elif folder is getattr(study, "Results", None):
        for name in ("SF_CutPlot", "SF_SurfacePlot", "SF_Isosurface", "SF_Trajectories", "SF_Probes", "SF_XYPlot"):
            _command(menu, name, study=study)
        menu.addSeparator()
        _command(menu, "SF_UpdateResults", study=study)
        plots = [o for o in folder.Items if type_of(o) in RESULT_TYPES]
        if plots:
            _action(menu, "Hide All Plots", None, lambda: [setattr(p.ViewObject, "Visibility", False)
                                                           for p in plots if p.ViewObject],
                    "Hide every plot of the study")
    else:
        _study_menu(menu, study)


def _other_menu(menu, obj):
    """The study's own settings objects: fluid region, fluid, mesh, domain, solids."""
    study = ST.study_of(obj)
    t = type_of(obj)
    _action(menu, "Edit…", obj.ViewObject.Proxy.ICON if obj.ViewObject and hasattr(obj.ViewObject.Proxy, "ICON")
            else None, lambda: _edit(obj), "Change its settings", bold=True)
    if t == "GWTF_FluidVolume":
        _command(menu, "SF_LeakCheck", study=study)
    elif t == "GWTF_Mesh":
        _command(menu, "SF_PreviewMesh", study=study)
        _command(menu, "SF_Refinement", study=study)
    menu.addSeparator()
    _visibility_entry(menu, [obj])


def _faces_menu(menu, study):
    external = ST.is_external(study)
    for name in (() if external else ("SF_AddInlet", "SF_AddOutlet")) + ("SF_AddWall",):
        _command(menu, name, study=study)
    if not external:
        _command(menu, "SF_Lid", study=study)
    menu.addSeparator()
    _command(menu, "SF_Goal", study=study)
    _command(menu, "SF_Refinement", study=study)


def _play_entry(menu):
    """Play or Pause for the flow trajectories in view, named for what it will do."""
    from . import commands

    shown = commands.shown_trajectories()
    if not shown:
        return
    playing = any(getattr(o.ViewObject.Proxy, "animated", False) and o.ViewObject.Proxy.playing for o in shown)
    _action(menu, "Pause Flow" if playing else "Play Flow", "Pause" if playing else "Play",
            lambda: commands.play_pause(shown), "Pause or play the moving markers of the trajectories in view")


def _empty_menu(menu, study):
    from . import run

    if run.running():
        _command(menu, "SF_Stop")
        _command(menu, "SF_Monitor")
    else:
        _command(menu, "SF_CheckStudy", study=study)
        _command(menu, "SF_Run", study=study)
        _command(menu, "SF_PreviewMesh", study=study)
    if getattr(study, "State", "") == "Solved":
        _results_submenu(menu, study)
        if ST.is_transient(study):
            _command(menu, "SF_ResultTime", study=study)
    _play_entry(menu)
    menu.addSeparator()
    _command(menu, "SF_ShowLabels", study=study)
    _command(menu, "SF_SeeThrough", study=study)


# -- entry point ------------------------------------------------------------------------------------
def fill(menu: QtWidgets.QMenu, objs: list, faces: bool = False) -> bool:
    """Fill *menu* for *objs* (the selected objects, or what is under the cursor). *faces*:
    faces of the user's part are selected. Returns False when there is nothing to offer."""
    from . import commands

    menu.setToolTipsVisible(True)
    doc = FreeCAD.ActiveDocument
    if doc is None or not ST.studies(doc):
        return False
    kinds = {type_of(o) for o in objs}
    first = objs[0] if objs else None
    if first is not None and len(kinds) == 1:
        t = type_of(first)
        if t == "GWTF_Study":
            _study_menu(menu, first)
        elif t == "GWTF_BoundaryCondition":
            _condition_menu(menu, objs)
        elif t == "GWTF_Lid":
            _lid_menu(menu, objs)
        elif t == "GWTF_Goal":
            _goal_menu(menu, objs)
        elif t in RESULT_TYPES:
            _plot_menu(menu, objs)
        elif t in (R.POROUS_TYPE, R.ROTATING_TYPE):
            _region_menu(menu, objs)
        elif t == "GWTF_Folder":
            _folder_menu(menu, first)
        elif t.startswith("GWTF_"):
            _other_menu(menu, first)
        elif faces:
            _faces_menu(menu, commands.active_study(quiet=True) or ST.studies(doc)[0])
        elif commands._selected_solid() is not None:
            _command(menu, "SF_Porous")
            _command(menu, "SF_Rotating")
        else:
            return False
        return True
    if first is not None and all(t in RESULT_TYPES for t in kinds):
        _plot_menu(menu, objs)
        return True
    if first is not None and kinds <= set(SETUP_TYPES) | {"GWTF_Goal"}:
        _tail(menu, objs, renamable=False)
        return True
    if first is None:
        study = commands.active_study(quiet=True) or ST.studies(doc)[0]
        _empty_menu(menu, study)
        return True
    return False
