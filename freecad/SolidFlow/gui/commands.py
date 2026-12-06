# SPDX-License-Identifier: LGPL-2.1-or-later
"""Toolbar and menu commands."""

from __future__ import annotations

import os
import subprocess

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from ..foam import spec as S
from ..objects import study as ST
from ..objects.base import icon, is_type, resolve_pick, type_of
from .panels.base import FRESH

# --------------------------------------------------------------------------------------
# Active study
# --------------------------------------------------------------------------------------

_active: dict = {}       # document name -> study object name


def set_active(study):
    _active[study.Document.Name] = study.Name


def active_study(quiet=False):
    doc = FreeCAD.ActiveDocument
    if doc is None:
        return None
    for sel in FreeCADGui.Selection.getSelection():
        s = ST.study_of(sel)
        if s:
            set_active(s)
            return s
    name = _active.get(doc.Name)
    if name and doc.getObject(name):
        return doc.getObject(name)
    found = ST.studies(doc)
    if len(found) >= 1:
        set_active(found[-1])
        return found[-1]
    if not quiet:
        QtWidgets.QMessageBox.information(None, "Solid Flow", "Create a flow study first (New Study).")
    return None


def _selected_refs():
    """Current 3D selection as LinkSubList-style pairs."""
    refs = []
    for sel in FreeCADGui.Selection.getSelectionEx():
        obj = sel.Object
        subs = [s for s in sel.SubElementNames if s]
        if is_type(obj, "GWTF_Lid"):
            refs.append((obj, ("",)))
        elif subs and hasattr(obj, "Shape"):
            by_obj: dict = {}
            for sub in subs:
                o, s = resolve_pick(obj, sub)      # faces of a PartDesign feature belong to its Body
                by_obj.setdefault(o, []).append(s)
            refs.extend((o, tuple(ss)) for o, ss in by_obj.items())
    return refs


def _edit(obj, fresh=True):
    if fresh:
        FRESH.add(obj.Name)
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.ActiveDocument.setEdit(obj.Name)


class Command:
    MENU = ""
    TIP = ""
    ICON = ""
    ACCEL = ""
    NEEDS_STUDY = True
    ANALYSIS = None          # "Internal" or "External": only for studies of that kind

    def GetResources(self):
        res = {"Pixmap": icon(self.ICON), "MenuText": self.MENU, "ToolTip": self.TIP}
        if self.ACCEL:
            res["Accel"] = self.ACCEL
        return res

    def IsActive(self):
        if FreeCAD.ActiveDocument is None:
            return False
        if FreeCADGui.Control.activeDialog() and not _monitor_only():
            return False
        if self.NEEDS_STUDY and not ST.studies(FreeCAD.ActiveDocument):
            return False
        if self.ANALYSIS:
            s = _peek_study()
            return s is not None and s.AnalysisType == self.ANALYSIS
        return True


def _monitor_only() -> bool:
    """The open task panel is the run monitor, which gives way to any command."""
    from . import run

    return run.monitor_is_open()


def _closing_monitor(activated):
    """Wrap a command's Activated so the run monitor gives way first."""
    def wrapped(*args, **kwargs):
        from . import run

        run.close_monitor()
        return activated(*args, **kwargs)

    return wrapped


def _peek_study():
    """The active study without side effects (for IsActive, which runs constantly)."""
    doc = FreeCAD.ActiveDocument
    if doc is None:
        return None
    for sel in FreeCADGui.Selection.getSelection():
        s = ST.study_of(sel)
        if s:
            return s
    name = _active.get(doc.Name)
    if name and doc.getObject(name):
        return doc.getObject(name)
    found = ST.studies(doc)
    return found[-1] if found else None


# --------------------------------------------------------------------------------------
# Study
# --------------------------------------------------------------------------------------

class NewStudy(Command):
    MENU = "New Study…"
    TIP = "Set up a new flow study with a short wizard"
    ICON = "NewStudy"
    NEEDS_STUDY = False

    def Activated(self):
        from .wizard import run_wizard

        study = run_wizard()
        if study:
            set_active(study)


class CloneStudy(Command):
    MENU = "Clone Study"
    TIP = "Copy the active study with all its settings, to try a change and compare"
    ICON = "Clone"

    def Activated(self):
        from ..objects.clone import clone_study

        s = active_study()
        if not s:
            return
        name, ok = QtWidgets.QInputDialog.getText(None, "Clone Study", "Name of the copy:",
                                                  text=f"{s.Label} (copy)")
        if not ok:
            return
        FreeCAD.ActiveDocument.openTransaction("Clone study")
        new = clone_study(s, name.strip() or None)
        FreeCAD.ActiveDocument.commitTransaction()
        set_active(new)
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(new)


class CompareStudies(Command):
    MENU = "Compare Studies"
    TIP = "Every goal of every study side by side, with the change against a baseline"
    ICON = "Compare"

    def Activated(self):
        from .dialogs.compare import show_compare

        show_compare(FreeCAD.ActiveDocument)


class ParameterStudy(Command):
    MENU = "Parameter Study"
    TIP = "Solve the study for a range of values of one input (a speed, a flow, or a dimension in a VarSet "
    TIP += "or spreadsheet) and chart the goals"
    ICON = "Sweep"

    def IsActive(self):
        from . import batch, run

        return super().IsActive() and not run.running() and not batch.running()

    def Activated(self):
        from ..objects.sweep import make_sweep

        s = active_study()
        if not s:
            return
        FreeCAD.ActiveDocument.openTransaction("Add parameter study")
        obj = make_sweep(s)
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(obj)


class StudySettings(Command):
    MENU = "Study Settings"
    TIP = "Flow type, how the run finishes, cores, and the case folder"
    ICON = "Study"

    def Activated(self):
        s = active_study()
        if s:
            _edit(s, fresh=False)


class Dependencies(Command):
    MENU = "Setup && Dependencies…"
    TIP = "Check OpenFOAM and the other tools the workbench needs, and install what is missing"
    ICON = "Dependencies"
    NEEDS_STUDY = False

    def IsActive(self):
        return True

    def Activated(self):
        from .dialogs.deps import DependencyDialog

        DependencyDialog().exec()


# --------------------------------------------------------------------------------------
# Setup
# --------------------------------------------------------------------------------------

class AddLid(Command):
    MENU = "Lid"
    TIP = "Cap an opening of the part: pick the face around it, or its edge loop"
    ICON = "Lid"
    ANALYSIS = "Internal"

    def Activated(self):
        s = active_study()
        if not s:
            return
        refs = [(o, subs) for o, subs in _selected_refs() if not is_type(o, "GWTF_Lid")]
        names = {lid.Label for lid in ST.lids(s)}
        default = "Inlet" if "Lid: Inlet" not in names else ("Outlet" if "Lid: Outlet" not in names else
                                                            f"Opening {len(names) + 1}")
        FreeCAD.ActiveDocument.openTransaction("Add lid")
        lid = ST.make_lid(s, refs, f"Lid: {default}")
        FreeCAD.ActiveDocument.commitTransaction()
        lid.recompute()
        _edit(lid)


class LeakCheck(Command):
    MENU = "Fluid Volume && Leak Check"
    TIP = "Choose the bodies and check the fluid region is sealed"
    ICON = "LeakCheck"
    ANALYSIS = "Internal"

    def Activated(self):
        s = active_study()
        if s:
            _edit(s.FluidVolume, fresh=False)


class EditFluid(Command):
    MENU = "Fluid"
    TIP = "Fluid and its properties"
    ICON = "Fluid"

    def Activated(self):
        s = active_study()
        if s:
            _edit(s.Fluid, fresh=False)


class EditDomain(Command):
    MENU = "Domain"
    TIP = "The box of air or water around the part: flow speed and direction, size, symmetry planes"
    ICON = "Domain"
    ANALYSIS = "External"

    def Activated(self):
        s = active_study()
        if s and s.Domain:
            _edit(s.Domain, fresh=False)


class AddCondition(Command):
    MENU = "Boundary Condition"
    TIP = "Inlet, outlet or wall condition on lids or faces"
    ICON = "BoundaryCondition"

    def Activated(self):
        s = active_study()
        if not s:
            return
        refs = _selected_refs()
        existing = [c.ConditionType for c in ST.conditions(s)]
        if ST.is_external(s):
            kind = S.WALL
        elif any(t in S.INLET_TYPES for t in existing) and not any(t in S.PRESSURE_TYPES for t in existing):
            kind = S.OUTLET_PRESSURE
        else:
            kind = S.INLET_VELOCITY
        FreeCAD.ActiveDocument.openTransaction("Add boundary condition")
        bc = ST.make_condition(s, kind, refs)
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(bc)


class AddGoal(Command):
    MENU = "Goal"
    TIP = "A number to compute, such as a pressure drop or flow rate. Goals also decide when the run is done."
    ICON = "Goal"

    def Activated(self):
        s = active_study()
        if not s:
            return
        FreeCAD.ActiveDocument.openTransaction("Add goal")
        kind = S.GOAL_PRESSURE_DROP if not ST.goals(s) else S.GOAL_SURFACE_AVERAGE
        g = ST.make_goal(s, kind)
        refs = _selected_refs()
        if refs:
            g.References = refs
        # a first pressure-drop goal between the inlet and outlet lids is almost always wanted
        if kind == S.GOAL_PRESSURE_DROP and not refs:
            inlets, outlets = [], []
            for c in ST.conditions(s):
                for o, _ in c.References:
                    if is_type(o, "GWTF_Lid"):
                        (inlets if c.ConditionType in S.INLET_TYPES else outlets).append(o)
            if inlets and outlets:
                g.References = [(o, ("",)) for o in inlets]
                g.ReferencesB = [(o, ("",)) for o in outlets]
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(g)


# --------------------------------------------------------------------------------------
# Mesh
# --------------------------------------------------------------------------------------

class MeshSettings(Command):
    MENU = "Mesh Settings"
    TIP = "Mesh level and boundary layers"
    ICON = "Mesh"

    def Activated(self):
        s = active_study()
        if s:
            _edit(s.Mesh, fresh=False)


class AddRefinement(Command):
    MENU = "Local Refinement"
    TIP = "Finer cells around chosen faces"
    ICON = "Refinement"

    def Activated(self):
        s = active_study()
        if not s:
            return
        FreeCAD.ActiveDocument.openTransaction("Add refinement")
        r = ST.make_refinement(s, _selected_refs())
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(r)


def _selected_solid():
    """The first selected object with a closed solid (a PartDesign feature counts as its Body)."""
    for o in FreeCADGui.Selection.getSelection():
        if type_of(o).startswith("GWTF_") or not hasattr(o, "Shape"):
            continue
        try:
            group = o.getParentGeoFeatureGroup()
        except Exception:  # noqa: BLE001
            group = None
        o = group if group is not None and group.TypeId == "PartDesign::Body" else o
        if o.Shape.Solids and o.Shape.isClosed():
            return o
    return None


class AddPorous(Command):
    MENU = "Porous Medium"
    TIP = "A filter, screen or packed bed: fluid flows through a region with extra resistance"
    ICON = "Porous"
    ANALYSIS = "Internal"

    def Activated(self):
        from ..objects import regions as R

        s = active_study()
        if not s:
            return
        FreeCAD.ActiveDocument.openTransaction("Add porous medium")
        obj = R.make_porous(s, _selected_solid())
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(obj)


class AddParticles(Command):
    MENU = "Particle Injection"
    TIP = ("Particles carried by the flow (a spray, dust, a powder): where they go, by size, with charged "
           "walls if any. Needs a transient study.")
    ICON = "Particles"
    ANALYSIS = "Internal"

    def Activated(self):
        from ..objects import regions as R

        s = active_study()
        if not s:
            return
        FreeCAD.ActiveDocument.openTransaction("Add particle injection")
        obj = R.make_particles(s)
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(obj)


class AddRotating(Command):
    MENU = "Rotating Region"
    TIP = "A fan, impeller or stirrer: the fluid round a rotor turns with it (moving reference frame)"
    ICON = "Rotating"
    ANALYSIS = "Internal"

    def Activated(self):
        from ..objects import regions as R

        s = active_study()
        if not s:
            return
        FreeCAD.ActiveDocument.openTransaction("Add rotating region")
        obj = R.make_rotating(s, _selected_solid())
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(obj)


class PreviewMesh(Command):
    MENU = "Preview Mesh"
    TIP = "Build the mesh only and report its size and quality"
    ICON = "PreviewMesh"

    def IsActive(self):
        from . import run

        return super().IsActive() and not run.running()

    def Activated(self):
        from . import run

        s = active_study()
        if s:
            run.run_study(s, mesh_only=True)


# --------------------------------------------------------------------------------------
# Run
# --------------------------------------------------------------------------------------

class Run(Command):
    MENU = "Run"
    TIP = "Mesh and solve the study, watching the goals until they settle"
    ICON = "Run"
    ACCEL = "Ctrl+R"

    def IsActive(self):
        from . import run

        return super().IsActive() and not run.running()

    def Activated(self):
        from . import run

        s = active_study()
        if s:
            run.run_study(s)


class Continue(Command):
    MENU = "Continue"
    TIP = "Solve further from the latest results, for example after Finish Now or the iteration limit"
    ICON = "Continue"

    def IsActive(self):
        from . import run

        if not super().IsActive() or run.running():
            return False
        s = _peek_study()
        return s is not None and run.can_continue(s)

    def Activated(self):
        from . import run

        s = active_study()
        if s:
            run.continue_study(s)


class Stop(Command):
    MENU = "Finish Now"
    TIP = "Stop the running study at the next iteration and keep its results"
    ICON = "Stop"

    def IsActive(self):
        from . import run

        return run.running()

    def Activated(self):
        from . import run

        if run._controller:
            run._controller.stop()


class ShowMonitor(Command):
    MENU = "Run Monitor"
    TIP = "Show the run monitor"
    ICON = "Monitor"
    NEEDS_STUDY = False

    def Activated(self):
        from . import run

        run.monitor()


# --------------------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------------------

def _solved(study):
    if study.State not in ("Solved", "Out of date"):
        QtWidgets.QMessageBox.information(None, "Solid Flow", "Run the study first.")
        return False
    return True


class CutPlot(Command):
    MENU = "Cut Plot"
    TIP = "Colour a plane through the fluid by pressure or velocity"
    ICON = "CutPlot"

    def Activated(self):
        from ..objects.results import make_cut_plot

        s = active_study()
        if not s or not _solved(s):
            return
        bb = ST.focus_box(s)
        FreeCAD.ActiveDocument.openTransaction("Add cut plot")
        obj = make_cut_plot(s, bb.Center, FreeCAD.Vector(0, 0, 1))
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(obj)


class SurfacePlot(Command):
    MENU = "Surface Plot"
    TIP = "Colour the walls or lids by pressure or velocity"
    ICON = "SurfacePlot"

    def Activated(self):
        from ..objects.results import make_surface_plot

        s = active_study()
        if not s or not _solved(s):
            return
        FreeCAD.ActiveDocument.openTransaction("Add surface plot")
        obj = make_surface_plot(s)
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(obj)


class Trajectories(Command):
    MENU = "Flow Trajectories"
    TIP = "Paths the fluid takes, starting from the inlets"
    ICON = "Trajectories"

    def Activated(self):
        from ..objects.results import make_trajectories

        s = active_study()
        if not s or not _solved(s):
            return
        seeds = []
        for c in ST.conditions(s):
            if c.ConditionType in S.INLET_TYPES:
                seeds += [o for o, _ in c.References if is_type(o, "GWTF_Lid")]
        FreeCAD.ActiveDocument.openTransaction("Add trajectories")
        obj = make_trajectories(s, seeds or ST.lids(s)[:1])
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(obj)


class Isosurface(Command):
    MENU = "Isosurface"
    TIP = "A surface where speed or pressure has one value, for example the region of fast flow"
    ICON = "Isosurface"

    def Activated(self):
        from ..objects.results import make_isosurface
        from .panels.isosurface import ranges_si

        s = active_study()
        if not s or not _solved(s):
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            r = ranges_si(s).get("Velocity")
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        FreeCAD.ActiveDocument.openTransaction("Add isosurface")
        obj = make_isosurface(s, "Velocity", 0.5 * r[1] if r else 1.0)
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(obj)


class PointProbes(Command):
    MENU = "Point Probes"
    TIP = "Read pressure and velocity at chosen points in the fluid"
    ICON = "Probes"

    def Activated(self):
        from ..objects.results import make_probes

        s = active_study()
        if not s or not _solved(s):
            return
        FreeCAD.ActiveDocument.openTransaction("Add point probes")
        obj = make_probes(s)
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(obj)


class XYPlot(Command):
    MENU = "XY Plot"
    TIP = "Chart a quantity along a line or along edges through the fluid"
    ICON = "XYPlot"

    def Activated(self):
        from ..objects.results import make_xy_plot

        s = active_study()
        if not s or not _solved(s):
            return
        refs = [(o, subs) for o, subs in _selected_refs() if any(str(x).startswith("Edge") for x in subs)]
        bb = ST.focus_box(s)
        # default: straight through the middle along the longest direction
        axis = max(((bb.XLength, FreeCAD.Vector(1, 0, 0)), (bb.YLength, FreeCAD.Vector(0, 1, 0)),
                    (bb.ZLength, FreeCAD.Vector(0, 0, 1))), key=lambda a: a[0])
        half = axis[1] * (axis[0] / 2)
        FreeCAD.ActiveDocument.openTransaction("Add XY plot")
        obj = make_xy_plot(s, bb.Center - half, bb.Center + half)
        if refs:
            obj.Path = [(o, tuple(x for x in subs if str(x).startswith("Edge"))) for o, subs in refs]
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(obj)


class MeshCheck(Command):
    MENU = "Mesh Check"
    TIP = "Solve again one mesh level finer and compare the goals, to see whether the mesh is fine enough"
    ICON = "MeshCheck"

    def IsActive(self):
        from . import run

        return super().IsActive() and not run.running()

    def Activated(self):
        from . import meshcheck

        s = active_study()
        if s and _solved(s):
            meshcheck.start(s)


class GoalTable(Command):
    MENU = "Goal Table"
    TIP = "Goal values from the last run, ready to copy"
    ICON = "GoalTable"

    def Activated(self):
        from .dialogs.goaltable import show_goal_table

        show_goal_table(active_study())


class Report(Command):
    MENU = "Report"
    TIP = "Save a report of the study as PDF or a web page: setup, goals, convergence and every result plot"
    ICON = "Report"

    def Activated(self):
        from .report import export_report

        s = active_study()
        if not s:
            return
        path = export_report(s)
        if path:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))


class UpdateResults(Command):
    MENU = "Update Result Plots"
    TIP = "Sample every result plot of the study again"
    ICON = "UpdateResults"

    def Activated(self):
        from . import run

        s = active_study()
        if s and _solved(s):
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
            try:
                run.refresh_results(s)
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()


class OpenParaView(Command):
    MENU = "Open in ParaView"
    TIP = "Open the case in ParaView for detailed post-processing"
    ICON = "ParaView"

    def IsActive(self):
        from ..foam.environment import find_paraview

        return super().IsActive() and find_paraview() is not None

    def Activated(self):
        s = active_study()
        if not s or not s.CaseFolder:
            return
        foam = os.path.join(s.CaseFolder, "case.foam")
        open(foam, "a").close()
        from ..foam.environment import find_paraview

        subprocess.Popen([find_paraview() or "paraview", foam], cwd=s.CaseFolder)


class CheckStudy(Command):
    MENU = "Check Study"
    TIP = "What the study has and what it still needs before it can run, with a button to fix each"
    ICON = "Check"

    def Activated(self):
        s = active_study()
        if s:
            from .panels import checklist

            checklist.show(s)


class _QuickCondition(Command):
    """A condition of one type on the faces selected (pick first, then choose)."""
    KIND = S.WALL

    def Activated(self):
        s = active_study()
        if not s:
            return
        refs = _selected_refs()
        FreeCAD.ActiveDocument.openTransaction("Add " + self.MENU.lower())
        bc = ST.make_condition(s, self.KIND, refs)
        FreeCAD.ActiveDocument.commitTransaction()
        _edit(bc)


class AddInlet(_QuickCondition):
    MENU = "Inlet"
    TIP = "An inlet on the selected faces or lids (a velocity to start with; change it in the panel)"
    ICON = "Inlet"
    KIND = S.INLET_VELOCITY
    ANALYSIS = "Internal"


class AddOutlet(_QuickCondition):
    MENU = "Outlet"
    TIP = "An outlet at a static pressure on the selected faces or lids"
    ICON = "Outlet"
    KIND = S.OUTLET_PRESSURE
    ANALYSIS = "Internal"


class AddWall(_QuickCondition):
    MENU = "Wall"
    TIP = "A wall condition on the selected faces (heat, slip, roughness…)"
    ICON = "BoundaryCondition"
    KIND = S.WALL


class ShowOnlyPlot(Command):
    MENU = "Show Only This Plot"
    TIP = "Hide the study's other result plots and show the selected one"
    ICON = "CutPlot"

    def IsActive(self):
        return bool(super().IsActive() and _selected_plots())

    def Activated(self):
        show_only(*_selected_plots())


class SeeThrough(Command):
    MENU = "See-Through Model"
    TIP = "Make the study's bodies see-through (or solid again) so the result plots inside them show"
    ICON = "SeeThrough"

    def Activated(self):
        s = active_study()
        if not s:
            return
        bodies = [b for b in s.FluidVolume.Solids if getattr(b, "ViewObject", None)]
        clear = not all(b.ViewObject.Transparency >= 70 for b in bodies)
        for b in bodies:
            vo = b.ViewObject
            if clear:
                _transparency.setdefault(b.Name, vo.Transparency)
                vo.Transparency = 80
            else:
                vo.Transparency = _transparency.pop(b.Name, 0)


_transparency: dict = {}


class ShowLabels(Command):
    MENU = "Show Labels"
    TIP = "Show or hide the name tags of lids and conditions in the 3D view"
    ICON = "Labels"
    NEEDS_STUDY = False

    def Activated(self):
        from .. import settings
        from . import glyphs

        on = not settings.params().GetBool("ShowLabels", True)
        settings.params().SetBool("ShowLabels", on)
        glyphs.refresh_labels(FreeCAD.ActiveDocument)


class CapturePlots(Command):
    MENU = "Capture Plots"
    TIP = "Save a picture of every result plot of the study, each on its own, to a folder"
    ICON = "Capture"

    def Activated(self):
        s = active_study()
        if not s:
            return
        from .capture import capture_plots

        folder = capture_plots(s)
        if folder:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder))


def _trajectories(study):
    return [o for o in _plots(study) if is_type(o, "GWTF_Trajectories")]


def export_animation(obj=None):
    """Open Export Animation for trajectory plot *obj* (or the one selected, or the study's first)."""
    if obj is None:
        sel = [o for o in FreeCADGui.Selection.getSelection() if is_type(o, "GWTF_Trajectories")]
        s = active_study()
        found = sel or (_trajectories(s) if s else [])
        if not found:
            QtWidgets.QMessageBox.information(None, "Export Animation", "Add Flow Trajectories to the study "
                                              "first: they are what the animation shows.")
            return
        obj = found[0]
    from .panels import animexport

    animexport.show(obj)


class ExportAnimation(Command):
    MENU = "Export Animation"
    TIP = "Save the flow trajectories' animation as a GIF or an MP4 video"
    ICON = "Video"

    def Activated(self):
        export_animation()


def shown_trajectories(doc=None) -> list:
    """The document's flow trajectory plots that are in view."""
    doc = doc or FreeCAD.ActiveDocument
    if doc is None:
        return []
    return [o for o in doc.Objects if is_type(o, "GWTF_Trajectories")
            and getattr(o, "ViewObject", None) is not None and o.ViewObject.Visibility]


def play_pause(objs=None) -> bool | None:
    """Play or pause the moving markers of trajectory plots *objs* (or those in view): all
    pause when any is playing, else all play. A plot that does not move yet starts moving.
    Returns whether they play now (None when there is nothing to play)."""
    objs = objs if objs is not None else shown_trajectories()
    if not objs:
        return None
    vps = [o.ViewObject.Proxy for o in objs]
    if any(vp.animated and vp.playing for vp in vps):
        for vp in vps:
            vp.set_playing(False)
        return False
    for o, vp in zip(objs, vps):
        vp.set_playing(True)
        if not vp.animated and not getattr(o, "Animate", False):
            o.Animate = True                  # builds the moving markers, playing
            o.Document.recompute()
    return True


class PlayPause(Command):
    MENU = "Play / Pause Flow"
    TIP = "Play or pause the moving markers of the flow trajectories in view"
    ICON = "Play"
    NEEDS_STUDY = False

    def IsActive(self):
        return bool(shown_trajectories())

    def Activated(self):
        play_pause()


class ResultTime(Command):
    MENU = "Result Time"
    TIP = "Step a transient study's result plots through its saved moments"
    ICON = "Time"

    def IsActive(self):
        s = active_study(quiet=True) if super().IsActive() else None
        return bool(s) and ST.is_transient(s) and s.State == "Solved"

    def Activated(self):
        s = active_study()
        if s:
            from .panels import resulttime

            resulttime.show(s)


class Example(Command):
    MENU = "Example: Tee Junction"
    TIP = "A tee with an inlet, two outlets and a goal, ready to run: a first study to try"
    ICON = "Study"
    NEEDS_STUDY = False

    def IsActive(self):
        return not FreeCADGui.Control.activeDialog() or _monitor_only()

    def Activated(self):
        from .example import make_example

        make_example()


def show_only(*chosen):
    """Show *chosen* and hide the other result plots of their study."""
    if not chosen:
        return
    study = ST.study_of(chosen[0])
    for o in _plots(study):
        o.ViewObject.Visibility = o in chosen


def selection_kinds() -> set:
    """What is selected, for the context menu: "faces" (of the user's parts), "lids",
    "plots" (result plots). Empty without a study."""
    from ..objects.base import type_of

    doc = FreeCAD.ActiveDocument
    if doc is None or not ST.studies(doc):
        return set()
    kinds = set()
    for sel in FreeCADGui.Selection.getSelectionEx():
        o = sel.Object
        t = type_of(o)
        if t == "GWTF_Lid":
            kinds.add("lids")
        elif t in RESULT_TYPES:
            kinds.add("plots")
        elif not t.startswith("GWTF_") and any(s.startswith("Face") for s in sel.SubElementNames):
            kinds.add("faces")
        elif not t.startswith("GWTF_") and not sel.SubElementNames and _selected_solid() is not None:
            kinds.add("bodies")
    return kinds


def _plots(study):
    from ..objects.base import type_of

    return [o for o in study.Document.Objects if ST.study_of(o) is study and type_of(o) in RESULT_TYPES]


RESULT_TYPES = ("GWTF_CutPlot", "GWTF_SurfacePlot", "GWTF_Isosurface", "GWTF_Trajectories", "GWTF_Probes",
                "GWTF_XYPlot")


def _selected_plots():
    from ..objects.base import type_of

    return [o for o in FreeCADGui.Selection.getSelection() if type_of(o) in RESULT_TYPES]


COMMANDS = {
    "SF_NewStudy": NewStudy, "SF_Clone": CloneStudy, "SF_Compare": CompareStudies,
    "SF_Sweep": ParameterStudy, "SF_StudySettings": StudySettings, "SF_Dependencies": Dependencies,
    "SF_Lid": AddLid, "SF_LeakCheck": LeakCheck, "SF_Domain": EditDomain, "SF_Fluid": EditFluid,
    "SF_BoundaryCondition": AddCondition, "SF_Goal": AddGoal,
    "SF_MeshSettings": MeshSettings, "SF_Refinement": AddRefinement, "SF_PreviewMesh": PreviewMesh,
    "SF_Porous": AddPorous, "SF_Rotating": AddRotating, "SF_Particles": AddParticles,
    "SF_Run": Run, "SF_Continue": Continue, "SF_Stop": Stop, "SF_Monitor": ShowMonitor,
    "SF_CutPlot": CutPlot, "SF_SurfacePlot": SurfacePlot, "SF_Trajectories": Trajectories,
    "SF_Isosurface": Isosurface, "SF_Probes": PointProbes, "SF_XYPlot": XYPlot,
    "SF_CheckStudy": CheckStudy, "SF_AddInlet": AddInlet, "SF_AddOutlet": AddOutlet,
    "SF_AddWall": AddWall, "SF_ShowOnlyPlot": ShowOnlyPlot, "SF_SeeThrough": SeeThrough,
    "SF_ShowLabels": ShowLabels, "SF_CapturePlots": CapturePlots,
    "SF_PlayPause": PlayPause, "SF_ExportAnimation": ExportAnimation, "SF_ResultTime": ResultTime, "SF_Example": Example,
    "SF_MeshCheck": MeshCheck, "SF_GoalTable": GoalTable, "SF_Report": Report, "SF_UpdateResults": UpdateResults, "SF_ParaView": OpenParaView,
}

# Drop-down groups on the toolbars: (name, menu text, tooltip, commands). The button shows the
# last one used; its arrow lists the rest.
GROUPS = [
    ("SF_RegionGroup", "Regions and Particles", "Porous media, rotating regions and particles in the flow",
     ["SF_Porous", "SF_Rotating", "SF_Particles"]),
    ("SF_MeshGroup", "Mesh", "The mesh level, and finer mesh in places",
     ["SF_MeshSettings", "SF_Refinement"]),
    ("SF_RunGroup", "Run", "Run the study, continue a finished run, or check the mesh is fine enough",
     ["SF_Run", "SF_Continue", "SF_MeshCheck"]),
    ("SF_PlotGroup", "Result Plots", "Cut and surface plots, isosurfaces, trajectories, probes, XY plots",
     ["SF_CutPlot", "SF_SurfacePlot", "SF_Isosurface", "SF_Trajectories", "SF_Probes", "SF_XYPlot"]),
    ("SF_ExportGroup", "Export", "A report, pictures of the plots, an animation, or the case in ParaView",
     ["SF_Report", "SF_CapturePlots", "SF_ExportAnimation", "SF_ParaView"]),
    ("SF_CompareGroup", "Compare", "Compare studies side by side, or solve one over a range of an input",
     ["SF_Compare", "SF_Sweep"]),
]
# What the toolbars show: the everyday commands, groups behind drop-downs, separators between
# kinds. The rest (Clone, Check Study, See-Through, Labels, Play/Pause, Result Time...) is in
# the Flow menu and the right-click menus, and the playback bar, where it is used.
TOOLBARS = {
    "Flow Study": ["SF_NewStudy", "SF_StudySettings"],
    "Flow Setup": ["SF_Lid", "SF_LeakCheck", "Separator", "SF_Fluid", "SF_Domain", "Separator",
                   "SF_BoundaryCondition", "SF_Goal", "SF_RegionGroup"],
    "Flow Mesh": ["SF_MeshGroup", "SF_PreviewMesh"],
    "Flow Run": ["SF_RunGroup", "SF_Stop"],
    "Flow Results": ["SF_PlotGroup", "SF_GoalTable", "Separator", "SF_ExportGroup", "SF_CompareGroup"],
}

MENU = ["SF_Example", "Separator", "SF_NewStudy", "SF_StudySettings", "SF_Clone", "Separator", "SF_Lid", "SF_LeakCheck", "SF_Domain", "SF_Fluid",
        "SF_BoundaryCondition", "SF_AddInlet", "SF_AddOutlet", "SF_AddWall", "SF_Porous", "SF_Rotating", "SF_Particles", "SF_Goal", "Separator", "SF_MeshSettings", "SF_Refinement",
        "SF_PreviewMesh", "Separator", "SF_CheckStudy", "SF_Run", "SF_Continue", "SF_Stop", "SF_MeshCheck", "SF_Monitor", "Separator",
        "SF_CutPlot", "SF_SurfacePlot", "SF_Isosurface", "SF_Trajectories", "SF_Probes",
        "SF_XYPlot", "SF_GoalTable", "SF_Report", "SF_UpdateResults", "SF_ShowOnlyPlot",
        "SF_SeeThrough", "SF_ShowLabels", "SF_CapturePlots", "SF_PlayPause", "SF_ExportAnimation", "SF_ResultTime", "Separator",
        "SF_Compare", "SF_Sweep",
        "SF_ParaView", "Separator", "SF_Dependencies"]

_registered = False
# commands that open no task panel, so the run monitor can stay open beside them
KEEP_MONITOR = {"SF_Monitor", "SF_Stop", "SF_GoalTable", "SF_Report", "SF_ParaView",
                "SF_Dependencies", "SF_UpdateResults", "SF_Compare", "SF_ShowOnlyPlot",
                "SF_SeeThrough", "SF_ShowLabels", "SF_CapturePlots", "SF_PlayPause"}


INSTANCES: dict = {}      # command name -> the registered command (for menus: icon, text, IsActive)


def register():
    global _registered
    if _registered:
        return
    for name, cls in COMMANDS.items():
        cmd = cls()
        if name not in KEEP_MONITOR:
            cmd.Activated = _closing_monitor(cmd.Activated)
        FreeCADGui.addCommand(name, cmd)
        INSTANCES[name] = cmd
    for name, text, tip, members in GROUPS:
        FreeCADGui.addCommand(name, CommandGroup(text, tip, members))
    _registered = True


class CommandGroup:
    """Several commands behind one toolbar button with a drop-down arrow."""

    def __init__(self, text, tip, members):
        self.text, self.tip, self.members = text, tip, tuple(members)

    def GetCommands(self):
        return self.members

    def GetDefaultCommand(self):
        return 0

    def GetResources(self):
        return {"MenuText": self.text, "ToolTip": self.tip, "DropDownMenu": True, "Exclusive": False}

    def IsActive(self):
        return any(INSTANCES[m].IsActive() for m in self.members if m in INSTANCES)
