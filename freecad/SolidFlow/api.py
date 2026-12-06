# SPDX-License-Identifier: LGPL-2.1-or-later
"""Solid Flow without the GUI: run a document's studies and read their goals.

From FreeCAD's Python console, a macro, or ``freecadcmd``::

    from freecad.SolidFlow import api

    doc = FreeCAD.openDocument("valve.FCStd")
    for result in api.run_document(doc):
        print(result.study, result.ok, result.goals)

From a shell (see :func:`main`)::

    freecadcmd tools/solidflow_run.py --pass valve.FCStd json=results.json

Everything here is synchronous and touches no window, so it runs in CI and on headless
servers. The GUI's Run uses the same :func:`write_case` and :func:`apply_goals`.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field

from . import __version__, settings
from .foam import case_writer as W
from .foam import monitor as M
from .foam import pipeline as P
from .objects import build as B
from .objects import study as ST


@dataclass
class GoalResult:
    name: str
    value: float | None
    unit: str
    settled: bool
    fluctuation: float          # ± percent of the value over the last stretch of the run


@dataclass
class RunResult:
    study: str
    ok: bool
    message: str = ""
    case_dir: str = ""
    cells: int = 0
    iterations: int = 0          # steady: the last iteration; transient: time steps taken
    stopped_by_goals: bool = False
    goals: list = field(default_factory=list)     # GoalResult
    warnings: list = field(default_factory=list)
    particles: dict = field(default_factory=dict)  # where the particles went (foam.particles.read_fate)

    def to_dict(self) -> dict:
        return asdict(self)


class SolidFlowError(Exception):
    """Something the user can fix, in a sentence (a study that is not ready, no OpenFOAM)."""


# -- the shared steps ---------------------------------------------------------------------------
def install():
    """The OpenFOAM to use: the one named by the SOLIDFLOW_FOAM environment variable (an
    installation folder, its etc/bashrc, a conda environment, the folder of OpenCFD's
    Windows build, or wsl:<distribution>) if set, else the one set up in the workbench.
    SolidFlowError when there is none."""
    from .foam import environment as E

    path = os.environ.get("SOLIDFLOW_FOAM") or os.environ.get("GWTF_FOAM")
    if path:
        found = E.kind_of_path(path)
        if not found:
            raise SolidFlowError(f"SOLIDFLOW_FOAM={path}: no OpenFOAM installation there.")
        inst = E.load(*found)
        if getattr(inst, "error", ""):
            raise SolidFlowError(f"SOLIDFLOW_FOAM={path}: {inst.error}")
        return inst
    inst = settings.install()
    if inst is None or getattr(inst, "error", ""):
        raise SolidFlowError("No working OpenFOAM is set up. Open the Solid Flow workbench once and follow "
                             "the Dependencies dialog, or name one with the SOLIDFLOW_FOAM environment variable.")
    return inst


def write_case(study, inst=None):
    """Check *study* and write its OpenFOAM case next to the document. Returns (prepared,
    info). Raises objects.build.StudyError with a sentence when the study is not ready."""
    prepared = B.prepare(study)
    case_dir = B.case_folder(study)
    os.makedirs(case_dir, exist_ok=True)
    info = prepared.write(case_dir)
    processes = study.Cores or B.default_processes(info.estimated_cells)
    inst = inst if inst is not None else settings.install()
    if inst is not None and not inst.has_mpi():
        processes = 1
    prepared.spec.processes = processes
    W.write_decompose(case_dir, processes)
    with open(os.path.join(case_dir, "gwtf_map.json"), "w", encoding="utf-8") as f:
        json.dump({"lid_patch": prepared.lid_patch,
                   "face_patch": {f"{k[0]}:{k[1]}": v for k, v in prepared.face_patch.items()}}, f, indent=1)
    study.CaseFolder = case_dir
    return prepared, info


def apply_goals(study, case_dir, info):
    """Copy a finished run's goal values into the goal objects. Returns the log parser."""
    log = P.solver_log(case_dir)
    parser = M.LogParser(log) if log else None
    transient = getattr(info, "transient", False)
    if parser:
        parser.update()
        if parser.iterations:
            # a transient run counts time steps; a steady one its last iteration
            study.LastIterations = len(parser.iterations) if transient else int(parser.iterations[-1])
    since = getattr(study, "AverageFrom", 0.0) if transient and getattr(study, "TimeAverages", False) else None
    for gobj, r in zip(ST.goals(study), info.goals):
        its, vals = M.goal_series(case_dir, r)
        if not vals:
            continue
        if transient:      # the mean over the averaging window, or the value at the end time
            gobj.Value = float(M.time_mean(its, vals, since) if since is not None else vals[-1])
        else:
            gobj.Value = float(M.settled_value(vals))
        gobj.Unit = r["unit"]
        gobj.HasValue = True
        ref = r.get("ref", 0.0)
        # a transient run follows the flow: there is nothing to settle
        gobj.Converged = True if transient else M.is_converged(vals, study.GoalTolerance / 100.0, ref=ref)
        gobj.Fluctuation = round(100.0 * M.fluctuation(vals, ref=ref), 2)
    particle_fate(study, case_dir, log)
    return parser


def surface_names(study, case_dir) -> dict:
    """Patch name -> what the user calls that surface (a lid's label, "Face3 · Body")."""
    names = {}
    try:
        with open(os.path.join(case_dir, "gwtf_map.json"), encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return names
    doc = study.Document
    for obj_name, patch in m.get("lid_patch", {}).items():
        o = doc.getObject(obj_name)
        names[patch] = o.Label if o else patch
    for key, patch in m.get("face_patch", {}).items():
        o_name, _, face = key.partition(":")
        o = doc.getObject(o_name)
        names.setdefault(patch, f"{face} · {o.Label}" if o else patch)
    names.setdefault("walls", "the other walls")
    return names


def particle_fate(study, case_dir, log=None) -> dict:
    """Read where the particles went from the solver's log, keep it on the study
    (ParticleResults) and return it (empty without particles)."""
    from .foam import particles as PT

    log = log or P.solver_log(case_dir)
    if not log or not os.path.isfile(os.path.join(case_dir, "particles.json")):
        if hasattr(study, "ParticleResults"):
            study.ParticleResults = ""
        return {}
    with open(log, encoding="utf-8", errors="replace") as f:
        fate = PT.read_fate(case_dir, f.read()) or {}
    fate["names"] = surface_names(study, case_dir)
    if hasattr(study, "ParticleResults"):
        study.ParticleResults = json.dumps(fate)
    return fate


def goal_results(study) -> list[GoalResult]:
    return [GoalResult(g.Label, float(g.Value) if g.HasValue else None, g.Unit, bool(g.Converged),
                       float(g.Fluctuation)) for g in ST.goals(study)]


# -- running ----------------------------------------------------------------------------------
def run(study, mesh_only: bool = False, log=None, inst=None) -> RunResult:
    """Mesh and solve *study* (or only mesh it) and store the results in the document.
    *log(text)* hears each step. Never raises for a failed run: the result says why."""
    say = log or (lambda text: None)
    out = RunResult(study.Label, False)
    try:
        inst = inst or install()
        prepared, info = write_case(study, inst)
    except (B.StudyError, SolidFlowError, ValueError) as exc:
        out.message = str(exc)
        return out
    out.case_dir, out.warnings = study.CaseFolder, list(prepared.warnings)
    case_dir = study.CaseFolder

    def on_step(step):
        say(f"{study.Label}: {step.title}")

    r = P.run_headless(inst, case_dir, P.mesh_steps(case_dir), on_step=on_step)
    if not r["ok"] and r["failed_step"] == "Fitting mesh to geometry" and W.relax_mesh(case_dir):
        say(f"{study.Label}: meshing again without boundary layers and with looser quality limits")
        out.warnings.append("The mesh was made without boundary layers: the first attempt failed.")
        r = P.run_headless(inst, case_dir, P.mesh_steps(case_dir), on_step=on_step)
    cm = M.parse_check_mesh(os.path.join(case_dir, "logs", "log.checkMesh"))
    out.cells = study.LastCellCount = cm["cells"] or 0
    if not r["ok"]:
        out.message = f"{r['failed_step']} failed: see {os.path.join(case_dir, 'logs')}"
        return out
    if mesh_only:
        study.State = "Meshed"
        out.ok, out.message = True, f"Meshed: {out.cells:,} cells."
        return out
    processes = W.processes_of(case_dir) if inst.has_mpi() else 1
    r = P.run_headless(inst, case_dir, P.solve_steps(case_dir, processes), info.goals,
                       study.GoalTolerance / 100.0, on_step=on_step)
    if not r["ok"]:
        out.message = f"{r['failed_step']} failed: see {os.path.join(case_dir, 'logs')}"
        return out
    parser = apply_goals(study, case_dir, info)
    study.State = "Solved"
    ST.update_result_times(study)
    out.ok = True
    out.iterations = study.LastIterations
    out.stopped_by_goals = bool(r["stopped_by_goals"])
    out.goals = goal_results(study)
    if getattr(study, "ParticleResults", ""):
        out.particles = json.loads(study.ParticleResults)
    del parser
    out.message = (f"Solved on {out.cells:,} cells in {out.iterations} "
                   f"{'time steps' if info.transient else 'iterations'}.")
    return out


def run_document(doc, names=None, mesh_only=False, log=None) -> list[RunResult]:
    """Run every study of *doc* (or those labelled in *names*), one after another."""
    inst = install()
    chosen = [s for s in ST.studies(doc) if not names or s.Label in names or s.Name in names]
    if names and not chosen:
        raise SolidFlowError(f"No study called {', '.join(names)} in {doc.Label}.")
    return [run(s, mesh_only, log, inst) for s in chosen]


# -- command line ---------------------------------------------------------------------------------
USAGE = """Run the Solid Flow studies of FreeCAD documents without opening a window.

  freecadcmd tools/solidflow_run.py --pass FILE.FCStd [FILE.FCStd ...] [options]

OpenFOAM: the one set up in the workbench, or SOLIDFLOW_FOAM=/path/to/openfoam.

Options (plain words: FreeCAD's own parser takes anything starting with -- as its own):
  study=NAME      only this study (repeat for several); default: every study
  mesh-only       build the meshes, do not solve
  json=PATH       write the results (goals, cells, messages) as JSON
  no-save         leave the documents unchanged (results stay in the case folders)
Exit status: 0 when every study ran, 1 when one failed, 2 for a usage error."""


def main(argv=None) -> int:
    """The command line (see USAGE). Arguments come after FreeCAD's ``--pass``."""
    import FreeCAD

    args = list(sys.argv if argv is None else argv)
    if "--pass" in args:
        args = args[args.index("--pass") + 1:]
    files = [a for a in args if a.lower().endswith(".fcstd")]
    if not files or any(a in ("-h", "--help", "help") for a in args):
        print(USAGE)
        return 2
    opts = [a.lstrip("-") for a in args if a not in files]
    names = [o.split("=", 1)[1] for o in opts if o.startswith("study=")]
    json_path = next((o.split("=", 1)[1] for o in opts if o.startswith("json=")), None)
    mesh_only, save = "mesh-only" in opts, "no-save" not in opts
    unknown = [o for o in opts if o.split("=", 1)[0] not in ("study", "json", "mesh-only", "no-save")]
    if unknown:
        print(f"Unknown option {unknown[0]}.\n\n{USAGE}")
        return 2
    print(f"Solid Flow {__version__}")
    results, status = [], 0
    for path in files:
        doc = FreeCAD.openDocument(os.path.abspath(path))
        try:
            for r in run_document(doc, names or None, mesh_only, log=print):
                results.append(r)
                print(("OK    " if r.ok else "FAILED") + f" {r.study}: {r.message}")
                for g in r.goals:
                    shown = "—" if g.value is None else f"{g.value:.6g} {g.unit}"
                    print(f"         {g.name}: {shown}" + ("" if g.settled else "  (not settled)"))
                status = status or (0 if r.ok else 1)
            if save:
                doc.save()
        except SolidFlowError as exc:
            print(f"FAILED {path}: {exc}")
            status = 1
        finally:
            FreeCAD.closeDocument(doc.Name)
    if json_path:
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump({"version": __version__, "results": [r.to_dict() for r in results]}, f, indent=1)
    return status
