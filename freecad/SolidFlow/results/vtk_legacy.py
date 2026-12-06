# SPDX-License-Identifier: LGPL-2.1-or-later
"""Read the ASCII legacy VTK polydata that OpenFOAM's sampling writes.

Only what OpenFOAM produces is supported: POINTS, POLYGONS, LINES and
POINT_DATA / CELL_DATA given as FIELD arrays (or SCALARS / VECTORS).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class PolyData:
    points: np.ndarray                                 # (n, 3) float, metres
    polygons: list = field(default_factory=list)       # list of index arrays
    lines: list = field(default_factory=list)          # list of index arrays
    point_data: dict = field(default_factory=dict)     # name -> (n,) or (n, 3)
    cell_data: dict = field(default_factory=dict)

    def triangles(self) -> np.ndarray:
        """Fan-triangulate polygons into an (m, 3) index array."""
        tris = []
        for poly in self.polygons:
            for k in range(1, len(poly) - 1):
                tris.append((poly[0], poly[k], poly[k + 1]))
        return np.asarray(tris, dtype=np.int64).reshape(-1, 3)


def _cells(tokens, pos, n_cells, n_total):
    flat = np.asarray(tokens[pos:pos + n_total], dtype=np.int64)
    cells, i = [], 0
    for _ in range(n_cells):
        k = int(flat[i])
        cells.append(flat[i + 1:i + 1 + k])
        i += k + 1
    return cells, pos + n_total


def read(path: str) -> PolyData:
    with open(path, encoding="ascii", errors="replace") as f:
        text = f.read()
    tokens = text.split()
    pd = PolyData(np.zeros((0, 3)))
    i, n = 0, len(tokens)
    target = None
    count = 0
    while i < n:
        t = tokens[i]
        if t == "POINTS":
            npts = int(tokens[i + 1])
            i += 3
            pd.points = np.asarray(tokens[i:i + 3 * npts], dtype=float).reshape(npts, 3)
            i += 3 * npts
        elif t in ("POLYGONS", "LINES", "TRIANGLE_STRIPS", "VERTICES"):
            ncells, ntotal = int(tokens[i + 1]), int(tokens[i + 2])
            i += 3
            if i < n and tokens[i] == "OFFSETS":       # VTK 5.1 style (not used by OpenFOAM's legacy writer)
                raise ValueError("VTK 5.1 cell arrays are not supported")
            cells, i = _cells(tokens, i, ncells, ntotal)
            if t == "POLYGONS":
                pd.polygons = cells
            elif t == "LINES":
                pd.lines = cells
        elif t == "POINT_DATA":
            target, count = pd.point_data, int(tokens[i + 1])
            i += 2
        elif t == "CELL_DATA":
            target, count = pd.cell_data, int(tokens[i + 1])
            i += 2
        elif t == "FIELD" and target is not None:
            narrays = int(tokens[i + 2])
            i += 3
            for _ in range(narrays):
                name, ncomp, ntuples = tokens[i], int(tokens[i + 1]), int(tokens[i + 2])
                i += 4
                arr = np.asarray(tokens[i:i + ncomp * ntuples], dtype=float)
                i += ncomp * ntuples
                target[name] = arr.reshape(ntuples, ncomp) if ncomp > 1 else arr
        elif t == "FIELD":
            # file-level field data (TimeValue): FIELD FieldData k, then arrays
            narrays = int(tokens[i + 2])
            i += 3
            for _ in range(narrays):
                ncomp, ntuples = int(tokens[i + 1]), int(tokens[i + 2])
                i += 4 + ncomp * ntuples
        elif t in ("SCALARS", "VECTORS") and target is not None:
            name = tokens[i + 1]
            ncomp = 3 if t == "VECTORS" else 1
            i += 3
            if t == "SCALARS" and i < n and tokens[i] == "LOOKUP_TABLE":
                i += 2
            arr = np.asarray(tokens[i:i + ncomp * count], dtype=float)
            i += ncomp * count
            target[name] = arr.reshape(count, ncomp) if ncomp > 1 else arr
        else:
            i += 1
    return pd


# --------------------------------------------------------------------------------------
# Merging (results that span several mesh regions)
# --------------------------------------------------------------------------------------

def merge(parts: list) -> PolyData:
    """One PolyData from several (a plot through fluid and solid regions). A field missing
    from a part is filled with NaN (scalars) or zero (vectors): a solid has no pressure or
    velocity."""
    parts = [p for p in parts if p is not None and len(p.points)]
    if not parts:
        return PolyData(np.zeros((0, 3)))
    if len(parts) == 1:
        return parts[0]
    names = {}
    for p in parts:
        for k, v in p.point_data.items():
            names.setdefault(k, 3 if np.ndim(v) == 2 else 1)
    out = PolyData(np.concatenate([p.points for p in parts]))
    offset = 0
    for p in parts:
        out.polygons += [c + offset for c in p.polygons]
        out.lines += [c + offset for c in p.lines]
        offset += len(p.points)
    for k, ncomp in names.items():
        arrays = []
        for p in parts:
            v = p.point_data.get(k)
            if v is None:
                v = np.zeros((len(p.points), 3)) if ncomp == 3 else np.full(len(p.points), np.nan)
            arrays.append(np.asarray(v, dtype=float))
        out.point_data[k] = np.concatenate(arrays)
    return out


def write(path: str, pd: PolyData) -> None:
    """ASCII legacy VTK polydata, as ``read`` reads it back (NaN written as nan)."""
    def cells(kind, cs):
        if not cs:
            return []
        total = sum(len(c) + 1 for c in cs)
        rows = [f"{kind} {len(cs)} {total}"]
        rows += [" ".join(str(int(x)) for x in [len(c), *c]) for c in cs]
        return rows

    lines = ["# vtk DataFile Version 2.0", "Solid Flow", "ASCII", "DATASET POLYDATA",
             f"POINTS {len(pd.points)} double"]
    lines += [f"{x:.9g} {y:.9g} {z:.9g}" for x, y, z in pd.points]
    lines += cells("POLYGONS", pd.polygons)
    lines += cells("LINES", pd.lines)
    if pd.point_data:
        lines.append(f"POINT_DATA {len(pd.points)}")
        lines.append(f"FIELD attributes {len(pd.point_data)}")
        for k, v in pd.point_data.items():
            v = np.asarray(v, dtype=float)
            ncomp = v.shape[1] if v.ndim == 2 else 1
            lines.append(f"{k} {ncomp} {len(v)} double")
            flat = v.reshape(-1)
            for s in range(0, len(flat), 9):
                lines.append(" ".join(f"{x:.9g}" for x in flat[s:s + 9]))
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
