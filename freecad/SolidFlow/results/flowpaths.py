# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flow trajectories drawn as SolidWorks draws them: lines, lines with arrows, pipes, arrows
or spheres, coloured by a quantity, and animated: markers that travel along each path at the
speed of the flow there.

A path is a streamline from OpenFOAM: points (metres) with the velocity at each. The time to
travel along it comes from that velocity, so markers bunch up where the flow is slow and
spread out where it is fast, as particles carried by the flow would.

Everything is built as a few Coin nodes from numpy arrays: one face set for all the pipes,
one for all the spheres, one for all the arrows. An animation frame only rewrites their
coordinates and colours.

The animation repeats: every marker is where the one behind it was a gap ago. So in the 3D
view one cycle is drawn once, frame by frame, and kept (``Animation.keep_frames``); after
that, playing only switches between finished frames that the graphics card already holds,
and runs as smoothly as the view can redraw. Export draws its frames afresh, at exact times.
"""

from __future__ import annotations

import math
import time

import numpy as np
from pivy import coin

from . import fields as F

MM = 1000.0
STYLES = ["Lines", "Lines with arrows", "Pipes", "Arrows", "Spheres"]
SIDES = 8                    # round a pipe or a cone with this many faces
TRAVEL_S = 8.0               # at speed 1, a typical path is crossed in this many seconds
MARKERS_PER_PATH = 6         # moving markers on a typical path at once
STATIC_MARKERS = 12          # markers along a typical path when it isn't moving
FPS = 60                     # frames kept per second of a cycle, as it plays in the view
MIN_FRAMES = 24              # fewer than this per cycle would judder: keep none instead
MAX_FRAMES = 360
CACHE_MB = 200.0             # at most this much memory for kept frames, per plot


class Path:
    """One trajectory: points (m), the quantity at each, the travel time to each (s)."""

    __slots__ = ("pts", "vals", "t", "T")

    def __init__(self, pts, vals, speeds):
        self.pts = pts
        self.vals = vals
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        v = 0.5 * (speeds[1:] + speeds[:-1])
        v = np.maximum(v, max(float(np.median(speeds)) * 1e-3, 1e-9))
        self.t = np.concatenate([[0.0], np.cumsum(seg / v)])
        self.T = float(self.t[-1])

    def at(self, times):
        """Points, values and unit directions at *times* along the path (clipped to it)."""
        tt = np.clip(times, 0.0, self.T)
        p = np.column_stack([np.interp(tt, self.t, self.pts[:, k]) for k in range(3)])
        val = np.interp(tt, self.t, self.vals)
        ahead = np.column_stack([np.interp(np.minimum(tt + 1e-3 * self.T + 1e-12, self.T), self.t,
                                           self.pts[:, k]) for k in range(3)])
        behind = np.column_stack([np.interp(np.maximum(tt - 1e-3 * self.T - 1e-12, 0.0), self.t,
                                            self.pts[:, k]) for k in range(3)])
        d = ahead - behind
        n = np.linalg.norm(d, axis=1, keepdims=True)
        d = np.where(n > 0, d / np.where(n > 0, n, 1), np.array([[0.0, 0.0, 1.0]]))
        return p, val, d


def paths_from(pd, vals) -> list:
    """The trajectories in a streamline result (points, lines, point data U)."""
    U = pd.point_data.get("U")
    speeds = np.linalg.norm(U, axis=1) if U is not None else np.ones(len(pd.points))
    out = []
    for line in pd.lines:
        line = np.asarray(line)
        if len(line) < 2:
            continue
        pts = np.asarray(pd.points[line], dtype=float)
        keep = np.concatenate([[True], np.linalg.norm(np.diff(pts, axis=0), axis=1) > 0])
        line = line[keep]
        if len(line) < 2:
            continue
        out.append(Path(pts[keep], np.asarray(vals[line], dtype=float), speeds[line]))
    return [p for p in out if p.T > 0]


def auto_size(paths) -> float:
    """A pipe radius (m) that reads at the scale of the model: 0.4 % of its size."""
    if not paths:
        return 1e-3
    pts = np.concatenate([p.pts for p in paths])
    diag = float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)))
    return max(diag * 0.004, 1e-6)


def typical_time(paths) -> float:
    return float(np.median([p.T for p in paths])) if paths else 1.0


# --------------------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------------------

def _frames(tangents):
    """Two unit vectors square to each tangent (rows), turning smoothly along a path."""
    n = len(tangents)
    a = np.zeros((n, 3))
    ref = np.array([0.0, 0.0, 1.0]) if abs(tangents[0][2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    a0 = np.cross(tangents[0], ref)
    a[0] = a0 / (np.linalg.norm(a0) or 1.0)
    for i in range(1, n):                 # parallel transport: no twist along the pipe
        v = a[i - 1] - tangents[i] * np.dot(a[i - 1], tangents[i])
        nv = np.linalg.norm(v)
        if nv < 1e-9:
            v = np.cross(tangents[i], ref)
            nv = np.linalg.norm(v) or 1.0
        a[i] = v / nv
    b = np.cross(tangents, a)
    return a, b


def _tangents(pts):
    d = np.zeros_like(pts)
    d[1:-1] = pts[2:] - pts[:-2]
    d[0] = pts[1] - pts[0]
    d[-1] = pts[-1] - pts[-2]
    n = np.linalg.norm(d, axis=1, keepdims=True)
    return d / np.where(n > 0, n, 1.0)


def tube(pts, radius):
    """Vertices (n*SIDES, 3) and triangles (k, 3) of a pipe along *pts*."""
    t = _tangents(pts)
    a, b = _frames(t)
    ang = np.linspace(0, 2 * math.pi, SIDES, endpoint=False)
    ring = np.cos(ang)[None, :, None] * a[:, None, :] + np.sin(ang)[None, :, None] * b[:, None, :]
    verts = (pts[:, None, :] + radius * ring).reshape(-1, 3)
    n = len(pts)
    j, k = np.meshgrid(np.arange(n - 1), np.arange(SIDES), indexing="ij")
    k1 = (k + 1) % SIDES
    v00, v01 = j * SIDES + k, j * SIDES + k1
    v10, v11 = (j + 1) * SIDES + k, (j + 1) * SIDES + k1
    tris = np.concatenate([np.stack([v00, v10, v11], -1).reshape(-1, 3),
                           np.stack([v00, v11, v01], -1).reshape(-1, 3)])
    return verts, tris


def _icosphere():
    """A unit sphere: 42 vertices, 80 triangles."""
    g = (1 + 5 ** 0.5) / 2
    v = [(-1, g, 0), (1, g, 0), (-1, -g, 0), (1, -g, 0), (0, -1, g), (0, 1, g), (0, -1, -g), (0, 1, -g),
         (g, 0, -1), (g, 0, 1), (-g, 0, -1), (-g, 0, 1)]
    f = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2),
         (10, 7, 6), (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11),
         (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    verts = [np.array(p, float) / np.linalg.norm(p) for p in v]
    cache = {}

    def mid(i, j):
        key = (min(i, j), max(i, j))
        if key not in cache:
            m = verts[i] + verts[j]
            verts.append(m / np.linalg.norm(m))
            cache[key] = len(verts) - 1
        return cache[key]

    faces = []
    for a, b, c in f:
        ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
        faces += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
    return np.array(verts), np.array(faces)


SPHERE = _icosphere()


def _cone():
    """An arrowhead along +Y from y=0 (base) to y=1 (tip), base radius 0.35."""
    ang = np.linspace(0, 2 * math.pi, SIDES, endpoint=False)
    ring = np.column_stack([0.35 * np.cos(ang), np.zeros(SIDES), 0.35 * np.sin(ang)])
    verts = np.vstack([ring, [[0, 1, 0], [0, 0, 0]]])
    tip, base = SIDES, SIDES + 1
    tris = []
    for k in range(SIDES):
        k1 = (k + 1) % SIDES
        tris += [(k, tip, k1), (k1, base, k)]
    return verts, np.array(tris)


CONE = _cone()


def _rotations(d):
    """Rotation matrices (n, 3, 3) taking +Y to each unit row of *d*."""
    y = np.array([0.0, 1.0, 0.0])
    v = np.cross(np.broadcast_to(y, d.shape), d)
    c = d @ y
    s = np.linalg.norm(v, axis=1)
    k = np.zeros((len(d), 3, 3))
    k[:, 0, 1], k[:, 0, 2] = -v[:, 2], v[:, 1]
    k[:, 1, 0], k[:, 1, 2] = v[:, 2], -v[:, 0]
    k[:, 2, 0], k[:, 2, 1] = -v[:, 1], v[:, 0]
    eye = np.broadcast_to(np.eye(3), k.shape)
    factor = np.where(s > 1e-9, (1 - c) / np.where(s > 1e-9, s * s, 1.0), 0.0)[:, None, None]
    r = eye + k + k @ k * factor
    flip = (s <= 1e-9) & (c < 0)                       # pointing down: turn half way round X
    r[flip] = np.diag([1.0, -1.0, -1.0])
    return r


def instances(template, centres, scales, dirs=None):
    """The template (verts, tris) placed at each centre, scaled, turned from +Y to dirs."""
    tv, tt = template
    m = len(centres)
    local = np.broadcast_to(tv, (m,) + tv.shape) * scales[:, None, None]
    if dirs is not None:
        local = np.einsum("nij,nvj->nvi", _rotations(dirs), local)
    verts = (local + centres[:, None, :]).reshape(-1, 3)
    tris = (tt[None, :, :] + (np.arange(m) * len(tv))[:, None, None]).reshape(-1, 3)
    return verts, tris


# --------------------------------------------------------------------------------------
# Coin nodes
# --------------------------------------------------------------------------------------

class Mesh:
    """One coloured face set whose coordinates and colours can be rewritten."""

    def __init__(self, lit=True):
        self.root = coin.SoSeparator()
        hints = coin.SoShapeHints()
        hints.vertexOrdering = coin.SoShapeHints.UNKNOWN_ORDERING
        hints.creaseAngle = 0.8
        self.root.addChild(hints)
        if not lit:
            lm = coin.SoLightModel()
            lm.model = coin.SoLightModel.BASE_COLOR
            self.root.addChild(lm)
        self.mat = coin.SoMaterial()
        self.root.addChild(self.mat)
        bind = coin.SoMaterialBinding()
        bind.value = coin.SoMaterialBinding.PER_VERTEX_INDEXED
        self.root.addChild(bind)
        self.coords = coin.SoCoordinate3()
        self.root.addChild(self.coords)
        self.faces = coin.SoIndexedFaceSet()
        self.root.addChild(self.faces)
        self.n_tris = -1

    def set(self, verts_m, tris, cols):
        pts = (verts_m * MM).tolist()
        self.coords.point.setNum(len(pts))
        self.coords.point.setValues(0, len(pts), pts)
        self.mat.diffuseColor.setNum(len(cols))
        self.mat.diffuseColor.setValues(0, len(cols), np.asarray(cols, float).tolist())
        if len(tris) != self.n_tris:
            idx = np.hstack([tris, -np.ones((len(tris), 1), dtype=np.int64)]).ravel().tolist()
            self.faces.coordIndex.setNum(len(idx))
            self.faces.coordIndex.setValues(0, len(idx), idx)
            # materialIndex is left at its default: the colours follow coordIndex
            self.n_tris = len(tris)


class Lines:
    """Coloured polylines whose points can be rewritten."""

    def __init__(self, width=2.0, faint=False):
        self.root = coin.SoSeparator()
        lm = coin.SoLightModel()
        lm.model = coin.SoLightModel.BASE_COLOR
        self.root.addChild(lm)
        ds = coin.SoDrawStyle()
        ds.lineWidth = width
        self.root.addChild(ds)
        if faint:
            tr = coin.SoTransparencyType()
            tr.value = coin.SoTransparencyType.SORTED_OBJECT_BLEND
            self.root.addChild(tr)
        self.mat = coin.SoMaterial()
        if faint:
            self.mat.transparency = 0.7
        self.root.addChild(self.mat)
        bind = coin.SoMaterialBinding()
        bind.value = coin.SoMaterialBinding.PER_VERTEX
        self.root.addChild(bind)
        self.coords = coin.SoCoordinate3()
        self.root.addChild(self.coords)
        self.lines = coin.SoLineSet()
        self.root.addChild(self.lines)

    def set(self, pieces, cols):
        """*pieces*: list of (k, 3) point arrays (m); *cols*: one colour per point, in order."""
        if not pieces:
            self.lines.numVertices.setNum(0)
            return
        pts = (np.concatenate(pieces) * MM).tolist()
        self.coords.point.setNum(len(pts))
        self.coords.point.setValues(0, len(pts), pts)
        self.mat.diffuseColor.setNum(len(cols))
        self.mat.diffuseColor.setValues(0, len(cols), np.asarray(cols, float).tolist())
        counts = [len(p) for p in pieces]
        self.lines.numVertices.setNum(len(counts))
        self.lines.numVertices.setValues(0, len(counts), counts)


def _colours(vals, vmin, vmax, cmap, bands=0):
    return np.asarray(F.colors(np.asarray(vals), vmin, vmax, cmap, bands), float)


def _thin(path, max_points=300):
    """The path's points, thinned to at most *max_points* (a pipe needs no more)."""
    step = max(1, len(path.pts) // max_points)
    idx = np.arange(0, len(path.pts), step)
    if idx[-1] != len(path.pts) - 1:
        idx = np.append(idx, len(path.pts) - 1)
    return path.pts[idx], path.vals[idx]


def static_node(paths, style, radius, vmin, vmax, cmap, width=2.0, bands=0, faint=False):
    """The trajectories drawn still, in *style*."""
    root = coin.SoSeparator()
    if not paths:
        return root
    if style in ("Lines", "Lines with arrows") or faint:
        lines = Lines(width if not faint else max(1.0, width * 0.6), faint=faint)
        pieces, cols = [], []
        for p in paths:
            pts, vals = _thin(p, 400)
            pieces.append(pts)
            cols.append(_colours(vals, vmin, vmax, cmap, bands))
        lines.set(pieces, np.concatenate(cols))
        root.addChild(lines.root)
        if faint:
            return root
    if style == "Pipes":
        verts, tris, cols, base = [], [], [], 0
        for p in paths:
            pts, vals = _thin(p)
            v, t = tube(pts, radius)
            verts.append(v)
            tris.append(t + base)
            cols.append(np.repeat(_colours(vals, vmin, vmax, cmap, bands), SIDES, axis=0))
            base += len(v)
        mesh = Mesh()
        mesh.set(np.concatenate(verts), np.concatenate(tris), np.concatenate(cols))
        root.addChild(mesh.root)
    elif style in ("Arrows", "Lines with arrows", "Spheres"):
        step = typical_time(paths) / STATIC_MARKERS
        centres, vals, dirs = [], [], []
        for p in paths:
            times = np.arange(0.5 * step, p.T, step)
            if not len(times):
                times = np.array([0.5 * p.T])
            c, v, d = p.at(times)
            centres.append(c)
            vals.append(v)
            dirs.append(d)
        root.addChild(_markers(style, np.concatenate(centres), np.concatenate(vals), np.concatenate(dirs),
                               radius, vmin, vmax, cmap, bands).root)
    return root


def _markers(style, centres, vals, dirs, radius, vmin, vmax, cmap, bands=0, mesh=None):
    """Spheres or arrowheads at *centres*, coloured by *vals*."""
    mesh = mesh or Mesh()
    cols = _colours(vals, vmin, vmax, cmap, bands)
    if style == "Spheres":
        tv = SPHERE[0]
        verts, tris = instances(SPHERE, centres, np.full(len(centres), radius * 2.2))
    else:
        tv = CONE[0]
        length = radius * 9.0
        # the arrowhead's middle sits on the path
        verts, tris = instances(CONE, centres - dirs * (0.5 * length), np.full(len(centres), length), dirs)
    mesh.set(verts, tris, np.repeat(cols, len(tv), axis=0))
    return mesh


class PathSet:
    """All the paths laid end to end on one time axis (each shifted past the one before),
    so points along many paths at once come from one interpolation instead of one per path:
    a frame of 500 trajectories in a few milliseconds."""

    def __init__(self, paths):
        self.T = np.array([p.T for p in paths], float)
        self.off = np.concatenate([[0.0], np.cumsum(self.T + 1.0)[:-1]]) if paths else np.zeros(0)
        self.t = np.concatenate([p.t + o for p, o in zip(paths, self.off)]) if paths else np.zeros(0)
        self.pts = np.concatenate([p.pts for p in paths]) if paths else np.zeros((0, 3))
        self.vals = np.concatenate([p.vals for p in paths]) if paths else np.zeros(0)

    def _xyz(self, tt):
        return np.column_stack([np.interp(tt, self.t, self.pts[:, k]) for k in range(3)])

    def at(self, which, times):
        """Points, values and unit directions at *times* along paths *which* (indices, one
        per time), each clipped to its path, as Path.at gives them."""
        T, off = self.T[which], self.off[which]
        tt = np.clip(times, 0.0, T)
        p = self._xyz(tt + off)
        val = np.interp(tt + off, self.t, self.vals)
        eps = 1e-3 * T + 1e-12
        d = self._xyz(np.minimum(tt + eps, T) + off) - self._xyz(np.maximum(tt - eps, 0.0) + off)
        n = np.linalg.norm(d, axis=1, keepdims=True)
        d = np.where(n > 0, d / np.where(n > 0, n, 1), np.array([[0.0, 0.0, 1.0]]))
        return p, val, d


def _packed(cols) -> np.ndarray:
    """Colours (n, 3) in 0..1 as packed RGBA integers, 4 bytes each instead of 12."""
    c = np.clip(np.asarray(cols, float) * 255.0 + 0.5, 0, 255).astype(np.uint32)
    return (c[:, 0] << 24) | (c[:, 1] << 16) | (c[:, 2] << 8) | 255


class SphereShape:
    """What every frame of moving spheres has in common, made once and shared: the faces
    (one icosphere per marker), the normals (a sphere's normal at a vertex is the unit
    vertex itself, whatever its centre and size) and the bindings. A frame then holds only
    its vertices and a colour per vertex: 16 bytes a vertex, a fifth of a full mesh."""

    def __init__(self, markers: int):
        tv, tt = SPHERE
        self.root = coin.SoGroup()
        hints = coin.SoShapeHints()
        hints.vertexOrdering = coin.SoShapeHints.UNKNOWN_ORDERING
        self.root.addChild(hints)
        normals = coin.SoNormal()
        normals.vector.setValues(0, markers * len(tv), np.tile(tv, (markers, 1)).tolist())
        self.root.addChild(normals)
        nb = coin.SoNormalBinding()
        nb.value = coin.SoNormalBinding.PER_VERTEX_INDEXED
        self.root.addChild(nb)
        mb = coin.SoMaterialBinding()
        mb.value = coin.SoMaterialBinding.PER_VERTEX_INDEXED
        self.root.addChild(mb)
        faces = coin.SoIndexedFaceSet()
        tris = (tt[None, :, :] + (np.arange(markers) * len(tv))[:, None, None]).reshape(-1, 3)
        idx = np.hstack([tris, -np.ones((len(tris), 1), dtype=np.int64)]).ravel().tolist()
        faces.coordIndex.setValues(0, len(idx), idx)     # normals and colours follow it
        self.root.addChild(faces)


class SphereFrame:
    """One frame of moving spheres: its vertices and colours, then the shared shape."""

    def __init__(self, shape: SphereShape):
        self.root = coin.SoSeparator()
        self.coords = coin.SoCoordinate3()
        self.colour = coin.SoPackedColor()
        self.root.addChild(self.coords)
        self.root.addChild(self.colour)
        self.root.addChild(shape.root)

    def set_spheres(self, centres, sizes, cols):
        tv = SPHERE[0]
        verts = (tv[None, :, :] * sizes[:, None, None] + centres[:, None, :]).reshape(-1, 3) * MM
        self.coords.point.setNum(len(verts))
        self.coords.point.setValues(0, len(verts), verts)           # numpy straight in: no lists
        packed = _packed(np.repeat(cols, len(tv), axis=0))
        self.colour.orderedRGBA.setNum(len(packed))
        self.colour.orderedRGBA.setValues(0, len(packed), packed)


class Animation:
    """Markers carried along the paths by the flow. frame(seconds) moves them to where
    they are that many seconds (of real time) after the start.

    By default each frame is drawn when it is asked for (Export Animation wants exact times).
    After keep_frames(n), a cycle is cut into n frames, each drawn once and kept in a switch;
    frame() then shows the nearest kept frame, drawing it first if it is not there yet."""

    def __init__(self, paths, style, radius, vmin, vmax, cmap, speed=1.0, bands=0):
        self.paths = paths
        self.style = style
        self.radius = radius
        self.range = (vmin, vmax, cmap, bands)
        typical = typical_time(paths)
        self.rate = typical / TRAVEL_S * max(speed, 1e-3)      # flow seconds per real second
        self.gap = typical / MARKERS_PER_PATH                 # flow seconds between markers
        # a fixed number of marker slots on each path, so the meshes keep their shape
        self.slots = [max(1, int(math.ceil(p.T / self.gap)) + 1) for p in paths]
        self.spheres = SphereShape(sum(self.slots)) if style == "Spheres" else None
        self.flat = PathSet(paths)
        self.which = np.repeat(np.arange(len(paths)), self.slots)          # each slot's path
        self.step = np.concatenate([np.arange(n) for n in self.slots]) if paths else np.zeros(0)
        self.root = coin.SoSeparator()
        self.live = self._new_target()
        self.root.addChild(self.live.root)
        # kept frames
        self.frames = 0                     # per cycle; 0: draw every frame afresh
        self.kept: dict[int, int] = {}      # frame index -> child of the switch
        self.switch = None
        self.shown = -1

    # -- what a frame is drawn into -------------------------------------------------------
    @property
    def dash(self):
        return self.live if self.style in ("Lines", "Pipes") else None

    @property
    def mesh(self):
        return self.live if self.style not in ("Lines", "Pipes") else None

    def _new_target(self):
        if self.spheres is not None:
            return SphereFrame(self.spheres)
        return Lines(3.0) if self.style == "Lines" else Mesh()

    @property
    def cycle(self) -> float:
        """Real seconds (at speed 1) before the picture repeats."""
        return self.gap / self.rate

    # -- keeping frames ------------------------------------------------------------------
    def frame_bytes(self) -> int:
        """About how much memory one kept frame takes (coordinates, colours, normals, faces)."""
        markers = sum(self.slots)
        if self.style == "Lines":
            verts, idx = markers * 6, 0
        elif self.style == "Pipes":
            verts, idx = markers * 6 * SIDES, markers * 5 * SIDES * 2 * 4
        elif self.style == "Spheres":          # vertices and packed colours; the rest is shared
            return markers * len(SPHERE[0]) * 16 + 2048
        else:
            tv, tt = CONE
            verts, idx = markers * len(tv), markers * len(tt) * 4
        return verts * 36 + idx * 4 + 2048

    def frames_for(self, speed_factor=1.0, fps=FPS) -> int:
        """Frames to keep for a cycle played at *speed_factor*: one per screen frame, within
        the memory allowed (0 when even a few would not fit)."""
        want = int(math.ceil(self.cycle / max(speed_factor, 1e-3) * fps))
        want = max(MIN_FRAMES, min(MAX_FRAMES, want))
        fits = int(CACHE_MB * 1e6 // max(self.frame_bytes(), 1))
        n = min(want, fits)
        return n if n >= MIN_FRAMES else 0

    def keep_frames(self, n: int) -> None:
        """Cut a cycle into *n* kept frames (0: draw every frame afresh). Frames already kept
        for the same n stay."""
        n = max(0, int(n))
        if n == self.frames:
            return
        self.root.removeAllChildren()
        self.kept, self.shown, self.frames = {}, -1, n
        if n == 0:
            self.switch = None
            self.root.addChild(self.live.root)
            return
        self.switch = coin.SoSwitch()
        self.switch.whichChild = coin.SO_SWITCH_NONE
        self.root.addChild(self.switch)

    @property
    def full(self) -> bool:
        """Every frame of the cycle is kept."""
        return self.frames > 0 and len(self.kept) >= self.frames

    def _index(self, seconds) -> int:
        phase = (seconds * self.rate) % self.gap
        return int(phase / self.gap * self.frames + 0.5) % self.frames

    def _keep(self, i: int) -> int:
        target = self._new_target()
        self._draw(i * self.gap / self.frames, target)
        target.root.renderCaching = coin.SoSeparator.ON     # into the graphics card, once
        target.root.boundingBoxCaching = coin.SoSeparator.ON
        self.switch.addChild(target.root)
        self.kept[i] = self.switch.getNumChildren() - 1
        return self.kept[i]

    def warm(self, budget_s: float) -> int:
        """Draw and keep the frames that come next, for at most *budget_s* seconds, so the
        first cycle plays smoothly too. Returns how many were drawn."""
        if not self.frames or self.full:
            return 0
        start, done = time.perf_counter(), 0
        i = (self.shown + 1) % self.frames if self.shown >= 0 else 0
        for _ in range(self.frames):
            if i not in self.kept:
                self._keep(i)
                done += 1
                if time.perf_counter() - start >= budget_s:
                    break
            i = (i + 1) % self.frames
        return done

    # -- drawing --------------------------------------------------------------------------
    def frame(self, seconds) -> bool:
        """Show the picture *seconds* after the start. Returns whether it was already drawn."""
        if not self.frames:
            self._draw((seconds * self.rate) % self.gap, self.live)
            return False
        i = self._index(seconds)
        was = i in self.kept
        child = self.kept[i] if was else self._keep(i)
        if i != self.shown:
            self.switch.whichChild = child
            self.shown = i
        return was

    def _draw(self, t0, target):
        vmin, vmax, cmap, bands = self.range
        if self.style in ("Lines", "Pipes"):
            self._dashes(t0, vmin, vmax, cmap, bands, target)
            return
        times = t0 + self.gap * self.step
        centres, vals, dirs = self.flat.at(self.which, times)
        alive = times <= self.flat.T[self.which]
        cols = _colours(vals, vmin, vmax, cmap, bands)
        if self.style == "Spheres":
            target.set_spheres(centres, np.where(alive, self.radius * 2.2, 0.0), cols)
            return
        length = self.radius * 9.0
        scale = np.where(alive, length, 0.0)
        verts, tris = instances(CONE, centres - dirs * (0.5 * length), scale, dirs)
        target.set(verts, tris, np.repeat(cols, len(CONE[0]), axis=0))

    def _dashes(self, t0, vmin, vmax, cmap, bands, target):
        """Short pieces of the paths (a third of the gap between markers) moving along."""
        samples = 6
        span = self.gap * 0.35
        frac = np.linspace(0.0, 1.0, samples)
        heads = t0 + self.gap * self.step
        T = self.flat.T[self.which]
        keep = heads - span <= T
        if not keep.any():
            return
        heads, T, which = heads[keep], T[keep], self.which[keep]
        start = np.maximum(heads - span, 0.0)
        end = np.minimum(heads, T)
        times = start[:, None] + (end - start)[:, None] * frac[None, :]
        c, v, _d = self.flat.at(np.repeat(which, samples), times.ravel())
        pts, vals = c.reshape(-1, samples, 3), v.reshape(-1, samples)
        cols = _colours(vals.ravel(), vmin, vmax, cmap, bands)
        if self.style == "Lines":
            target.set(list(pts), cols)
            return
        verts, tris = tubes(pts, self.radius * 1.3)
        target.set(verts, tris, np.repeat(cols, SIDES, axis=0))


def tubes(pts, radius):
    """Pipes along many short paths at once: *pts* (d, m, 3). Each is short, so one frame
    per path is enough (no twist to carry along it)."""
    d, m, _ = pts.shape
    t = np.zeros_like(pts)
    t[:, 1:-1] = pts[:, 2:] - pts[:, :-2]
    t[:, 0] = pts[:, 1] - pts[:, 0]
    t[:, -1] = pts[:, -1] - pts[:, -2]
    t /= np.maximum(np.linalg.norm(t, axis=2, keepdims=True), 1e-12)
    mean = t.mean(axis=1)
    ref = np.where(np.abs(mean[:, 2:3]) < 0.9, np.array([[0.0, 0.0, 1.0]]), np.array([[1.0, 0.0, 0.0]]))
    a = np.cross(t, ref[:, None, :])
    a /= np.maximum(np.linalg.norm(a, axis=2, keepdims=True), 1e-12)
    b = np.cross(t, a)
    ang = np.linspace(0, 2 * math.pi, SIDES, endpoint=False)
    ring = np.cos(ang)[None, None, :, None] * a[:, :, None, :] + np.sin(ang)[None, None, :, None] * b[:, :, None, :]
    verts = (pts[:, :, None, :] + radius * ring).reshape(-1, 3)
    j, k = np.meshgrid(np.arange(m - 1), np.arange(SIDES), indexing="ij")
    k1 = (k + 1) % SIDES
    one = np.concatenate([np.stack([j * SIDES + k, (j + 1) * SIDES + k, (j + 1) * SIDES + k1], -1).reshape(-1, 3),
                          np.stack([j * SIDES + k, (j + 1) * SIDES + k1, j * SIDES + k1], -1).reshape(-1, 3)])
    tris = (one[None, :, :] + (np.arange(d) * m * SIDES)[:, None, None]).reshape(-1, 3)
    return verts, tris
