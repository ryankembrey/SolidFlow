# SPDX-License-Identifier: LGPL-2.1-or-later
"""A few-second check that an OpenFOAM installation gives correct answers.

It solves laminar flow through a square duct (16 x 16 x 60 cells, Re = 50) with
the same solver settings Solid Flow uses, and compares the fully developed
pressure gradient with the exact solution (Darcy fRe = 56.91). It also runs the
case on two cores when MPI is available.

Why: a broken build can run without errors and still be wrong. The conda-forge
OpenFOAM v2412 build, for example, miscompiles an in-place tensor transpose and
over-predicts laminar duct pressure drop by 22% unless grad(U) is cached.
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import time
from dataclasses import dataclass

from . import environment as E
from . import pipeline as P
from .dictionaries import Raw, uniform, write

TOLERANCE = 0.06   # relative error allowed on a deliberately coarse mesh


@dataclass
class SelfTestResult:
    ok: bool
    message: str
    error: float = math.nan       # relative error of the pressure gradient
    seconds: float = 0.0
    parallel_ok: bool | None = None


def _case(d: str, cache_grad: bool = True):
    a = 0.005                       # half width, m
    length = 0.15                   # 15 hydraulic diameters
    nu, v = 1e-6, 0.005             # Re = 50
    nx, ny = 60, 16
    verts = [(0, -a, -a), (length, -a, -a), (length, a, -a), (0, a, -a),
             (0, -a, a), (length, -a, a), (length, a, a), (0, a, a)]
    write(f"{d}/system/blockMeshDict", "dictionary", "blockMeshDict", {
        "scale": 1,
        "vertices": [Raw("(%g %g %g)" % p) for p in verts],
        "blocks": [Raw(f"hex (0 1 2 3 4 5 6 7) ({nx} {ny} {ny}) simpleGrading (1 1 1)")],
        "boundary": Raw("(\n inlet { type patch; faces ((0 4 7 3)); }\n outlet { type patch; faces ((2 6 5 1)); }\n"
                        " walls { type wall; faces ((3 7 6 2) (1 5 4 0) (0 3 2 1) (4 5 6 7)); }\n)"),
    })
    write(f"{d}/system/controlDict", "dictionary", "controlDict", {
        "application": "simpleFoam", "startFrom": "startTime", "startTime": 0, "stopAt": "endTime",
        "endTime": 400, "deltaT": 1, "writeControl": "timeStep", "writeInterval": 400,
        "writeFormat": "ascii", "runTimeModifiable": False,
        "functions": {
            "probes": {"type": "probes", "libs": Raw("(sampling)"), "fields": Raw("(p)"),
                       "writeControl": "writeTime",
                       "probeLocations": Raw("((0.075 0.0001 0.0001) (0.125 0.0001 0.0001))")},
        },
    })
    write(f"{d}/system/fvSchemes", "dictionary", "fvSchemes", {
        "ddtSchemes": {"default": "steadyState"},
        "gradSchemes": {"default": Raw("Gauss linear")},
        "divSchemes": {"default": "none", "div(phi,U)": Raw("bounded Gauss linearUpwind grad(U)"),
                       "div((nuEff*dev2(T(grad(U)))))": Raw("Gauss linear")},
        "laplacianSchemes": {"default": Raw("Gauss linear corrected")},
        "interpolationSchemes": {"default": "linear"},
        "snGradSchemes": {"default": "corrected"},
    })
    sol = {
        "solvers": {Raw('"(p|Phi)"'): {"solver": "GAMG", "smoother": "GaussSeidel", "tolerance": 1e-8,
                                        "relTol": 0.05},
                    "U": {"solver": "smoothSolver", "smoother": "symGaussSeidel", "tolerance": 1e-9,
                          "relTol": 0.1}},
        "SIMPLE": {"nNonOrthogonalCorrectors": 0, "consistent": True,
                   "residualControl": {"p": 1e-6, "U": 1e-7}},
        "relaxationFactors": {"equations": {"U": 0.9}},
    }
    if cache_grad:
        sol["cache"] = {Raw("grad(U)"): Raw("")}
    write(f"{d}/system/fvSolution", "dictionary", "fvSolution", sol)
    write(f"{d}/system/decomposeParDict", "dictionary", "decomposeParDict",
          {"numberOfSubdomains": 2, "method": "simple",
           "coeffs": {"n": Raw("(2 1 1)")}})
    write(f"{d}/constant/transportProperties", "dictionary", "transportProperties",
          {"transportModel": "Newtonian", "nu": nu})
    write(f"{d}/constant/turbulenceProperties", "dictionary", "turbulenceProperties",
          {"simulationType": "laminar"})
    write(f"{d}/0/U", "volVectorField", "U", {
        "dimensions": Raw("[0 1 -1 0 0 0 0]"), "internalField": uniform((v, 0, 0)),
        "boundaryField": {"inlet": {"type": "fixedValue", "value": uniform((v, 0, 0))},
                          "outlet": {"type": "zeroGradient"}, "walls": {"type": "noSlip"}}})
    write(f"{d}/0/p", "volScalarField", "p", {
        "dimensions": Raw("[0 2 -2 0 0 0 0]"), "internalField": uniform(0),
        "boundaryField": {"inlet": {"type": "zeroGradient"},
                          "outlet": {"type": "fixedValue", "value": uniform(0)},
                          "walls": {"type": "zeroGradient"}}})
    f_re = 56.908
    dh = 2 * a
    expected = f_re * nu * v / (2 * dh ** 2) * 0.05      # kinematic Δp between the probes
    return expected


def _read_dp(d: str) -> float:
    path = None
    for root, _, files in os.walk(os.path.join(d, "postProcessing", "probes")):
        if "p" in files:
            path = os.path.join(root, "p")
    if not path:
        raise RuntimeError("the solver wrote no results")
    rows = [line.split() for line in open(path) if line.strip() and not line.startswith("#")]
    last = rows[-1]
    return float(last[1]) - float(last[2])


def run(inst: E.FoamInstall, parallel: bool = True, keep: bool = False,
        cache_grad: bool = True) -> SelfTestResult:
    t0 = time.time()
    d = E.work_dir("gwtf_selftest_")       # no spaces: OpenFOAM could not find its files
    env = P.run_env(inst, d)

    def sh(argv, log):
        with open(os.path.join(d, log), "w") as f:
            return subprocess.run(inst.command(argv, d), cwd=d, env=env, stdout=f, stderr=subprocess.STDOUT,
                                  timeout=300, **E.popen_options()).returncode

    try:
        expected = _case(d, cache_grad)
        if sh(["blockMesh"], "log.blockMesh") != 0:
            return SelfTestResult(False, "blockMesh failed: " + _tail(d, "log.blockMesh"), seconds=time.time() - t0)
        if sh(["simpleFoam"], "log.simpleFoam") != 0:
            return SelfTestResult(False, "simpleFoam failed: " + _tail(d, "log.simpleFoam"),
                                  seconds=time.time() - t0)
        dp = _read_dp(d)
        err = dp / expected - 1.0
        ok = abs(err) <= TOLERANCE
        par = None
        if parallel and inst.has_mpi():
            shutil.rmtree(os.path.join(d, "postProcessing"), ignore_errors=True)
            for t in os.listdir(d):
                if t not in ("0", "constant", "system") and t.replace(".", "").isdigit():
                    shutil.rmtree(os.path.join(d, t))
            par = (sh(["decomposePar", "-force"], "log.decomposePar") == 0
                   and sh(["mpirun", "-np", "2", "simpleFoam", "-parallel"], "log.parallel") == 0)
        msg = (f"Laminar duct check: pressure gradient within {abs(err) * 100:.1f}% of the exact value."
               if ok else
               f"This OpenFOAM build gives a pressure gradient {err * 100:+.0f}% away from the exact value "
               "in a simple laminar duct. Its results cannot be trusted.")
        if par is False:
            msg += " Parallel runs failed (MPI problem); studies will run on one core."
        return SelfTestResult(ok, msg, err, time.time() - t0, par)
    except Exception as exc:  # noqa: BLE001 - reported to the user
        return SelfTestResult(False, f"The check could not run: {exc}", seconds=time.time() - t0)
    finally:
        if not keep:
            shutil.rmtree(d, ignore_errors=True)


def _tail(d, log, n=6):
    try:
        lines = open(os.path.join(d, log), errors="replace").read().strip().splitlines()
        return " ".join(lines[-n:])
    except OSError:
        return ""
