# SPDX-License-Identifier: LGPL-2.1-or-later
"""Parameter study: solve a study for a list of values of one input and tabulate every goal.

The input can be a boundary condition value, the free-stream speed, the mesh level, or any
number in a VarSet or a spreadsheet alias, which is how FreeCAD models are usually driven,
so geometry can be swept too. Each value gets its own case folder; the study itself, and
its results, are left as they were.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable

import FreeCAD

from ..foam import spec as S
from .base import HIDDEN, READ_ONLY, Proxy, ViewSettings, add_property, clean_label
from .study import add_result, conditions, study_of

Q = FreeCAD.Units.Quantity


@dataclass
class Parameter:
    key: str                       # stable id stored in the document
    label: str                     # shown to the user
    unit: str                      # unit the values are given in ("" for plain numbers)
    get: Callable[[], float]
    set: Callable[[float], None]
    integer: bool = False


def _quantity_param(key, label, obj, prop, unit):
    return Parameter(key, label, unit, lambda: float(getattr(obj, prop).getValueAs(unit)),
                     lambda v: setattr(obj, prop, Q(f"{v!r} {unit}")))


def _float_param(key, label, obj, prop, unit="", integer=False):
    def setter(v):
        setattr(obj, prop, int(round(v)) if integer else float(v))
    return Parameter(key, label, unit, lambda: float(getattr(obj, prop)), setter, integer)


def parameters(study) -> list[Parameter]:
    """Every input of *study* (and of the document) that a sweep can vary."""
    out = []
    for bc in conditions(study):
        t = bc.ConditionType
        if t == S.INLET_VELOCITY:
            out.append(_quantity_param(f"obj:{bc.Name}:Velocity", f"{clean_label(bc.Label)}: velocity", bc, "Velocity", "m/s"))
        elif t == S.INLET_VOLUME_FLOW:
            out.append(_quantity_param(f"obj:{bc.Name}:VolumeFlowRate", f"{clean_label(bc.Label)}: flow", bc, "VolumeFlowRate",
                                       "l/min"))
        elif t == S.INLET_MASS_FLOW:
            out.append(_float_param(f"obj:{bc.Name}:MassFlowRate", f"{clean_label(bc.Label)}: mass flow", bc, "MassFlowRate",
                                    "kg/s"))
        elif t in S.PRESSURE_TYPES:
            out.append(_quantity_param(f"obj:{bc.Name}:Pressure", f"{clean_label(bc.Label)}: pressure", bc, "Pressure", "Pa"))
        if getattr(study, "HeatTransfer", False) and "Thermal" in bc.PropertiesList:
            name = clean_label(bc.Label)
            if t in S.INLET_TYPES:
                out.append(_float_param(f"obj:{bc.Name}:Temperature", f"{name}: temperature", bc, "Temperature", "°C"))
            elif t == S.WALL and bc.Thermal in (S.WALL_TEMPERATURE, S.CONVECTION):
                out.append(_float_param(f"obj:{bc.Name}:Temperature", f"{name}: temperature", bc, "Temperature", "°C"))
            if t == S.WALL and bc.Thermal == S.HEAT_FLUX:
                out.append(_quantity_param(f"obj:{bc.Name}:HeatFlux", f"{name}: heat flux", bc, "HeatFlux", "W/m^2"))
            elif t == S.WALL and bc.Thermal == S.HEAT_POWER:
                out.append(_quantity_param(f"obj:{bc.Name}:HeatPower", f"{name}: heat power", bc, "HeatPower", "W"))
            elif t == S.WALL and bc.Thermal == S.CONVECTION:
                out.append(_quantity_param(f"obj:{bc.Name}:HeatTransferCoefficient", f"{name}: coefficient", bc,
                                           "HeatTransferCoefficient", "W/m^2/K"))
    from .study import conducts, solid_bodies

    if conducts(study):
        for sb in solid_bodies(study):
            name = sb.Body.Label if sb.Body else sb.Label
            out.append(_quantity_param(f"obj:{sb.Name}:HeatPower", f"{name}: heat power", sb, "HeatPower", "W"))
            out.append(_quantity_param(f"obj:{sb.Name}:ThermalConductivity", f"{name}: conductivity", sb,
                                       "ThermalConductivity", "W/m/K"))
    if study.Domain is not None:
        out.append(_quantity_param(f"obj:{study.Domain.Name}:Speed", "Free-stream speed", study.Domain, "Speed",
                                   "m/s"))
        for prop, label in (("AngleOfAttack", "Angle of attack"), ("Yaw", "Yaw")):
            if prop in study.Domain.PropertiesList:
                out.append(_quantity_param(f"obj:{study.Domain.Name}:{prop}", label, study.Domain, prop, "deg"))
    out.append(_float_param(f"obj:{study.Mesh.Name}:Level", "Mesh level", study.Mesh, "Level", integer=True))
    doc = study.Document
    for o in doc.Objects:
        if o.TypeId == "App::VarSet":
            for prop in o.PropertiesList:
                if o.getGroupOfProperty(prop) in ("Base", "") or prop in ("Label", "Label2", "ExpressionEngine"):
                    continue
                v = getattr(o, prop)
                if hasattr(v, "getUserPreferred"):
                    unit = v.getUserPreferred()[2]
                    out.append(_quantity_param(f"obj:{o.Name}:{prop}", f"{o.Label}.{prop}", o, prop, unit))
                elif isinstance(v, (int, float)) and not isinstance(v, bool):
                    out.append(_float_param(f"obj:{o.Name}:{prop}", f"{o.Label}.{prop}", o, prop,
                                            integer=isinstance(v, int)))
        elif o.TypeId == "Spreadsheet::Sheet":
            out.extend(_sheet_params(o))
    return out


def _sheet_params(sheet) -> list[Parameter]:
    out = []
    try:
        cells = sheet.getUsedCells()
    except Exception:  # noqa: BLE001 - older FreeCAD
        return out
    for cell in cells:
        alias = sheet.getAlias(cell)
        if not alias:
            continue
        try:
            v = sheet.get(alias)
        except Exception:  # noqa: BLE001
            continue
        if hasattr(v, "getUserPreferred"):
            unit = v.getUserPreferred()[2]

            def get(alias=alias, unit=unit):
                return float(sheet.get(alias).getValueAs(unit))

            def put(x, cell=cell, unit=unit):
                sheet.set(cell, f"={x!r} {unit}")
        elif isinstance(v, (int, float)):
            unit = ""

            def get(alias=alias):
                return float(sheet.get(alias))

            def put(x, cell=cell):
                sheet.set(cell, repr(float(x)))
        else:
            continue
        out.append(Parameter(f"sheet:{sheet.Name}:{alias}", f"{sheet.Label}.{alias}", unit, get, put))
    return out


def find_parameter(study, key) -> Parameter | None:
    return next((p for p in parameters(study) if p.key == key), None)


class Sweep(Proxy):
    TYPE = "GWTF_Sweep"

    def setup(self, obj):
        add_property(obj, "App::PropertyString", "Parameter", "Sweep", "The input that is varied", "")
        add_property(obj, "App::PropertyString", "ParameterLabel", "Sweep", "", "", mode=READ_ONLY)
        add_property(obj, "App::PropertyString", "ParameterUnit", "Sweep", "", "", mode=READ_ONLY)
        add_property(obj, "App::PropertyFloatList", "Values", "Sweep", "Values to solve for", [])
        add_property(obj, "App::PropertyString", "Data", "Sweep", "Goal values per point (JSON)", "", mode=HIDDEN)
        add_property(obj, "App::PropertyString", "Status", "Sweep", "", "", mode=READ_ONLY)

    @staticmethod
    def points(obj) -> list:
        """[{"value": v, "ok": bool, "goals": {label: value}, "units": {label: unit}}] in sweep order."""
        try:
            return json.loads(obj.Data) if obj.Data else []
        except ValueError:
            return []


class ViewSweep(ViewSettings):
    ICON = "Sweep"

    def task_panel(self, obj):
        from ..gui.panels.sweep import SweepPanel

        return SweepPanel(obj)


def make_sweep(study):
    doc = study.Document
    obj = doc.addObject("App::FeaturePython", "Sweep")
    Sweep(obj)
    obj.Label = "Parameter Study"
    if FreeCAD.GuiUp:
        ViewSweep(obj.ViewObject)
    add_result(study, obj)
    return obj


def sweep_study(obj):
    return study_of(obj)
