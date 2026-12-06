# SPDX-License-Identifier: LGPL-2.1-or-later
"""Coin3D scene nodes for flow results: coloured surfaces, contour lines, vectors, streamlines.

Geometry arrives in metres from OpenFOAM and is drawn in FreeCAD millimetres.
"""

from __future__ import annotations

import numpy as np
from pivy import coin

from . import fields as F

MM = 1000.0


def _coords(points_m: np.ndarray) -> coin.SoCoordinate3:
    c = coin.SoCoordinate3()
    pts = (points_m * MM).astype(float)
    c.point.setValues(0, len(pts), pts.tolist())
    return c


def surface(points_m, triangles, vals, vmin, vmax, cmap="Rainbow", lit=False, bands=0,
            transparency=0.0) -> coin.SoSeparator:
    """A smooth-shaded coloured surface (per-vertex colours)."""
    sep = coin.SoSeparator()
    hints = coin.SoShapeHints()
    hints.vertexOrdering = coin.SoShapeHints.UNKNOWN_ORDERING
    hints.shapeType = coin.SoShapeHints.UNKNOWN_SHAPE_TYPE
    sep.addChild(hints)
    if not lit:
        lm = coin.SoLightModel()
        lm.model = coin.SoLightModel.BASE_COLOR
        sep.addChild(lm)
    off = coin.SoPolygonOffset()
    off.factor = 1.0
    off.units = 1.0
    sep.addChild(off)
    mat = coin.SoMaterial()
    cols = F.colors(vals, vmin, vmax, cmap, bands)
    mat.diffuseColor.setValues(0, len(cols), cols.tolist())
    if transparency > 0:
        mat.transparency.setValue(transparency)
    sep.addChild(mat)
    bind = coin.SoMaterialBinding()
    bind.value = coin.SoMaterialBinding.PER_VERTEX_INDEXED
    sep.addChild(bind)
    sep.addChild(_coords(points_m))
    faces = coin.SoIndexedFaceSet()
    idx = np.hstack([triangles, -np.ones((len(triangles), 1), dtype=np.int64)]).ravel().tolist()
    faces.coordIndex.setValues(0, len(idx), idx)
    faces.materialIndex.setValues(0, len(idx), idx)
    sep.addChild(faces)
    return sep


def contour_segments(points_m, triangles, vals, levels) -> np.ndarray:
    """Iso-line segments (k, 2, 3) through a triangulated scalar field (marching triangles)."""
    segs = []
    v = np.asarray(vals)
    tri_v = v[triangles]                 # (m, 3)
    tri_p = points_m[triangles]          # (m, 3, 3)
    for lev in levels:
        above = tri_v > lev
        n_above = above.sum(axis=1)
        mixed = (n_above == 1) | (n_above == 2)
        if not mixed.any():
            continue
        tv, tp, ab = tri_v[mixed], tri_p[mixed], above[mixed]
        pts = []
        for a, b in ((0, 1), (1, 2), (2, 0)):
            cross = ab[:, a] != ab[:, b]
            denom = tv[:, b] - tv[:, a]
            denom = np.where(np.abs(denom) < 1e-300, 1e-300, denom)
            t = ((lev - tv[:, a]) / denom)[:, None]
            p = tp[:, a] + t * (tp[:, b] - tp[:, a])
            pts.append((cross, p))
        # each mixed triangle has exactly two crossing edges
        first = np.where(pts[0][0][:, None], pts[0][1], np.where(pts[1][0][:, None], pts[1][1], pts[2][1]))
        second = np.where(pts[2][0][:, None], pts[2][1], np.where(pts[1][0][:, None], pts[1][1], pts[0][1]))
        segs.append(np.stack([first, second], axis=1))
    if not segs:
        return np.zeros((0, 2, 3))
    return np.concatenate(segs)


def segments(segs_m: np.ndarray, color=(0.1, 0.1, 0.1), width=1.0) -> coin.SoSeparator:
    sep = coin.SoSeparator()
    lm = coin.SoLightModel()
    lm.model = coin.SoLightModel.BASE_COLOR
    sep.addChild(lm)
    ds = coin.SoDrawStyle()
    ds.lineWidth = width
    sep.addChild(ds)
    mat = coin.SoMaterial()
    mat.diffuseColor = color
    sep.addChild(mat)
    pts = segs_m.reshape(-1, 3)
    sep.addChild(_coords(pts))
    ls = coin.SoLineSet()
    ls.numVertices.setValues(0, len(segs_m), [2] * len(segs_m))
    sep.addChild(ls)
    return sep


def even_subset(points_m: np.ndarray, normal: np.ndarray, count: int) -> np.ndarray:
    """Indices of about *count* points spread evenly over a plane."""
    n = normal / (np.linalg.norm(normal) or 1.0)
    a = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(n, a)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(n, e1)
    u, v = points_m @ e1, points_m @ e2
    span_u, span_v = np.ptp(u) or 1.0, np.ptp(v) or 1.0
    k = max(2, int(np.sqrt(count * span_u / span_v)))
    m = max(2, int(count / k))
    iu = np.minimum(((u - u.min()) / span_u * k).astype(int), k - 1)
    iv = np.minimum(((v - v.min()) / span_v * m).astype(int), m - 1)
    cell = iu * m + iv
    _, first = np.unique(cell, return_index=True)
    return first


def vectors(points_m, U, normal, vmin, vmax, cmap="Rainbow", count=500, color=None) -> coin.SoSeparator:
    """Arrows for the in-plane velocity, sized relative to the local spacing."""
    idx = even_subset(points_m, np.asarray(normal, float), count)
    p, u = points_m[idx], U[idx]
    n = np.asarray(normal, float)
    n = n / (np.linalg.norm(n) or 1.0)
    u_in = u - np.outer(u @ n, n)                  # project onto the plane
    mag = np.linalg.norm(u, axis=1)
    umax = mag.max() or 1.0
    span = np.sqrt(np.ptp(points_m[:, 0]) ** 2 + np.ptp(points_m[:, 1]) ** 2 + np.ptp(points_m[:, 2]) ** 2)
    spacing = span / np.sqrt(max(count, 1)) * 0.9
    L = (np.linalg.norm(u_in, axis=1) / umax * spacing)[:, None]
    d = u_in / np.maximum(np.linalg.norm(u_in, axis=1), 1e-30)[:, None]
    tip = p + d * L
    side = np.cross(n, d)
    head = 0.3 * L
    barb1 = tip - d * head + side * head * 0.45
    barb2 = tip - d * head - side * head * 0.45
    keep = (L[:, 0] > spacing * 0.02)
    segs = np.concatenate([np.stack([p, tip], 1)[keep], np.stack([tip, barb1], 1)[keep],
                           np.stack([tip, barb2], 1)[keep]])
    if color is not None:
        return segments(segs, color, 1.5)
    cols = F.colors(np.concatenate([mag[keep]] * 3), vmin, vmax, cmap)
    sep = coin.SoSeparator()
    lm = coin.SoLightModel()
    lm.model = coin.SoLightModel.BASE_COLOR
    sep.addChild(lm)
    ds = coin.SoDrawStyle()
    ds.lineWidth = 1.5
    sep.addChild(ds)
    mat = coin.SoMaterial()
    mat.diffuseColor.setValues(0, len(cols), cols.tolist())
    sep.addChild(mat)
    bind = coin.SoMaterialBinding()
    bind.value = coin.SoMaterialBinding.PER_PART
    sep.addChild(bind)
    sep.addChild(_coords(segs.reshape(-1, 3)))
    ls = coin.SoLineSet()
    ls.numVertices.setValues(0, len(segs), [2] * len(segs))
    sep.addChild(ls)
    return sep


def polylines(points_m, lines, vals, vmin, vmax, cmap="Rainbow", width=2.0, max_points=400) -> coin.SoSeparator:
    """Streamlines coloured along their length."""
    pts_all, cols_all, counts = [], [], []
    for line in lines:
        line = np.asarray(line)
        if len(line) < 2:
            continue
        step = max(1, len(line) // max_points)
        sel = line[::step]
        if sel[-1] != line[-1]:
            sel = np.append(sel, line[-1])
        pts_all.append(points_m[sel])
        cols_all.append(F.colors(vals[sel], vmin, vmax, cmap))
        counts.append(len(sel))
    sep = coin.SoSeparator()
    if not counts:
        return sep
    lm = coin.SoLightModel()
    lm.model = coin.SoLightModel.BASE_COLOR
    sep.addChild(lm)
    ds = coin.SoDrawStyle()
    ds.lineWidth = width
    sep.addChild(ds)
    cols = np.concatenate(cols_all)
    mat = coin.SoMaterial()
    mat.diffuseColor.setValues(0, len(cols), cols.tolist())
    sep.addChild(mat)
    bind = coin.SoMaterialBinding()
    bind.value = coin.SoMaterialBinding.PER_VERTEX
    sep.addChild(bind)
    sep.addChild(_coords(np.concatenate(pts_all)))
    ls = coin.SoLineSet()
    ls.numVertices.setValues(0, len(counts), counts)
    sep.addChild(ls)
    return sep


def plain_surface(points_m, triangles, color=(0.86, 0.88, 0.92)) -> coin.SoSeparator:
    """An unshaded single-colour surface (the background of a bare mesh cut)."""
    sep = coin.SoSeparator()
    hints = coin.SoShapeHints()
    hints.vertexOrdering = coin.SoShapeHints.UNKNOWN_ORDERING
    sep.addChild(hints)
    lm = coin.SoLightModel()
    lm.model = coin.SoLightModel.BASE_COLOR
    sep.addChild(lm)
    off = coin.SoPolygonOffset()
    off.factor = 1.0
    off.units = 1.0
    sep.addChild(off)
    mat = coin.SoMaterial()
    mat.diffuseColor.setValue(*color)
    sep.addChild(mat)
    sep.addChild(_coords(points_m))
    faces = coin.SoIndexedFaceSet()
    idx = np.hstack([triangles, -np.ones((len(triangles), 1), dtype=np.int64)]).ravel().tolist()
    faces.coordIndex.setValues(0, len(idx), idx)
    sep.addChild(faces)
    return sep


def polygon_edges(points_m, polygons, color=(0.2, 0.2, 0.2), width=1.0) -> coin.SoSeparator:
    """The outlines of polygons, each shared edge drawn once: on a cut plane, the mesh cells."""
    edges = set()
    for poly in polygons:
        n = len(poly)
        for k in range(n):
            a, b = int(poly[k]), int(poly[(k + 1) % n])
            edges.add((a, b) if a < b else (b, a))
    sep = coin.SoSeparator()
    if not edges:
        return sep
    lm = coin.SoLightModel()
    lm.model = coin.SoLightModel.BASE_COLOR
    sep.addChild(lm)
    ds = coin.SoDrawStyle()
    ds.lineWidth = width
    sep.addChild(ds)
    mat = coin.SoMaterial()
    mat.diffuseColor.setValue(*color)
    sep.addChild(mat)
    sep.addChild(_coords(points_m))
    lines = coin.SoIndexedLineSet()
    idx = np.array([(a, b, -1) for a, b in edges], dtype=np.int64).ravel().tolist()
    lines.coordIndex.setValues(0, len(idx), idx)
    sep.addChild(lines)
    return sep


def _text_color(color):
    """Labels in near-black: readable on the light 3D background and on most of a colour map."""
    return (0.08, 0.08, 0.1)


def markers(points_mm, labels, radius_mm, color=(0.91, 0.51, 0.23)) -> coin.SoSeparator:
    """Small spheres with a text label beside each (points in mm)."""
    sep = coin.SoSeparator()
    mat = coin.SoMaterial()
    mat.diffuseColor.setValue(*color)
    mat.emissiveColor.setValue(*(c * 0.35 for c in color))
    sep.addChild(mat)
    font = coin.SoFont()
    font.name = "sans"
    font.size = 14
    for (x, y, z), text in zip(points_mm, labels):
        s = coin.SoSeparator()
        t = coin.SoTranslation()
        t.translation.setValue(x, y, z)
        s.addChild(t)
        sph = coin.SoSphere()
        sph.radius = max(radius_mm, 1e-3)
        s.addChild(sph)
        if text:
            tl = coin.SoSeparator()
            off = coin.SoTranslation()
            off.translation.setValue(radius_mm * 1.6, radius_mm * 1.6, 0)
            tl.addChild(off)
            tm = coin.SoMaterial()
            tm.diffuseColor.setValue(*_text_color(color))
            tl.addChild(tm)
            tl.addChild(font)
            txt = coin.SoText2()
            txt.string = text
            tl.addChild(txt)
            s.addChild(tl)
        sep.addChild(s)
    return sep


def path(points_mm, color=(0.91, 0.51, 0.23), width=3.0) -> coin.SoSeparator:
    """A single-colour polyline (points in mm)."""
    sep = coin.SoSeparator()
    lm = coin.SoLightModel()
    lm.model = coin.SoLightModel.BASE_COLOR
    sep.addChild(lm)
    ds = coin.SoDrawStyle()
    ds.lineWidth = width
    sep.addChild(ds)
    mat = coin.SoMaterial()
    mat.diffuseColor.setValue(*color)
    sep.addChild(mat)
    c = coin.SoCoordinate3()
    c.point.setValues(0, len(points_mm), [list(p) for p in points_mm])
    sep.addChild(c)
    ls = coin.SoLineSet()
    ls.numVertices.setValue(len(points_mm))
    sep.addChild(ls)
    return sep
