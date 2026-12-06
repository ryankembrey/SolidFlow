# SPDX-License-Identifier: LGPL-2.1-or-later
"""Shared test geometry: a straight pipe with lids at both ends."""
import FreeCAD
import Part

from freecad.SolidFlow.geometry import fluid as G


def pipe(d_inner=10.0, length=500.0, wall=2.0):
    outer = Part.makeCylinder(d_inner / 2 + wall, length, FreeCAD.Vector(), FreeCAD.Vector(1, 0, 0))
    inner = Part.makeCylinder(d_inner / 2, length, FreeCAD.Vector(), FreeCAD.Vector(1, 0, 0))
    solid = outer.cut(inner)
    ends = sorted((f for f in solid.Faces if f.Surface.__class__.__name__ == "Plane"),
                  key=lambda f: f.CenterOfMass.x)
    inlet = G.caps_from_face(ends[0])
    outlet = G.caps_from_face(ends[1])
    res = G.build_fluid([solid], inlet + outlet)
    assert res.sealed, res.message
    patches = G.assign_patches(res.shape, {"Inlet": inlet, "Outlet": outlet})
    return solid, res.shape, patches
