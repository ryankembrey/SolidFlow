# SPDX-License-Identifier: LGPL-2.1-or-later
"""Particles carried by the flow, and the electric field that charged walls set up.

Particles are tracked during the transient solve by OpenFOAM's ``icoUncoupledKinematicCloud``
function object: one-way coupled (a dilute cloud does not push the air back), with drag,
gravity and, in turbulent flow, turbulent dispersion. Walls catch them (or they bounce, with
a coefficient of restitution); they leave through every opening. OpenFOAM counts, per
surface, the mass that sticks there and the mass that leaves through it.

Size classes: each class of particle sizes (between two diameters) is its own cloud, so the
fate of the particles comes out class by class. Each class gets its share of the mass from
the size distribution, and within the class its sizes are drawn from that distribution
(OpenFOAM's ``general`` distribution, sampled from it).

The electric force. A charged particle in a field feels ``F = q E = (q/m) m E``. OpenFOAM's
particle forces have none for electricity, but its paramagnetic force is exactly of that
form, ``F = m · 3μ0χ/((χ+3)ρp) · H`` for a field H, mass m and density ρp: with H the
gradient of the electric potential and χ chosen so that ``3μ0χ/((χ+3)ρp) = -(q/m)``, it is
the electric force. The potential comes first, from Laplace's equation on the fluid mesh
(``laplacianFoam`` in a side case): walls held at their voltage, grounded walls and openings
at 0 V, other walls insulating. Image charges and the cloud's own space charge are not
modelled.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil

from . import spec as S
from .dictionaries import Raw, fmt_number, write

MU0 = 4e-7 * math.pi
FIELD = "gwtfElectricGrad"          # grad of the potential, read by the clouds
SIDE = "electrostatics"             # side case where the potential is solved
LOG_KEY = "Cloud: "


def cloud_name(i: int, k: int) -> str:
    return f"particles{i + 1}_{k + 1}"


def has_field(case: S.CaseSpec) -> bool:
    return bool(case.particles) and any(b.voltage not in (None, 0.0) for b in case.boundaries)


# -- sizes -----------------------------------------------------------------------------------

def mass_cdf(p: S.ParticleSpec):
    """The fraction of the mass in particles smaller than d (m)."""
    if p.size == "Log-normal by mass":
        s = math.log(max(p.spread, 1.0001))
        return lambda d: 0.5 * (1 + math.erf(math.log(max(d, 1e-12) / p.d50) / (s * math.sqrt(2))))
    if p.size == "Normal by mass":
        sd = max(p.spread, 1e-12)
        return lambda d: 0.5 * (1 + math.erf((d - p.d50) / (sd * math.sqrt(2))))
    if p.size == "Rosin-Rammler by mass":
        return lambda d: 1 - math.exp(-((max(d, 0.0) / p.d50) ** max(p.spread, 0.1)))
    if p.size == "Table by mass":
        pts = sorted((float(d), float(f)) for d, f in p.table if f >= 0)
        total = sum(f for _d, f in pts) or 1.0
        cum, acc = [], 0.0
        for d, f in pts:
            acc += f / total
            cum.append((d, acc))

        def cdf(d):
            return max([c for dd, c in cum if dd <= d], default=0.0)
        return cdf
    return lambda d: 1.0 if d >= p.d50 else 0.0          # one size


def classes(p: S.ParticleSpec) -> list:
    """[(lo, hi, mass fraction)] for each size class with mass in it (m)."""
    edges = sorted({e for e in p.classes if e > 0})
    bounds = [0.0] + edges + [float("inf")]
    cdf = mass_cdf(p)
    out = []
    for lo, hi in zip(bounds, bounds[1:]):
        frac = (cdf(hi) if hi != float("inf") else 1.0) - cdf(lo)
        if frac > 1e-6:
            out.append((lo, hi, frac))
    return out


def _range(p: S.ParticleSpec, lo: float, hi: float) -> tuple:
    """Finite diameters to sample a class between (m)."""
    if p.size == "One size":
        return p.d50, p.d50
    if p.size == "Table by mass":
        ds = [d for d, _f in p.table]
        return max(lo, min(ds)), min(hi, max(ds))
    low = max(lo, p.d50 / 100.0, 1e-8)
    high = hi if hi != float("inf") else p.d50 * (p.spread ** 4 if p.size == "Log-normal by mass" else 5.0)
    if p.size == "Normal by mass":
        high = min(high, p.d50 + 5 * p.spread)
    return low, max(high, low * 1.0001)


def size_distribution(p: S.ParticleSpec, lo: float, hi: float) -> dict:
    """OpenFOAM's sizeDistribution for one class: the mass distribution between lo and hi."""
    a, b = _range(p, lo, hi)
    if b <= a * 1.0001:
        return {"type": "fixedValue", "fixedValueDistribution": {"value": a}}
    cdf = mass_cdf(p)
    n = 24
    ds = [a * (b / a) ** (i / n) for i in range(n + 1)]
    pdf = []
    for d0, d1 in zip(ds, ds[1:]):
        pdf.append(((d0 + d1) / 2, max(cdf(d1) - cdf(d0), 0.0) / (d1 - d0)))
    if not any(v > 0 for _d, v in pdf):
        return {"type": "fixedValue", "fixedValueDistribution": {"value": (a + b) / 2}}
    pts = " ".join(f"({fmt_number(d)} {fmt_number(v)})" for d, v in pdf)
    return {"type": "general", "generalDistribution": {"distribution": Raw(f"({pts})"), "cumulative": False}}


# -- the electric force --------------------------------------------------------------------

def susceptibility(charge: float, density: float) -> float:
    """χ for OpenFOAM's paramagnetic force so that it is the electric force on particles with
    *charge* (C/kg) and *density*, with H the gradient of the potential (E = -grad φ)."""
    c = -charge * density / MU0             # 3χ/(χ+3) = c
    if abs(c - 3.0) < 1e-9:
        c += 1e-6
    return 3.0 * c / (3.0 - c)


# -- writing ----------------------------------------------------------------------------------

def _interaction(case: S.CaseSpec, kinds: dict) -> list:
    rows = []
    bounce = {p: b.bounce for b in case.boundaries for p in b.patches if b.bounce is not None}
    for name, kind in sorted(kinds.items()):
        if kind == "wall":
            if name in bounce:
                rows.append(f'{name} {{ type rebound; e {fmt_number(bounce[name])}; mu 0; }}')
            else:
                rows.append(f"{name} {{ type stick; }}")
        else:
            rows.append(f"{name} {{ type escape; }}")
    return rows


def cloud_properties(case: S.CaseSpec, p: S.ParticleSpec, lo: float, hi: float, frac: float,
                     turbulent: bool, kinds: dict) -> dict:
    parcels = max(50, int(round(p.parcels * frac)))
    inj = {"SOI": p.start, "duration": max(p.duration, 1e-6), "massTotal": p.mass * frac,
           "parcelBasisType": "mass", "flowRateProfile": Raw("constant 1"),
           "sizeDistribution": size_distribution(p, lo, hi)}
    if p.patch:
        inj.update({"type": "patchInjection", "patch": p.patch, "U0": Raw("(0 0 0)"),
                    "parcelsPerSecond": parcels / max(p.duration, 1e-6)})
    else:
        point = " ".join(fmt_number(c) for c in p.point)
        d = " ".join(fmt_number(c) for c in p.direction)
        inj.update({"type": "coneInjection", "positionAxis": Raw(f"( (({point}) ({d})) )"),
                    "parcelsPerInjector": parcels, "Umag": Raw(f"constant {fmt_number(p.speed)}"),
                    "thetaInner": Raw("constant 0"), "thetaOuter": Raw(f"constant {fmt_number(p.cone_angle / 2)}")})
    forces = {"sphereDrag": Raw(""), "gravity": Raw("")}
    if p.charge and has_field(case):
        forces["paramagnetic"] = {"magneticSusceptibility": susceptibility(p.charge, p.density), "HdotGradH": FIELD}
    rows = "\n            ".join(_interaction(case, kinds))
    return {
        "solution": {"active": True, "coupled": False, "transient": "yes", "cellValueSourceCorrection": "off",
                     "maxCo": 0.3, "sourceTerms": {"schemes": {}},
                     "interpolationSchemes": {"rho": "cell", "U": "cellPoint", "mu": "cell", FIELD: "cellPoint"},
                     "integrationSchemes": {"U": "Euler"}},
        "constantProperties": {"rho0": p.density},
        "subModels": {
            "particleForces": forces,
            "injectionModels": {"injection": inj},
            "dispersionModel": "stochasticDispersionRAS" if turbulent else "none",
            "patchInteractionModel": "localInteraction",
            "localInteractionCoeffs": {"patches": Raw(f"(\n            {rows}\n        )")},
            "surfaceFilmModel": "none",
            "stochasticCollisionModel": "none",
            "collisionModel": "none",
        },
        "cloudFunctions": {},
    }


def function_objects(case: S.CaseSpec) -> dict:
    """The clouds (one per particle injection and size class), after reading the field."""
    if not case.particles:
        return {}
    fos = {}
    if has_field(case):
        fos["gwtfReadElectric"] = {"type": "readFields", "libs": Raw("(fieldFunctionObjects)"),
                                   "fields": Raw(f"({FIELD})")}
    for i, p in enumerate(case.particles):
        for k, _c in enumerate(classes(p)):
            name = cloud_name(i, k)
            fos[name] = {"type": "icoUncoupledKinematicCloud", "libs": Raw("(lagrangianFunctionObjects)"),
                         "kinematicCloud": name, "rho": "rhoInf", "rhoInf": case.density}
    return fos


def write_all(case_dir: str, case: S.CaseSpec, kinds: dict) -> None:
    """Cloud properties, gravity, the class table (particles.json) and the side case for the
    potential. Call after the rest of the case is written."""
    side = os.path.join(case_dir, SIDE)
    if os.path.isdir(side):
        shutil.rmtree(side)
    if not case.particles:
        return
    turbulent = case.turbulence != "laminar"
    table = []
    for i, p in enumerate(case.particles):
        for k, (lo, hi, frac) in enumerate(classes(p)):
            name = cloud_name(i, k)
            write(os.path.join(case_dir, "constant", f"{name}Properties"), "dictionary", f"{name}Properties",
                  cloud_properties(case, p, lo, hi, frac, turbulent, kinds))
            table.append({"cloud": name, "injection": p.name, "lo": lo, "hi": hi if hi != float("inf") else None,
                          "fraction": frac, "mass": p.mass * frac})
    g = " ".join(fmt_number(9.81 * c) for c in case.gravity_dir)
    write(os.path.join(case_dir, "constant", "g"), "uniformDimensionedVectorField", "g",
          {"dimensions": Raw("[0 1 -2 0 0 0 0]"), "value": Raw(f"({g})")})
    with open(os.path.join(case_dir, "particles.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"classes": table}, f, indent=1)
    if has_field(case):
        _write_side_case(side, case, kinds)


def _write_side_case(side: str, case: S.CaseSpec, kinds: dict) -> None:
    for sub in ("system", "constant", "0"):
        os.makedirs(os.path.join(side, sub), exist_ok=True)
    write(os.path.join(side, "system", "controlDict"), "dictionary", "controlDict", {
        "application": "laplacianFoam", "startFrom": "startTime", "startTime": 0, "stopAt": "endTime",
        "endTime": 1, "deltaT": 1, "writeControl": "timeStep", "writeInterval": 1, "writeFormat": "ascii",
        "writePrecision": 10, "runTimeModifiable": False})
    write(os.path.join(side, "system", "fvSchemes"), "dictionary", "fvSchemes", {
        "ddtSchemes": {"default": "steadyState"}, "gradSchemes": {"default": Raw("Gauss linear")},
        "divSchemes": {"default": "none"}, "laplacianSchemes": {"default": Raw("Gauss linear corrected")},
        "interpolationSchemes": {"default": "linear"}, "snGradSchemes": {"default": "corrected"}})
    write(os.path.join(side, "system", "fvSolution"), "dictionary", "fvSolution", {
        "solvers": {"T": {"solver": "PCG", "preconditioner": "DIC", "tolerance": 1e-10, "relTol": 0}},
        "SIMPLE": {"nNonOrthogonalCorrectors": 3}})
    write(os.path.join(side, "constant", "transportProperties"), "dictionary", "transportProperties",
          {"DT": Raw("DT [0 2 -1 0 0 0 0] 1")})
    volts = {p: b.voltage for b in case.boundaries for p in b.patches if b.voltage is not None}
    bf = {}
    for name, kind in kinds.items():
        if kind == "wall" and name not in volts:
            bf[name] = {"type": "zeroGradient"}                     # an uncharged insulator
        else:
            bf[name] = {"type": "fixedValue", "value": Raw(f"uniform {fmt_number(volts.get(name, 0.0))}")}
    write(os.path.join(side, "0", "T"), "volScalarField", "T", {
        "dimensions": Raw("[0 0 0 1 0 0 0]"), "internalField": Raw("uniform 0"), "boundaryField": bf})


# -- running ----------------------------------------------------------------------------------

def side_steps_needed(case_dir: str) -> bool:
    return os.path.isdir(os.path.join(case_dir, SIDE))


def copy_mesh(case_dir: str) -> None:
    dst = os.path.join(case_dir, SIDE, "constant", "polyMesh")
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    shutil.copytree(os.path.join(case_dir, "constant", "polyMesh"), dst)
    for t in os.listdir(os.path.join(case_dir, SIDE)):
        if t not in ("0", "constant", "system") and re.fullmatch(r"[0-9.eE+-]+", t):
            shutil.rmtree(os.path.join(case_dir, SIDE, t), ignore_errors=True)


def take_field(case_dir: str) -> None:
    """Put the gradient of the solved potential into the case's 0 folder, named FIELD."""
    side = os.path.join(case_dir, SIDE)
    times = sorted((t for t in os.listdir(side) if re.fullmatch(r"[0-9.eE+-]+", t) and t != "0"), key=float)
    src = os.path.join(side, times[-1], "grad(T)") if times else ""
    if not os.path.isfile(src):
        raise RuntimeError("The electric field was not worked out (see logs/log.laplacianFoam).")
    with open(src, encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"object\s+[^;]+;", f"object      {FIELD};", text, count=1)
    text = re.sub(r"dimensions\s+\[[^\]]*\];", "dimensions      [0 0 0 0 0 0 0];", text, count=1)
    # the start of a fresh run, and the latest results a continued run starts from
    starts = {"0"} | {max((t for t in os.listdir(case_dir) if re.fullmatch(r"[0-9.eE+-]+", t)), key=float,
                          default="0")}
    for t in starts:
        with open(os.path.join(case_dir, t, FIELD), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)


# -- results ----------------------------------------------------------------------------------

def read_fate(case_dir: str, log_text: str) -> dict | None:
    """Where the particles went, from the solver's last cloud reports: per size class and in
    all, the injected mass, and per surface the mass that left through it or stuck to it.
    Fractions are of the injected mass."""
    try:
        with open(os.path.join(case_dir, "particles.json"), encoding="utf-8") as f:
            table = json.load(f)["classes"]
    except (OSError, ValueError, KeyError):
        return None
    blocks = {}
    for m in re.finditer(r"Cloud: (\S+)\n(.*?)(?=\nCloud: |\n\S|\Z)", log_text, re.S):
        blocks[m.group(1)] = m.group(2)            # the last report of each cloud wins
    out = {"classes": [], "surfaces": {}, "injected": 0.0, "airborne": 0.0}
    for row in table:
        text = blocks.get(row["cloud"], "")
        injected = sum(float(x) for x in re.findall(r"mass introduced\s*=\s*([-+0-9.eE]+)", text))
        airborne = float((re.search(r"Current mass in system\s*=\s*([-+0-9.eE]+)", text) or [0, 0])[1])
        surf = {}
        for pm in re.finditer(r"Parcel fate: patch (\S+) \(number, mass\)\n\s*- escape\s*=\s*\d+, ([-+0-9.eE]+)"
                              r"\n\s*- stick\s*=\s*\d+, ([-+0-9.eE]+)", text):
            surf[pm.group(1)] = {"left": float(pm.group(2)), "stuck": float(pm.group(3))}
        # stuck parcels stay in the cloud (inactive): what is still in the air is the rest
        airborne = max(0.0, airborne - sum(v["stuck"] for v in surf.values()))
        out["classes"].append({**row, "injected": injected, "airborne": airborne, "surfaces": surf})
        out["injected"] += injected
        out["airborne"] += airborne
        for name, v in surf.items():
            acc = out["surfaces"].setdefault(name, {"left": 0.0, "stuck": 0.0})
            acc["left"] += v["left"]
            acc["stuck"] += v["stuck"]
    if out["injected"] <= 0:
        return out
    tot = out["injected"]
    for name, v in out["surfaces"].items():
        v["left_pct"], v["stuck_pct"] = 100 * v["left"] / tot, 100 * v["stuck"] / tot
    out["airborne_pct"] = 100 * out["airborne"] / tot
    for c in out["classes"]:
        inj = c["injected"] or 1e-300
        for v in c["surfaces"].values():
            v["left_pct"], v["stuck_pct"] = 100 * v["left"] / inj, 100 * v["stuck"] / inj
    return out


def summary(fate: dict, names: dict | None = None) -> list:
    """Lines saying where the particles went, by surface (with *names*: patch -> label)."""
    if not fate or not fate.get("injected"):
        return ["No particles were put into the flow."]
    names = names or {}
    lines = []
    for p, v in sorted(fate["surfaces"].items(), key=lambda kv: -(kv[1]["left"] + kv[1]["stuck"])):
        label = names.get(p, p)
        if v["left_pct"] >= 0.05:
            lines.append(f"{v['left_pct']:.1f} % left through {label}")
        if v["stuck_pct"] >= 0.05:
            lines.append(f"{v['stuck_pct']:.1f} % stuck on {label}")
    if fate.get("airborne_pct", 0) >= 0.05:
        lines.append(f"{fate['airborne_pct']:.1f} % still in the air at the end")
    return lines
