# SPDX-License-Identifier: LGPL-2.1-or-later
"""Result objects: cut plot, surface plot, isosurface, flow trajectories, point probes
and XY plots.

Each samples the solved case with OpenFOAM (see ``results/sample.py``). The plots
keep the sampled file in the case folder and draw it in the 3D view; probes and XY
plots keep their (small) numbers in the document itself.
"""

from __future__ import annotations

import json
import os

import FreeCAD
import numpy as np

from ..results import fields as F
from .base import HIDDEN, READ_ONLY, Proxy, ViewProxy, add_property
from .study import add_result, set_enum, study_of

SURFACE_CHOICES = ["All walls", "All lids", "All surfaces", "Picked faces"]


class ResultPlot(Proxy):
    TYPE = "GWTF_Result"

    def setup(self, obj):
        add_property(obj, "App::PropertyEnumeration", "Quantity", "Display", "Quantity shown in colour")
        set_enum(obj, "Quantity", F.QUANTITIES, self.default_quantity())
        add_property(obj, "App::PropertyEnumeration", "ColorMap", "Display", "Colour map")
        if not obj.ColorMap:
            obj.ColorMap = F.COLORMAP_NAMES
            obj.ColorMap = "Rainbow"
        add_property(obj, "App::PropertyBool", "AutoRange", "Display", "Fit the colour range to the data", True)
        add_property(obj, "App::PropertyFloat", "Minimum", "Display", "Low end of the colour range (SI units)", 0.0)
        add_property(obj, "App::PropertyFloat", "Maximum", "Display", "High end of the colour range (SI units)", 1.0)
        add_property(obj, "App::PropertyIntegerConstraint", "Bands", "Display",
                     "0 for a smooth gradient, or the number of colour bands", (0, 0, 32, 1))
        add_property(obj, "App::PropertyString", "DataFile", "Data", "Sampled result file", "", mode=HIDDEN)
        add_property(obj, "App::PropertyString", "Status", "Data", "Sampling status", "", mode=READ_ONLY)

    def default_quantity(self):
        return "Pressure"

    def sample(self, obj, inst, case_dir) -> str:
        raise NotImplementedError

    def ready(self, case_dir) -> bool:
        """Whether there is something to sample: by default a solution."""
        from ..results import sample as Smp

        return Smp.latest_time(case_dir) is not None

    def store(self, obj, case_dir, result):
        obj.DataFile = os.path.relpath(result, case_dir)

    def refresh(self, obj) -> bool:
        """Sample the latest results. Returns False (and sets Status) on failure."""
        return refresh_result(self, obj)


def refresh_result(proxy, obj) -> bool:
    ctx = prepare_refresh(proxy, obj)
    if ctx is None:
        return False
    study, inst = ctx
    try:
        result = proxy.sample(obj, inst, study.CaseFolder)
    except Exception as exc:  # noqa: BLE001 - shown on the object
        return finish_refresh(proxy, obj, study, error=exc)
    return finish_refresh(proxy, obj, study, result)


def prepare_refresh(proxy, obj):
    """(study, OpenFOAM) to sample *obj* with, or None with the reason in its Status."""
    from .. import settings

    study = study_of(obj)
    if study is None or not study.CaseFolder or not os.path.isdir(study.CaseFolder) \
            or not proxy.ready(study.CaseFolder):
        obj.Status = "Run the study first."
        return None
    inst = settings.install()
    if inst is None:
        obj.Status = "OpenFOAM is not set up."
        return None
    return study, inst


def finish_refresh(proxy, obj, study, result=None, error=None) -> bool:
    """Keep a sampled *result* (or show the *error*) on *obj* and draw it."""
    if error is not None:
        obj.Status = str(error).splitlines()[0] if str(error) else type(error).__name__
        FreeCAD.Console.PrintError(f"{obj.Label}: {error}\n")
        return False
    proxy.store(obj, study.CaseFolder, result)
    from ..results import sample as Smp

    obj.Status = "Up to date" if Smp.latest_time(study.CaseFolder) else "Mesh only: run the study to see the flow"
    obj.touch()
    _redraw_if_stale(obj)
    return True


def _redraw_if_stale(obj):
    """Draw the plot again if it still shows the data from before. Sampling again writes the
    same file name, and FreeCAD does not report a property set to the value it has, so a
    new count of trajectories (say) would otherwise wait for some other change to show."""
    vp = getattr(getattr(obj, "ViewObject", None), "Proxy", None)
    if vp is None or not hasattr(vp, "rebuild") or not getattr(obj, "DataFile", ""):
        return
    study = study_of(obj)
    path = os.path.join(study.CaseFolder, obj.DataFile) if study else ""
    if path and os.path.isfile(path) and getattr(vp, "_data_key", None) != (path, os.path.getmtime(path)):
        vp.rebuild()


def _region_m(obj):
    """External flow: the region around the bodies that plots are clipped to (m), else None."""
    from .study import view_region

    r = view_region(study_of(obj))
    return None if r is None else (tuple(c * 0.001 for c in r[0]), tuple(c * 0.001 for c in r[1]))


def _rho(obj) -> float:
    """The study's fluid density (1 while the object is not yet part of a study)."""
    study = study_of(obj)
    fluid = getattr(study, "Fluid", None) if study else None
    return fluid.Proxy.rho(fluid) if fluid else 1.0


def _conv(obj) -> "F.Conversion":
    """How the study's solved case turns into user values (density, heat transfer)."""
    study = study_of(obj)
    case = getattr(study, "CaseFolder", "") if study else ""
    return F.conversion(case, _rho(obj)) if case else F.Conversion(_rho(obj))


def result_quantities(obj) -> list:
    """Quantities offered for *obj* (a result or a study): temperature with heat transfer."""
    from .study import has_heat, is_type

    study = obj if is_type(obj, "GWTF_Study") else study_of(obj)
    return F.quantities(has_heat(study) if study else False,
                        bool(getattr(study, "TrackConcentration", False)) if study else False)


class CutPlot(ResultPlot):
    TYPE = "GWTF_CutPlot"

    def setup(self, obj):
        super().setup(obj)
        add_property(obj, "App::PropertyVector", "Origin", "Plane", "A point on the cut plane (mm)")
        add_property(obj, "App::PropertyVector", "Normal", "Plane", "Direction normal to the cut plane",
                     FreeCAD.Vector(0, 0, 1))
        add_property(obj, "App::PropertyBool", "Contours", "Display", "Draw contour lines", True)
        add_property(obj, "App::PropertyIntegerConstraint", "ContourCount", "Display", "Number of contour lines",
                     (12, 2, 60, 1))
        add_property(obj, "App::PropertyBool", "Vectors", "Display", "Draw velocity arrows in the plane", False)
        add_property(obj, "App::PropertyIntegerConstraint", "VectorCount", "Display",
                     "Approximate number of arrows", (400, 20, 5000, 50))
        add_property(obj, "App::PropertyBool", "ShowMesh", "Display",
                     "Draw the mesh cells where the plane cuts them", False)

    def ready(self, case_dir):
        from ..results import sample as Smp

        return Smp.latest_time(case_dir) is not None or Smp.has_mesh(case_dir)

    def sample(self, obj, inst, case_dir):
        from ..results import sample as Smp

        n = obj.Normal
        if n.Length == 0:
            raise ValueError("The plane normal has zero length.")
        return Smp.cut_plane(inst, case_dir, f"gwtf_{obj.Name}", tuple(c * 0.001 for c in obj.Origin),
                             (n.x, n.y, n.z), bounds_m=_region_m(obj))


class SurfacePlot(ResultPlot):
    TYPE = "GWTF_SurfacePlot"

    def setup(self, obj):
        super().setup(obj)
        add_property(obj, "App::PropertyEnumeration", "Surfaces", "Surface", "Which surfaces to colour")
        set_enum(obj, "Surfaces", SURFACE_CHOICES, SURFACE_CHOICES[0])
        add_property(obj, "App::PropertyLinkSubList", "References", "Surface",
                     "Faces or lids to colour when Surfaces is Picked faces", [])
        add_property(obj, "App::PropertyBool", "Shaded", "Display", "Light the surface so its shape reads", True)
        add_property(obj, "App::PropertyFloatConstraint", "Transparency", "Display", "0 opaque … 0.9 see-through",
                     (0.0, 0.0, 0.9, 0.1))

    def sample(self, obj, inst, case_dir):
        from ..results import sample as Smp

        kinds = Smp.case_patches(case_dir)
        multi = bool(Smp.regions(case_dir))
        if multi:
            # with solids: no picked-only samples, and no faces where two bodies touch
            info = Smp.case_patch_info(case_dir)
            kinds = {n: k for n, k in kinds.items() if k not in ("sample",)
                     and not (k == "interface" and Smp.FLUID not in (info[n]["region"], info[n]["neighbour"]))}
        if obj.Surfaces == "All walls":
            pats = [p for p, k in kinds.items() if k in ("wall", "interface")]
        elif obj.Surfaces == "All lids":
            pats = [p for p, k in kinds.items() if k not in ("wall", "interface")]
        elif obj.Surfaces == "Picked faces":
            pats = picked_patches(case_dir, obj.References)
        else:
            pats = list(kinds)
        if not pats:
            raise ValueError("No surfaces of that kind in the study.")
        if multi:
            return Smp.surfaces_in_regions(inst, case_dir, f"gwtf_{obj.Name}", pats)
        return Smp.patch_surface(inst, case_dir, f"gwtf_{obj.Name}", pats)


def picked_patches(case_dir: str, refs) -> list:
    """The mesh patches behind picked lids and faces. A face is its own patch only if a
    condition, goal or refinement picked it when the study last ran."""
    import json

    try:
        with open(os.path.join(case_dir, "gwtf_map.json"), encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        m = {}
    lid_patch, face_patch = m.get("lid_patch", {}), m.get("face_patch", {})
    pats, missing = [], []
    for o, subs in refs:
        if o.Name in lid_patch:
            pats.append(lid_patch[o.Name])
            continue
        for sub in subs:
            key = f"{o.Name}:{sub}"
            if key in face_patch:
                pats.append(face_patch[key])
            else:
                missing.append(f"{o.Label} {sub}")
    if missing:
        raise ValueError("Not a separate surface in the last run: " + ", ".join(missing[:4])
                         + (" …" if len(missing) > 4 else "") + ". Use the faces in a goal or condition and "
                         "run the study again, or show All walls.")
    if not pats:
        raise ValueError("Pick the faces or lids to colour.")
    return list(dict.fromkeys(pats))


class Trajectories(ResultPlot):
    TYPE = "GWTF_Trajectories"

    def default_quantity(self):
        return "Velocity"

    def setup(self, obj):
        super().setup(obj)
        add_property(obj, "App::PropertyLinkList", "Seeds", "Trajectories", "Lids the trajectories start from", [])
        add_property(obj, "App::PropertyIntegerConstraint", "Count", "Trajectories", "Number of trajectories",
                     (60, 5, 2000, 5))
        add_property(obj, "App::PropertyFloatConstraint", "LineWidth", "Display", "Line width in pixels",
                     (2.0, 0.5, 8.0, 0.5))
        from ..results.flowpaths import STYLES

        add_property(obj, "App::PropertyEnumeration", "Style", "Display",
                     "How the trajectories are drawn: lines, lines with arrows, pipes, arrows or spheres")
        set_enum(obj, "Style", STYLES, "Lines")
        add_property(obj, "App::PropertyLength", "Size", "Display",
                     "Radius of the pipes (spheres and arrows scale with it); 0 sizes them to the model", 0.0)
        add_property(obj, "App::PropertyBool", "Animate", "Animation",
                     "Move markers along the trajectories at the speed of the flow", False)
        add_property(obj, "App::PropertyFloatConstraint", "AnimationSpeed", "Animation",
                     "How fast the animation plays: 1 crosses a typical trajectory in about 8 seconds",
                     (_animation_speed(), 0.1, 10.0, 0.1))
        add_property(obj, "App::PropertyBool", "ShowPaths", "Animation",
                     "Draw the trajectories faintly under the moving markers", True)

    def sample(self, obj, inst, case_dir):
        return self.job(obj, inst, case_dir)()

    def job(self, obj, inst, case_dir):
        """The tracing as a function of no arguments that reads nothing from the document,
        so the task panel can run it off the GUI thread (it takes a while in swirling flow)."""
        from ..results import sample as Smp

        lp = Smp.lid_patches(case_dir)
        seeds = [lp[s.Name] for s in obj.Seeds if s.Name in lp]
        study = study_of(obj)
        from .study import is_external

        key, count = f"gwtf_{obj.Name}", int(obj.Count)
        if not seeds and is_external(study):
            pts = [tuple(c * 0.001 for c in p) for p in rake(study, count)]
            bounds = _region_m(obj)
            return lambda: Smp.streamlines(inst, case_dir, key, [], count, seed_points=pts, bounds_m=bounds)
        if not seeds:
            raise ValueError("Pick the lid (inlet) the trajectories start from.")
        return lambda: Smp.streamlines(inst, case_dir, key, seeds, count)


def rake(study, count: int) -> list:
    """Seed points (mm) for external-flow trajectories: a grid across the oncoming flow,
    a little upstream of the bodies and a bit wider than them."""
    import math

    from .study import focus_box

    dom = study.Domain
    d = FreeCAD.Vector(*dom.Proxy.direction(dom))
    lift = FreeCAD.Vector(*dom.Proxy.lift(dom))
    side = d.cross(lift)
    bb = focus_box(study)
    corners = [FreeCAD.Vector(x, y, z) for x in (bb.XMin, bb.XMax) for y in (bb.YMin, bb.YMax)
               for z in (bb.ZMin, bb.ZMax)]
    along = [c.dot(d) for c in corners]
    u = [c.dot(side) for c in corners]
    v = [c.dot(lift) for c in corners]
    gap = 0.15 * bb.DiagonalLength
    origin_d = min(along) - gap
    n = max(2, int(round(math.sqrt(count))))
    pts = []
    lo_u, hi_u = min(u), max(u)
    lo_v, hi_v = min(v), max(v)
    pad_u, pad_v = 0.15 * (hi_u - lo_u), 0.15 * (hi_v - lo_v)
    dmin, dmax = dom.Min, dom.Max
    for i in range(n):
        for j in range(n):
            a = lo_u - pad_u + (hi_u - lo_u + 2 * pad_u) * (i + 0.5) / n
            b = lo_v - pad_v + (hi_v - lo_v + 2 * pad_v) * (j + 0.5) / n
            p = d * origin_d + side * a + lift * b
            if all(lo < c < hi for lo, c, hi in zip(dmin, p, dmax)):
                pts.append(p)
    return pts


class Isosurface(ResultPlot):
    TYPE = "GWTF_Isosurface"

    def setup(self, obj):
        super().setup(obj)
        add_property(obj, "App::PropertyEnumeration", "IsoQuantity", "Isosurface",
                     "Quantity that is constant over the surface")
        set_enum(obj, "IsoQuantity", F.QUANTITIES, "Velocity")
        add_property(obj, "App::PropertyFloat", "IsoValue", "Isosurface",
                     "Value of that quantity on the surface (SI units: Pa or m/s)", 0.0)
        add_property(obj, "App::PropertyBool", "Shaded", "Display", "Light the surface so its shape reads", True)
        add_property(obj, "App::PropertyFloatConstraint", "Transparency", "Display", "0 opaque … 0.9 see-through",
                     (0.0, 0.0, 0.9, 0.1))

    def sample(self, obj, inst, case_dir):
        from ..results import sample as Smp

        value = F.conversion(case_dir, _rho(obj)).to_raw(obj.IsoQuantity, obj.IsoValue)
        return Smp.isosurface(inst, case_dir, f"gwtf_{obj.Name}", obj.IsoQuantity, value)


class _NumbersResult(Proxy):
    """Base for results kept as numbers in the document (probes, XY plots)."""

    def setup(self, obj):
        add_property(obj, "App::PropertyEnumeration", "Quantity", "Display", "Quantity shown")
        set_enum(obj, "Quantity", F.QUANTITIES, "Pressure")
        add_property(obj, "App::PropertyString", "Data", "Data", "Sampled values (JSON)", "", mode=HIDDEN)
        add_property(obj, "App::PropertyString", "Status", "Data", "Sampling status", "", mode=READ_ONLY)

    def ready(self, case_dir):
        from ..results import sample as Smp

        return Smp.latest_time(case_dir) is not None

    def store(self, obj, case_dir, result):
        obj.Data = json.dumps(result)

    def refresh(self, obj) -> bool:
        return refresh_result(self, obj)

    @staticmethod
    def data(obj):
        try:
            return json.loads(obj.Data) if obj.Data else None
        except ValueError:
            return None


class Probes(_NumbersResult):
    TYPE = "GWTF_Probes"

    def setup(self, obj):
        super().setup(obj)
        add_property(obj, "App::PropertyVectorList", "Points", "Probes", "Probe locations (mm)", [])
        add_property(obj, "App::PropertyBool", "ShowLabels", "Display", "Write each probe's value in the view",
                     True)

    def sample(self, obj, inst, case_dir):
        from ..results import sample as Smp

        if not obj.Points:
            raise ValueError("Add at least one point.")
        return Smp.probes(inst, case_dir, f"gwtf_{obj.Name}", [tuple(c * 0.001 for c in v) for v in obj.Points])

    @staticmethod
    def table(obj) -> list:
        """One row per point: (name, x, y, z [mm], {quantity: SI value} or None)."""
        data = _NumbersResult.data(obj) or []
        conv = _conv(obj)
        qs = F.quantities(conv.thermal, conv.scalar)
        rows = []
        for i, v in enumerate(obj.Points):
            d = data[i] if i < len(data) else None
            vals = None
            if d:
                import numpy as np

                pd = {"p": np.array([d["p"]]), "U": np.array([d["U"]])}
                if "T" in d:
                    pd["T"] = np.array([d["T"]])
                vals = {q: float(F.values(pd, q, conv)[0]) for q in qs}
            rows.append((f"P{i + 1}", v.x, v.y, v.z, vals))
        return rows


class XYPlot(_NumbersResult):
    TYPE = "GWTF_XYPlot"

    def setup(self, obj):
        super().setup(obj)
        add_property(obj, "App::PropertyVector", "Start", "Line", "Start of a straight line (mm)")
        add_property(obj, "App::PropertyVector", "End", "Line", "End of a straight line (mm)")
        add_property(obj, "App::PropertyLinkSubList", "Path", "Line",
                     "Edges (for example a sketch) to sample along instead of the straight line", [])
        add_property(obj, "App::PropertyIntegerConstraint", "Samples", "Line", "Number of points along the line",
                     (100, 10, 2000, 10))

    def path_points(self, obj) -> list:
        """The sampling path in mm: the picked edges chained end to end, or Start → End."""
        pts = []
        if obj.Path:
            import Part

            for o, subs in obj.Path:
                for sub in subs:
                    edge = Part.getShape(o, sub, needSubElement=True, transform=True)
                    if edge.isNull() or edge.ShapeType != "Edge":
                        continue
                    seg = [FreeCAD.Vector(p) for p in edge.discretize(Deflection=0.05 * max(edge.Length, 1e-6))]
                    if pts and (seg[-1] - pts[-1]).Length < (seg[0] - pts[-1]).Length:
                        seg.reverse()
                    pts += seg if not pts else seg[1:]
        if len(pts) < 2:
            pts = [obj.Start, obj.End]
        return pts

    def sample(self, obj, inst, case_dir):
        from ..results import sample as Smp

        pts = self.path_points(obj)
        if (pts[-1] - pts[0]).Length == 0 and len(pts) == 2:
            raise ValueError("The line has no length: set its start and end.")
        return Smp.line(inst, case_dir, f"gwtf_{obj.Name}", [tuple(c * 0.001 for c in p) for p in pts],
                        obj.Samples)

    @staticmethod
    def series(obj, quantity=None):
        """(distance in mm, values in SI) for *quantity* (default: the shown one)."""
        d = _NumbersResult.data(obj)
        if not d:
            return [], []
        import numpy as np

        pd = {"p": np.array(d["p"]), "U": np.array(d["U"])}
        if "T" in d:
            pd["T"] = np.array(d["T"])
        vals = F.values(pd, quantity or obj.Quantity, _conv(obj))
        return [x * 1000.0 for x in d["distance"]], [float(v) for v in vals]


# --------------------------------------------------------------------------------------
# View providers
# --------------------------------------------------------------------------------------

def _animation_speed():
    from .. import settings

    try:
        return settings.default_animation_speed()
    except Exception:  # noqa: BLE001
        return 1.0


class ViewResult(ViewProxy):
    ICON = "CutPlot"

    def getIcon(self):
        from ..gui import badges

        try:
            return badges.badged(self.ICON, badges.plot_badge(self.Object))
        except Exception:  # noqa: BLE001
            return super().getIcon()

    def attach(self, vobj):
        super().attach(vobj)
        from pivy import coin

        self.root = coin.SoSeparator()
        vobj.addDisplayMode(self.root, "Result")
        self._data = None
        self._data_key = None

    def getDisplayModes(self, vobj):
        return ["Result"]

    def getDefaultDisplayMode(self):
        return "Result"

    def updateData(self, obj, prop):
        if prop == "Status":
            try:
                obj.ViewObject.signalChangeIcon()
            except Exception:  # noqa: BLE001
                pass
        if prop in ("DataFile", "Quantity", "ColorMap", "AutoRange", "Minimum", "Maximum", "Bands", "Contours",
                    "ContourCount", "Vectors", "VectorCount", "Shaded", "Transparency", "LineWidth", "Status",
                    "ShowMesh"):
            self.rebuild()

    def onChanged(self, vobj, prop):
        if prop == "Visibility":
            if vobj.Visibility:
                self.rebuild()
            else:
                from ..results import legend

                if getattr(legend_owner, "name", None) == vobj.Object.Name:
                    legend.hide_all()

    def _load(self):
        obj = self.Object
        study = study_of(obj)
        if not study or not obj.DataFile:
            return None
        path = os.path.join(study.CaseFolder, obj.DataFile)
        if not os.path.isfile(path):
            return None
        key = (path, os.path.getmtime(path))
        if key != self._data_key:
            from ..results import vtk_legacy

            self._data = vtk_legacy.read(path)
            self._data_key = key
        return self._data

    def rebuild(self):
        if not hasattr(self, "root"):
            return
        self.root.removeAllChildren()
        obj = self.Object
        try:
            pd = self._load()
        except Exception as exc:  # noqa: BLE001
            FreeCAD.Console.PrintError(f"{obj.Label}: could not read results ({exc})\n")
            return
        if pd is None or len(pd.points) == 0:
            return
        if "p" not in pd.point_data:          # a bare mesh (Preview Mesh): nothing to colour
            self.range = None
            self.build(obj, pd, None, 0.0, 1.0)
            self._drop_legend()
            return
        vals = F.values(pd.point_data, obj.Quantity, _conv(obj))
        self.hover = (np.asarray(pd.points, float) * 1000.0, vals)     # mm, for the value under the cursor
        finite = vals[np.isfinite(vals)]
        if obj.AutoRange:
            vmin, vmax = F.nice_range(float(finite.min()), float(finite.max())) if len(finite) else (0.0, 1.0)
        else:
            vmin, vmax = obj.Minimum, obj.Maximum
        self.range = (vmin, vmax)
        self.build(obj, pd, vals, vmin, vmax)
        if obj.ViewObject.Visibility:
            from ..results import legend

            legend.show(obj.Quantity, vmin, vmax, F.UNITS[obj.Quantity], obj.ColorMap, obj.Bands)
            legend_owner.name = obj.Name

    def build(self, obj, pd, vals, vmin, vmax):
        raise NotImplementedError

    def _drop_legend(self):
        from ..results import legend

        if getattr(legend_owner, "name", None) == self.Object.Name:
            legend.hide_all()
            legend_owner.name = None


def value_at(obj, point_mm):
    """The plot's quantity at the data point nearest *point_mm* (on the plot), or None."""
    vp = getattr(getattr(obj, "ViewObject", None), "Proxy", None)
    data = getattr(vp, "hover", None)
    if data is None:
        return None
    pts, vals = data
    if not len(pts):
        return None
    d = ((pts - np.asarray(point_mm, float)) ** 2).sum(axis=1)
    i = int(np.argmin(d))
    v = float(vals[i])
    return v if np.isfinite(v) else None


class _Owner:
    name = None


legend_owner = _Owner()


class ViewCutPlot(ViewResult):
    ICON = "CutPlot"

    def build(self, obj, pd, vals, vmin, vmax):
        from ..results import render

        tris = pd.triangles()
        if vals is None:                     # mesh only
            self.root.addChild(render.plain_surface(pd.points, tris, (0.86, 0.88, 0.92)))
            self.root.addChild(render.polygon_edges(pd.points, pd.polygons, (0.25, 0.27, 0.32), 1.0))
            return
        self.root.addChild(render.surface(pd.points, tris, vals, vmin, vmax, obj.ColorMap, lit=False,
                                          bands=obj.Bands))
        if getattr(obj, "ShowMesh", False):
            self.root.addChild(render.polygon_edges(pd.points, pd.polygons, (0.15, 0.15, 0.15), 1.0))
        if obj.Contours and len(tris):
            levels = [vmin + (vmax - vmin) * (i + 0.5) / obj.ContourCount for i in range(obj.ContourCount)]
            segs = render.contour_segments(pd.points, tris, vals, levels)
            if len(segs):
                self.root.addChild(render.segments(segs, (0.12, 0.12, 0.12), 1.0))
        if obj.Vectors and "U" in pd.point_data:
            U = pd.point_data["U"]
            mag = (U ** 2).sum(axis=1) ** 0.5
            n = obj.Normal
            self.root.addChild(render.vectors(pd.points, U, (n.x, n.y, n.z), 0.0, float(mag.max() or 1.0),
                                              color=(0.05, 0.05, 0.05), count=obj.VectorCount))

    def task_panel(self, obj):
        from ..gui.panels.cutplot import CutPlotPanel

        return CutPlotPanel(obj)


class ViewSurfacePlot(ViewResult):
    ICON = "SurfacePlot"

    def build(self, obj, pd, vals, vmin, vmax):
        from ..results import render

        self.root.addChild(render.surface(pd.points, pd.triangles(), vals, vmin, vmax, obj.ColorMap,
                                          lit=obj.Shaded, bands=obj.Bands, transparency=obj.Transparency))

    def task_panel(self, obj):
        from ..gui.panels.surfaceplot import SurfacePlotPanel

        return SurfacePlotPanel(obj)


class ViewTrajectories(ViewResult):
    ICON = "Trajectories"
    WATCH = ("Style", "Size", "Animate", "AnimationSpeed", "ShowPaths")

    def updateData(self, obj, prop):
        if prop in self.WATCH:
            self.rebuild()
        else:
            super().updateData(obj, prop)

    def onChanged(self, vobj, prop):
        if prop == "Visibility" and not vobj.Visibility:
            self._stop()
        super().onChanged(vobj, prop)

    def onDelete(self, vobj, subelements):
        self._stop()
        return super().onDelete(vobj, subelements)

    def rebuild(self):
        self._stop()
        self.export_args = None
        super().rebuild()

    def pause(self, on):
        """Hold the live animation still while Export Animation draws its frames (and pick up
        again after, unless the user had paused it)."""
        if on:
            self._halt_timer()
        elif self.playing:
            self._run_timer()

    def build(self, obj, pd, vals, vmin, vmax):
        from ..results import flowpaths as FP
        from ..results import render

        if vals is None:
            return
        style = getattr(obj, "Style", "Lines")
        paths = FP.paths_from(pd, vals)
        if not paths:
            self.root.addChild(render.polylines(pd.points, pd.lines, vals, vmin, vmax, obj.ColorMap,
                                                obj.LineWidth))
            return
        size = float(getattr(obj, "Size", FreeCAD.Units.Quantity(0)).Value) / 1000.0
        radius = size if size > 0 else FP.auto_size(paths)
        bands = getattr(obj, "Bands", 0)
        # what Export Animation needs to play the plot, animated or not
        self.export_args = dict(paths=paths, style=style, radius=radius, vmin=vmin, vmax=vmax,
                                cmap=obj.ColorMap, width=obj.LineWidth, bands=bands,
                                speed=getattr(obj, "AnimationSpeed", 1.0), show_paths=getattr(obj, "ShowPaths", True))
        if not getattr(obj, "Animate", False):
            self.root.addChild(FP.static_node(paths, style, radius, vmin, vmax, obj.ColorMap,
                                              obj.LineWidth, bands))
            return
        if getattr(obj, "ShowPaths", True):
            self.root.addChild(FP.static_node(paths, style, radius, vmin, vmax, obj.ColorMap, obj.LineWidth,
                                              bands, faint=True))
        self._anim = FP.Animation(paths, style, radius, vmin, vmax, obj.ColorMap,
                                  getattr(obj, "AnimationSpeed", 1.0), bands)
        self._anim.keep_frames(self._anim.frames_for(min(getattr(self, "speed_factor", 1.0), 1.0)))
        self.root.addChild(self._anim.root)
        self._start()

    # -- animation ---------------------------------------------------------------------
    # A playback clock: it runs while playing, holds still while paused (the markers stay where
    # they are), and advances at speed_factor times the plot's own speed (the viewport's
    # playback bar sets it, without rebuilding the plot).
    #
    # The frames of one cycle are kept as they are drawn (flowpaths.Animation.keep_frames), and
    # each tick also draws a few of the frames still to come while there is time, so after a
    # moment playing is only switching between finished frames: smooth at the screen's rate.
    TICK_MS = 16            # as often as a 60 Hz screen shows a new picture
    WARM_S = 0.008          # of each tick, at most this long drawing frames ahead
    @property
    def animated(self) -> bool:
        return getattr(self, "_anim", None) is not None

    @property
    def playing(self) -> bool:
        return self.animated and not getattr(self, "_paused", False)

    def set_playing(self, on: bool):
        self._paused = not on
        if not self.animated:
            return
        if on:
            self._run_timer()
        else:
            self._halt_timer()

    def toggle_playing(self):
        self.set_playing(not self.playing)

    def set_speed_factor(self, factor: float):
        self._advance()
        self.speed_factor = max(0.05, float(factor))
        if self.animated:          # slower play shows each part of the cycle longer: more frames
            self._anim.keep_frames(self._anim.frames_for(min(self.speed_factor, 1.0)))
            self._anim.frame(getattr(self, "_clock", 0.0))

    def _advance(self):
        """Bring the playback clock up to now."""
        import time

        now = time.monotonic()
        last = getattr(self, "_last", now)
        if self.playing and getattr(self, "_timer", None) is not None:
            self._clock = getattr(self, "_clock", 0.0) + (now - last) * getattr(self, "speed_factor", 1.0)
        self._last = now

    def _start(self):
        self._anim.frame(getattr(self, "_clock", 0.0))
        if not getattr(self, "_paused", False):
            self._run_timer()

    def _run_timer(self):
        import time

        from PySide import QtCore

        if getattr(self, "_timer", None) is None:
            self._timer = QtCore.QTimer()
            self._timer.setTimerType(QtCore.Qt.PreciseTimer)
            self._timer.setInterval(self.TICK_MS)
            self._timer.timeout.connect(self._tick)
        self._last = time.monotonic()
        self._timer.start()

    def _halt_timer(self):
        self._advance()
        t = getattr(self, "_timer", None)
        if t is not None:
            t.stop()

    def _tick(self):
        anim = getattr(self, "_anim", None)
        try:
            if anim is None or not self.Object.ViewObject.Visibility:
                self._stop()
                return
            self._advance()
            if anim.frame(self._clock) and not anim.full:
                anim.warm(self.WARM_S)        # this frame was ready: use the spare time
        except Exception:  # noqa: BLE001 - the object or its view went away
            self._stop()

    def _stop(self):
        t = getattr(self, "_timer", None)
        if t is not None:
            t.stop()
            self._timer = None
        self._anim = None

    def task_panel(self, obj):
        from ..gui.panels.trajectories import TrajectoriesPanel

        return TrajectoriesPanel(obj)


class ViewIsosurface(ViewResult):
    ICON = "Isosurface"

    def build(self, obj, pd, vals, vmin, vmax):
        from ..results import render

        self.root.addChild(render.surface(pd.points, pd.triangles(), vals, vmin, vmax, obj.ColorMap,
                                          lit=obj.Shaded, bands=obj.Bands, transparency=obj.Transparency))

    def task_panel(self, obj):
        from ..gui.panels.isosurface import IsosurfacePanel

        return IsosurfacePanel(obj)


class _ViewNumbers(ViewProxy):
    """Markers and labels drawn on top of the model (so they show inside the part)."""

    def attach(self, vobj):
        super().attach(vobj)
        from pivy import coin

        self.root = coin.SoSeparator()
        self.top = coin.SoAnnotation()
        self.root.addChild(self.top)
        vobj.addDisplayMode(self.root, "Result")

    def getDisplayModes(self, vobj):
        return ["Result"]

    def getDefaultDisplayMode(self):
        return "Result"

    def updateData(self, obj, prop):
        if prop in self.WATCH:
            self.rebuild()

    def onChanged(self, vobj, prop):
        if prop == "Visibility" and vobj.Visibility:
            self.rebuild()

    def _size(self):
        from .study import focus_box

        bb = focus_box(study_of(self.Object))
        return bb.DiagonalLength if bb.isValid() else 1.0


class ViewProbes(_ViewNumbers):
    ICON = "Probes"
    WATCH = ("Points", "Data", "Quantity", "ShowLabels")

    def rebuild(self):
        if not hasattr(self, "top"):
            return
        from ..results import render

        self.top.removeAllChildren()
        obj = self.Object
        rows = Probes.table(obj)
        labels = []
        for name, x, y, z, vals in rows:
            if not obj.ShowLabels:
                labels.append("")
            elif vals is None:
                labels.append(f"{name}  outside the fluid" if obj.Data else name)
            else:
                labels.append(f"{name}  {F.format_value(vals[obj.Quantity], F.UNITS[obj.Quantity])}")
        pts = [(x, y, z) for _, x, y, z, _ in rows]
        self.top.addChild(render.markers(pts, labels, 0.006 * self._size(), (0.91, 0.51, 0.23)))

    def task_panel(self, obj):
        from ..gui.panels.probes import ProbesPanel

        return ProbesPanel(obj)


class ViewXYPlot(_ViewNumbers):
    ICON = "XYPlot"
    WATCH = ("Start", "End", "Path", "Data", "Samples")

    def rebuild(self):
        if not hasattr(self, "top"):
            return
        from ..results import render

        self.top.removeAllChildren()
        obj = self.Object
        pts = obj.Proxy.path_points(obj)
        if len(pts) < 2 or (pts[-1] - pts[0]).Length == 0 and len(pts) == 2:
            return
        self.top.addChild(render.path([(p.x, p.y, p.z) for p in pts], (0.91, 0.51, 0.23), 3.0))
        self.top.addChild(render.markers([tuple(pts[0]), tuple(pts[-1])], ["Start", "End"],
                                         0.004 * self._size(), (0.91, 0.51, 0.23)))

    def task_panel(self, obj):
        from ..gui.panels.xyplot import XYPlotPanel

        return XYPlotPanel(obj)


# --------------------------------------------------------------------------------------
# Creation
# --------------------------------------------------------------------------------------

def _make(study, proxy_cls, view_cls, name, label):
    doc = study.Document
    obj = doc.addObject("App::FeaturePython", name)
    proxy_cls(obj)
    obj.Label = label
    if FreeCAD.GuiUp:
        view_cls(obj.ViewObject)
    add_result(study, obj)
    return obj


def make_cut_plot(study, origin, normal):
    obj = _make(study, CutPlot, ViewCutPlot, "CutPlot", "Cut Plot")
    obj.Origin, obj.Normal = origin, normal
    return obj


def make_surface_plot(study):
    return _make(study, SurfacePlot, ViewSurfacePlot, "SurfacePlot", "Surface Plot")


def make_trajectories(study, seeds):
    obj = _make(study, Trajectories, ViewTrajectories, "Trajectories", "Flow Trajectories")
    obj.Seeds = list(seeds)
    return obj


def make_isosurface(study, quantity="Velocity", value=0.0):
    obj = _make(study, Isosurface, ViewIsosurface, "Isosurface", "Isosurface")
    obj.IsoQuantity = quantity
    obj.IsoValue = value
    return obj


def make_probes(study, points=()):
    obj = _make(study, Probes, ViewProbes, "Probes", "Point Probes")
    obj.Points = list(points)
    return obj


def make_xy_plot(study, start, end):
    obj = _make(study, XYPlot, ViewXYPlot, "XYPlot", "XY Plot")
    obj.Start, obj.End = start, end
    return obj


def results_of(study) -> list:
    return list(study.Results.Items) if study and study.Results else []
