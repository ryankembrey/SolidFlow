# SPDX-License-Identifier: LGPL-2.1-or-later
"""Faces picked on a PartDesign feature (the Body's tip or an earlier one) become faces of the
Body, so lids and conditions never link into the Body ("links are out of scope"), and files
saved with feature links are moved to the Body when opened.

Run with:  xvfb-run freecad tests/gui_partdesign_picks.py   (writes GWTF_OUT)
"""
import os, traceback
import FreeCAD, FreeCADGui
from PySide import QtCore, QtWidgets
OUT = open(os.environ.get("GWTF_OUT", "/tmp/partdesign_picks.txt"), "w")
def log(*a): OUT.write(" ".join(str(x) for x in a) + "\n"); OUT.flush()
def main():
    from freecad.SolidFlow.objects import study as ST
    from freecad.SolidFlow.gui.panels.base import Sel, accept_geometry
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    doc = FreeCAD.newDocument("bridge")
    body = doc.addObject("PartDesign::Body", "Body")
    cyl = doc.addObject("PartDesign::AdditiveCylinder", "Cylinder"); cyl.Radius = 10; cyl.Height = 50
    body.addObject(cyl)
    hole = doc.addObject("PartDesign::SubtractiveCylinder", "Pocket"); hole.Radius = 8; hole.Height = 50
    body.addObject(hole)
    body.Placement.Base = FreeCAD.Vector(5, 0, 0)
    doc.recompute()
    log("tip", body.Tip.Name)
    study = ST.make_study(doc, [body], "Study 1")
    doc.recompute()
    # pick the end annulus of the tip (Pocket), and a face of the non-tip Cylinder feature
    ends = [f"Face{i+1}" for i, f in enumerate(hole.Shape.Faces) if f.Surface.__class__.__name__ == "Plane"]
    accept = accept_geometry(("face",), "a face")
    picks = [accept(Sel(hole, e)) for e in ends]
    side = [f"Face{i+1}" for i, f in enumerate(cyl.Shape.Faces) if f.Surface.__class__.__name__ == "Cylinder"][0]
    picks.append(accept(Sel(cyl, side)))
    refs = [(doc.getObject(n), s) for (n, s), _t in picks]
    log("refs", [(o.Name, s) for o, s in refs])
    log("texts", [t for _p, t in picks])
    for o, sub in refs[:len(ends)]:
        ST.make_lid(study, [(o, (sub,))], "Lid")
    doc.recompute()
    log("lid types", study.FluidVolume.Lids[0].getTypeIdOfProperty("References"))
    log("sealed", study.FluidVolume.Sealed, study.FluidVolume.Status)
    # migration: a lid saved linking the feature
    old = ST.make_lid(study, [(hole, (ends[0],))], "Old lid")
    old.Proxy.onDocumentRestored(old)
    log("migrated", [(o.Name, s) for o, s in old.References])
def go():
    try: main()
    except Exception: log(traceback.format_exc())
    OUT.close(); os._exit(0)
QtCore.QTimer.singleShot(1000, go)
