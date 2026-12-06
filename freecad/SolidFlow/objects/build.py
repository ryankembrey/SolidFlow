# SPDX-License-Identifier: LGPL-2.1-or-later
"""Turn a study in the document into a case specification plus geometry."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import FreeCAD
import Part

from ..foam import spec as S
from .base import patch_name
from .study import (DIRECTIONS, GRAVITY, conditions, conducts, ensure_solids, flow_faces, goals, has_heat,
                    is_external, is_transient, lids, solid_bodies, study_of, tracks_concentration, turbulence_of)
from .regions import rotating_regions


class StudyError(Exception):
    """Something the user must fix before the study can run (message is shown as-is).
    *obj* is the object to edit to fix it, when there is one."""

    def __init__(self, message, obj=None):
        super().__init__(message)
        self.obj = obj


@dataclass
class Prepared:
    spec: S.CaseSpec
    fluid: object                       # Part solid, mm
    patches: dict                       # patch name -> list of Part faces (mm)
    lid_patch: dict = field(default_factory=dict)      # lid object name -> patch name
    face_patch: dict = field(default_factory=dict)     # (object name, Face#) -> patch name
    warnings: list = field(default_factory=list)
    body_patch: dict = field(default_factory=dict)     # body object name -> patch name (external flow)
    solids: dict = field(default_factory=dict)         # conduction: solid region -> body shape (mm)
    named: dict = field(default_factory=dict)          # conduction: patch -> faces with a surface of their own
    body_region: dict = field(default_factory=dict)    # conduction: body object name -> solid region
    zones: dict = field(default_factory=dict)          # porous / rotating region: zone name -> body (mm)

    def write(self, case_dir: str):
        """Write the OpenFOAM case (see ``case_writer.write_case``)."""
        from ..foam import case_writer as W

        return W.write_case(case_dir, self.spec, self.fluid, self.patches, zones=self.zones,
                            solids=self.solids or None,
                            named=self.named or None)


def case_folder(study) -> str:
    """Where the study's OpenFOAM case goes: next to the document, in <file>_flow/<study>.
    OpenFOAM cannot use a folder with a space in its path, so such a place is swapped for one
    it can use (the short Windows form of the same folder, else one under the workbench's
    data folder), the same one every time."""
    from ..foam import environment as E

    doc = study.Document
    if doc.FileName:
        base = os.path.splitext(doc.FileName)[0] + "_flow"
    else:
        base = os.path.join(E.user_data_dir(), "unsaved", doc.Name)
    return E.safe_dir(os.path.join(base, study.Name))


def _resolve(refs, lid_patch, wall_faces, body_patch=None):
    """Patch names for a LinkSubList: lids map to their patch, part faces to their own patch,
    whole bodies (external flow) to the body's patch."""
    names = []
    body_patch = body_patch or {}
    for obj, subs in refs:
        if obj.Name in lid_patch:
            names.append(lid_patch[obj.Name])
            continue
        if obj.Name in body_patch and (not subs or all(not x for x in subs)):
            names.append(body_patch[obj.Name])
            continue
        for sub in subs:
            key = (obj.Name, sub)
            if key in wall_faces:
                names.append(wall_faces[key][0])
    return list(dict.fromkeys(names))


def prepare(study, processes: int = 1) -> Prepared:
    if is_external(study):
        return _prepare_external(study, processes)
    fv = study.FluidVolume
    if not fv.Solids:
        raise StudyError("The study has no geometry. Edit the Fluid Volume and pick the bodies that hold the fluid.",
                         fv)
    natural = has_heat(study) and getattr(study, "Gravity", False)
    if not lids(study) and not natural and not flow_faces(study):
        raise StudyError("Add an inlet and an outlet: a Boundary Condition on the face the fluid comes in "
                         "through and one on the face it leaves through (a face of the part, or a Lid). "
                         "Other openings are closed as walls.")
    fv.recompute()
    if not fv.Sealed or fv.Shape.isNull():
        raise StudyError(fv.Status or "The fluid region is not sealed.", fv)
    fluid = fv.Shape.Solids[0]

    taken: set = set()
    lid_patch, named = {}, {}
    for lid in lids(study):
        if lid.Shape.isNull():
            continue
        name = patch_name(lid.Label, taken)
        lid_patch[lid.Name] = name
        named[name] = lid.Shape.Faces

    # wall faces picked by conditions, goals or refinements get their own patch
    wall_faces = {}
    refs_lists = []
    for bc in conditions(study):
        refs_lists.append(bc.References)
    for g in goals(study):
        refs_lists.append(g.References)
        refs_lists.append(g.ReferencesB)
    for r in study.Mesh.Refinements:
        refs_lists.append(r.References)
    for refs in refs_lists:
        for obj, subs in refs:
            if obj.Name in lid_patch:
                continue
            for sub in subs:
                if not sub.startswith("Face") or (obj.Name, sub) in wall_faces:
                    continue
                try:
                    face = obj.Shape.getElement(sub)
                except Exception:
                    continue
                pname = patch_name(f"{obj.Label}_{sub}", taken)
                wall_faces[(obj.Name, sub)] = (pname, face)
                named[pname] = [face]

    from ..geometry import fluid as G

    patches = G.assign_patches(fluid, named, default="walls")
    missing = [n for n in lid_patch.values() if n not in patches]
    if missing:
        raise StudyError("These lids do not touch the fluid region: " + ", ".join(missing))
    conduction = conducts(study)
    if conduction and getattr(fv, "BodiesAreFluid", False):
        raise StudyError("The bodies are the fluid in this study, so heat can't conduct through them. "
                         "Switch off Conduction through the bodies, or set Fluid Volume ▸ Fluid is to "
                         "Inside the bodies.")
    solid_shapes, body_region, solid_specs = {}, {}, []
    if conduction:
        # every body conducts: picked faces may lie on its outside, so they count even when
        # the fluid does not touch them
        patches = dict(patches)
        for n, fs in named.items():
            patches.setdefault(n, fs)
        solid_shapes, body_region, solid_specs = _solids(study, taken)

    fl = study.Fluid
    rho = fl.Proxy.rho(fl)
    nu = fl.Proxy.nu(fl)
    turbulence = _turbulence(study)

    boundaries = []
    for bc in conditions(study):
        pnames = [p for p in _resolve(bc.References, lid_patch, wall_faces) if p in patches]
        if not pnames:
            if any(subs for _o, subs in bc.References):
                faces = ", ".join(f"{s} · {o.Label}" for o, subs in bc.References for s in subs if s) or \
                    ", ".join(o.Label for o, _s in bc.References)
                raise StudyError(f"“{bc.Label}” is on {faces}, which the fluid doesn't touch. Pick a face "
                                 "the fluid is against, or a Lid over the opening.", bc)
            raise StudyError(f"“{bc.Label}” is not applied to any face. Edit it and pick a lid or wall face.", bc)
        boundaries.append(S.BoundarySpec(bc.Label, bc.ConditionType, pnames, bc.Proxy.value_si(bc),
                                         bc.TurbulenceIntensity / 100.0, **_thermal_bc(bc),
                                         profile=profile_of(bc), concentration=bc.Concentration,
                                         **_particle_wall(bc)))
    # a lid with no condition is a wall, like every other face without one

    goal_specs = []
    for g in goals(study):
        gs = S.GoalSpec(g.Label, g.GoalType, g.Quantity,
                        [p for p in _resolve(g.References, lid_patch, wall_faces) if p in patches],
                        [p for p in _resolve(g.ReferencesB, lid_patch, wall_faces) if p in patches],
                        tuple(c * 0.001 for c in g.Point), g.UseForConvergence)
        if g.Quantity == S.Q_TORQUE:
            gs.point, gs.axis = _torque_axis(g, study)
        if g.GoalType == S.GOAL_PRESSURE_DROP and (not gs.patches or not gs.patches_b):
            raise StudyError(f"Goal “{g.Label}” needs an upstream and a downstream surface.", g)
        if g.GoalType in (S.GOAL_SURFACE_AVERAGE, S.GOAL_FLOW_RATE, S.GOAL_FORCE) and not gs.patches:
            raise StudyError(f"Goal “{g.Label}” is not measuring any surface.", g)
        if g.GoalType == S.GOAL_POINT and not fluid.isInside(FreeCAD.Vector(*g.Point), 1e-6, True):
            region = _region_at(FreeCAD.Vector(*g.Point), solid_shapes) if conduction else None
            if region is None:
                raise StudyError(f"The point of goal “{g.Label}” is outside the fluid"
                                 + (" and the bodies." if conduction else "."), g)
            if g.Quantity != S.Q_TEMPERATURE:
                raise StudyError(f"The point of goal “{g.Label}” is inside a body, where only the temperature "
                                 "is known.", g)
            gs.region = region
        elif g.GoalType == S.GOAL_POINT and conduction:
            gs.region = W_FLUID
        if g.GoalType == S.GOAL_BODY:
            if not conduction:
                raise StudyError(f"Goal “{g.Label}” measures a body's temperature: switch on conduction in "
                                 "solids in the study settings.", g)
            gs.bodies = [body_region[b.Name] for b in getattr(g, "Bodies", []) if b.Name in body_region]
            if not gs.bodies:
                raise StudyError(f"Goal “{g.Label}” has no body to measure. Pick one of the study's bodies.", g)
        goal_specs.append(gs)

    m = study.Mesh
    refinements = [S.RefinementSpec(r.Label, [p for p in _resolve(r.References, lid_patch, wall_faces)
                                              if p in patches], r.ExtraLevels)
                   for r in m.Refinements]
    porous, rotating, zones = _regions(study, rho, nu, conduction,
                                       lambda refs: [p for p in _resolve(refs, lid_patch, wall_faces) if p in patches])
    particles = _particles(study, conduction,
                           lambda refs: [p for p in _resolve(refs, lid_patch, wall_faces) if p in patches])
    spec = S.CaseSpec(
        name=study.Label, density=rho, viscosity=nu, turbulence=turbulence,
        boundaries=boundaries, goals=goal_specs, porous=porous, rotating=rotating,
        mesh=S.MeshSpec(level=m.Level, boundary_layers=m.BoundaryLayers, layers=m.LayerCount,
                        refinements=refinements),
        max_iterations=study.MaxIterations, goal_tolerance=study.GoalTolerance / 100.0,
        processes=processes, thermal=thermal_spec(study),
        transient=transient_spec(study), scalar=scalar_spec(study), solids=solid_specs,
        particles=particles, gravity_dir=tuple(float(c) for c in DIRECTIONS[study.GravityDirection]),
    )
    prepared = Prepared(spec, fluid, patches, lid_patch, {k: v[0] for k, v in wall_faces.items()},
                        solids=solid_shapes, named=named if conduction else {}, body_region=body_region,
                        zones=zones)
    if not goal_specs:
        prepared.warnings.append("No goals are defined, so the run stops on residuals alone. "
                                 "Add a goal (for example a pressure drop) for a reliable answer.")
    return prepared


def _picked_faces(study, taken, skip=()):
    """Wall faces picked by conditions, goals or refinements: (object, Face#) -> (patch, face)."""
    wall_faces, named = {}, {}
    refs_lists = [bc.References for bc in conditions(study)]
    for g in goals(study):
        refs_lists += [g.References, g.ReferencesB]
    refs_lists += [r.References for r in study.Mesh.Refinements]
    refs_lists += [r.StillWalls for r in rotating_regions(study)]
    for refs in refs_lists:
        for obj, subs in refs:
            if obj.Name in skip:
                continue
            for sub in subs:
                if not sub.startswith("Face") or (obj.Name, sub) in wall_faces:
                    continue
                try:
                    face = obj.Shape.getElement(sub)
                except Exception:
                    continue
                pname = patch_name(f"{obj.Label}_{sub}", taken)
                wall_faces[(obj.Name, sub)] = (pname, face)
                named[pname] = [face]
    return wall_faces, named


def reference_length(bb, faces: dict) -> float:
    """The body size the external mesh is sized from (mm): the middle one of its three extents,
    with half and quarter models mirrored across their symmetry planes first."""
    from ..foam import spec as Sp

    dims = [bb.XLength, bb.YLength, bb.ZLength]
    for i, axis in enumerate("XYZ"):
        if Sp.SYMMETRY_PLANE in (faces.get(axis + "Min"), faces.get(axis + "Max")):
            dims[i] *= 2
    return sorted(dims)[1]


def _prepare_external(study, processes: int) -> Prepared:
    if conducts(study):
        raise StudyError("Conduction through the bodies works for internal flow so far. For flow around a "
                         "part, untick Conduction in the study settings (the bodies' surfaces can still be "
                         "heated with Wall conditions).")
    from ..geometry import external as X
    from ..geometry import fluid as G

    dom = study.Domain
    if dom is None:
        raise StudyError("The study has no domain. Create the study again as an external flow study.")
    bodies = [b for b in study.FluidVolume.Solids if hasattr(b, "Shape") and not b.Shape.isNull()]
    if not bodies:
        raise StudyError("The study has no geometry. Pick the bodies the fluid flows around.")
    dom.recompute()
    if dom.Status:
        raise StudyError(dom.Status)
    faces = dom.Proxy.faces(dom)
    dmin, dmax = dom.Min, dom.Max
    direction = dom.Proxy.direction(dom)
    speed = float(dom.Speed.getValueAs("m/s"))
    if speed <= 0:
        raise StudyError("Set the free-stream speed of the domain.")
    for bc in conditions(study):
        if bc.ConditionType not in (S.WALL, S.SLIP_WALL, S.SYMMETRY):
            raise StudyError(f"“{bc.Label}”: an external flow study takes its inflow from the domain, so only wall "
                             "conditions can go on the bodies.")

    taken: set = set()
    body_patch = {b.Name: patch_name(b.Label, taken) for b in bodies}
    wall_faces, named = _picked_faces(study, taken)
    wetted = X.wetted([b.Shape for b in bodies], dmin, dmax)
    if wetted is None:
        raise StudyError("No body is inside the domain.")
    length = reference_length(wetted.BoundBox, faces)
    from ..foam import case_writer as W

    base, _, _ = W.external_sizing(S.ExternalSpec((speed, 0, 0), (0, 0, 0), (1, 1, 1),
                                                  reference_length=length * 0.001), study.Mesh.Level)
    patches: dict = {}
    fitted_all = []
    for b in bodies:
        fitted = X.fit_bodies([b.Shape], dmin, dmax, faces, margin=2 * base * 1000)
        if not fitted:
            continue
        shape = Part.makeCompound(fitted)
        fitted_all.extend(fitted)
        mine = {k: v for k, v in named.items() if any(wf[0] == k for key, wf in wall_faces.items()
                                                      if key[0] == b.Name)}
        for name, fs in G.assign_patches(shape, mine, default=body_patch[b.Name]).items():
            patches.setdefault(name, []).extend(fs)
    if not fitted_all:
        raise StudyError("No body is inside the domain.")
    fluid = Part.makeCompound(fitted_all)

    fl = study.Fluid
    rho = fl.Proxy.rho(fl)
    nu = fl.Proxy.nu(fl)
    turbulence = _turbulence(study)
    boundaries = []
    for bc in conditions(study):
        pnames = [p for p in _resolve(bc.References, {}, wall_faces, body_patch) if p in patches]
        if pnames:
            boundaries.append(S.BoundarySpec(bc.Label, bc.ConditionType, pnames, 0.0, **_thermal_bc(bc)))
    all_bodies = sorted({p for p in patches})
    goal_specs = []
    for g in goals(study):
        pa = [p for p in _resolve(g.References, {}, wall_faces, body_patch) if p in patches]
        if g.GoalType == S.GOAL_FORCE and not pa:
            pa = all_bodies                                  # no surfaces picked: every body
        if g.GoalType in (S.GOAL_PRESSURE_DROP, S.GOAL_FLOW_RATE):
            raise StudyError(f"Goal “{g.Label}”: pressure drops and flow rates need openings, which an external "
                             "flow does not have. Use force, surface or point goals.", g)
        if g.GoalType == S.GOAL_SURFACE_AVERAGE and not pa:
            raise StudyError(f"Goal “{g.Label}” is not measuring any surface.", g)
        if g.GoalType == S.GOAL_POINT:
            pt = FreeCAD.Vector(g.Point)
            inside_domain = all(lo <= c <= hi for lo, c, hi in zip(dmin, pt, dmax))
            if not inside_domain or any(b.Shape.isInside(pt, 1e-6, True) for b in bodies):
                raise StudyError(f"The point of goal “{g.Label}” is not in the fluid.", g)
        goal_specs.append(S.GoalSpec(g.Label, g.GoalType, g.Quantity, pa, [],
                                     tuple(c * 0.001 for c in g.Point), g.UseForConvergence))

    m = study.Mesh
    refinements = [S.RefinementSpec(r.Label, [p for p in _resolve(r.References, {}, wall_faces, body_patch)
                                              if p in patches], r.ExtraLevels)
                   for r in m.Refinements]
    vel = tuple(c * speed for c in direction)
    ext = S.ExternalSpec(
        velocity=vel, domain_min=tuple(c * 0.001 for c in dmin), domain_max=tuple(c * 0.001 for c in dmax),
        faces=faces, lift_direction=dom.Proxy.lift(dom), reference_area=dom.Proxy.reference_area_m2(dom),
        reference_length=length * 0.001, turbulence_intensity=dom.TurbulenceIntensity / 100.0)
    spec = S.CaseSpec(
        name=study.Label, density=rho, viscosity=nu, turbulence=turbulence, boundaries=boundaries,
        goals=goal_specs,
        mesh=S.MeshSpec(level=m.Level, boundary_layers=m.BoundaryLayers, layers=m.LayerCount,
                        refinements=refinements),
        max_iterations=study.MaxIterations, goal_tolerance=study.GoalTolerance / 100.0,
        processes=processes, external=ext, thermal=thermal_spec(study),
        transient=transient_spec(study), scalar=scalar_spec(study),
    )
    prepared = Prepared(spec, fluid, patches, {}, {k: v[0] for k, v in wall_faces.items()},
                        body_patch=body_patch)
    if not goal_specs:
        prepared.warnings.append("No goals are defined, so the run stops on residuals alone. "
                                 "Add a goal (for example the drag) for a reliable answer.")
    re_num = speed * length * 0.001 / nu
    if turbulence == "laminar" and re_num > 2e5:
        prepared.warnings.append(f"The Reynolds number is about {re_num:,.0f}: the flow around the body is "
                                 "likely turbulent. Consider the turbulent flow model.")
    return prepared


def _regions(study, rho, nu, conduction, patch_names):
    """Porous media and rotating regions of an internal study, as specs and zone bodies."""
    from . import regions as R

    if not (R.porous_media(study) or R.rotating_regions(study)):
        return [], [], {}
    if conduction:
        raise StudyError("Porous media and rotating regions do not work with conduction through the bodies "
                         "yet. Untick Conduction through the bodies, or remove the regions.", obj=study)
    try:
        return R.zones_of(study, rho * nu, rho, patch_names)
    except R.StudyError as exc:
        raise StudyError(str(exc), obj=exc.obj or study) from None


def _torque_axis(goal, study):
    """(point m, unit axis) a torque goal is measured about: its own picked axis, else the
    study's only rotating region's."""
    from . import regions as R

    try:
        if getattr(goal, "TorqueAxis", None):
            point, d = R.axis_from(goal.TorqueAxis, goal.Label, goal)
        else:
            rotors = R.rotating_regions(study)
            if len(rotors) != 1:
                raise R.StudyError(f"Goal “{goal.Label}” measures a torque: pick the axis it is about (a circular "
                                   "edge or a round face).", goal)
            point, d = R.RotatingRegion.axis_of(rotors[0])
    except R.StudyError as exc:
        raise StudyError(str(exc), obj=goal) from None
    return tuple(c * 0.001 for c in point), (d.x, d.y, d.z)


def profile_of(bc) -> S.ProfileSpec:
    """How a condition's value changes in time (transient studies)."""
    kind = getattr(bc, "TimeVariation", S.PROFILE_CONSTANT)
    study = study_of(bc)
    return S.ProfileSpec(kind, ramp_time=max(bc.RampTime, 1e-6), amplitude=bc.Amplitude / 100.0,
                         frequency=bc.Frequency,
                         table=list(zip(bc.TableTimes, bc.TableFactors)) if kind == S.PROFILE_TABLE else [],
                         pulses_per_minute=max(getattr(bc, "PulseRate", 15.0), 1e-6),
                         on_fraction=getattr(bc, "PulseOn", 40.0) / 100.0,
                         shape=getattr(bc, "PulseShape", S.PULSE_SHAPES[0]),
                         until=float(getattr(study, "EndTime", 10.0) or 10.0) if study else 10.0)


def _particle_wall(bc) -> dict:
    """Walls: whether particles bounce off, and the wall's electric potential."""
    if bc.ConditionType not in (S.WALL, S.SLIP_WALL):
        return {}
    out = {}
    if getattr(bc, "ParticleWall", "Stick") == "Bounce":
        out["bounce"] = min(max(bc.Restitution, 0.0), 1.0)
    charge = getattr(bc, "WallCharge", "Uncharged")
    if charge == "Grounded":
        out["voltage"] = 0.0
    elif charge == "Charged":
        out["voltage"] = bc.SurfaceVoltage * 1000.0
    return out


def _particles(study, conduction, patch_of_refs) -> list:
    """The study's particle injections, refusing what particles cannot be run with yet."""
    from . import regions as R

    objs = R.particle_injections(study)
    if not objs:
        return []
    if not is_transient(study):
        raise StudyError("Particles move with the flow in time: set the study to Transient (Study ▸ Time).",
                         objs[0])
    if conduction or getattr(study, "HeatTransfer", False):
        raise StudyError("Particles together with heat transfer are not available yet. Switch heat transfer "
                         "off, or remove the particle injection.", objs[0])
    if is_external(study):
        raise StudyError("Particles are available for internal flow only, for now.", objs[0])
    return [R.ParticleInjection.spec(o, patch_of_refs) for o in objs]


def scalar_spec(study) -> S.ScalarSpec | None:
    """The concentration a study tracks, if any."""
    if not tracks_concentration(study):
        return None
    if conducts(study):
        raise StudyError("Tracking a concentration together with conduction through the bodies is not "
                         "available yet. Untick one of them.", obj=study)
    name = (study.ConcentrationName or "Concentration").strip()
    return S.ScalarSpec(name=name, diffusivity=max(study.Diffusivity, 0.0))


def transient_spec(study) -> S.TransientSpec | None:
    """The time settings of a transient study, refusing what a transient run cannot do yet."""
    if not is_transient(study):
        return None
    if conducts(study):
        raise StudyError("Transient runs with conduction through the bodies are not available yet. Untick "
                         "Conduction through the bodies, or make the study steady.", obj=study)
    if has_heat(study):
        for bc in conditions(study):
            if bc.ConditionType in S.PRESSURE_TYPES and getattr(bc, "TimeVariation", S.PROFILE_CONSTANT) \
                    != S.PROFILE_CONSTANT:
                raise StudyError(f"“{bc.Label}” changes in time, which pressure conditions cannot do with heat "
                                 "transfer yet. Make it constant, or vary an inlet's velocity or flow instead.",
                                 obj=bc)
    for bc in conditions(study):
        if getattr(bc, "TimeVariation", "") == S.PROFILE_TABLE and len(bc.TableTimes) != len(bc.TableFactors):
            raise StudyError(f"“{bc.Label}”: its table has {len(bc.TableTimes)} times but {len(bc.TableFactors)} "
                             "values. Give a value for each time.", obj=bc)
    return S.TransientSpec(end_time=study.EndTime, max_courant=study.MaxCourant, saves=study.Saves,
                           average_from=study.AverageFrom if study.TimeAverages else -1.0)


def _turbulence(study) -> str:
    """The study's OpenFOAM turbulence model, refusing one the run cannot use."""
    from ..foam import turbulence as TURB

    key = turbulence_of(study)
    model = TURB.model_of(key)
    if model.transient_only and not is_transient(study):
        raise StudyError(f"{model.label} resolves eddies in time, so it needs a transient run. Make the study "
                         "transient, or choose a model such as k-ω SST.", obj=study)
    return key


W_FLUID = "fluid"


def _solids(study, taken: set):
    """Conduction in solids: (region -> body shape, body name -> region, [SolidSpec])."""
    items = {o.Body.Name: o for o in solid_bodies(study) if getattr(o, "Body", None) is not None}
    if len(items) < len(study.FluidVolume.Solids):
        items = {o.Body.Name: o for o in ensure_solids(study)}
    shapes, regions, specs = {}, {}, []
    used = set(taken) | {W_FLUID}
    for body in study.FluidVolume.Solids:
        sb = items.get(body.Name)
        if sb is None or not hasattr(body, "Shape") or body.Shape.isNull():
            continue
        name = patch_name(body.Label, used)
        regions[body.Name] = name
        shapes[name] = body.Shape
        rho, cp, k, power = sb.Proxy.si(sb)
        if k <= 0 or rho <= 0 or cp <= 0:
            raise StudyError(f"“{sb.Label}”: density, specific heat and conductivity must be above zero.")
        specs.append(S.SolidSpec(name, rho, cp, k, power, body.Label))
    if not specs:
        raise StudyError("Conduction in solids is on, but the study has no bodies to conduct through.")
    return shapes, regions, specs


def _region_at(pt, shapes: dict):
    for name, shp in shapes.items():
        if shp.isInside(pt, 1e-6, True):
            return name
    return None


def thermal_spec(study):
    """The heat-transfer part of the case, or None when the study has none."""
    if not has_heat(study):
        return None
    fl = study.Fluid
    g = (0.0, 0.0, 0.0)
    if getattr(study, "Gravity", False):
        g = tuple(GRAVITY * c for c in DIRECTIONS[study.GravityDirection])
    return S.ThermalSpec(cp=fl.Proxy.cp(fl), conductivity=fl.Proxy.conductivity(fl),
                         expansion=fl.Proxy.expansion(fl),
                         initial_temperature=study.InitialTemperature + S.ZERO_CELSIUS, gravity=g)


def _thermal_bc(bc) -> dict:
    if "Thermal" not in bc.PropertiesList:
        return {}
    heat = 0.0
    if bc.Thermal == S.HEAT_FLUX:
        heat = float(bc.HeatFlux.getValueAs("W/m^2"))
    elif bc.Thermal == S.HEAT_POWER:
        heat = float(bc.HeatPower.getValueAs("W"))
    return {"temperature": bc.Temperature + S.ZERO_CELSIUS, "thermal": bc.Thermal, "heat": heat,
            "htc": float(bc.HeatTransferCoefficient.getValueAs("W/m^2/K"))}


def default_processes(estimated_cells: int) -> int:
    cores = os.cpu_count() or 1
    # Measured (tests/benchmark.py): a second process already pays off from about 40k
    # cells, at roughly 1.75x the speed of one.
    if estimated_cells < 40_000:
        return 1
    want = max(2, estimated_cells // 30_000)
    return int(max(1, min(cores - 1 if cores > 2 else cores, want)))


def scratch_folder() -> str:
    from ..foam import environment as E

    return E.work_dir("gwtf_")
