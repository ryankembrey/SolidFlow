# SPDX-License-Identifier: LGPL-2.1-or-later
"""Turbulence models: what each one solves for, and how its fields are set at boundaries.

Every case writer asks this module instead of naming turbulence fields itself, so a new
model is one entry in :data:`MODELS` (and, if it solves a new field, one in :data:`FIELDS`).

A writer builds a :class:`TurbulenceFields` for its case, tells it what each patch is
(inlet, outlet, wall, or a plain type such as ``symmetry``), then writes the files::

    tf = TurbulenceFields(model_of(case.turbulence), u_ref=2.0, intensity=0.05, length=0.004, nu=1e-6)
    tf.inlet("inlet", intensity=0.05)
    tf.outlet("outlet")
    tf.wall("walls")
    tf.write(d0)
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

from .dictionaries import Raw, uniform, write

C_MU = 0.09

LAMINAR, RAS, LES = "laminar", "RAS", "LES"


@dataclass(frozen=True)
class Model:
    """A turbulence model as the user picks it and as OpenFOAM names it."""
    key: str                      # OpenFOAM model name ("laminar" for none)
    label: str                    # what the user picks
    family: str                   # LAMINAR, RAS or LES (DES models are LES in OpenFOAM)
    fields: tuple = ()            # turbulence fields solved, besides nut
    nut_wall: str = "nutUSpaldingWallFunction"
    transient_only: bool = False  # LES and DES resolve eddies in time: no steady runs
    tip: str = ""

    @property
    def laminar(self) -> bool:
        return self.family == LAMINAR

    @property
    def solved(self) -> tuple:
        """Fields with a transport equation (schemes, solvers, residuals)."""
        return tuple(f for f in self.fields if FIELDS[f].solved)


MODELS: dict[str, Model] = {m.key: m for m in (
    Model("laminar", "Laminar", LAMINAR,
          tip="No turbulence model: smooth, layered flow (pipe Reynolds number below about 2300)"),
    Model("kOmegaSST", "k-ω SST", RAS, ("k", "omega"),
          tip="The all-round choice: good near walls and in separated flow"),
    Model("realizableKE", "k-ε realizable", RAS, ("k", "epsilon"),
          tip="Robust for internal flow with swirl, jets and recirculation; less accurate where flow separates "
              "from a smooth wall"),
    # standard k-ε keeps its own wall function: on the turbulent pipe it lands 6 % low with it and
    # 13 % high with Spalding's (tests/validate_pipe_turbulent.py); the others do best with Spalding's
    Model("kEpsilon", "k-ε standard", RAS, ("k", "epsilon"), "nutkWallFunction",
          tip="The classic model: robust and well known, over-predicts turbulence where flow hits a wall"),
    Model("RNGkEpsilon", "k-ε RNG", RAS, ("k", "epsilon"),
          tip="k-ε tuned for strongly strained and swirling flow"),
    Model("SpalartAllmaras", "Spalart–Allmaras", RAS, ("nuTilda",),
          tip="One equation, made for flow over wings and bodies; cheap and stable for external flow"),
    Model("WALE", "LES (WALE)", LES, ("k",), transient_only=True,
          tip="Large-eddy simulation: resolves the large eddies in time. Needs a fine mesh and a transient run"),
    Model("kOmegaSSTDES", "DES (k-ω SST)", LES, ("k", "omega"), transient_only=True,
          tip="Detached-eddy simulation: k-ω SST near walls, LES away from them. Needs a transient run"),
    Model("SpalartAllmarasDDES", "DDES (Spalart–Allmaras)", LES, ("nuTilda",), transient_only=True,
          tip="Delayed detached-eddy simulation on Spalart–Allmaras: bluff bodies and wakes. Needs a transient "
              "run"),
)}

DEFAULT = "kOmegaSST"


def model_of(key: str) -> Model:
    """The model called *key* (an OpenFOAM name or a label); k-ω SST when unknown."""
    if key in MODELS:
        return MODELS[key]
    for m in MODELS.values():
        if m.label == key:
            return m
    return MODELS[DEFAULT]


def labels(transient: bool = True, laminar: bool = False) -> list[str]:
    """The model labels a user can pick: turbulent ones, and LES/DES only for transient runs."""
    return [m.label for m in MODELS.values()
            if (laminar or not m.laminar) and (transient or not m.transient_only)]


# -- fields -------------------------------------------------------------------------------
@dataclass(frozen=True)
class Field:
    name: str
    dimensions: str
    solved: bool = True
    wall: dict = field(default_factory=dict)   # the wall condition, "value" filled in
    inlet: str = ""                            # how an inlet value is set (see TurbulenceFields.inlet)


FIELDS: dict[str, Field] = {f.name: f for f in (
    Field("k", "[0 2 -2 0 0 0 0]", wall={"type": "kqRWallFunction"}, inlet="intensity"),
    Field("omega", "[0 0 -1 0 0 0 0]", wall={"type": "omegaWallFunction"}, inlet="mixingLength"),
    Field("epsilon", "[0 2 -3 0 0 0 0]", wall={"type": "epsilonWallFunction"}, inlet="mixingLength"),
    Field("nuTilda", "[0 2 -1 0 0 0 0]", wall={"type": "fixedValue"}, inlet="fixed"),
)}
NUT_DIMENSIONS = "[0 2 -1 0 0 0 0]"


def reference_values(u: float, intensity: float, length: float, nu: float) -> dict[str, float]:
    """Turbulence levels for a flow of speed *u*, *intensity* (0.05 = 5 %) and mixing length
    *length* (m): k from the intensity, ω and ε from the length, ν̃ from the eddy viscosity."""
    u = max(u, 1e-6)
    length = max(length, 1e-9)
    k = 1.5 * (u * intensity) ** 2
    return {
        "k": k,
        "omega": math.sqrt(k) / (C_MU ** 0.25 * length),
        "epsilon": C_MU ** 0.75 * k ** 1.5 / length,
        "nuTilda": max(math.sqrt(1.5) * u * intensity * length, 3.0 * nu),
        "nut": 0.0,
    }


class TurbulenceFields:
    """Boundary conditions for the turbulence fields of one case (or one fluid region)."""

    def __init__(self, model: Model, u_ref: float, intensity: float, length: float, nu: float):
        self.model = model
        self.length, self.nu, self.u_ref = length, nu, u_ref
        self.ref = reference_values(u_ref, intensity, length, nu)
        self.bc: dict[str, dict] = {f: {} for f in model.fields + ("nut",)}

    @property
    def names(self) -> tuple:
        return self.model.fields + ("nut",)

    def _value(self, f, v=None):
        return uniform(self.ref[f] if v is None else v)

    def inlet(self, patch: str, intensity: float, u: float | None = None):
        """Turbulence carried in by the flow: *intensity* of speed *u* (the reference speed
        by default), with the case's mixing length."""
        vals = reference_values(self.u_ref if u is None else u, intensity, self.length, self.nu)
        for f in self.model.fields:
            how = FIELDS[f].inlet
            if how == "intensity":
                self.bc[f][patch] = {"type": "turbulentIntensityKineticEnergyInlet", "intensity": intensity,
                                     "value": uniform(vals[f])}
            elif f == "omega":
                self.bc[f][patch] = {"type": "turbulentMixingLengthFrequencyInlet", "mixingLength": self.length,
                                     "value": uniform(vals[f])}
            elif f == "epsilon":
                self.bc[f][patch] = {"type": "turbulentMixingLengthDissipationRateInlet",
                                     "mixingLength": self.length, "value": uniform(vals[f])}
            else:
                self.bc[f][patch] = {"type": "fixedValue", "value": uniform(vals[f])}
        self.bc["nut"][patch] = {"type": "calculated", "value": uniform(0)}

    def outlet(self, patch: str):
        """Flow may leave or come back in; coming back it carries the reference levels."""
        for f in self.model.fields:
            v = self._value(f)
            self.bc[f][patch] = {"type": "inletOutlet", "inletValue": v, "value": v}
        self.bc["nut"][patch] = {"type": "calculated", "value": uniform(0)}

    far_field = outlet

    def wall(self, patch: str):
        for f in self.model.fields:
            d = dict(FIELDS[f].wall)
            d["value"] = uniform(0 if f == "nuTilda" else self.ref[f])
            self.bc[f][patch] = d
        self.bc["nut"][patch] = {"type": self.model.nut_wall, "value": uniform(0)}

    def plain(self, patch: str, kind: str, nut: bool = True):
        """The same simple condition on every field: ``symmetry``, ``slip``, ``zeroGradient``."""
        for f in self.model.fields:
            self.bc[f][patch] = {"type": kind}
        if nut:
            self.bc["nut"][patch] = {"type": kind} if kind in ("symmetry", "cyclic", "empty") else \
                {"type": "calculated", "value": uniform(0)}

    def fill(self, patches, how="wall"):
        """Give *patches* that have no condition yet one (walls by default)."""
        for p in patches:
            if not any(p in self.bc[f] for f in self.names):
                getattr(self, how)(p)

    def write(self, d0: str, internal: dict | None = None):
        """Write the field files into *d0* (and remove ones another model left there)."""
        for name in ("k", "omega", "epsilon", "nuTilda", "nut"):
            path = os.path.join(d0, name)
            if os.path.exists(path):
                os.remove(path)
        if self.model.laminar:
            return
        internal = internal or {}
        for f in self.names:
            dims = NUT_DIMENSIONS if f == "nut" else FIELDS[f].dimensions
            write(os.path.join(d0, f), "volScalarField", f,
                  {"dimensions": Raw(dims), "internalField": uniform(internal.get(f, self.ref[f])),
                   "boundaryField": self.bc[f]})


# -- dictionaries ---------------------------------------------------------------------------
def properties(model: Model) -> dict:
    """The body of constant/turbulenceProperties."""
    if model.laminar:
        return {"simulationType": "laminar"}
    if model.family == RAS:
        return {"simulationType": "RAS", "RAS": {"RASModel": model.key, "turbulence": "on", "printCoeffs": "off"}}
    # the filter width is the side of a cube of the cell's volume
    return {"simulationType": "LES", "LES": {"LESModel": model.key, "turbulence": "on", "printCoeffs": "off",
                                             "delta": "cubeRootVol", "cubeRootVolCoeffs": {"deltaCoeff": 1}}}


def div_schemes(model: Model, transient: bool = False) -> dict:
    """Convection schemes for the turbulence fields. LES needs a low-dissipation scheme in
    time-resolved runs; RANS fields are bounded."""
    out = {}
    for f in model.solved:
        if transient:
            out[f"div(phi,{f})"] = Raw("Gauss limitedLinear 1")
        else:
            out[f"div(phi,{f})"] = Raw("bounded Gauss limitedLinear 1")
    return out


def grad_schemes(model: Model) -> dict:
    return {f"grad({f})": Raw("cellLimited Gauss linear 1") for f in model.solved}


def solver_key(model: Model, *extra: str, final: bool = False) -> Raw:
    """A regex key for fvSolution naming *extra* and the model's fields, e.g. ``"(U|k|omega)"``."""
    names = "|".join(list(extra) + list(model.solved))
    return Raw(f'"({names}){"Final" if final else ""}"')


def residual_key(model: Model) -> Raw | None:
    """The residualControl key for the model's fields (None when it has none)."""
    if not model.solved:
        return None
    return Raw('"(' + "|".join(model.solved) + ')"')
