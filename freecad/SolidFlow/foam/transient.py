# SPDX-License-Identifier: LGPL-2.1-or-later
"""Solver settings for transient runs: the flow followed in time.

A steady run iterates towards one answer; a transient one marches in seconds with a time
step that adapts to keep the Courant number (cells the flow crosses per step) at or under
the user's limit. pimpleFoam runs plain flow, buoyantPimpleFoam flow with heat.

RANS models march with first-order Euler steps and two outer correctors, which tolerates a
Courant number of a few. LES and DES need second-order steps (backward), a low-dissipation
convection scheme (LUST) and a Courant number near one; :func:`write_system` picks these
from the turbulence model.
"""

from __future__ import annotations

import os

from . import scalars as SC
from . import spec as S
from . import turbulence as T
from .dictionaries import Raw, vec, write

P_ATM = 1e5


def is_eddy_resolving(case: S.CaseSpec) -> bool:
    return T.model_of(case.turbulence).family == T.LES


def first_step(case: S.CaseSpec, info) -> float:
    """A safe first time step: the flow crosses half the smallest cells' width at the
    Courant limit. The adaptive step grows from there."""
    tr = case.transient
    if tr.initial_step > 0:
        return tr.initial_step
    smallest = info.cell_size / 8.0                 # surface cells are about 3 levels finer
    dt = 0.5 * tr.max_courant * smallest / max(info.u_ref, 1e-6)
    return min(dt, tr.write_interval / 10.0)


def time_controls(case: S.CaseSpec, info) -> dict:
    """The controlDict entries of a transient run."""
    tr = case.transient
    return {
        "endTime": tr.end_time,
        "deltaT": first_step(case, info),
        "adjustTimeStep": True,
        "maxCo": tr.max_courant,
        "maxDeltaT": tr.write_interval,
        "writeControl": "adjustable",
        "writeInterval": tr.write_interval,
        "purgeWrite": 0,                   # every save is kept: results can be shown at each one
    }


def function_objects(case: S.CaseSpec) -> dict:
    """Time averages of velocity and pressure, from ``average_from`` on."""
    tr = case.transient
    if tr is None or tr.average_from < 0:
        return {}
    p = "p_rgh" if case.thermal is not None else "p"
    fields = " ".join(f"{f} {{ mean on; prime2Mean {'on' if f == 'U' else 'off'}; base time; }}"
                      for f in ("U", p) + (("T",) if case.thermal is not None else ()))
    return {"timeAverages": {
        "type": "fieldAverage",
        "libs": Raw("(fieldFunctionObjects)"),     # no .so: the Windows build's libraries are .dll
        "timeStart": tr.average_from,
        "writeControl": "writeTime",
        "fields": Raw(f"( {fields} )"),
    }}


def _schemes(case: S.CaseSpec) -> dict:
    model = T.model_of(case.turbulence)
    les = is_eddy_resolving(case)
    convection = Raw("Gauss LUST grad(U)") if les else Raw("Gauss linearUpwind grad(U)")
    div = {
        "default": "none",
        "div(phi,U)": convection,
        **T.div_schemes(model, transient=True),
        **SC.div_schemes(case),
        "div(div(phi,U))": Raw("Gauss linear"),                  # potentialFoam
    }
    if case.thermal is None:
        div["div((nuEff*dev2(T(grad(U)))))"] = Raw("Gauss linear")
    else:
        div.update({"div(phi,h)": Raw("Gauss limitedLinear 1"), "div(phi,K)": Raw("Gauss limitedLinear 1"),
                    "div(((rho*nuEff)*dev2(T(grad(U)))))": Raw("Gauss linear")})
    return {
        "ddtSchemes": {"default": "backward" if les else "Euler"},
        "gradSchemes": {"default": Raw("Gauss linear"), "grad(U)": Raw("cellLimited Gauss linear 1"),
                        **T.grad_schemes(model)},
        "divSchemes": div,
        "laplacianSchemes": {"default": Raw("Gauss linear limited corrected 0.5")},
        "interpolationSchemes": {"default": "linear"},
        "snGradSchemes": {"default": Raw("limited corrected 0.5")},
        "wallDist": {"method": "meshWave"},
    }


def _solution(case: S.CaseSpec, info, has_pressure: bool) -> dict:
    model = T.model_of(case.turbulence)
    thermal = case.thermal is not None
    p = "p_rgh" if thermal else "p"
    others = ("U", "h") if thermal else ("U",)
    pressure = {"solver": "GAMG", "smoother": "GaussSeidel", "tolerance": 1e-6, "relTol": 0.01}
    momentum = {"solver": "smoothSolver", "smoother": "symGaussSeidel", "tolerance": 1e-7, "relTol": 0.1}
    solvers = {
        Raw(f'"({p}|Phi)"'): pressure,
        f"{p}Final": {**pressure, "relTol": 0},
        T.solver_key(model, *others): momentum,
        T.solver_key(model, *others, final=True): {**momentum, "relTol": 0},
        **SC.solvers(case),
    }
    if thermal:
        solvers[Raw('"rho.*"')] = {"solver": "diagonal"}
    pimple = {
        "momentumPredictor": True,
        # eddy-resolving runs take small steps and one pass; RANS runs take two passes per
        # step so the step can be several cells long
        "nOuterCorrectors": 1 if is_eddy_resolving(case) else 2,
        "nCorrectors": 2,
        "nNonOrthogonalCorrectors": 1,
    }
    if not has_pressure:
        pimple["pRefPoint"] = vec(info.location_in_mesh)
        pimple["pRefValue"] = P_ATM if thermal else 0
    return {
        "solvers": solvers,
        "PIMPLE": pimple,
        "potentialFlow": {"nNonOrthogonalCorrectors": 3},
        "relaxationFactors": {"equations": {Raw('".*"'): 1}},
        "cache": {Raw("grad(U)"): Raw("")},       # see case_writer._write_system
    }


def write_system(case_dir: str, case: S.CaseSpec, info, has_pressure: bool) -> None:
    """fvSchemes and fvSolution of a transient run."""
    write(os.path.join(case_dir, "system", "fvSchemes"), "dictionary", "fvSchemes", _schemes(case))
    write(os.path.join(case_dir, "system", "fvSolution"), "dictionary", "fvSolution",
          _solution(case, info, has_pressure))
