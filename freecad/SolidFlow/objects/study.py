# SPDX-License-Identifier: LGPL-2.1-or-later
"""Document objects that describe a flow study.

Tree layout (children are claimed by their parent's view provider)::

    Study 1
    ├─ Fluid Volume        (Part feature: the sealed fluid region)
    │  ├─ Lid: Inlet
    │  └─ Lid: Outlet
    ├─ Fluid: Water, 20 °C
    ├─ Boundary Conditions (folder)
    ├─ Goals               (folder)
    ├─ Mesh
    │  └─ Local Refinement
    └─ Results             (folder)
"""

from __future__ import annotations

import FreeCAD
import Part

from ..foam import spec as S
from ..foam import turbulence as TURB
from .base import HIDDEN, READ_ONLY, Proxy, ViewProxy, ViewSettings, add_property, is_type

# --------------------------------------------------------------------------------------
# Fluids
# --------------------------------------------------------------------------------------

# name: (density kg/m³, dynamic viscosity Pa·s) at the stated temperature
FLUIDS = {
    "Water, 20 °C": (998.2, 1.002e-3),
    "Water, 40 °C": (992.2, 0.653e-3),
    "Water, 60 °C": (983.2, 0.467e-3),
    "Air, 20 °C, 1 atm": (1.204, 1.825e-5),
    "Air, 40 °C, 1 atm": (1.127, 1.918e-5),
    "Ethylene glycol 50 % (water mix), 20 °C": (1071.0, 3.8e-3),
    "Engine oil SAE 30, 40 °C": (876.0, 0.0871),
    "Custom": None,
}
FLUID_NAMES = list(FLUIDS)
# name: (specific heat J/(kg·K), thermal conductivity W/(m·K), thermal expansion 1/K)
THERMAL = {
    "Water, 20 °C": (4182.0, 0.598, 2.07e-4),
    "Water, 40 °C": (4179.0, 0.631, 3.85e-4),
    "Water, 60 °C": (4185.0, 0.654, 5.23e-4),
    "Air, 20 °C, 1 atm": (1007.0, 0.0257, 3.41e-3),
    "Air, 40 °C, 1 atm": (1007.0, 0.0271, 3.19e-3),
    "Ethylene glycol 50 % (water mix), 20 °C": (3283.0, 0.380, 5.6e-4),
    "Engine oil SAE 30, 40 °C": (1964.0, 0.144, 7.0e-4),
}
GRAVITY = 9.81
WALL_CHARGES = ("Uncharged", "Grounded", "Charged")

# Solid materials for conduction: name: (density kg/m³, specific heat J/(kg·K), conductivity W/(m·K))
SOLID_MATERIALS = {
    "Aluminium 6061": (2700.0, 896.0, 167.0),
    "Aluminium, cast": (2680.0, 963.0, 96.0),
    "Copper": (8960.0, 385.0, 401.0),
    "Brass": (8530.0, 380.0, 109.0),
    "Steel, carbon": (7850.0, 486.0, 50.0),
    "Stainless steel 304": (8000.0, 500.0, 16.2),
    "Titanium Ti-6Al-4V": (4430.0, 526.0, 6.7),
    "Alumina ceramic": (3900.0, 880.0, 30.0),
    "Silicon": (2330.0, 712.0, 148.0),
    "Glass": (2500.0, 840.0, 1.0),
    "FR-4 circuit board": (1850.0, 1100.0, 0.3),
    "ABS": (1050.0, 1400.0, 0.17),
    "Polycarbonate": (1200.0, 1250.0, 0.20),
    "Nylon PA6": (1140.0, 1670.0, 0.25),
    "PTFE": (2200.0, 1050.0, 0.25),
    "Custom": None,
}
SOLID_NAMES = list(SOLID_MATERIALS)

REGIMES = ["Turbulent", "Laminar"]
ANALYSES = ["Internal", "External"]
DIRECTIONS = {"+X": (1, 0, 0), "-X": (-1, 0, 0), "+Y": (0, 1, 0), "-Y": (0, -1, 0), "+Z": (0, 0, 1),
              "-Z": (0, 0, -1)}


def turned(base, aoa: float, yaw: float) -> tuple:
    """*base* (a unit vector) turned by *yaw* degrees round the up direction (the one
    across the flow nearest +Z) and then tilted up towards it by *aoa* degrees."""
    import math

    from ..geometry import external as X

    d = FreeCAD.Vector(*base)
    if not aoa and not yaw:
        return tuple(base)
    up = FreeCAD.Vector(*X.lift_direction(base))
    side = up.cross(d)
    a, b = math.radians(aoa), math.radians(yaw)
    v = (d * math.cos(b) + side * math.sin(b)) * math.cos(a) + up * math.sin(a)
    v.normalize()
    return (v.x, v.y, v.z)


def restoring(obj) -> bool:
    """True while *obj* is being loaded from a file."""
    try:
        return "Restore" in obj.State or bool(getattr(obj.Document, "Restoring", False))
    except Exception:  # noqa: BLE001
        return False


TURBULENCE_MODELS = TURB.labels(transient=True)
TIME_MODES = ["Steady", "Transient"]
LATEST = "Latest"


def update_result_times(study) -> list[str]:
    """Offer every saved time of the study's case in ResultTime, keeping the current choice."""
    from ..results import sample as Smp

    found = Smp.times(study.CaseFolder) if study.CaseFolder else []
    choices = [LATEST] + (found if is_transient(study) else [])
    set_enum(study, "ResultTime", choices, LATEST)
    return found


def show_result_time(study, refresh: bool = False) -> None:
    """Sample results at the study's ResultTime; with *refresh*, redraw its plots (in the GUI)."""
    from ..results import sample as Smp

    case_dir = getattr(study, "CaseFolder", "")       # (not there yet while the study is being set up)
    if not case_dir:
        return
    t = getattr(study, "ResultTime", LATEST)
    Smp.show_time(case_dir, None if t == LATEST else t)
    if refresh and FreeCAD.GuiUp:
        from PySide import QtCore

        from ..gui import run

        QtCore.QTimer.singleShot(0, lambda: run.refresh_results(study, add_default=False))


def turbulence_of(study) -> str:
    """The OpenFOAM turbulence model a study uses ("laminar" when laminar)."""
    if getattr(study, "FlowRegime", REGIMES[0]) == REGIMES[1]:
        return "laminar"
    return TURB.model_of(getattr(study, "TurbulenceModel", TURB.DEFAULT)).key


def tracks_concentration(study) -> bool:
    return bool(getattr(study, "TrackConcentration", False))


def is_transient(study) -> bool:
    """The study follows the flow in time instead of solving for its steady state."""
    return getattr(study, "TimeMode", "Steady") == "Transient"


def flow_model_text(study) -> str:
    """"Laminar" or "Turbulent, k-ω SST": for reports and summaries."""
    key = turbulence_of(study)
    return REGIMES[1] if key == "laminar" else f"Turbulent, {TURB.model_of(key).label}"


def set_enum(obj, prop, values, default):
    """Give an enumeration property its full list (files saved by older versions may lack
    newer entries), keeping the current choice."""
    current = getattr(obj, prop, None)
    if list(obj.getEnumerationsOfProperty(prop) or []) != list(values):
        setattr(obj, prop, list(values))
        setattr(obj, prop, current if current in values else default)


# --------------------------------------------------------------------------------------
# Study
# --------------------------------------------------------------------------------------

class Study(Proxy):
    TYPE = "GWTF_Study"

    def setup(self, obj):
        add_property(obj, "App::PropertyEnumeration", "AnalysisType", "Study",
                     "Internal: flow inside the part, through its openings. External: flow around the part, "
                     "in a box-shaped domain.")
        set_enum(obj, "AnalysisType", ANALYSES, "Internal")
        old = getattr(obj, "FlowRegime", None)        # files before 0.10 say "Turbulent (k-ω SST)"
        add_property(obj, "App::PropertyEnumeration", "FlowRegime", "Study",
                     "Turbulent suits most engineering flows; choose Laminar for slow, viscous flow "
                     "(Reynolds number below about 2000).")
        set_enum(obj, "FlowRegime", REGIMES, REGIMES[1] if old == REGIMES[1] else REGIMES[0])
        add_property(obj, "App::PropertyEnumeration", "TurbulenceModel", "Study",
                     "How turbulence is modelled when the flow is turbulent. k-ω SST suits most flows.")
        set_enum(obj, "TurbulenceModel", TURBULENCE_MODELS, TURB.MODELS[TURB.DEFAULT].label)
        add_property(obj, "App::PropertyLink", "FluidVolume", "Study", "The sealed fluid region", mode=HIDDEN)
        add_property(obj, "App::PropertyLink", "Domain", "Study", "The domain around the bodies (external flow)",
                     mode=HIDDEN)
        add_property(obj, "App::PropertyLink", "Fluid", "Study", "Fluid properties", mode=HIDDEN)
        add_property(obj, "App::PropertyLink", "Mesh", "Study", "Mesh settings", mode=HIDDEN)
        add_property(obj, "App::PropertyLink", "Conditions", "Study", "Boundary conditions folder", mode=HIDDEN)
        add_property(obj, "App::PropertyLink", "Goals", "Study", "Goals folder", mode=HIDDEN)
        add_property(obj, "App::PropertyLink", "Results", "Study", "Results folder", mode=HIDDEN)
        add_property(obj, "App::PropertyIntegerConstraint", "MaxIterations", "Solver",
                     "The run stops here even if the goals have not settled.", (2000, 50, 100000, 100))
        add_property(obj, "App::PropertyFloatConstraint", "GoalTolerance", "Solver",
                     "A goal has settled when it stays inside this band (percent of its value).",
                     (0.5, 0.01, 10.0, 0.1))
        add_property(obj, "App::PropertyInteger", "Cores", "Solver",
                     "Processor cores to use. 0 picks a sensible number for the mesh size.", 0)
        add_property(obj, "App::PropertyBool", "HeatTransfer", "Heat Transfer",
                     "Solve for temperature: heated or cooled walls, inflow at a set temperature", False)
        add_property(obj, "App::PropertyFloat", "InitialTemperature", "Heat Transfer",
                     "Temperature of the fluid at the start, °C. Also the free-stream temperature of an "
                     "external study and the temperature of any backflow through an outlet.", 20.0)
        add_property(obj, "App::PropertyBool", "SolidConduction", "Heat Transfer",
                     "Heat also conducts through the bodies (conjugate heat transfer): each body gets a "
                     "material, and can generate heat", False)
        add_property(obj, "App::PropertyLink", "Solids", "Study", "Solid bodies folder (conduction)", mode=HIDDEN)
        add_property(obj, "App::PropertyString", "ParticleResults", "Study",
                     "Where the particles went in the last run (JSON)", "", mode=HIDDEN)
        add_property(obj, "App::PropertyBool", "Gravity", "Heat Transfer",
                     "Buoyancy: warm fluid rises (natural convection)", False)
        add_property(obj, "App::PropertyEnumeration", "GravityDirection", "Heat Transfer",
                     "The direction gravity pulls in")
        set_enum(obj, "GravityDirection", list(DIRECTIONS), "-Z")
        add_property(obj, "App::PropertyEnumeration", "TimeMode", "Time",
                     "Steady: the flow as it settles. Transient: the flow followed in time (start-up, pulsing "
                     "inflow, vortex shedding).")
        set_enum(obj, "TimeMode", TIME_MODES, TIME_MODES[0])
        add_property(obj, "App::PropertyFloatConstraint", "EndTime", "Time",
                     "Transient: how long to follow the flow, in seconds", (1.0, 1e-6, 1e6, 0.1))
        add_property(obj, "App::PropertyFloatConstraint", "MaxCourant", "Time",
                     "Transient: the time step adapts so the flow crosses at most this many cells per step. "
                     "1 is safe; up to 5 is fine for k-ω SST and k-ε; keep 1 for LES and DES.",
                     (1.0, 0.1, 20.0, 0.1))
        add_property(obj, "App::PropertyIntegerConstraint", "Saves", "Time",
                     "Transient: results are saved this many times, evenly over the run", (20, 1, 2000, 1))
        add_property(obj, "App::PropertyBool", "TimeAverages", "Time",
                     "Transient: average velocity and pressure over time (and goal values over the same "
                     "stretch)", False)
        add_property(obj, "App::PropertyFloat", "AverageFrom", "Time",
                     "Transient: time averages start here, in seconds (after the start-up has passed)", 0.0)
        add_property(obj, "App::PropertyBool", "TrackConcentration", "Concentration",
                     "Follow something the flow carries (dye, a gas, smoke): inlets set how much comes in", False)
        add_property(obj, "App::PropertyString", "ConcentrationName", "Concentration",
                     "What is tracked, e.g. Dye, CO₂, Smoke", "Concentration")
        add_property(obj, "App::PropertyFloat", "Diffusivity", "Concentration",
                     "Molecular diffusivity, m²/s: about 1e-9 for something dissolved in water, 2e-5 for a gas "
                     "in air. Turbulence mixes far faster in turbulent flow.", 1e-9)
        add_property(obj, "App::PropertyEnumeration", "ResultTime", "Results",
                     "Transient: the saved moment the result plots show (Latest: the end of the run)")
        if not obj.getEnumerationsOfProperty("ResultTime"):
            obj.ResultTime = [LATEST]
            obj.ResultTime = LATEST
        add_property(obj, "App::PropertyString", "CaseFolder", "Run",
                     "Where the OpenFOAM case is written", "", mode=READ_ONLY)
        add_property(obj, "App::PropertyString", "State", "Run",
                     "Not run, Meshed, Solved or Out of date", "Not run", mode=READ_ONLY)
        add_property(obj, "App::PropertyInteger", "LastCellCount", "Run", "Cells in the last mesh", 0,
                     mode=READ_ONLY)
        add_property(obj, "App::PropertyInteger", "LastIterations", "Run", "Iterations of the last run", 0,
                     mode=READ_ONLY)
        add_property(obj, "App::PropertyString", "MeshCheck", "Run",
                     "Outcome of the last mesh check (goals compared one mesh level finer)", "", mode=READ_ONLY)
        show_result_time(obj)            # a reopened file shows the moment it was saved at

    def onChanged(self, obj, prop):
        if restoring(obj):
            return              # values being read back from a file are not changes
        if prop == "ResultTime":
            show_result_time(obj, refresh=True)
            return
        if prop in ("FlowRegime", "TurbulenceModel", "TimeMode", "TrackConcentration", "Diffusivity", "EndTime", "MaxCourant", "Saves",
                    "TimeAverages", "AverageFrom", "AnalysisType", "HeatTransfer", "InitialTemperature", "Gravity",
                    "GravityDirection", "SolidConduction") and getattr(obj, "State", "") == "Solved":
            obj.State = "Out of date"


class ViewStudy(ViewSettings):
    ICON = "Study"

    def getIcon(self):
        from ..gui import badges

        try:
            return badges.badged(self.ICON, badges.study_badge(self.Object))
        except Exception:  # noqa: BLE001
            return super().getIcon()

    def updateData(self, obj, prop):
        if prop == "State":
            try:
                obj.ViewObject.signalChangeIcon()
            except Exception:  # noqa: BLE001
                pass

    def claimChildren(self):
        o = self.Object
        solids = getattr(o, "Solids", None) if conducts(o) else None
        return [x for x in (getattr(o, "FluidVolume", None), getattr(o, "Domain", None), getattr(o, "Fluid", None),
                            solids, getattr(o, "Conditions", None), getattr(o, "Goals", None),
                            getattr(o, "Mesh", None), getattr(o, "Results", None)) if x]

    def task_panel(self, obj):
        from ..gui.panels.study import StudyPanel

        return StudyPanel(obj)


# --------------------------------------------------------------------------------------
# Folder
# --------------------------------------------------------------------------------------

class Folder(Proxy):
    TYPE = "GWTF_Folder"

    def setup(self, obj):
        add_property(obj, "App::PropertyLinkList", "Items", "Folder", "Objects in this folder", [], mode=HIDDEN)
        add_property(obj, "App::PropertyString", "Role", "Folder", "conditions, goals or results", "",
                     mode=HIDDEN)


class ViewFolder(ViewSettings):
    def getIcon(self):
        from .base import icon

        role = getattr(self.Object, "Role", "")
        return icon({"conditions": "FolderConditions", "goals": "FolderGoals",
                     "results": "FolderResults", "solids": "Solid"}.get(role, "FolderConditions"))

    def claimChildren(self):
        return list(getattr(self.Object, "Items", []))

    def doubleClicked(self, vobj):
        if getattr(vobj.Object, "Role", "") == "goals":
            from ..gui.dialogs.goaltable import show_goal_table

            show_goal_table(study_of(vobj.Object))
            return True
        return False


# --------------------------------------------------------------------------------------
# Fluid volume and lids
# --------------------------------------------------------------------------------------

def _signature(shape) -> tuple:
    """A cheap fingerprint of a fluid region: face count, volume, area and centroid.

    (Not the bounding box: OCC widens it by the display tessellation, so it moves on
    its own.)
    """
    if shape is None or shape.isNull():
        return ()
    c = shape.CenterOfMass if hasattr(shape, "CenterOfMass") else shape.Solids[0].CenterOfMass
    return (len(shape.Faces), shape.Volume, shape.Area, c.x, c.y, c.z)


def _same_region(a: tuple, b: tuple) -> bool:
    if not a or not b or a[0] != b[0]:
        return a == b
    length = max(abs(a[1]) ** (1 / 3), 1e-9)
    return abs(a[1] - b[1]) <= 1e-6 * max(abs(a[1]), 1e-9) \
        and abs(a[2] - b[2]) <= 1e-6 * max(abs(a[2]), 1e-9) \
        and all(abs(x - y) <= 1e-6 * length for x, y in zip(a[3:], b[3:]))


FLUID_INSIDE = "Inside the bodies"
FLUID_BODIES = "The bodies themselves"
FLUID_IS = ["Automatic", FLUID_INSIDE, FLUID_BODIES]


def _bodies_fluid(solids):
    """The bodies as one fluid region, or None if they don't make one solid."""
    try:
        shape = solids[0] if len(solids) == 1 else solids[0].fuse(solids[1:])
        shape = shape.removeSplitter()
    except Exception:  # noqa: BLE001
        return None
    return shape.Solids[0] if len(shape.Solids) == 1 else None


class FluidVolume(Proxy):
    TYPE = "GWTF_FluidVolume"

    def setup(self, obj):
        add_property(obj, "App::PropertyLinkListGlobal", "Solids", "Fluid Volume",
                     "The solid bodies that hold the fluid", [])
        add_property(obj, "App::PropertyLinkList", "Lids", "Fluid Volume", "Openings capped by lids", [],
                     mode=HIDDEN)
        add_property(obj, "App::PropertyBool", "Sealed", "Fluid Volume", "True when a sealed region was found",
                     False, mode=READ_ONLY)
        add_property(obj, "App::PropertyString", "Status", "Fluid Volume", "Result of the last leak check", "",
                     mode=READ_ONLY)
        add_property(obj, "App::PropertyLink", "Domain", "Fluid Volume", "Domain of an external flow study",
                     mode=HIDDEN)
        add_property(obj, "App::PropertyBool", "CloseOpenings", "Fluid Volume",
                     "Close every opening without a lid with a wall, so only the inlets and outlets need lids",
                     True)
        add_property(obj, "App::PropertyEnumeration", "FluidIs", "Fluid Volume",
                     "Where the fluid is: inside the bodies (they are the walls round it), or the bodies "
                     "themselves (you modelled the fluid). Automatic decides from where the inlet and "
                     "outlet are.", FLUID_IS)
        add_property(obj, "App::PropertyBool", "BodiesAreFluid", "Fluid Volume",
                     "True when the last leak check took the bodies themselves as the fluid", False,
                     mode=READ_ONLY)

    def _bodies(self, obj, solids, study, why):
        before = _signature(obj.Shape)
        fluid = _bodies_fluid(solids)
        if fluid is None:
            obj.Shape, obj.Sealed = Part.Shape(), False
            obj.Status = "The bodies don't make one solid, so they can't be the fluid. Join them into one."
            return
        obj.Shape = fluid
        obj.Sealed = True
        obj.BodiesAreFluid = True
        obj.Status = f"{why}: {fluid.Volume / 1000.0:.4g} cm³. Every face without a condition is a wall."
        if study and getattr(study, "State", "") in ("Solved", "Meshed") \
                and not _same_region(_signature(obj.Shape), before):
            study.State = "Out of date"

    def execute(self, obj):
        from ..geometry import fluid as G

        solids = [s.Shape for s in obj.Solids if hasattr(s, "Shape") and not s.Shape.isNull()]
        caps = []
        for lid in obj.Lids:
            if hasattr(lid, "Shape") and not lid.Shape.isNull():
                caps.extend(lid.Shape.Faces)
        if not solids:
            obj.Shape = Part.Shape()
            obj.Sealed = False
            obj.Status = "Pick the bodies that hold the fluid."
            return
        study = study_of(obj)
        if is_external(study):
            dom = study.Domain
            if dom is None or dom.Shape.isNull():
                obj.Shape, obj.Sealed, obj.Status = Part.Shape(), False, "The study has no domain."
                return
            before = _signature(obj.Shape)
            obj.Shape = dom.Shape.cut(solids)
            obj.Sealed = True
            obj.Status = "External flow: the fluid fills the domain around the bodies."
            if getattr(study, "State", "") in ("Solved", "Meshed") and not _same_region(_signature(obj.Shape), before):
                study.State = "Out of date"
            return
        mode = getattr(obj, "FluidIs", "Automatic")
        if mode == FLUID_BODIES:
            self._bodies(obj, solids, study, "The bodies are the fluid")
            return
        obj.BodiesAreFluid = False
        touch = flow_faces(study)
        res = G.build_fluid(solids, caps, close_openings=getattr(obj, "CloseOpenings", True), touch=touch)
        if not res.sealed and mode == "Automatic" and (touch or caps) and _on_bodies(touch + caps, solids):
            # the inlet and outlet are on outside faces of the bodies, and no space inside them
            # is bounded by those faces: the bodies are the fluid (as modelled for CFD)
            self._bodies(obj, solids, study, "The bodies are taken as the fluid, as the inlet and outlet "
                                             "are on their outside faces")
            return
        if not res.sealed and caps and getattr(obj, "CloseOpenings", True) \
                and res.message.startswith("No sealed fluid region"):
            res.message = ("No sealed fluid region was found: the fluid leaks to the outside. Openings "
                           "without a lid are closed as walls when the opening is a hole in one face; add "
                           "a lid to any other opening, and check the part has no gaps.")
        before = _signature(obj.Shape)
        obj.Sealed = res.sealed
        obj.Status = res.message
        obj.Shape = res.shape if res.shape is not None else Part.Shape()
        study = study_of(obj)
        # A plain recompute rebuilds the same region; only a real change invalidates results.
        if study and getattr(study, "State", "") in ("Solved", "Meshed") \
                and not _same_region(_signature(obj.Shape), before):
            study.State = "Out of date"


def _on_bodies(faces, solids) -> bool:
    """True if every face lies on the outside of one of *solids*."""
    for f in faces:
        try:
            c = f.CenterOfMass
            if not any(s.isInside(c, 1e-6 * max(s.BoundBox.DiagonalLength, 1.0), True)
                       and not s.isInside(c, 1e-6 * max(s.BoundBox.DiagonalLength, 1.0), False)
                       for s in solids):
                return False
        except Exception:  # noqa: BLE001
            return False
    return True


class ViewFluidVolume(ViewProxy):
    ICON = "FluidVolume"

    def attach(self, vobj):
        super().attach(vobj)
        vobj.ShapeColor = (0.30, 0.62, 0.95)
        vobj.Transparency = 70
        vobj.LineColor = (0.20, 0.45, 0.80)

    def claimChildren(self):
        return list(getattr(self.Object, "Lids", []))

    def updateData(self, obj, prop):
        # Inlet/outlet arrows are oriented against the fluid region, so redraw them
        # whenever the region changes.
        if prop == "Shape":
            study = study_of(obj)
            for bc in conditions(study) if study else []:
                vp = getattr(bc.ViewObject, "Proxy", None) if bc.ViewObject else None
                if vp is not None and hasattr(vp, "glyph"):
                    vp.glyph.update(bc)

    def getIcon(self):
        from .base import icon

        if getattr(self.Object, "Status", "") and not getattr(self.Object, "Sealed", True):
            return icon("FluidVolumeLeak")
        return icon(self.ICON)

    def task_panel(self, obj):
        from ..gui.panels.leakcheck import LeakCheckPanel

        return LeakCheckPanel(obj)


# --------------------------------------------------------------------------------------
# Domain (external flow)
# --------------------------------------------------------------------------------------

def has_heat(study) -> bool:
    return bool(getattr(study, "HeatTransfer", False))


def conducts(study) -> bool:
    """Heat transfer with conduction through the bodies (conjugate heat transfer)."""
    return has_heat(study) and bool(getattr(study, "SolidConduction", False))


def is_external(study) -> bool:
    return bool(study) and getattr(study, "AnalysisType", "Internal") == "External"


class Domain(Proxy):
    """The box of fluid around the bodies in an external flow study: a virtual wind tunnel."""

    TYPE = "GWTF_Domain"

    def setup(self, obj):
        add_property(obj, "App::PropertyLinkListGlobal", "Bodies", "Domain", "The bodies the fluid flows around", [],
                     mode=HIDDEN)
        add_property(obj, "App::PropertySpeed", "Speed", "Free Stream", "Speed of the oncoming flow")
        if obj.Speed.Value == 0:
            obj.Speed = FreeCAD.Units.Quantity("1 m/s")
        add_property(obj, "App::PropertyEnumeration", "Direction", "Free Stream", "Direction the flow comes from "
                     "upstream towards the bodies")
        set_enum(obj, "Direction", list(DIRECTIONS) + ["Custom"], "+X")
        add_property(obj, "App::PropertyVector", "CustomDirection", "Free Stream",
                     "Flow direction when Direction is Custom", FreeCAD.Vector(1, 0, 0))
        add_property(obj, "App::PropertyAngle", "AngleOfAttack", "Free Stream",
                     "Tilts the flow up over the bodies (positive: the flow meets them from below)")
        add_property(obj, "App::PropertyAngle", "Yaw", "Free Stream",
                     "Turns the flow sideways round the up direction (side wind)")
        add_property(obj, "App::PropertyVector", "LiftDirection", "Free Stream",
                     "Direction lift is measured in. Zero: across the flow, as near to +Z as possible.",
                     FreeCAD.Vector(0, 0, 0))
        add_property(obj, "App::PropertyPercent", "TurbulenceIntensity", "Free Stream",
                     "Turbulence of the oncoming flow (1 % is a calm day or a good wind tunnel)", 1)
        add_property(obj, "App::PropertyBool", "AutoSize", "Size",
                     "Size the domain from the bodies and the lengths below", True)
        add_property(obj, "App::PropertyFloatConstraint", "Upstream", "Size",
                     "Space in front of the bodies, in body lengths", (5.0, 0.5, 100.0, 0.5))
        add_property(obj, "App::PropertyFloatConstraint", "Downstream", "Size",
                     "Space behind the bodies, in body lengths", (12.0, 1.0, 200.0, 1.0))
        add_property(obj, "App::PropertyFloatConstraint", "Lateral", "Size",
                     "Space beside, above and below the bodies, in body lengths", (5.0, 0.5, 100.0, 0.5))
        add_property(obj, "App::PropertyVector", "Min", "Size", "Lowest corner of the domain (mm)")
        add_property(obj, "App::PropertyVector", "Max", "Size", "Highest corner of the domain (mm)")
        for f in S.DOMAIN_FACES:
            add_property(obj, "App::PropertyEnumeration", f, "Faces",
                         "Far field: open air. Symmetry: a mirror plane through a half model. Wall: a floor "
                         "or tunnel wall.")
            set_enum(obj, f, S.DOMAIN_FACE_KINDS, S.FAR_FIELD)
        add_property(obj, "App::PropertyArea", "ReferenceArea", "Coefficients",
                     "Area the drag and lift coefficients are based on. Zero: the frontal area.")
        add_property(obj, "App::PropertyArea", "FrontalArea", "Coefficients",
                     "Area of the bodies seen from upstream", mode=READ_ONLY)
        add_property(obj, "App::PropertyString", "Status", "Domain", "", "", mode=READ_ONLY)
        self._sync_modes(obj)

    def _sync_modes(self, obj):
        props = obj.PropertiesList
        auto = getattr(obj, "AutoSize", True)
        modes = {"Min": READ_ONLY if auto else 0, "Max": READ_ONLY if auto else 0,
                 "Upstream": 0 if auto else READ_ONLY, "Downstream": 0 if auto else READ_ONLY,
                 "Lateral": 0 if auto else READ_ONLY,
                 "CustomDirection": 0 if getattr(obj, "Direction", "") == "Custom" else HIDDEN}
        for p, m in modes.items():
            if p in props:                      # not yet there while the object is being set up
                obj.setEditorMode(p, m)

    def onChanged(self, obj, prop):
        if restoring(obj):
            return              # values being read back from a file are not changes
        if prop in ("AutoSize", "Direction"):
            self._sync_modes(obj)
        study = study_of(obj)
        if study and prop in ("Speed", "Direction", "CustomDirection", "AngleOfAttack", "Yaw", "Min", "Max",
                              "TurbulenceIntensity", "ReferenceArea", "LiftDirection") + S.DOMAIN_FACES \
                and getattr(study, "State", "") in ("Solved", "Meshed"):
            study.State = "Out of date"

    def faces(self, obj) -> dict:
        return {f: getattr(obj, f) for f in S.DOMAIN_FACES}

    def base_direction(self, obj) -> tuple:
        """The axis (or custom vector) the flow travels along, before angle of attack and yaw."""
        v = DIRECTIONS.get(obj.Direction) or tuple(obj.CustomDirection)
        n = sum(c * c for c in v) ** 0.5
        if n == 0:
            raise ValueError("The custom flow direction has zero length.")
        return tuple(c / n for c in v)

    def direction(self, obj, aoa=None, yaw=None) -> tuple:
        """The way the flow travels: the base direction turned by the yaw round the up
        direction, then tilted up by the angle of attack (degrees; None: the object's)."""
        aoa = float(obj.AngleOfAttack.getValueAs("deg")) if aoa is None and hasattr(obj, "AngleOfAttack") \
            else (aoa or 0.0)
        yaw = float(obj.Yaw.getValueAs("deg")) if yaw is None and hasattr(obj, "Yaw") else (yaw or 0.0)
        return turned(self.base_direction(obj), aoa, yaw)

    def lift(self, obj) -> tuple:
        from ..geometry import external as X

        v = obj.LiftDirection
        if v.Length == 0:
            return X.lift_direction(self.direction(obj))
        d = FreeCAD.Vector(*self.direction(obj))
        lv = v - d * v.dot(d)
        if lv.Length == 0:
            return X.lift_direction(self.direction(obj))
        lv.normalize()
        return (lv.x, lv.y, lv.z)

    def bodies(self, obj) -> list:
        return [b.Shape for b in obj.Bodies if hasattr(b, "Shape") and not b.Shape.isNull()]

    def execute(self, obj):
        from ..geometry import external as X

        solids = self.bodies(obj)
        if not solids:
            obj.Shape = Part.Shape()
            obj.Status = "No bodies."
            return
        bb = FreeCAD.BoundBox()
        for sh in solids:
            bb.add(sh.BoundBox)
        try:
            d = self.direction(obj)
        except ValueError as exc:
            obj.Status = str(exc)
            return
        if obj.AutoSize:
            lo, hi = X.default_domain(bb, d, self.faces(obj), obj.Upstream, obj.Downstream, obj.Lateral)
            lo = FreeCAD.Vector(*(round(c, 6) for c in lo))
            hi = FreeCAD.Vector(*(round(c, 6) for c in hi))
            if (lo - obj.Min).Length > 1e-9:
                obj.Min = lo
            if (hi - obj.Max).Length > 1e-9:
                obj.Max = hi
        lo, hi = obj.Min, obj.Max
        try:
            X.check_inside(bb, lo, hi, self.faces(obj))
            obj.Status = ""
        except ValueError as exc:
            obj.Status = str(exc)
        if hi.x > lo.x and hi.y > lo.y and hi.z > lo.z:
            obj.Shape = Part.makeBox(hi.x - lo.x, hi.y - lo.y, hi.z - lo.z, lo)
            wet = X.wetted(solids, lo, hi)
            obj.FrontalArea = FreeCAD.Units.Quantity(X.frontal_area(wet, d), FreeCAD.Units.Unit("mm^2"))
        else:
            obj.Shape = Part.Shape()

    def reference_area_m2(self, obj) -> float:
        a = obj.ReferenceArea.getValueAs("m^2") if obj.ReferenceArea.Value > 0 else obj.FrontalArea.getValueAs("m^2")
        return float(a)


class ViewDomain(ViewProxy):
    ICON = "Domain"

    def attach(self, vobj):
        super().attach(vobj)
        from pivy import coin

        self.arrow = coin.SoSeparator()
        vobj.RootNode.addChild(self.arrow)
        try:
            vobj.DisplayMode = "Wireframe"
        except Exception:  # noqa: BLE001 - display modes are not there yet on some FreeCAD versions
            pass
        vobj.LineColor = (0.45, 0.48, 0.55)
        vobj.LineWidth = 1.0
        vobj.PointSize = 1.0

    def updateData(self, obj, prop):
        if prop in ("Shape", "Direction", "CustomDirection", "Speed", "AngleOfAttack", "Yaw"):
            self._arrow(obj)

    def preview(self, obj, direction):
        """Point the arrow along *direction* (a unit vector) without changing the domain:
        follows the wind controls while they are dragged."""
        self._arrow(obj, direction)

    def _arrow(self, obj, direction=None):
        """A big arrow in front of the bodies showing the free stream."""
        if not hasattr(self, "arrow"):
            return
        self.arrow.removeAllChildren()
        if obj.Shape.isNull():
            return
        from ..gui import glyphs

        bb = FreeCAD.BoundBox()
        for sh in obj.Proxy.bodies(obj):
            bb.add(sh.BoundBox)
        try:
            d = FreeCAD.Vector(*(direction or obj.Proxy.direction(obj)))
        except ValueError:
            return
        size = max(bb.DiagonalLength, 1e-3) * 0.5
        start = bb.Center - d * (bb.DiagonalLength * 0.5 + size * 1.2)
        self.arrow.addChild(glyphs.arrow_node(start, d, size, (0.24, 0.48, 0.85)))

    def task_panel(self, obj):
        from ..gui.panels.domain import DomainPanel

        return DomainPanel(obj)


class Lid(Proxy):
    TYPE = "GWTF_Lid"

    def setup(self, obj):
        add_property(obj, "App::PropertyLinkSubList", "References", "Lid",
                     "Faces or edge loops of the opening. A flat face with holes caps the holes.", [])
        add_property(obj, "Part::PropertyPartShape", "Cap", "Lid",
                     "The cap itself, for an opening found by Find Openings that no single face goes round",
                     mode=HIDDEN)

    def execute(self, obj):
        from ..geometry import fluid as G

        if not obj.References and hasattr(obj, "Cap") and not obj.Cap.isNull():
            obj.Shape = obj.Cap.copy()
            return
        caps = []
        for ref_obj, subs in obj.References:
            if not hasattr(ref_obj, "Shape"):
                continue
            try:
                caps.extend(G.caps_from_subelements(ref_obj.Shape, list(subs)))
            except Exception as exc:  # noqa: BLE001 - reported on the object
                FreeCAD.Console.PrintWarning(f"{obj.Label}: {exc}\n")
        obj.Shape = Part.makeCompound(caps) if caps else Part.Shape()


class ViewLid(ViewProxy):
    ICON = "Lid"

    def attach(self, vobj):
        super().attach(vobj)
        from ..gui import glyphs

        vobj.Transparency = 35
        vobj.LineWidth = 2                  # blue for an inlet, red for an outlet (below)
        self.label = glyphs.LidLabel()      # its name beside it in the 3D view
        vobj.RootNode.addChild(self.label.root)
        self.label.update(vobj.Object)
        glyphs.colour_lid(vobj.Object)
        self.label.set_visible(vobj.Visibility)

    def updateData(self, obj, prop):
        if hasattr(self, "label") and prop in ("Shape", "Label"):
            self.label.update(obj)

    def onChanged(self, vobj, prop):
        if hasattr(self, "label"):
            if prop == "Visibility":
                self.label.set_visible(vobj.Visibility)

    def task_panel(self, obj):
        from ..gui.panels.lid import LidPanel

        return LidPanel(obj)


# --------------------------------------------------------------------------------------
# Fluid properties
# --------------------------------------------------------------------------------------

class Fluid(Proxy):
    TYPE = "GWTF_Fluid"

    def setup(self, obj):
        add_property(obj, "App::PropertyEnumeration", "Material", "Fluid", "Fluid from the library, or Custom")
        if not obj.Material:
            obj.Material = FLUID_NAMES
            obj.Material = FLUID_NAMES[0]
        add_property(obj, "App::PropertyDensity", "Density", "Fluid", "Density",
                     FreeCAD.Units.Quantity("998.2 kg/m^3"))
        add_property(obj, "App::PropertyDynamicViscosity", "DynamicViscosity", "Fluid", "Dynamic viscosity",
                     FreeCAD.Units.Quantity("1.002e-3 Pa*s"))
        cp, k, beta = THERMAL.get(obj.Material, THERMAL[FLUID_NAMES[0]])
        add_property(obj, "App::PropertySpecificHeat", "SpecificHeat", "Thermal", "Specific heat capacity",
                     FreeCAD.Units.Quantity(f"{cp} J/kg/K"))
        add_property(obj, "App::PropertyThermalConductivity", "ThermalConductivity", "Thermal",
                     "Thermal conductivity", FreeCAD.Units.Quantity(f"{k} W/m/K"))
        add_property(obj, "App::PropertyThermalExpansionCoefficient", "ThermalExpansion", "Thermal",
                     "Volumetric thermal expansion coefficient (drives buoyancy)",
                     FreeCAD.Units.Quantity(f"{beta} 1/K"))

    def onChanged(self, obj, prop):
        if restoring(obj):
            return              # values being read back from a file are not changes
        if prop == "Material" and getattr(obj, "Material", "Custom") != "Custom" and "Density" in obj.PropertiesList:
            rho, mu = FLUIDS[obj.Material]
            if abs(obj.Density.getValueAs("kg/m^3") - rho) > 1e-9:
                obj.Density = FreeCAD.Units.Quantity(f"{rho} kg/m^3")
            if abs(obj.DynamicViscosity.getValueAs("Pa*s") - mu) > 1e-15:
                obj.DynamicViscosity = FreeCAD.Units.Quantity(f"{mu} Pa*s")
            if "ThermalExpansion" in obj.PropertiesList and obj.Material in THERMAL:
                cp, k, beta = THERMAL[obj.Material]
                for name, value, unit in (("SpecificHeat", cp, "J/kg/K"), ("ThermalConductivity", k, "W/m/K"),
                                          ("ThermalExpansion", beta, "1/K")):
                    if abs(float(getattr(obj, name).getValueAs(unit)) - value) > 1e-12 * max(1.0, value):
                        setattr(obj, name, FreeCAD.Units.Quantity(f"{value} {unit}"))
            obj.Label = f"Fluid: {obj.Material}"

    def rho(self, obj) -> float:
        return float(obj.Density.getValueAs("kg/m^3"))

    def nu(self, obj) -> float:
        return float(obj.DynamicViscosity.getValueAs("Pa*s")) / self.rho(obj)

    def cp(self, obj) -> float:
        return float(obj.SpecificHeat.getValueAs("J/kg/K"))

    def conductivity(self, obj) -> float:
        return float(obj.ThermalConductivity.getValueAs("W/m/K"))

    def expansion(self, obj) -> float:
        return float(obj.ThermalExpansion.getValueAs("1/K"))


class ViewFluid(ViewSettings):
    ICON = "Fluid"

    def task_panel(self, obj):
        from ..gui.panels.fluid import FluidPanel

        return FluidPanel(obj)


# --------------------------------------------------------------------------------------
# Solid bodies (conduction)
# --------------------------------------------------------------------------------------

class SolidBody(Proxy):
    TYPE = "GWTF_Solid"

    def setup(self, obj):
        add_property(obj, "App::PropertyLinkGlobal", "Body", "Solid", "The body this material belongs to")
        add_property(obj, "App::PropertyEnumeration", "Material", "Solid", "Material from the library, or Custom")
        set_enum(obj, "Material", SOLID_NAMES, SOLID_NAMES[0])
        rho, cp, k = SOLID_MATERIALS.get(obj.Material) or SOLID_MATERIALS[SOLID_NAMES[0]]
        add_property(obj, "App::PropertyDensity", "Density", "Solid", "Density",
                     FreeCAD.Units.Quantity(f"{rho} kg/m^3"))
        add_property(obj, "App::PropertySpecificHeat", "SpecificHeat", "Solid", "Specific heat capacity",
                     FreeCAD.Units.Quantity(f"{cp} J/kg/K"))
        add_property(obj, "App::PropertyThermalConductivity", "ThermalConductivity", "Solid",
                     "Thermal conductivity", FreeCAD.Units.Quantity(f"{k} W/m/K"))
        add_property(obj, "App::PropertyPower", "HeatPower", "Solid",
                     "Heat generated inside the body, spread through its volume (a chip, a coil, a resistor)")

    def onChanged(self, obj, prop):
        if restoring(obj):
            return
        if prop == "Material" and "ThermalConductivity" in obj.PropertiesList and SOLID_MATERIALS.get(obj.Material):
            rho, cp, k = SOLID_MATERIALS[obj.Material]
            for name, value, unit in (("Density", rho, "kg/m^3"), ("SpecificHeat", cp, "J/kg/K"),
                                      ("ThermalConductivity", k, "W/m/K")):
                if abs(float(getattr(obj, name).getValueAs(unit)) - value) > 1e-9 * max(1.0, value):
                    setattr(obj, name, FreeCAD.Units.Quantity(f"{value} {unit}"))
        if prop in ("Material", "Body", "HeatPower"):
            self.relabel(obj)
        study = study_of(obj)
        if study and prop in ("Material", "Density", "SpecificHeat", "ThermalConductivity", "HeatPower") \
                and getattr(study, "State", "") == "Solved":
            study.State = "Out of date"

    def relabel(self, obj):
        body = getattr(obj, "Body", None)
        if body is None or "HeatPower" not in obj.PropertiesList:
            return
        power = float(obj.HeatPower.getValueAs("W"))
        text = f"{body.Label}: {obj.Material}" + (f", {power:g} W" if power else "")
        if obj.Label != text:
            obj.Label = text

    def si(self, obj) -> tuple:
        """(density, specific heat, conductivity, heat power) in SI."""
        return (float(obj.Density.getValueAs("kg/m^3")), float(obj.SpecificHeat.getValueAs("J/kg/K")),
                float(obj.ThermalConductivity.getValueAs("W/m/K")), float(obj.HeatPower.getValueAs("W")))


class ViewSolidBody(ViewSettings):
    ICON = "Solid"

    def task_panel(self, obj):
        from ..gui.panels.solid import SolidPanel

        return SolidPanel(obj)


def solid_bodies(study) -> list:
    folder = getattr(study, "Solids", None) if study else None
    return list(folder.Items) if folder else []


def ensure_solids(study, material=None) -> list:
    """Give every body of the study a solid material object (conduction in solids)."""
    doc = study.Document
    folder = study.Solids
    if folder is None:
        folder = _make(doc, Folder, ViewFolder, "Solids", "Solid Bodies")
        folder.Role = "solids"
        study.Solids = folder
    have = {o.Body.Name for o in folder.Items if getattr(o, "Body", None) is not None}
    items = [o for o in folder.Items if getattr(o, "Body", None) in study.FluidVolume.Solids]
    for body in study.FluidVolume.Solids:
        if body.Name in have:
            continue
        sb = _make(doc, SolidBody, ViewSolidBody, "Solid", body.Label)
        sb.Body = body
        if material:
            sb.Material = material
        sb.Proxy.relabel(sb)
        items.append(sb)
    removed = [o for o in folder.Items if o not in items]
    folder.Items = items
    for o in removed:
        doc.removeObject(o.Name)
    return items


# --------------------------------------------------------------------------------------
# Boundary conditions
# --------------------------------------------------------------------------------------

class BoundaryCondition(Proxy):
    TYPE = "GWTF_BoundaryCondition"

    def setup(self, obj):
        add_property(obj, "App::PropertyString", "AutoLabel", "Condition",
                     "The name the workbench gave it last; a name you type yourself is kept", "", mode=HIDDEN)
        add_property(obj, "App::PropertyEnumeration", "ConditionType", "Condition", "What happens at these faces")
        if not obj.ConditionType:
            obj.ConditionType = list(S.BC_TYPES)
            obj.ConditionType = S.INLET_VELOCITY
        add_property(obj, "App::PropertyLinkSubList", "References", "Condition",
                     "Lid faces or wall faces this condition applies to", [])
        add_property(obj, "App::PropertySpeed", "Velocity", "Value", "Velocity normal to the opening, into the part")
        add_property(obj, "App::PropertyVolumeFlowRate", "VolumeFlowRate", "Value", "Volume flow rate")
        # FreeCAD has no mass-flow property type and PropertyQuantity is dimensionless from
        # Python, so this one is a plain float in kg/s.
        add_property(obj, "App::PropertyFloat", "MassFlowRate", "Value", "Mass flow rate in kg/s")
        add_property(obj, "App::PropertyPressure", "Pressure", "Value",
                     "Gauge pressure (relative to the reference pressure)")
        add_property(obj, "App::PropertyFloatConstraint", "TurbulenceIntensity", "Turbulence",
                     "Turbulence intensity of incoming flow, percent", (5.0, 0.1, 50.0, 0.5))
        add_property(obj, "App::PropertyEnumeration", "Thermal", "Heat Transfer",
                     "Walls: what the wall does with heat (used when the study has heat transfer)")
        set_enum(obj, "Thermal", list(S.WALL_THERMAL_TYPES), S.ADIABATIC)
        add_property(obj, "App::PropertyFloat", "Temperature", "Heat Transfer",
                     "°C. Inlets: temperature of the incoming fluid. Walls: the wall temperature, or the "
                     "ambient temperature for convection.", 20.0)
        add_property(obj, "App::PropertyHeatFlux", "HeatFlux", "Heat Transfer",
                     "Heat flux into the fluid through the wall (negative: cooling)")
        add_property(obj, "App::PropertyPower", "HeatPower", "Heat Transfer",
                     "Total heat into the fluid through these walls (negative: cooling)")
        add_property(obj, "App::PropertyThermalTransferCoefficient", "HeatTransferCoefficient", "Heat Transfer",
                     "Convection outside the wall: heat transfer coefficient to the ambient temperature")
        if obj.HeatTransferCoefficient.Value == 0:
            obj.HeatTransferCoefficient = FreeCAD.Units.Quantity("10 W/m^2/K")
        add_property(obj, "App::PropertyFloat", "Concentration", "Concentration",
                     "Inlets, when the study tracks a concentration: how much of it comes in, percent", 0.0)
        add_property(obj, "App::PropertyEnumeration", "TimeVariation", "Change in Time",
                     "Transient studies: how the value changes in time. Ramp up starts from nothing; Sine "
                     "swings about the value; Table follows your own points.")
        set_enum(obj, "TimeVariation", list(S.PROFILES), S.PROFILE_CONSTANT)
        add_property(obj, "App::PropertyFloat", "RampTime", "Change in Time",
                     "Ramp up: seconds to reach the full value", 1.0)
        add_property(obj, "App::PropertyFloat", "Amplitude", "Change in Time",
                     "Sine: how far the value swings either way, percent of the value", 10.0)
        add_property(obj, "App::PropertyFloat", "Frequency", "Change in Time", "Sine: cycles per second (Hz)", 1.0)
        add_property(obj, "App::PropertyFloatList", "TableTimes", "Change in Time", "Table: times in seconds")
        add_property(obj, "App::PropertyFloatList", "TableFactors", "Change in Time",
                     "Table: the value at each time as a fraction of the set value (1 = the set value)")
        add_property(obj, "App::PropertyFloat", "PulseRate", "Change in Time",
                     "Pulse train: pulses a minute; the set value is the peak", 15.0)
        add_property(obj, "App::PropertyFloat", "PulseOn", "Change in Time",
                     "Pulse train: the part of each cycle that flows, percent (the rest is still)", 40.0)
        add_property(obj, "App::PropertyEnumeration", "PulseShape", "Change in Time",
                     "Pulse train: each pulse rises and falls smoothly (half-sine) or is on and off (square)")
        set_enum(obj, "PulseShape", list(S.PULSE_SHAPES), S.PULSE_SHAPES[0])
        add_property(obj, "App::PropertyEnumeration", "ParticleWall", "Particles",
                     "Walls, when the study has particles: they stick here, or bounce off")
        set_enum(obj, "ParticleWall", ["Stick", "Bounce"], "Stick")
        add_property(obj, "App::PropertyFloat", "Restitution", "Particles",
                     "Bounce: the share of the speed across the wall a particle keeps (0 to 1)", 0.8)
        add_property(obj, "App::PropertyEnumeration", "WallCharge", "Electric Charge",
                     "Walls: uncharged (an insulator with no charge on it), grounded (anti-static or "
                     "conductive, 0 V), or charged to a surface voltage")
        set_enum(obj, "WallCharge", list(WALL_CHARGES), WALL_CHARGES[0])
        add_property(obj, "App::PropertyFloat", "SurfaceVoltage", "Electric Charge",
                     "Charged walls: the surface voltage, kV (as a field meter reads it; rubbed plastics can "
                     "reach several kV, either sign)", 1.0)
        if obj.Velocity.Value == 0 and obj.ConditionType == S.INLET_VELOCITY:
            obj.Velocity = FreeCAD.Units.Quantity("1 m/s")

    def value_si(self, obj) -> float:
        t = obj.ConditionType
        if t == S.INLET_VELOCITY:
            return float(obj.Velocity.getValueAs("m/s"))
        if t == S.INLET_VOLUME_FLOW:
            return float(obj.VolumeFlowRate.getValueAs("m^3/s"))
        if t == S.INLET_MASS_FLOW:
            return float(obj.MassFlowRate)
        if t in S.PRESSURE_TYPES:
            return float(obj.Pressure.getValueAs("Pa"))
        return 0.0

    def relabel(self, obj):
        """Name it after what it does ("Inlet Velocity — 2 m/s"), unless you renamed it."""
        from ..foam import spec as S

        auto = getattr(obj, "AutoLabel", "")
        if obj.Label in (auto, "") or obj.Label in S.BC_TYPES or obj.Label.rstrip("0123456789") in S.BC_TYPES:
            text = self.summary(obj)
            if obj.Label == auto and (auto == text or (auto.startswith(text + " ")
                                                       and auto[len(text) + 1:].isdigit())):
                return                      # already named for these settings
            taken = {o.Label for o in obj.Document.Objects if o is not obj}
            label, n = text, 2
            while label in taken:           # "… 2", not FreeCAD's "…001"
                label, n = f"{text} {n}", n + 1
            obj.Label = label
            obj.AutoLabel = obj.Label

    def summary(self, obj) -> str:
        base = self._flow_summary(obj)
        study = study_of(obj)
        heat = self.thermal_summary(obj) if study is not None and has_heat(study) else ""
        if not heat:
            return base
        if obj.ConditionType == S.WALL:
            return f"{S.WALL} — {heat}"
        return f"{base}, {heat}"

    def _flow_summary(self, obj) -> str:
        t = obj.ConditionType
        if t == S.INLET_VELOCITY:
            return f"{t} — {_si(obj.Velocity, 'm/s')}"
        if t == S.INLET_VOLUME_FLOW:
            return f"{t} — {_flow_text(obj.VolumeFlowRate)}"
        if t == S.INLET_MASS_FLOW:
            return f"{t} — {obj.MassFlowRate:g} kg/s"
        if t in S.PRESSURE_TYPES:
            return f"{t} — {_si(obj.Pressure, 'Pa')} gauge"
        return t

    def thermal_summary(self, obj) -> str:
        """The heat-transfer part of the condition, for studies that have it ('' if none)."""
        t = obj.ConditionType
        if t in S.INLET_TYPES:
            return f"{obj.Temperature:g} °C"
        if t != S.WALL:
            return ""
        k = obj.Thermal
        if k == S.WALL_TEMPERATURE:
            return f"{obj.Temperature:g} °C"
        if k == S.HEAT_FLUX:
            return f"{float(obj.HeatFlux.getValueAs('W/m^2')):g} W/m²"
        if k == S.HEAT_POWER:
            return f"{float(obj.HeatPower.getValueAs('W')):g} W"
        if k == S.CONVECTION:
            return f"h = {float(obj.HeatTransferCoefficient.getValueAs('W/m^2/K')):g} W/(m²·K) to {obj.Temperature:g} °C"
        return ""

    def onChanged(self, obj, prop):
        if restoring(obj):
            return              # values being read back from a file are not changes
        study = study_of(obj)
        if study and prop in ("ConditionType", "References", "Velocity", "VolumeFlowRate", "MassFlowRate",
                              "Pressure", "TurbulenceIntensity", "Thermal", "Temperature", "HeatFlux",
                              "HeatPower", "HeatTransferCoefficient", "Concentration", "TimeVariation", "RampTime", "Amplitude",
                              "Frequency", "TableTimes", "TableFactors", "PulseRate", "PulseOn", "PulseShape",
                              "ParticleWall", "Restitution", "WallCharge", "SurfaceVoltage") \
                and getattr(study, "State", "") == "Solved":
            study.State = "Out of date"


def _si(q, unit: str) -> str:
    """Flow-friendly text for a quantity (m/s, Pa/kPa) whatever the user's unit schema."""
    try:
        from ..results.fields import format_value

        return format_value(float(q.getValueAs(unit)), unit)
    except Exception:
        return q.UserString


def _flow_text(q) -> str:
    try:
        lpm = q.getValueAs("m^3/s") * 60000.0
        return f"{lpm:.4g} L/min"
    except Exception:
        return q.UserString


class ViewBoundaryCondition(ViewProxy):
    ICON = "BoundaryCondition"

    def getIcon(self):
        from .base import icon

        t = getattr(self.Object, "ConditionType", "")
        if t in S.INLET_TYPES:
            return icon("Inlet")
        if t in (S.OUTLET_PRESSURE, S.OUTLET_OUTFLOW):
            return icon("Outlet")
        return icon("Wall")

    def attach(self, vobj):
        super().attach(vobj)
        from ..gui import glyphs

        self.glyph = glyphs.ConditionGlyph()
        vobj.addDisplayMode(self.glyph.root, "Glyph")
        self.glyph.update(vobj.Object)

    def getDisplayModes(self, vobj):
        return ["Glyph"]

    def getDefaultDisplayMode(self):
        return "Glyph"

    def updateData(self, obj, prop):
        if hasattr(self, "glyph") and prop in ("ConditionType", "References"):
            self.glyph.update(obj)

    def onDelete(self, vobj, subelements):
        # its lids go back to the colour of a lid with no condition
        from PySide import QtCore

        from ..gui import glyphs

        doc = vobj.Object.Document
        QtCore.QTimer.singleShot(0, lambda: glyphs.colour_lids(doc))
        return super().onDelete(vobj, subelements)

    def task_panel(self, obj):
        from ..gui.panels.condition import ConditionPanel

        return ConditionPanel(obj)


# --------------------------------------------------------------------------------------
# Goals
# --------------------------------------------------------------------------------------

class Goal(Proxy):
    TYPE = "GWTF_Goal"

    def setup(self, obj):
        add_property(obj, "App::PropertyEnumeration", "GoalType", "Goal", "What to measure")
        set_enum(obj, "GoalType", list(S.GOAL_TYPES), S.GOAL_PRESSURE_DROP)
        add_property(obj, "App::PropertyEnumeration", "Quantity", "Goal", "Measured quantity")
        add_property(obj, "App::PropertyLinkSub", "TorqueAxis", "Goal",
                     "Torque goals: a circular edge or round face whose axis the torque is about (empty: the "
                     "study's rotating region's axis)")
        set_enum(obj, "Quantity", list(S.SURFACE_QUANTITIES + S.FLOW_QUANTITIES + S.ALL_FORCE_QUANTITIES
                                       + S.THERMAL_SURFACE_QUANTITIES + S.BODY_QUANTITIES
                                       + S.SCALAR_SURFACE_QUANTITIES), S.Q_PRESSURE)
        add_property(obj, "App::PropertyLinkListGlobal", "Bodies", "Goal",
                     "Bodies whose temperature a body goal measures (conduction in solids)", [])
        add_property(obj, "App::PropertyLinkSubList", "References", "Goal",
                     "Surfaces measured (for a pressure drop: the upstream surface)", [])
        add_property(obj, "App::PropertyLinkSubList", "ReferencesB", "Goal",
                     "Downstream surface of a pressure drop", [])
        add_property(obj, "App::PropertyVector", "Point", "Goal", "Location of a point goal")
        add_property(obj, "App::PropertyBool", "UseForConvergence", "Goal",
                     "The run finishes once every goal with this ticked has settled", True)
        add_property(obj, "App::PropertyFloat", "Value", "Result", "Value from the last run", 0.0, mode=READ_ONLY)
        add_property(obj, "App::PropertyString", "Unit", "Result", "Unit of Value", "", mode=READ_ONLY)
        add_property(obj, "App::PropertyBool", "HasValue", "Result", "Whether the last run gave a value", False,
                     mode=HIDDEN)
        add_property(obj, "App::PropertyString", "Key", "Goal",
                     "Identity shared with this goal's copies in cloned studies (for comparing)", "", mode=HIDDEN)
        if not obj.Key:
            obj.Key = obj.Name
        add_property(obj, "App::PropertyBool", "Converged", "Result", "Whether the goal settled", False,
                     mode=READ_ONLY)
        add_property(obj, "App::PropertyFloat", "Fluctuation", "Result",
                     "How much the goal still swings at the end of the run, ± percent of its value", 0.0,
                     mode=READ_ONLY)

    def onChanged(self, obj, prop):
        if restoring(obj):
            return              # values being read back from a file are not changes
        study = study_of(obj)
        if study and prop in ("GoalType", "Quantity", "References", "ReferencesB", "Point", "Bodies") \
                and getattr(study, "State", "") == "Solved":
            study.State = "Out of date"


class ViewGoal(ViewSettings):
    ICON = "Goal"

    def task_panel(self, obj):
        from ..gui.panels.goal import GoalPanel

        return GoalPanel(obj)


# --------------------------------------------------------------------------------------
# Mesh
# --------------------------------------------------------------------------------------

class MeshSettings(Proxy):
    TYPE = "GWTF_Mesh"

    def setup(self, obj):
        add_property(obj, "App::PropertyIntegerConstraint", "Level", "Mesh",
                     "1 = coarse and fast, 5 = fine and slow", (3, 1, 5, 1))
        add_property(obj, "App::PropertyBool", "BoundaryLayers", "Mesh",
                     "Thin cells along walls for accurate wall friction and heat transfer", True)
        add_property(obj, "App::PropertyIntegerConstraint", "LayerCount", "Mesh",
                     "Number of boundary layers. 0 lets the mesh level decide.", (0, 0, 10, 1))
        add_property(obj, "App::PropertyLinkList", "Refinements", "Mesh", "Local refinements", [], mode=HIDDEN)

    def onChanged(self, obj, prop):
        if restoring(obj):
            return              # values being read back from a file are not changes
        study = study_of(obj)
        if study and prop in ("Level", "BoundaryLayers", "LayerCount") \
                and getattr(study, "State", "") in ("Solved", "Meshed"):
            study.State = "Out of date"


class ViewMeshSettings(ViewSettings):
    ICON = "Mesh"

    def claimChildren(self):
        return list(getattr(self.Object, "Refinements", []))

    def task_panel(self, obj):
        from ..gui.panels.mesh import MeshPanel

        return MeshPanel(obj)


class Refinement(Proxy):
    TYPE = "GWTF_Refinement"

    def setup(self, obj):
        add_property(obj, "App::PropertyLinkSubList", "References", "Refinement",
                     "Faces (walls or lids) to refine the mesh around", [])
        add_property(obj, "App::PropertyIntegerConstraint", "ExtraLevels", "Refinement",
                     "Each extra level halves the cell size near these faces", (1, 1, 3, 1))


class ViewRefinement(ViewSettings):
    ICON = "Refinement"

    def task_panel(self, obj):
        from ..gui.panels.refinement import RefinementPanel

        return RefinementPanel(obj)


# --------------------------------------------------------------------------------------
# Lookup helpers
# --------------------------------------------------------------------------------------

def study_of(obj):
    """The study an object belongs to (walking up the claimed-children tree)."""
    if obj is None:
        return None
    if is_type(obj, "GWTF_Study"):
        return obj
    for o in obj.InList:
        if is_type(o, "GWTF_Study"):
            return o
        if is_type(o, "GWTF_Folder", "GWTF_FluidVolume", "GWTF_Mesh"):
            s = study_of(o)
            if s:
                return s
    return None


def focus_box(study):
    """Where the interesting flow is: the fluid region, or for external flow the bodies."""
    bb = FreeCAD.BoundBox()
    if study is None:
        return bb
    if is_external(study):
        for b in study.FluidVolume.Solids:
            if hasattr(b, "Shape") and not b.Shape.isNull():
                bb.add(b.Shape.BoundBox)
        dom = study.Domain
        if dom is not None and not dom.Shape.isNull() and bb.isValid():
            bb = bb.intersected(dom.Shape.BoundBox) if bb.intersect(dom.Shape.BoundBox) else bb
        return bb
    fv = study.FluidVolume
    return fv.Shape.BoundBox if fv and not fv.Shape.isNull() else bb


def view_region(study):
    """For external flow, the part of the domain worth plotting (mm): from one body length
    upstream to three downstream, one body length either side. None for internal flow."""
    if not is_external(study) or study.Domain is None or study.Domain.Shape.isNull():
        return None
    bb = focus_box(study)
    if not bb.isValid():
        return None
    dom = study.Domain
    d = dom.Proxy.direction(dom)
    L = max(bb.XLength, bb.YLength, bb.ZLength)
    lo = [bb.XMin - L, bb.YMin - L, bb.ZMin - L]
    hi = [bb.XMax + L, bb.YMax + L, bb.ZMax + L]
    for i in range(3):                      # three body lengths behind instead of one
        if d[i] > 0:
            hi[i] += 2 * L * d[i]
        elif d[i] < 0:
            lo[i] += 2 * L * d[i]
    dmin, dmax = dom.Min, dom.Max
    lo = [max(a, b) for a, b in zip(lo, dmin)]
    hi = [min(a, b) for a, b in zip(hi, dmax)]
    return FreeCAD.Vector(*lo), FreeCAD.Vector(*hi)


def studies(doc) -> list:
    return [o for o in doc.Objects if is_type(o, "GWTF_Study")] if doc else []


def conditions(study) -> list:
    """The study's boundary conditions (its Conditions folder also holds porous and rotating
    regions: see objects.regions)."""
    if not study or not study.Conditions:
        return []
    return [o for o in study.Conditions.Items if is_type(o, "GWTF_BoundaryCondition")]


def goals(study) -> list:
    return [o for o in study.Goals.Items] if study and study.Goals else []


def lids(study) -> list:
    return list(study.FluidVolume.Lids) if study and study.FluidVolume else []


# --------------------------------------------------------------------------------------
# Creation
# --------------------------------------------------------------------------------------

def _make(doc, proxy_cls, view_cls, name, label, ftype="App::FeaturePython"):
    obj = doc.addObject(ftype, name)
    proxy_cls(obj)
    obj.Label = label
    if FreeCAD.GuiUp:
        view_cls(obj.ViewObject)
    return obj


def make_study(doc, solids, name="Study", regime=REGIMES[0], fluid=FLUID_NAMES[0],
               density=None, viscosity=None, analysis="Internal", speed=None, direction="+X", default_goals=True,
               heat_transfer=False, gravity=None, conduction=False, solid_material=None):
    study = _make(doc, Study, ViewStudy, "Study", name)
    study.FlowRegime = regime
    study.AnalysisType = analysis
    study.HeatTransfer = bool(heat_transfer)
    if gravity:
        study.Gravity = True
        study.GravityDirection = gravity
    fv = _make(doc, FluidVolume, ViewFluidVolume, "FluidVolume", "Fluid Volume", "Part::FeaturePython")
    fv.Solids = list(solids)
    if analysis == "External":
        dom = _make(doc, Domain, ViewDomain, "Domain", "Domain", "Part::FeaturePython")
        dom.Bodies = list(solids)
        dom.Direction = direction
        if speed:
            dom.Speed = FreeCAD.Units.Quantity(f"{speed} m/s")
        study.Domain = dom
        fv.Domain = dom
        if FreeCAD.GuiUp:
            dom.ViewObject.DisplayMode = "Wireframe"
    fl = _make(doc, Fluid, ViewFluid, "Fluid", f"Fluid: {fluid}")
    fl.Material = fluid
    if fluid == "Custom" and density and viscosity:
        fl.Density = FreeCAD.Units.Quantity(f"{density} kg/m^3")
        fl.DynamicViscosity = FreeCAD.Units.Quantity(f"{viscosity} Pa*s")
    cond = _make(doc, Folder, ViewFolder, "Conditions", "Boundary Conditions")
    cond.Role = "conditions"
    gl = _make(doc, Folder, ViewFolder, "Goals", "Goals")
    gl.Role = "goals"
    from .. import settings
    from ..foam.case_writer import LEVEL_NAMES

    level = settings.default_mesh_level()
    mesh = _make(doc, MeshSettings, ViewMeshSettings, "Mesh", f"Mesh — Level {level} ({LEVEL_NAMES[level]})")
    mesh.Level = level
    study.Cores = settings.default_cores()
    res = _make(doc, Folder, ViewFolder, "Results", "Results")
    res.Role = "results"
    study.FluidVolume, study.Fluid, study.Conditions = fv, fl, cond
    study.Goals, study.Mesh, study.Results = gl, mesh, res
    if FreeCAD.GuiUp:
        fv.ViewObject.Visibility = False
    if heat_transfer and conduction:
        study.SolidConduction = True
        ensure_solids(study, solid_material)
    if analysis == "External" and default_goals:
        # a runnable study straight away: drag on every body
        for q, label in ((S.Q_DRAG, "Drag"), (S.Q_CD, "Drag Coefficient")):
            g = make_goal(study, S.GOAL_FORCE, label)
            g.Quantity = q
    return study


def make_lid(study, references, label="Lid"):
    doc = study.Document
    lid = _make(doc, Lid, ViewLid, "Lid", label, "Part::FeaturePython")
    lid.References = references
    fv = study.FluidVolume
    fv.Lids = list(fv.Lids) + [lid]
    return lid


def lid_for_cap(study, solids_objs, cap, label):
    """A lid over *cap* (an opening found by Find Openings): on the part face that goes
    round it when there is one (so it follows edits of the part), else holding the cap."""
    from ..geometry import fluid as G

    tol = max(cap.BoundBox.DiagonalLength * 1e-6, 1e-6)
    for body in solids_objs:
        for i, f in enumerate(body.Shape.Faces):
            if f.distToShape(cap)[0] > tol:
                continue
            for c in G.opening_of(f):
                if abs(c.Area - cap.Area) <= 1e-6 * max(cap.Area, 1.0) and \
                        (c.CenterOfMass - cap.CenterOfMass).Length <= 1e-4 * max(cap.BoundBox.DiagonalLength, 1.0):
                    return make_lid(study, [(body, (f"Face{i + 1}",))], label)
    lid = make_lid(study, [], label)
    lid.Cap = cap
    return lid


def flow_faces(study) -> list:
    """The faces of the part (not lids) that an inlet or outlet is on: the fluid region is
    the one these open onto."""
    from ..foam import spec as S

    out = []
    for bc in conditions(study) if study else []:
        if bc.ConditionType not in S.INLET_TYPES and bc.ConditionType not in (S.OUTLET_PRESSURE,
                                                                              S.OUTLET_OUTFLOW):
            continue
        for ref, subs in bc.References:
            if is_type(ref, "GWTF_Lid") or not hasattr(ref, "Shape"):
                continue
            for sub in subs:
                if sub.startswith("Face"):
                    try:
                        out.append(ref.Shape.getElement(sub))
                    except Exception:  # noqa: BLE001 - the face is gone from the part
                        pass
    return out


def make_condition(study, bc_type, references, label=None):
    doc = study.Document
    bc = _make(doc, BoundaryCondition, ViewBoundaryCondition, "Condition", label or bc_type)
    bc.ConditionType = bc_type
    bc.References = references
    folder = study.Conditions
    folder.Items = list(folder.Items) + [bc]
    return bc


def default_goal(study):
    """A pressure drop from the first inlet to the first outlet, when the study has both;
    else None. The first goal most studies want."""
    from ..foam import spec as S

    if is_external(study):
        return None
    ins = [c for c in conditions(study) if c.ConditionType in S.INLET_TYPES and c.References]
    outs = [c for c in conditions(study) if c.ConditionType in (S.OUTLET_PRESSURE, S.OUTLET_OUTFLOW)
            and c.References]
    if not ins or not outs:
        return None
    g = make_goal(study, S.GOAL_PRESSURE_DROP, "Pressure drop")
    g.References = ins[0].References
    g.ReferencesB = outs[0].References
    return g


def make_goal(study, goal_type, label=None):
    doc = study.Document
    g = _make(doc, Goal, ViewGoal, "Goal", label or goal_type)
    g.GoalType = goal_type
    folder = study.Goals
    folder.Items = list(folder.Items) + [g]
    return g


def make_refinement(study, references):
    doc = study.Document
    r = _make(doc, Refinement, ViewRefinement, "Refinement", "Local Refinement")
    r.References = references
    study.Mesh.Refinements = list(study.Mesh.Refinements) + [r]
    return r


def add_result(study, obj):
    folder = study.Results
    folder.Items = list(folder.Items) + [obj]
