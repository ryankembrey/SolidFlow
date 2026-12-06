# SPDX-License-Identifier: LGPL-2.1-or-later
"""Openings with no lid are closed as walls: a tee with lids on two ends only, a flanged
pipe with bolt holes, and a duct with a perforated plate inside (its holes stay open).

Run with:  freecadcmd tests/test_openings.py
"""
import os
import sys

import FreeCAD
import Part

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from freecad.SolidFlow.geometry import fluid as G  # noqa: E402

V = FreeCAD.Vector
FAILS = []
try:
    sys.stdout.reconfigure(errors="replace")      # cm³ on a terminal that isn't UTF-8
except Exception:  # noqa: BLE001
    pass


def check(ok, what):
    print("PASS" if ok else "FAIL", what)
    if not ok:
        FAILS.append(what)


def end_caps(shape, pred):
    faces = [f for f in shape.Faces if f.Surface.__class__.__name__ == "Plane" and pred(f.CenterOfMass)]
    return [c for f in faces for c in G.caps_from_face(f)]


# a tee: inlet and one outlet lidded, the branch left open
R, r, Rb, rb, L, Lb = 12.0, 10.0, 9.0, 7.0, 160.0, 60.0
outer = Part.makeCylinder(R, L, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeCylinder(Rb, Lb, V(L / 2, 0, 0), V(0, 1, 0)))
inner = Part.makeCylinder(r, L, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeCylinder(rb, Lb + 1, V(L / 2, 0, 0), V(0, 1, 0)))
tee = outer.cut(inner).removeSplitter()
caps = end_caps(tee, lambda c: c.x < 1) + end_caps(tee, lambda c: c.x > L - 1)
plain = G.build_fluid([tee], caps)
check(not plain.sealed, "tee: two lids alone leak")
res = G.build_fluid([tee], caps, close_openings=True)
full = Part.makeCylinder(r, L, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeCylinder(rb, Lb, V(L / 2, 0, 0), V(0, 1, 0))).Volume
check(res.sealed and len(res.closed) == 1, f"tee: the branch is closed as a wall ({res.message})")
check(res.sealed and abs(res.shape.Volume - full) < 1e-3 * full, "tee: the fluid fills the branch too")

# the same tee with four lugs round the main pipe: their faces share planes, but the
# outline between them crosses the pipe and is no opening
lugged = tee
for k in range(4):
    lug = Part.makeBox(10, 4, 16, V(30, -2, R - 1))
    lug.rotate(V(0, 0, 0), V(1, 0, 0), 45 + 90 * k)
    lugged = lugged.fuse(lug)
lugged = lugged.removeSplitter()
caps = end_caps(lugged, lambda c: c.x < 1) + end_caps(lugged, lambda c: c.x > L - 1)
res = G.build_fluid([lugged], caps, close_openings=True)
check(res.sealed and len(res.closed) == 1 and abs(res.shape.Volume - full) < 1e-3 * full,
      f"lugged tee: only the branch is closed, the pipe is whole ({res.message})")

# a flanged pipe: bolt holes through the flanges are not openings of the fluid
pipe = Part.makeCylinder(15, 100, V(0, 0, 0), V(0, 0, 1)).cut(Part.makeCylinder(10, 100, V(0, 0, 0), V(0, 0, 1)))
for z in (0, 90):
    fl = Part.makeCylinder(35, 10, V(0, 0, z), V(0, 0, 1)).cut(Part.makeCylinder(10, 10, V(0, 0, z), V(0, 0, 1)))
    for k in range(4):
        import math
        a = math.pi / 2 * k
        fl = fl.cut(Part.makeCylinder(3, 10, V(25 * math.cos(a), 25 * math.sin(a), z), V(0, 0, 1)))
    pipe = pipe.fuse(fl)
pipe = pipe.removeSplitter()
caps = end_caps(pipe, lambda c: abs(c.z) < 1e-6) + end_caps(pipe, lambda c: abs(c.z - 100) < 1e-6)
caps = [c for c in caps if c.Area > 300]          # the bores, not the bolt holes
res = G.build_fluid([pipe], caps, close_openings=True)
check(res.sealed and not res.closed, f"flanged pipe: sealed by its two lids, bolt holes left alone ({res.message})")

# a duct with an open side port and a perforated plate inside: the plate's holes stay open
duct = Part.makeBox(100, 20, 20).cut(Part.makeBox(100, 16, 16, V(0, 2, 2)))
plate = Part.makeBox(2, 16, 16, V(50, 2, 2))
for y in (6, 14):
    for z in (6, 14):
        plate = plate.cut(Part.makeCylinder(2, 2, V(50, y, z), V(1, 0, 0)))
duct = duct.fuse(plate).cut(Part.makeCylinder(4, 3, V(25, 10, 17), V(0, 0, 1))).removeSplitter()
caps = end_caps(duct, lambda c: c.x < 1e-6) + end_caps(duct, lambda c: c.x > 100 - 1e-6)
res = G.build_fluid([duct], caps, close_openings=True)
inside = 100 * 16 * 16 - 2 * 16 * 16 + 4 * 3.14159 * 4 * 2
check(res.sealed and len(res.closed) == 1, f"duct: the side port is closed, the plate's holes are not ({res.message})")
check(res.sealed and res.shape.Volume > 0.95 * (100 * 16 * 16 - 2 * 16 * 16),
      f"duct: the fluid is on both sides of the plate ({res.shape.Volume if res.shape else 0:.0f} mm³)")

def face_at(shape, pred):
    return [f for f in shape.Faces if f.Surface.__class__.__name__ == "Plane" and pred(f.CenterOfMass)][0]


# a channel cut under a block (open at both ends and along the bottom): an inlet and an
# outlet picked on the two U-shaped end faces cap the mouths; the bottom closes as a wall
block = Part.makeBox(100, 60, 40).cut(Part.makeBox(100, 30, 25, V(0, 15, 0))).removeSplitter()
inlet = G.caps_from_face(face_at(block, lambda c: c.x < 1e-6))
outlet = G.caps_from_face(face_at(block, lambda c: c.x > 100 - 1e-6))
check(len(inlet) == 1 and abs(inlet[0].Area - 30 * 25) < 1e-3,
      f"channel: the U-shaped end face caps its mouth ({[round(c.Area, 1) for c in inlet]})")
res = G.build_fluid([block], inlet + outlet, close_openings=True)
check(res.sealed and len(res.closed) == 1 and abs(res.shape.Volume - 100 * 30 * 25) < 1,
      f"channel: the bottom is closed as a wall ({res.message})")
# an inlet on a face of the part itself (the channel's ceiling), no lids: every opening
# closes and the fluid is the channel the face bounds
ceiling = face_at(block, lambda c: abs(c.z - 25) < 1e-6)
res = G.build_fluid([block], [], close_openings=True, touch=[ceiling])
check(res.sealed and len(res.closed) == 3 and abs(res.shape.Volume - 100 * 30 * 25) < 1,
      f"channel: a condition on the ceiling, every opening closed ({res.message})")
check(res.sealed and G.touches_fluid(res.shape, ceiling), "channel: the fluid touches the ceiling")
foot = face_at(block, lambda c: c.z < 1e-6 and c.y < 15)
check(res.sealed and not G.touches_fluid(res.shape, foot), "channel: the fluid doesn't touch the bottom of a foot")

# a pocket cut up into a block from below, open at the front, with a slot through the
# right-hand wall: inlet on the bottom face, outlet on the front face, the slot closes
block = Part.makeBox(100, 60, 40).cut(Part.makeBox(70, 45, 25, V(15, 0, 0)))
block = block.cut(Part.makeBox(16, 20, 8, V(84, 15, 10))).removeSplitter()
inlet = G.caps_from_face(face_at(block, lambda c: c.z < 1e-6))
outlet = G.caps_from_face(face_at(block, lambda c: c.y < 1e-6 and c.z > 1e-6))
check(len(inlet) == 1 and abs(inlet[0].Area - 70 * 45) < 1e-3,
      f"pocket: the bottom face caps the pocket's footprint ({[round(c.Area, 1) for c in inlet]})")
check(len(outlet) == 1 and abs(outlet[0].Area - 70 * 25) < 1e-3,
      f"pocket: the front face caps the mouth ({[round(c.Area, 1) for c in outlet]})")
res = G.build_fluid([block], inlet + outlet, close_openings=True)
check(res.sealed and len(res.closed) == 1 and abs(res.shape.Volume - (70 * 45 * 25 + 15 * 20 * 8)) < 1,
      f"pocket: the slot is closed as a wall at the outside surface ({res.message})")
print("FAILS", len(FAILS))
