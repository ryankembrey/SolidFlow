# SPDX-License-Identifier: LGPL-2.1-or-later
"""The sequence of OpenFOAM programs that meshes and solves a study.

:func:`mesh_steps` and :func:`solve_steps` return plain step lists. The GUI runs
them with QProcess (``gui/runner.py``); :func:`run_headless` runs them with
subprocess for tests and scripts. Both use :mod:`.monitor` to watch the solver
and stop it once every goal has settled.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from typing import Callable

from . import monitor as M


@dataclass
class Step:
    title: str
    argv: list | None = None            # program to run, or None for a Python action
    log: str = ""
    action: Callable | None = None
    monitored: bool = False             # the solver: watch residuals and goals
    optional: bool = False              # failure is reported but does not stop the run
    stage: str = ""                     # "mesh", "init", "solve", "post"


def _log(case_dir, name):
    return os.path.join(case_dir, "logs", f"log.{name}")


def is_multi_region(case_dir: str) -> bool:
    """Conduction in solids: several mesh regions (see foam/conjugate_writer.py)."""
    return os.path.isfile(os.path.join(case_dir, "constant", "regionProperties"))


def regions_of(case_dir: str) -> list[str]:
    """Mesh regions of a multi-region case, fluid first ([] for a single-region case)."""
    import re

    try:
        text = open(os.path.join(case_dir, "constant", "regionProperties"), encoding="utf-8").read()
    except OSError:
        return []
    out = []
    for kind in ("fluid", "solid"):
        m = re.search(rf"\b{kind}\s*\(([^)]*)\)", text)
        if m:
            out += m.group(1).split()
    return out


def mesh_steps(case_dir: str) -> list[Step]:
    multi = is_multi_region(case_dir)

    def clean():
        poly = os.path.join(case_dir, "constant", "polyMesh")
        if os.path.isdir(poly):
            shutil.rmtree(poly)
        for r in regions_of(case_dir):
            rpoly = os.path.join(case_dir, "constant", r, "polyMesh")
            if os.path.isdir(rpoly):
                shutil.rmtree(rpoly)
        for d in glob.glob(os.path.join(case_dir, "processor*")):
            shutil.rmtree(d)
        _clear_results(case_dir)

    steps = [
        Step("Preparing", action=clean, stage="mesh"),
        Step("Building background mesh", ["blockMesh"], _log(case_dir, "blockMesh"), stage="mesh"),
        Step("Fitting mesh to geometry", ["snappyHexMesh", "-overwrite"], _log(case_dir, "snappyHexMesh"),
             stage="mesh"),
    ]
    if os.path.exists(os.path.join(case_dir, "system", "topoSetDict")):
        # porous media and rotating regions: the cells inside their bodies become named zones
        steps.append(Step("Marking zones", ["topoSet"], _log(case_dir, "topoSet"), stage="mesh"))
    if multi:
        steps.append(Step("Separating fluid and solids", ["splitMeshRegions", "-cellZones", "-overwrite"],
                          _log(case_dir, "splitMeshRegions"), stage="mesh"))
        steps.append(Step("Checking mesh quality", ["checkMesh", "-allRegions"], _log(case_dir, "checkMesh"),
                          stage="mesh", optional=True))
    else:
        steps.append(Step("Checking mesh quality", ["checkMesh"], _log(case_dir, "checkMesh"), stage="mesh",
                          optional=True))
    return steps


def _clear_results(case_dir):
    for d in os.listdir(case_dir):
        full = os.path.join(case_dir, d)
        if not os.path.isdir(full):
            continue
        if d in ("postProcessing", "0") or d.startswith("processor"):
            shutil.rmtree(full)
            continue
        try:
            if float(d) > 0:
                shutil.rmtree(full)
        except ValueError:
            pass


SOLVERS = ("simpleFoam", "buoyantSimpleFoam", "chtMultiRegionSimpleFoam", "pimpleFoam", "buoyantPimpleFoam",
           "chtMultiRegionFoam")


def solver_of(case_dir: str) -> str:
    """The solver the case was written for (its controlDict ``application``)."""
    import re

    try:
        text = open(os.path.join(case_dir, "system", "controlDict"), encoding="utf-8").read()
        m = re.search(r"^application\s+(\w+);", text, flags=re.M)
        if m:
            return m.group(1)
    except OSError:
        pass
    return "simpleFoam"


def solve_steps(case_dir: str, processes: int = 1, fresh: bool = True, end_time: int | None = None) -> list[Step]:
    """Initialise and solve. ``fresh=False`` continues from the latest results up to *end_time*."""
    solver = solver_of(case_dir)

    def prepare():
        if fresh:
            _clear_results(case_dir)
            shutil.copytree(os.path.join(case_dir, "0.orig"), os.path.join(case_dir, "0"))
            for name in SOLVERS:
                for f in glob.glob(os.path.join(case_dir, "logs", f"log.{name}*")):
                    os.remove(f)
        M.reset_stop(case_dir, end_time)

    multi = is_multi_region(case_dir)
    fluid_dir = "fluid" if multi else ""

    def drop_volume_flux():
        # potentialFoam leaves a volume flux; the heat-transfer solver would read it as a mass flux
        for f in ("phi", "pPot"):
            path = os.path.join(case_dir, "0", fluid_dir, f)
            if os.path.exists(path):
                os.remove(path)

    steps = [Step("Preparing", action=prepare, stage="init")]
    from . import particles as PT

    if PT.side_steps_needed(case_dir):
        # charged walls: the electric potential on the same mesh, then its gradient for the particles
        side = PT.SIDE
        steps.append(Step("Working out the electric field", action=lambda: PT.copy_mesh(case_dir), stage="init"))
        steps.append(Step("Working out the electric field", ["laplacianFoam", "-case", side],
                          _log(case_dir, "laplacianFoam"), stage="init"))
        steps.append(Step("Working out the electric field", ["postProcess", "-case", side, "-func", "grad(T)",
                                                             "-latestTime"], _log(case_dir, "electricField"),
                          stage="init"))
        steps.append(Step("Working out the electric field", action=lambda: PT.take_field(case_dir), stage="init"))
    if fresh and solver == "simpleFoam":
        steps.append(Step("Initialising flow field", ["potentialFoam"], _log(case_dir, "potentialFoam"),
                          optional=True, stage="init"))
    elif fresh and os.path.exists(os.path.join(case_dir, "0.orig", fluid_dir, "pPot")):
        # the heat-transfer solver works on p_rgh; potentialFoam gets the same conditions as pPot
        steps.append(Step("Initialising flow field", ["potentialFoam", "-pName", "pPot"]
                          + (["-region", fluid_dir] if multi else []),
                          _log(case_dir, "potentialFoam"), optional=True, stage="init"))
        steps.append(Step("Initialising flow field", action=drop_volume_flux, stage="init"))
    regions = ["-allRegions"] if multi else []
    log = _log(case_dir, solver) if fresh else _log(case_dir, f"{solver}.{int(time.time())}")
    if processes > 1:
        steps.append(Step(f"Splitting the mesh for {processes} cores",
                          ["decomposePar", "-force"] + regions + ([] if fresh else ["-latestTime"]),
                          _log(case_dir, "decomposePar"), stage="init"))
        steps.append(Step("Solving", ["mpirun", "-np", str(processes), solver, "-parallel"], log,
                          monitored=True, stage="solve"))
        steps.append(Step("Collecting results", ["reconstructPar", "-latestTime"] + regions,
                          _log(case_dir, "reconstructPar"), stage="post"))
    else:
        steps.append(Step("Solving", [solver], log, monitored=True, stage="solve"))
    return steps


def solver_log(case_dir: str) -> str | None:
    logs = sorted((f for name in SOLVERS for f in glob.glob(os.path.join(case_dir, "logs", f"log.{name}*"))),
                  key=os.path.getmtime)
    return logs[-1] if logs else None


def run_env(inst, cwd: str = "") -> dict:
    """The environment OpenFOAM's tools start with (see FoamInstall.process_env)."""
    return inst.process_env(cwd)


class GoalWatcher:
    """Decides when every criterion goal has settled."""

    def __init__(self, case_dir: str, readers: list[dict], tolerance: float, since: int = 0):
        self.case_dir = case_dir
        self.readers = readers
        self.tolerance = tolerance
        self.since = since              # a continued run judges only its own iterations
        self.transient = M.is_transient(case_dir)   # runs to its end time: goals never stop it

    def series(self):
        return [M.goal_series(self.case_dir, r) for r in self.readers]

    def all_converged(self) -> bool:
        crit = [r for r in self.readers if r.get("criterion", True)]
        if not crit or self.transient:
            return False
        def values(r):
            its, vals = M.goal_series(self.case_dir, r)
            return [v for i, v in zip(its, vals) if i > self.since]

        return all(M.is_converged(values(r), self.tolerance, ref=r.get("ref", 0.0)) for r in crit)


def run_headless(inst, case_dir: str, steps: list[Step], readers: list[dict] | None = None,
                 tolerance: float = 0.005, timeout: float | None = None,
                 on_step: Callable | None = None) -> dict:
    """Run *steps* synchronously. Returns a summary dict."""
    from . import environment as E

    env = run_env(inst, case_dir)
    watcher = GoalWatcher(case_dir, readers or [], tolerance)
    result = {"ok": True, "failed_step": None, "stopped_by_goals": False, "times": {}}
    for step in steps:
        t0 = time.time()
        if on_step:
            on_step(step)
        if step.action:
            step.action()
            result["times"][step.title] = time.time() - t0
            continue
        with open(step.log, "w", encoding="utf-8") as log:
            proc = subprocess.Popen(inst.command(step.argv, case_dir), cwd=case_dir, env=env, stdout=log,
                                    stderr=subprocess.STDOUT, **E.popen_options())
            parser = M.LogParser(step.log) if step.monitored else None
            while proc.poll() is None:
                time.sleep(0.5)
                if parser:
                    parser.update()
                    if readers and not result["stopped_by_goals"] and watcher.all_converged():
                        M.request_stop(case_dir)
                        result["stopped_by_goals"] = True
                if timeout and time.time() - t0 > timeout:
                    inst.stop(proc.pid, case_dir)
                    proc.wait(30)
                    break
        result["times"][step.title] = time.time() - t0
        if proc.returncode != 0 and not step.optional:
            result["ok"] = False
            result["failed_step"] = step.title
            break
    return result
