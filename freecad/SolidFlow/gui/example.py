# SPDX-License-Identifier: LGPL-2.1-or-later
"""Example: a tee junction set up and ready to run, for a first look at the workbench."""

from __future__ import annotations

import FreeCAD
import FreeCADGui
import Part

from ..foam import spec as S
from ..objects import study as ST


def tee_shape():
    """A tee of 24 mm pipe (20 mm bore), 160 mm long, with an 18 mm branch."""
    V = FreeCAD.Vector
    R, r, Rb, rb, L, Lb = 12.0, 10.0, 9.0, 7.0, 160.0, 60.0
    outer = Part.makeCylinder(R, L, V(0, 0, 0), V(1, 0, 0)).fuse(
        Part.makeCylinder(Rb, Lb, V(L / 2, 0, 0), V(0, 1, 0)))
    inner = Part.makeCylinder(r, L, V(0, 0, 0), V(1, 0, 0)).fuse(
        Part.makeCylinder(rb, Lb + 1, V(L / 2, 0, 0), V(0, 1, 0)))
    return outer.cut(inner).removeSplitter()


def make_example(show=True):
    """A new document with the tee, a study, lids on its three ends, water in at 1 m/s,
    out at 0 Pa at both outlets, and a pressure-drop goal. With *show* (and a GUI) it is
    framed in the view and the study checklist opens; without, it works headless too."""
    doc = FreeCAD.newDocument("TeeExample")
    part = doc.addObject("Part::Feature", "Tee")
    part.Shape = tee_shape()
    part.Label = "Tee Junction"
    doc.recompute()
    study = ST.make_study(doc, [part], "Tee Study")

    def end(pred):
        return [f"Face{i + 1}" for i, f in enumerate(part.Shape.Faces)
                if "Plane" in type(f.Surface).__name__ and pred(f.CenterOfMass)][0]

    lin = ST.make_lid(study, [(part, (end(lambda c: c.x < 1),))], "Lid: Inlet")
    lmain = ST.make_lid(study, [(part, (end(lambda c: c.x > 159),))], "Lid: Outlet")
    lbranch = ST.make_lid(study, [(part, (end(lambda c: c.y > 59),))], "Lid: Branch")
    bc = ST.make_condition(study, S.INLET_VELOCITY, [(lin, ("",))])
    bc.Velocity = FreeCAD.Units.Quantity("1 m/s")
    for lid in (lmain, lbranch):
        ST.make_condition(study, S.OUTLET_PRESSURE, [(lid, ("",))])
    for c in ST.conditions(study):
        c.Proxy.relabel(c)
    ST.default_goal(study)
    study.Mesh.Level = 2
    doc.recompute()
    if not (show and FreeCAD.GuiUp):
        return study
    gd = FreeCADGui.ActiveDocument
    if gd is not None:
        part.ViewObject.Transparency = 60
        gd.ActiveView.viewIsometric()
        FreeCADGui.SendMsgToActiveView("ViewFit")
    from .panels import checklist

    checklist.show(study)
    return study
