# SPDX-License-Identifier: LGPL-2.1-or-later
"""A concentration carried by the flow (a passive scalar): dye, a gas, smoke, a contaminant.

OpenFOAM's ``scalarTransport`` function object solves for it alongside the flow, with every
solver Solid Flow uses, steady or transient. Its diffusivity is the molecular one plus the
turbulent one (eddy viscosity over a turbulent Schmidt number).

Boundary conditions follow the velocity conditions already written for each patch, so this
module never has to classify patches itself: where fluid comes in it carries the inlet's
concentration, where it leaves (or may come back) it carries none, and walls let none
through.
"""

from __future__ import annotations

import os

from . import spec as S
from .dictionaries import Raw, uniform, write

FIELD = "C"
DIMENSIONS = "[0 0 0 0 0 0 0]"
FO_NAME = "concentration"

INLET_U = ("surfaceNormalFixedValue", "flowRateInletVelocity", "fixedValue", "uniformNormalFixedValue")
OPEN_U = ("pressureInletOutletVelocity", "inletOutlet", "zeroGradient", "freestreamVelocity")


def function_objects(case: S.CaseSpec) -> dict:
    """The scalarTransport function object (first in controlDict's functions, so goals that
    read the concentration see this step's)."""
    sc = case.scalar
    if sc is None:
        return {}
    return {FO_NAME: {
        "type": "scalarTransport",
        "libs": Raw("(solverFunctionObjects)"),
        "field": FIELD,
        # diffusivity = alphaD·ν + alphaDt·νt: molecular from the Schmidt number, turbulent from Sct
        "alphaD": sc.diffusivity / max(case.viscosity, 1e-30),
        "alphaDt": 1.0 / max(sc.turbulent_schmidt, 1e-6),
        "resetOnStartUp": False,
        "writeControl": "writeTime",
    }}


def div_schemes(case: S.CaseSpec) -> dict:
    if case.scalar is None:
        return {}
    bounded = "" if case.transient is not None else "bounded "
    return {f"div(phi,{FIELD})": Raw(f"{bounded}Gauss limitedLinear01 1")}


def solvers(case: S.CaseSpec) -> dict:
    if case.scalar is None:
        return {}
    return {Raw(f'"{FIELD}.*"'): {"solver": "smoothSolver", "smoother": "symGaussSeidel",
                                   "tolerance": 1e-8, "relTol": 0.0 if case.transient else 0.1}}


def write_field(d0: str, case: S.CaseSpec, U: dict) -> None:
    """0.orig/C, its conditions read off the velocity conditions *U* (patch -> dict)."""
    path = os.path.join(d0, FIELD)
    if case.scalar is None:
        if os.path.exists(path):
            os.remove(path)
        return
    inflow = {p: b.concentration for b in case.boundaries if b.bc_type in S.INLET_TYPES for p in b.patches}
    bc = {}
    for patch, u in U.items():
        kind = u.get("type", "")
        if patch in inflow and kind in INLET_U:
            bc[patch] = {"type": "fixedValue", "value": uniform(inflow[patch])}
        elif patch in inflow:             # a pressure inlet: comes in at its concentration, may flow back out
            bc[patch] = {"type": "inletOutlet", "inletValue": uniform(inflow[patch]), "value": uniform(inflow[patch])}
        elif kind in OPEN_U:
            bc[patch] = {"type": "inletOutlet", "inletValue": uniform(0), "value": uniform(0)}
        elif kind in ("symmetry", "symmetryPlane", "cyclic", "empty"):
            bc[patch] = {"type": kind}
        else:                             # walls, slip walls, interfaces
            bc[patch] = {"type": "zeroGradient"}
    write(path, "volScalarField", FIELD, {"dimensions": Raw(DIMENSIONS), "internalField": uniform(0),
                                          "boundaryField": bc})
