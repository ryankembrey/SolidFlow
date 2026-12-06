# SPDX-License-Identifier: LGPL-2.1-or-later
"""Trajectories that keep going after they touch a wall.

OpenFOAM's ``streamLine`` steps a trajectory in straight pieces through each cell. In
swirling flow (a cyclone, a stirred tank, flow round a bend) each piece cuts the corner a
little outward, so the trajectory creeps into the wall and OpenFOAM stops it there, long
before it reaches an outlet. This module restarts such trajectories from a cell centre a
cell or two away from the wall and joins the pieces, until each one leaves through an
opening, comes back on itself too often, or reaches the length limit.
"""

from __future__ import annotations

import os
import re

import numpy as np

from . import vtk_legacy as VTK

ROUNDS = 20              # restarts per trajectory at most
MAX_POINTS = 60000       # samples per trajectory at most (a closed eddy goes round for ever)
NEIGHBOURS = 24          # cell centres looked at round a wall hit


def _list_after(data: bytes, start: int, binary: bool):
    """The vectors of the ``N ( ... )`` list (or ``uniform (x y z)``) after *start*: the
    array and where it ends. *binary* lists hold N × 3 little-endian doubles."""
    m = re.compile(rb"\s*(uniform\s*\(([^)]*)\)|nonuniform\s+List<vector>\s*(\d+)\s*\()").match(data, start)
    if m is None:
        return np.zeros((0, 3)), start
    if m.group(2) is not None:
        return np.asarray(m.group(2).split(), dtype=float).reshape(-1, 3), m.end()
    n = int(m.group(3))
    if binary:
        arr = np.frombuffer(data, dtype="<f8", count=3 * n, offset=m.end()).reshape(-1, 3)
        return arr.copy(), m.end() + 24 * n
    end = data.index(b"\n)", m.end())
    nums = re.findall(rb"[-+]?[0-9.]+(?:[eE][-+]?[0-9]+)?", data[m.end():end])
    return np.asarray(nums, dtype=float).reshape(-1, 3)[:n], end


def read_centres(path: str):
    """Cell centres and, per patch, its face centres, from a ``C`` field file (ASCII or
    binary, as the case writes)."""
    data = open(path, "rb").read()
    binary = re.search(rb"format\s+binary", data[:2000]) is not None
    i = data.index(b"internalField") + len(b"internalField")
    cells, pos = _list_after(data, i, binary)
    patches = {}
    bf = data.index(b"boundaryField", pos)
    pos = bf
    pat = re.compile(rb"\n    (\w+)\s*\n    \{")
    while True:
        m = pat.search(data, pos)
        if m is None:
            break
        name = m.group(1).decode()
        v = re.compile(rb"\n\s*value|\n    \}").search(data, m.end())
        if v is None:
            break
        if v.group(0).strip() == b"}":
            pos = v.end()
            continue
        arr, pos = _list_after(data, v.end(), binary)
        if len(arr):
            patches[name] = arr
        pos = data.index(b"\n    }", pos) + 6
    return cells, patches


def wall_patches(case_dir: str) -> set:
    path = os.path.join(case_dir, "constant", "polyMesh", "boundary")
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return set()
    return {m.group(1) for m in re.finditer(r"\n\s*(\w+)\s*\{[^}]*?type\s+wall\s*;", text)}


def _nearest(points: np.ndarray, targets: np.ndarray, k: int = 1, chunk: int = 32):
    """Indices (and squared distances) of the *k* nearest *targets* to each point."""
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    k = min(k, len(targets))
    t2 = (targets ** 2).sum(axis=1)
    idx = np.zeros((len(points), k), dtype=np.int64)
    d2 = np.zeros((len(points), k))
    for s in range(0, len(points), chunk):
        p = points[s:s + chunk]
        dist = t2[None, :] - 2.0 * (p @ targets.T) + (p ** 2).sum(axis=1)[:, None]
        part = np.argpartition(dist, k - 1, axis=1)[:, :k] if k < len(targets) else \
            np.tile(np.arange(len(targets)), (len(p), 1))
        idx[s:s + chunk] = part
        d2[s:s + chunk] = np.maximum(np.take_along_axis(dist, part, axis=1), 0.0)
    return idx, d2


class Boundary:
    """What a trajectory end touches: a wall (restart it) or an opening (it is done)."""

    def __init__(self, cells, patches, walls):
        self.cells = cells
        names = sorted(patches)
        self.faces = np.concatenate([patches[n] for n in names]) if names else np.zeros((0, 3))
        self.is_wall = np.concatenate([np.full(len(patches[n]), n in walls) for n in names]) \
            if names else np.zeros(0, bool)
        self.wall_faces = self.faces[self.is_wall]

    def at_wall(self, ends: np.ndarray) -> np.ndarray:
        if not len(self.faces):
            return np.zeros(len(ends), bool)
        i, _ = _nearest(ends, self.faces)
        return self.is_wall[i[:, 0]]

    def restart_points(self, ends: np.ndarray) -> np.ndarray:
        """For each end on a wall, the cell centre near it that lies furthest from any wall."""
        k = min(NEIGHBOURS, len(self.cells))
        near, away = _nearest(ends, self.cells, k)
        cand = self.cells[near.reshape(-1)]
        if len(self.wall_faces):
            _i, d2 = _nearest(cand, self.wall_faces)
            depth = np.sqrt(d2[:, 0]).reshape(len(ends), k)
        else:
            depth = np.zeros((len(ends), k))
        # nearly as deep as the deepest, and of those the nearest: a short hop inward
        deep = depth >= 0.8 * depth.max(axis=1, keepdims=True)
        best = np.argmin(np.where(deep, away, np.inf), axis=1)
        return self.cells[near[np.arange(len(ends)), best]]


def continue_tracks(pd: VTK.PolyData, trace, boundary: Boundary, inside=None) -> VTK.PolyData:
    """Join on fresh trajectories where *pd*'s trajectories stopped at a wall.

    *trace(points)* runs OpenFOAM's tracker from the points (metres) and returns PolyData;
    *inside(points)* (optional) says which points still lie in the region being drawn."""
    tracks = [[(pd, np.asarray(line))] for line in pd.lines if len(line) > 1]
    size = [len(t[0][1]) for t in tracks]
    open_ = list(range(len(tracks)))
    for _round in range(ROUNDS):
        if not open_:
            break
        ends = np.array([t[-1][0].points[t[-1][1][-1]] for t in (tracks[i] for i in open_)])
        keep = boundary.at_wall(ends) & np.array([size[i] < MAX_POINTS for i in open_])
        if inside is not None:
            keep &= inside(ends)
        open_ = [i for i, k in zip(open_, keep) if k]
        if not open_:
            break
        seeds = boundary.restart_points(ends[keep])
        try:
            fresh = trace(seeds)
        except Exception:  # noqa: BLE001 - keep what we have
            break
        starts = [(fresh, np.asarray(line)) for line in fresh.lines if len(line) > 1]
        if not starts:
            break
        firsts = np.array([f.points[line[0]] for f, line in starts])
        owner, _ = _nearest(firsts, seeds)
        joined = []
        for (f, line), o in zip(starts, owner[:, 0]):
            i = open_[o]
            if i in joined:
                continue
            tracks[i].append((f, line))
            size[i] += len(line)
            joined.append(i)
        open_ = joined
    return _assemble(pd, tracks)


def _assemble(pd: VTK.PolyData, tracks) -> VTK.PolyData:
    names = list(pd.point_data)
    pts, data, lines, n = [], {k: [] for k in names}, [], 0
    for track in tracks:
        start = n
        for src, line in track:
            pts.append(src.points[line])
            for k in names:
                v = src.point_data.get(k)
                if v is None:
                    v = np.zeros((len(src.points), 3)) if np.ndim(pd.point_data[k]) == 2 \
                        else np.full(len(src.points), np.nan)
                data[k].append(np.asarray(v)[line])
            n += len(line)
        lines.append(np.arange(start, n))
    if not pts:
        return pd
    out = VTK.PolyData(np.concatenate(pts), lines=lines)
    out.point_data = {k: np.concatenate(v) for k, v in data.items()}
    return out
