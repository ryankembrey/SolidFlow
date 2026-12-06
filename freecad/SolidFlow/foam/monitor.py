# SPDX-License-Identifier: LGPL-2.1-or-later
"""Read a running (or finished) simpleFoam case: residuals, goals and convergence.

Nothing here depends on Qt, so the same code drives the run monitor in the GUI
and the headless test runner.
"""

from __future__ import annotations

import math
import os
import re

_TIME = re.compile(r"^Time = (\S+)")
_RESID = re.compile(r"Solving for (\w+), Initial residual = ([0-9.eE+-]+)")
_REGION = re.compile(r"^Solving for (fluid|solid) region")
_ERRORS = ("FOAM FATAL ERROR", "FOAM FATAL IO ERROR", "Floating point exception", "Segmentation fault",
           "mpirun has exited", "MPI_ABORT")


def time_key(t: float):
    """A solver time as a series key: an iteration number in a steady run (an int), seconds in
    a transient one."""
    r = round(t)
    return int(r) if abs(t - r) < 1e-9 else round(t, 10)


def _case_entry(case_dir: str, key: str, default=None):
    import json

    try:
        with open(os.path.join(case_dir, "gwtf.json"), encoding="utf-8") as f:
            return json.load(f).get(key, default)
    except (OSError, ValueError):
        return default


def is_transient(case_dir: str) -> bool:
    """The case marches in time (its gwtf.json says so)."""
    return bool(_case_entry(case_dir, "transient", False))


def end_time(case_dir: str) -> float:
    """A transient case's end time in seconds (0 for a steady case)."""
    return float(_case_entry(case_dir, "end_time", 0.0) or 0.0) if is_transient(case_dir) else 0.0


def time_mean(times: list, values: list[float], since: float) -> float:
    """The time-weighted mean of a transient goal from *since* on (trapezoids; time steps vary)."""
    pts = [(t, v) for t, v in zip(times, values) if t >= since]
    if len(pts) < 2:
        return values[-1]
    area = sum((t1 - t0) * (v0 + v1) / 2 for (t0, v0), (t1, v1) in zip(pts, pts[1:]))
    return area / ((pts[-1][0] - pts[0][0]) or 1.0)


class LogParser:
    """Incrementally parse a solver log."""

    def __init__(self, path: str):
        self.path = path
        self._pos = 0
        self._partial = ""
        self.iterations: list = []         # iteration numbers, or times in seconds when transient
        self.residuals: dict[str, list[float]] = {}
        self._seen_in_step: set = set()
        self.converged = False
        self.finished = False
        self.error = ""
        self.error_lines: list[str] = []

    def update(self) -> bool:
        """Read new lines. Returns True if anything new arrived."""
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self._pos)
                chunk = f.read()
                self._pos = f.tell()
        except FileNotFoundError:
            return False
        if not chunk:
            return False
        text = self._partial + chunk
        lines = text.split("\n")
        self._partial = lines.pop()
        for line in lines:
            self._line(line)
        return True

    def _line(self, line: str):
        line = line.rstrip("\r")              # Windows programs end lines with CR LF
        m = _TIME.match(line)
        if m:
            try:
                it = time_key(float(m.group(1)))
            except ValueError:
                return
            self.iterations.append(it)
            self._seen_in_step = set()
            self._solid = False
            for vals in self.residuals.values():
                while len(vals) < len(self.iterations) - 1:
                    vals.append(vals[-1] if vals else math.nan)
            return
        m = _REGION.match(line)
        if m:
            self._solid = m.group(1) == "solid"
            return
        m = _RESID.search(line)
        if m and self.iterations:
            name = m.group(1)
            if getattr(self, "_solid", False):
                name = f"{name}_solid"         # solids' energy, apart from the fluid's
            if name in self._seen_in_step:   # p is solved several times per iteration
                return
            self._seen_in_step.add(name)
            vals = self.residuals.setdefault(name, [])
            while len(vals) < len(self.iterations) - 1:
                vals.append(math.nan)
            vals.append(float(m.group(2)))
            return
        if "solution converged in" in line:
            self.converged = True
        elif line.strip() == "End":
            self.finished = True
        elif any(e in line for e in _ERRORS):
            self.error = self.error or line.strip()
        if self.error and len(self.error_lines) < 30:
            self.error_lines.append(line)


def _read_columns(path: str):
    """Rows of a function-object .dat file as (time, [values...]) with vectors flattened."""
    rows = []
    header = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("#"):
                    parts = line[1:].split()
                    if parts and parts[0] == "Time":
                        header = parts
                    continue
                line = line.replace("(", " ").replace(")", " ")
                vals = line.split()
                if not vals:
                    continue
                try:
                    rows.append((float(vals[0]), [float(v) for v in vals[1:]]))
                except ValueError:
                    continue
    except FileNotFoundError:
        pass
    return header, rows


def _time_dirs(base: str) -> list[str]:
    try:
        dirs = [d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))]
    except FileNotFoundError:
        return []

    def key(d):
        try:
            return float(d)
        except ValueError:
            return math.inf

    return [os.path.join(base, d) for d in sorted(dirs, key=key)]


def _part_series(case_dir: str, part: dict) -> dict[int, float]:
    """iteration -> value for one part of a goal (unscaled, single component)."""
    out = {}
    # a multi-region case writes each region's function objects under postProcessing/<region>
    base = os.path.join(case_dir, "postProcessing", part.get("region") or "", part["fo"])
    for tdir in _time_dirs(base):
        path = os.path.join(tdir, part["file"])
        header, rows = _read_columns(path)
        comp = part.get("component")
        for t, vals in rows:
            if not vals:
                continue
            if part["file"] == "wallHeatFlux.dat":
                continue                     # read below: rows are per patch
            if part["file"] in ("force.dat", "moment.dat"):
                fx, fy, fz = vals[0:3]
                if isinstance(comp, (list, tuple)):          # along a direction (drag, lift)
                    v = fx * comp[0] + fy * comp[1] + fz * comp[2]
                elif comp == "mag":
                    v = math.sqrt(fx * fx + fy * fy + fz * fz)
                else:
                    v = vals[comp] if comp is not None else fx
            elif len(vals) >= 3 and comp is not None:
                v = math.sqrt(vals[0] ** 2 + vals[1] ** 2 + vals[2] ** 2) if comp == "mag" else vals[comp]
            elif len(vals) >= 3:
                v = math.sqrt(vals[0] ** 2 + vals[1] ** 2 + vals[2] ** 2)
            else:
                v = vals[0]
            out[time_key(t)] = v
        if part["file"] == "wallHeatFlux.dat":
            out.update(_heat_flux_rows(path, part["patch"]))
    return out


def _heat_flux_rows(path: str, patch: str) -> dict[int, float]:
    """wallHeatFlux.dat: ``time patch min max integral`` per patch per iteration (W)."""
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                vals = line.split()
                if len(vals) >= 5 and not line.startswith("#") and vals[1] == patch:
                    try:
                        out[time_key(float(vals[0]))] = float(vals[-1])
                    except ValueError:
                        continue
    except FileNotFoundError:
        pass
    return out


def goal_series(case_dir: str, reader: dict) -> tuple[list[int], list[float]]:
    """(iterations, values) of a goal in user units."""
    parts = [_part_series(case_dir, p) for p in reader["parts"]]
    if not parts or any(not p for p in parts):
        return [], []
    common = sorted(set.intersection(*(set(p) for p in parts)))
    values = []
    for it in common:
        terms = [p[it] * part["scale"] for p, part in zip(parts, reader["parts"])]
        v = (max(terms) if reader.get("combine") == "max" else sum(terms)) + reader.get("offset", 0.0)
        values.append(abs(v) if reader.get("abs") else v)
    return common, values


def _window(n: int, window: int = 0) -> int:
    return window or max(80, n // 5)


def _scale(values: list[float], tail: list[float], ref: float = 0.0) -> float:
    """What the tolerance is relative to: the goal's magnitude, or *ref* when given (a
    temperature is judged against the temperature difference that drives the case, not
    against how far it is from 0 °C)."""
    if ref and ref > 0:
        return max(ref, (max(values) - min(values)) * 0.05)
    return max(abs(sum(tail) / len(tail)), (max(values) - min(values)) * 0.05, 1e-30)


def is_converged(values: list[float], tolerance: float, window: int = 0, min_iterations: int = 150,
                 ref: float = 0.0) -> bool:
    """A goal has settled when its running average has stopped moving.

    Steady solvers rarely land on a single number in junctions, bends and wakes: the goal
    keeps wobbling around a fixed level. So instead of demanding the wobble vanish, the
    average of the first and second halves of the last *window* iterations must agree to
    within half the tolerance, and the wobble itself must stay within four times the
    tolerance. The tolerance is relative to the goal's magnitude, or to 5 % of its range
    over the run for goals that sit near zero.

    Some flows never steady (a jet into a plenum, vortex shedding): the goal swings by
    several percent for ever. Once the run is long enough (600 iterations) such a goal
    counts as settled when the averages over the last third of the run agree to within
    twice the tolerance; ``fluctuation`` then tells the user how much it swings.
    """
    n = len(values)
    if n < min_iterations:
        return False
    window = _window(n, window)
    tail = values[-window:]
    if len(tail) < window:
        return False
    scale = _scale(values, tail, ref)
    drift = _drift(tail)
    spread = max(tail) - min(tail)
    if drift <= 0.5 * tolerance * scale and spread <= 4.0 * tolerance * scale:
        return True
    if n >= 600:
        long_tail = values[-max(300, n // 3):]
        return _drift(long_tail) <= 2.0 * tolerance * _scale(values, long_tail, ref)
    return False


def _drift(tail: list[float]) -> float:
    half = len(tail) // 2
    first, second = tail[:half], tail[half:]
    return abs(sum(second) / len(second) - sum(first) / len(first))


def fluctuation(values: list[float], window: int = 0, ref: float = 0.0) -> float:
    """Half the goal's swing over the window, relative to its magnitude (0.05 = ±5 %)."""
    if len(values) < 2:
        return 0.0
    tail = values[-_window(len(values), window):]
    return 0.5 * (max(tail) - min(tail)) / _scale(values, tail, ref)


def settled_value(values: list[float], window: int = 0) -> float:
    """The goal's value: the average over the convergence window (the last value early on)."""
    n = len(values)
    if n < 100:
        return values[-1]
    w = _window(n, window)
    if n >= 600 and not window:
        # A long run that keeps swinging is averaged over more of it; one still creeping
        # towards its answer (conduction in solids) is not, or the average would lag.
        short, long = values[-w:], values[-max(w, n // 3):]
        if abs(sum(short) / len(short) - sum(long) / len(long)) < 0.5 * (max(short) - min(short)):
            w = len(long)
    tail = values[-w:]
    return sum(tail) / len(tail)


def settled_band(values: list[float], tolerance: float, window: int = 0, ref: float = 0.0) -> tuple[float, float]:
    """The band the running average has to stay in, for drawing on the goal chart."""
    tail = values[-_window(len(values), window):]
    mid = sum(tail) / len(tail)
    half = 0.5 * tolerance * _scale(values, tail, ref)
    return mid - half, mid + half


def request_stop(case_dir: str) -> None:
    """Ask a running solver to write its results and stop at the next iteration."""
    path = os.path.join(case_dir, "system", "controlDict")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"^stopAt\s+\w+;", "stopAt          writeNow;", text, flags=re.M)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def reset_stop(case_dir: str, end_time: float | None = None) -> None:
    """Let the solver run to *end_time* (an iteration, or seconds when transient). A steady
    case writes only at the end; a transient one keeps its own save interval."""
    path = os.path.join(case_dir, "system", "controlDict")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"^stopAt\s+\w+;", "stopAt          endTime;", text, flags=re.M)
    if end_time is not None:
        if is_transient(case_dir):
            text = re.sub(r"^endTime\s+\S+;", f"endTime         {end_time:.10g};", text, flags=re.M)
        else:
            text = re.sub(r"^endTime\s+\S+;", f"endTime         {int(end_time)};", text, flags=re.M)
            text = re.sub(r"^writeInterval\s+\S+;", f"writeInterval   {int(end_time)};", text, flags=re.M)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def parse_check_mesh(path: str) -> dict:
    """Summarise a checkMesh log in plain numbers."""
    out = {"cells": 0, "failed": 0, "max_non_ortho": 0.0, "max_skewness": 0.0, "ok": False, "messages": []}
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except FileNotFoundError:
        return out
    # checkMesh -allRegions reports each region in turn: add them up, keep the worst
    out["cells"] = sum(int(c) for c in re.findall(r"^\s*cells:\s+(\d+)", text, re.M))
    vals = [float(v) for v in re.findall(r"Mesh non-orthogonality Max: ([0-9.eE+-]+)", text)]
    if vals:
        out["max_non_ortho"] = max(vals)
    vals = [float(v) for v in re.findall(r"Max skewness = ([0-9.eE+-]+)", text)]
    if vals:
        out["max_skewness"] = max(vals)
    out["failed"] = sum(int(v) for v in re.findall(r"Failed (\d+) mesh checks", text))
    out["ok"] = "Mesh OK" in text and out["failed"] == 0
    for line in text.splitlines():
        if line.strip().startswith("***"):
            out["messages"].append(line.strip().lstrip("*").strip())
    return out
