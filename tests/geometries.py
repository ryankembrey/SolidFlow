# SPDX-License-Identifier: LGPL-2.1-or-later
"""Test parts with open ends, in mm. Each returns (shape, {opening name: predicate on face centre})."""
import FreeCAD
import Part

V = FreeCAD.Vector


def tee():
    """Main pipe along X (bore 20 mm, 160 long), branch along +Y (bore 14 mm)."""
    R, r, Rb, rb, L, Lb = 12.0, 10.0, 9.0, 7.0, 160.0, 60.0
    outer = Part.makeCylinder(R, L, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeCylinder(Rb, Lb, V(L / 2, 0, 0), V(0, 1, 0)))
    inner = Part.makeCylinder(r, L, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeCylinder(rb, Lb + 1, V(L / 2, 0, 0), V(0, 1, 0)))
    shape = outer.cut(inner).removeSplitter()
    ends = {"Inlet": lambda c: c.x < 1, "Outlet Main": lambda c: c.x > L - 1, "Outlet Branch": lambda c: c.y > Lb - 1}
    return shape, ends


def elbow():
    """A 90° bend (bore 25 mm, bend radius 50 mm) with 100 mm straight legs."""
    R, r, Rc, Lg = 15.0, 12.5, 50.0, 100.0

    def body(rad):
        leg1 = Part.makeCylinder(rad, Lg, V(-Lg, 0, 0), V(1, 0, 0))
        # a quarter torus round (0, Rc): swept from (Rc, Rc) back to the origin
        bend = Part.makeTorus(Rc, rad, V(0, Rc, 0), V(0, 0, 1), -180, 180, 90)
        bend.rotate(V(0, Rc, 0), V(0, 0, 1), -90)
        leg2 = Part.makeCylinder(rad, Lg, V(Rc, Rc, 0), V(0, 1, 0))
        return leg1.fuse([bend, leg2])

    shape = body(R).cut(body(r).fuse([Part.makeCylinder(r, 1, V(-Lg - 0.5, 0, 0), V(1, 0, 0)),
                                     Part.makeCylinder(r, 1, V(Rc, Rc + Lg - 0.5, 0), V(0, 1, 0))])).removeSplitter()
    ends = {"Inlet": lambda c: c.x < -Lg + 1, "Outlet": lambda c: c.y > Rc + Lg - 1}
    return shape, ends


def manifold():
    """A 60 x 40 x 30 mm plenum fed by one port, emptying through three smaller ports."""
    wall = 3.0
    box = Part.makeBox(60, 40, 30)
    cav = Part.makeBox(60 - 2 * wall, 40 - 2 * wall, 30 - 2 * wall, V(wall, wall, wall))
    inlet_o = Part.makeCylinder(8, 30, V(-30, 20, 15), V(1, 0, 0))
    inlet_i = Part.makeCylinder(6, 30 + wall + 1, V(-31, 20, 15), V(1, 0, 0))
    outs_o, outs_i = [], []
    for k, x in enumerate((15, 30, 45)):
        outs_o.append(Part.makeCylinder(5, 25, V(x, 20, 30), V(0, 0, 1)))
        outs_i.append(Part.makeCylinder(3.5, 25 + wall + 1, V(x, 20, 30 - wall - 0.5), V(0, 0, 1)))
    shape = box.fuse([inlet_o] + outs_o).cut(cav.fuse([inlet_i] + outs_i)).removeSplitter()
    ends = {"Inlet": lambda c: c.x < -29}
    for k, x in enumerate((15, 30, 45)):
        ends[f"Outlet {k + 1}"] = (lambda xx: (lambda c: c.z > 54 and abs(c.x - xx) < 1))(x)
    return shape, ends


def end_faces(shape, ends):
    """Opening name -> 'FaceN' for the annular/plane end faces matching each predicate."""
    out = {}
    for name, pred in ends.items():
        for i, f in enumerate(shape.Faces):
            if f.Surface.__class__.__name__ == "Plane" and pred(f.CenterOfMass):
                out[name] = f"Face{i + 1}"
                break
        else:
            raise RuntimeError(f"no end face for {name}")
    return out

