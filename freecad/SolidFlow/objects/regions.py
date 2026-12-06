# SPDX-License-Identifier: LGPL-2.1-or-later
"""Regions of the fluid with their own physics: porous media and rotating regions.

Each is marked by a closed body the user models (a filter's outline, a cylinder round an
impeller) or is the whole fluid. They live in the study's Conditions folder, after the
boundary conditions.
"""

from __future__ import annotations

import FreeCAD

from ..foam import spec as S
from .base import Proxy, ViewSettings, add_property, is_type
from .study import _make, restoring, set_enum, study_of

POROUS_TYPE = "GWTF_PorousMedium"
ROTATING_TYPE = "GWTF_RotatingRegion"
PARTICLE_TYPE = "GWTF_ParticleInjection"
FROM_FACE, FROM_NOZZLE = "A face or lid", "A nozzle"

COEFFICIENTS, CURVE = "Coefficients", "Pressure-drop curve"
POROUS_MODES = [COEFFICIENTS, CURVE]
EVERY_WAY = "Every way"
POROUS_DIRECTIONS = {EVERY_WAY: None, "Along X": (1.0, 0.0, 0.0), "Along Y": (0.0, 1.0, 0.0),
                     "Along Z": (0.0, 0.0, 1.0)}


class StudyError(Exception):
    """Raised by a region's spec with a sentence for the user (see objects.build)."""

    def __init__(self, message, obj=None):
        super().__init__(message)
        self.obj = obj


def _mark_out_of_date(obj, prop, watched):
    if restoring(obj):
        return
    study = study_of(obj)
    if study and prop in watched and getattr(study, "State", "") == "Solved":
        study.State = "Out of date"


def _body_shape(obj, label):
    body = obj.Body
    if body is None or not hasattr(body, "Shape") or body.Shape.isNull():
        raise StudyError(f"“{label}” has no body. Edit it and pick the body that outlines the region, or choose "
                         "the whole fluid.", obj)
    shape = body.Shape
    if not shape.Solids or not shape.isClosed():
        raise StudyError(f"“{label}”: {body.Label} is not a closed solid, so the cells inside it cannot be "
                         "found. Pick a solid body.", obj)
    return shape


# -- porous media ---------------------------------------------------------------------------
class PorousMedium(Proxy):
    TYPE = POROUS_TYPE
    WATCHED = ("Body", "WholeFluid", "Mode", "ViscousResistance", "InertialResistance", "CurveSpeeds",
               "CurvePressureDrops", "Thickness", "Direction")

    def setup(self, obj):
        add_property(obj, "App::PropertyLink", "Body", "Region", "The closed body that outlines the porous region")
        add_property(obj, "App::PropertyBool", "WholeFluid", "Region", "The whole fluid is porous", False)
        add_property(obj, "App::PropertyEnumeration", "Mode", "Resistance",
                     "Give the Darcy-Forchheimer coefficients, or measured pressure drops at a few speeds")
        set_enum(obj, "Mode", POROUS_MODES, COEFFICIENTS)
        add_property(obj, "App::PropertyFloat", "ViscousResistance", "Resistance",
                     "Darcy coefficient d, 1/m²: the pressure drop that grows with speed (μ·d·U per metre)", 1e7)
        add_property(obj, "App::PropertyFloat", "InertialResistance", "Resistance",
                     "Forchheimer coefficient f, 1/m: the pressure drop that grows with speed squared "
                     "(½·ρ·f·U² per metre)", 0.0)
        add_property(obj, "App::PropertyFloatList", "CurveSpeeds", "Resistance",
                     "Pressure-drop curve: approach speeds through the medium, m/s")
        add_property(obj, "App::PropertyFloatList", "CurvePressureDrops", "Resistance",
                     "Pressure-drop curve: the pressure drop across the medium at each speed, Pa")
        add_property(obj, "App::PropertyLength", "Thickness", "Resistance",
                     "Pressure-drop curve: the thickness of the medium the curve was measured on")
        if obj.Thickness.Value == 0:
            obj.Thickness = FreeCAD.Units.Quantity("10 mm")
        add_property(obj, "App::PropertyEnumeration", "Direction", "Resistance",
                     "Every way: the same resistance in all directions. Along X, Y or Z: flow goes that way "
                     "only (a honeycomb, a straightener); across it is 1000 times harder.")
        set_enum(obj, "Direction", list(POROUS_DIRECTIONS), EVERY_WAY)

    def onChanged(self, obj, prop):
        _mark_out_of_date(obj, prop, self.WATCHED)

    @staticmethod
    def spec(obj, zone: str, mu: float, rho: float) -> S.PorousSpec:
        direction = POROUS_DIRECTIONS.get(obj.Direction)
        if obj.Mode == CURVE:
            pts = list(zip(obj.CurveSpeeds, obj.CurvePressureDrops))
            if not pts:
                raise StudyError(f"“{obj.Label}” has no pressure-drop curve. Add at least one point.", obj)
            if obj.Thickness.Value <= 0:
                raise StudyError(f"“{obj.Label}”: give the thickness the curve was measured on.", obj)
            try:
                return S.PorousSpec.from_curve(obj.Label, zone, pts, obj.Thickness.Value * 0.001, mu, rho, direction)
            except (ValueError, ZeroDivisionError) as exc:
                raise StudyError(f"“{obj.Label}”: {exc}", obj) from None
        if obj.ViscousResistance < 0 or obj.InertialResistance < 0:
            raise StudyError(f"“{obj.Label}”: resistances cannot be negative.", obj)
        if obj.ViscousResistance == 0 and obj.InertialResistance == 0:
            raise StudyError(f"“{obj.Label}” has no resistance. Give a viscous or an inertial coefficient.", obj)
        return S.PorousSpec(obj.Label, zone, obj.ViscousResistance, obj.InertialResistance, direction)


class ViewPorousMedium(ViewSettings):
    ICON = "Porous"

    def task_panel(self, obj):
        from ..gui.panels.regions import PorousPanel

        return PorousPanel(obj)


# -- rotating regions ---------------------------------------------------------------------------
class RotatingRegion(Proxy):
    TYPE = ROTATING_TYPE
    WATCHED = ("Body", "WholeFluid", "Speed", "Axis", "StillWalls", "Reverse")

    def setup(self, obj):
        add_property(obj, "App::PropertyLink", "Body", "Region",
                     "The closed body round the rotor: the fluid inside it turns with the rotor")
        add_property(obj, "App::PropertyBool", "WholeFluid", "Region", "The whole fluid turns with the rotor", False)
        add_property(obj, "App::PropertyFloat", "Speed", "Rotation", "Rotor speed, revolutions per minute", 1000.0)
        add_property(obj, "App::PropertyLinkSub", "Axis", "Rotation",
                     "A circular edge or a round face whose axis the rotor turns about")
        add_property(obj, "App::PropertyBool", "Reverse", "Rotation",
                     "Turn the other way (clockwise looking along the axis)", False)
        add_property(obj, "App::PropertyLinkSubList", "StillWalls", "Region",
                     "Walls inside the region that do not turn with the rotor (a casing, a housing)", [])

    def onChanged(self, obj, prop):
        _mark_out_of_date(obj, prop, self.WATCHED)

    @staticmethod
    def axis_of(obj):
        """(point mm, unit direction) the region turns about, from its picked edge or face."""
        point, d = axis_from(obj.Axis, obj.Label, obj)
        return point, (-d if obj.Reverse else d)

    @staticmethod
    def spec(obj, zone: str, still: list[str]) -> S.RotatingSpec:
        if obj.Speed == 0:
            raise StudyError(f"“{obj.Label}” does not turn: give it a speed.", obj)
        point, d = RotatingRegion.axis_of(obj)
        return S.RotatingSpec(obj.Label, zone, tuple(c * 0.001 for c in point), (d.x, d.y, d.z), obj.Speed, still)


def axis_from(link, label, obj=None):
    """(point mm, unit direction) of the axis of a picked circular edge or round face (a
    LinkSub *link*). *label* names what needs it in the error."""
    if not link:
        raise StudyError(f"“{label}” has no axis. Edit it and pick a circular edge or a round face.", obj)
    src, subs = link
    sub = subs[0] if subs else ""
    try:
        geo = src.Shape.getElement(sub) if sub else None
    except Exception:  # noqa: BLE001 - a renamed or deleted face
        geo = None
    surf = getattr(geo, "Curve", None) or getattr(geo, "Surface", None)
    centre = getattr(surf, "Center", None) or getattr(surf, "Location", None)
    axis = getattr(surf, "Axis", None)
    if centre is None or axis is None:
        raise StudyError(f"“{label}”: {sub or src.Label} has no axis. Pick a circular edge or a round face "
                         "(cylinder or cone).", obj)
    return FreeCAD.Vector(centre), FreeCAD.Vector(axis).normalize()


class ViewRotatingRegion(ViewSettings):
    ICON = "Rotating"

    def task_panel(self, obj):
        from ..gui.panels.regions import RotatingPanel

        return RotatingPanel(obj)


# -- particles ----------------------------------------------------------------------------------
class ParticleInjection(Proxy):
    TYPE = PARTICLE_TYPE
    WATCHED = ("Source", "Face", "Nozzle", "Reverse", "ConeAngle", "Speed", "Start", "Duration", "Mass", "Parcels",
               "Density", "SizeModel", "MedianDiameter", "Spread", "TableDiameters", "TableMass", "ClassEdges",
               "Charge")

    def setup(self, obj):
        add_property(obj, "App::PropertyEnumeration", "Source", "Injection",
                     "Where the particles come in: spread over a face or lid, or from a nozzle as a cone")
        set_enum(obj, "Source", [FROM_FACE, FROM_NOZZLE], FROM_FACE)
        add_property(obj, "App::PropertyLinkSubList", "Face", "Injection", "The face or lid particles come in over",
                     [])
        add_property(obj, "App::PropertyLinkSub", "Nozzle", "Injection",
                     "A circular edge or round face: the nozzle is at its centre, pointing along its axis")
        add_property(obj, "App::PropertyBool", "Reverse", "Injection", "Point the nozzle the other way", False)
        add_property(obj, "App::PropertyFloat", "ConeAngle", "Injection", "Nozzle: the full angle of the spray "
                     "cone, degrees", 20.0)
        add_property(obj, "App::PropertyFloat", "Speed", "Injection",
                     "Nozzle: how fast particles leave it, m/s (from a face they start at rest)", 10.0)
        add_property(obj, "App::PropertyFloat", "Start", "Timing", "When the particles start coming in, s", 0.0)
        add_property(obj, "App::PropertyFloat", "Duration", "Timing", "How long they keep coming in, s", 0.1)
        add_property(obj, "App::PropertyFloat", "Mass", "Amount", "The mass put in, in all, mg", 1.0)
        add_property(obj, "App::PropertyInteger", "Parcels", "Amount",
                     "Packets of particles tracked, in all: more gives smoother statistics, and takes longer", 5000)
        add_property(obj, "App::PropertyFloat", "Density", "Particles", "The particles' own density, kg/m³", 1000.0)
        add_property(obj, "App::PropertyEnumeration", "SizeModel", "Sizes",
                     "How the particle mass is spread over sizes")
        set_enum(obj, "SizeModel", list(S.PARTICLE_SIZES), S.PARTICLE_SIZES[0])
        add_property(obj, "App::PropertyFloat", "MedianDiameter", "Sizes",
                     "µm: the mass median diameter (log-normal), the mean (normal), the scale (Rosin-Rammler) "
                     "or the one size", 3.0)
        add_property(obj, "App::PropertyFloat", "Spread", "Sizes",
                     "Log-normal: the geometric standard deviation (GSD, above 1). Normal: the standard "
                     "deviation, µm. Rosin-Rammler: the shape number n.", 1.8)
        add_property(obj, "App::PropertyFloatList", "TableDiameters", "Sizes", "Table: diameters, µm")
        add_property(obj, "App::PropertyFloatList", "TableMass", "Sizes", "Table: the mass at each diameter, %")
        add_property(obj, "App::PropertyFloatList", "ClassEdges", "Results",
                     "Diameters, µm, that split the particles into size classes; results come class by class")
        if not obj.ClassEdges:
            obj.ClassEdges = [1.0, 2.0, 3.0, 5.0, 10.0]
        add_property(obj, "App::PropertyFloat", "Charge", "Particles",
                     "Charge per mass, pC/µg (either sign); felt where charged walls make a field", 0.0)

    def onChanged(self, obj, prop):
        _mark_out_of_date(obj, prop, self.WATCHED)

    @staticmethod
    def spec(obj, patch_of_refs) -> S.ParticleSpec:
        um = 1e-6
        p = S.ParticleSpec(obj.Label, start=max(obj.Start, 0.0), duration=obj.Duration, mass=obj.Mass * 1e-6,
                           parcels=int(obj.Parcels), density=obj.Density, size=obj.SizeModel,
                           d50=obj.MedianDiameter * um,
                           spread=obj.Spread * (um if obj.SizeModel == "Normal by mass" else 1.0),
                           table=[(d * um, m) for d, m in zip(obj.TableDiameters, obj.TableMass)],
                           classes=[e * um for e in obj.ClassEdges], charge=obj.Charge * 1e-3,
                           speed=obj.Speed, cone_angle=obj.ConeAngle)
        if obj.Duration <= 0 or obj.Mass <= 0 or obj.Parcels < 1:
            raise StudyError(f"“{obj.Label}”: give a duration, a mass and a number of parcels.", obj)
        if obj.MedianDiameter <= 0 and obj.SizeModel != "Table by mass":
            raise StudyError(f"“{obj.Label}”: give the particle size.", obj)
        if obj.SizeModel == "Table by mass" and len(p.table) < 1:
            raise StudyError(f"“{obj.Label}”: the size table is empty.", obj)
        if obj.SizeModel == "Log-normal by mass" and obj.Spread <= 1.0:
            raise StudyError(f"“{obj.Label}”: a log-normal spread (GSD) is above 1.", obj)
        if obj.Source == FROM_FACE:
            patches = patch_of_refs(obj.Face)
            if not patches:
                raise StudyError(f"“{obj.Label}” has no face. Edit it and pick the face or lid particles come "
                                 "in over.", obj)
            p.patch = patches[0]
        else:
            point, d = axis_from(obj.Nozzle, obj.Label, obj)
            if obj.Reverse:
                d = -d
            p.point, p.direction = tuple(c * 0.001 for c in point), (d.x, d.y, d.z)
        return p


class ViewParticleInjection(ViewSettings):
    ICON = "Particles"

    def task_panel(self, obj):
        from ..gui.panels.particles import ParticlesPanel

        return ParticlesPanel(obj)


# -- helpers ------------------------------------------------------------------------------------
def porous_media(study) -> list:
    return [o for o in study.Conditions.Items if is_type(o, POROUS_TYPE)] if study and study.Conditions else []


def rotating_regions(study) -> list:
    return [o for o in study.Conditions.Items if is_type(o, ROTATING_TYPE)] if study and study.Conditions else []


def particle_injections(study) -> list:
    return [o for o in study.Conditions.Items if is_type(o, PARTICLE_TYPE)] if study and study.Conditions else []


def make_particles(study, label="Particle Injection"):
    obj = _make(study.Document, ParticleInjection, ViewParticleInjection, "ParticleInjection", label)
    study.Conditions.Items = list(study.Conditions.Items) + [obj]
    return obj


def make_porous(study, body=None, label="Porous Medium"):
    obj = _make(study.Document, PorousMedium, ViewPorousMedium, "PorousMedium", label)
    if body is not None:
        obj.Body = body
    study.Conditions.Items = list(study.Conditions.Items) + [obj]
    return obj


def make_rotating(study, body=None, label="Rotating Region"):
    obj = _make(study.Document, RotatingRegion, ViewRotatingRegion, "RotatingRegion", label)
    if body is not None:
        obj.Body = body
    study.Conditions.Items = list(study.Conditions.Items) + [obj]
    return obj


def zones_of(study, mu: float, rho: float, patch_of_refs) -> tuple[list, list, dict]:
    """(porous specs, rotating specs, {zone: body shape}) for a study. *patch_of_refs* turns a
    LinkSubList of faces into patch names (objects.build._resolve)."""
    from ..foam import zones as ZN

    porous, rotating, bodies = [], [], {}
    used = set()

    def zone_for(obj):
        if obj.WholeFluid:
            return S.ALL_CELLS
        shape = _body_shape(obj, obj.Label)
        zone = ZN.zone_name(obj.Label)
        while zone in used:
            zone += "_"
        used.add(zone)
        bodies[zone] = shape
        return zone

    for obj in porous_media(study):
        porous.append(PorousMedium.spec(obj, zone_for(obj), mu, rho))
    for obj in rotating_regions(study):
        rotating.append(RotatingRegion.spec(obj, zone_for(obj), patch_of_refs(obj.StillWalls)))
    if sum(1 for r in rotating if r.zone == S.ALL_CELLS) > 1:
        raise StudyError("Only one rotating region can be the whole fluid.")
    return porous, rotating, bodies


__all__ = ["PorousMedium", "RotatingRegion", "ParticleInjection", "porous_media", "rotating_regions",
           "particle_injections", "make_particles", "make_porous", "make_rotating",
           "zones_of", "StudyError", "POROUS_MODES", "POROUS_DIRECTIONS"]
