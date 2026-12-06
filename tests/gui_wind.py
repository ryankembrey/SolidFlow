# SPDX-License-Identifier: LGPL-2.1-or-later
"""The wind direction of an external flow study, set in the Domain panel after the wizard:
the yaw dial and angle-of-attack slider turn the arrow live and apply once they rest,
a picked face or edge sets the direction, Reverse flips it, and sweeps can vary the angles.

    xvfb-run -a freecad tests/gui_wind.py        (log in /tmp/wind)
"""
import gc
import math
import os
import time
import traceback

import FreeCAD
import FreeCADGui
import Part
from PySide import QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/wind")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "wind.log"), "w")
FAILS = []
V = FreeCAD.Vector


def log(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n")
    LOG.flush()


def check(ok, what):
    log("PASS" if ok else "FAIL", what)
    if not ok:
        FAILS.append(what)


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.02)


def close(a, b, tol=1e-6):
    return all(abs(x - y) < tol for x, y in zip(a, b))


def arrow_direction(vp):
    """The direction the domain's arrow points (from its transform)."""
    from pivy import coin

    sa = coin.SoSearchAction()
    sa.setType(coin.SoTransform.getClassTypeId())
    sa.setInterest(coin.SoSearchAction.FIRST)
    sa.apply(vp.arrow)
    tr = sa.getPath().getTail()
    v = coin.SbVec3f(0, 1, 0)
    v = tr.rotation.getValue().multVec(v)
    return tuple(v.getValue())


def main():
    __import__("freecad.SolidFlow.gui")      # registers the commands
    from freecad.SolidFlow.gui.panels import base
    from freecad.SolidFlow.objects import study as ST
    from freecad.SolidFlow.objects import sweep as SW

    doc = FreeCAD.newDocument("Wind")
    body = doc.addObject("Part::Feature", "Wing")
    body.Shape = Part.makeBox(200, 60, 12, V(-100, -30, -6))
    doc.recompute()
    study = ST.make_study(doc, [body], "Wind", analysis="External", speed=20, direction="+X")
    doc.recompute()
    dom = study.Domain
    check(close(dom.Proxy.direction(dom), (1, 0, 0)), "starts along +X, as the wizard set it")

    FreeCADGui.ActiveDocument.setEdit(dom.Name)
    pump(0.8)
    panel = next(o for o in gc.get_objects() if isinstance(o, base.TaskPanel) and not o._closing and o.obj is dom)
    from freecad.SolidFlow.gui.panels import parts
    missing = parts.untipped(panel.form)
    check(not missing, f"a tooltip on every control {[type(w).__name__ for w in missing]}")
    vp = dom.ViewObject.Proxy

    # the yaw dial: the arrow follows at once, the domain once it rests
    panel.yaw.handle.setValue(30)
    pump(0.1)
    a = arrow_direction(vp)
    want = (math.cos(math.radians(30)), math.sin(math.radians(30)), 0.0)
    check(close(a, want, 1e-4), f"turning the dial turns the arrow at once {a}")
    check(float(dom.Yaw.getValueAs("deg")) == 0, "but the domain waits for the dial to rest")
    pump(1.0)
    check(abs(float(dom.Yaw.getValueAs("deg")) - 30) < 1e-9 and close(dom.Proxy.direction(dom), want, 1e-9),
          f"once it rests the yaw applies ({dom.Yaw})")
    check("(0.866, 0.5, 0)" in panel.wind_note.text(), f"the panel says where the flow goes: {panel.wind_note.text()}")

    # angle of attack tilts the flow up; lift stays across it
    panel.aoa.box.setValue(10)
    pump(1.0)
    d = dom.Proxy.direction(dom)
    check(abs(d[2] - math.sin(math.radians(10))) < 1e-9, f"angle of attack tilts the flow up {d}")
    lift = dom.Proxy.lift(dom)
    check(abs(sum(x * y for x, y in zip(d, lift))) < 1e-9 and lift[2] > 0.9, f"lift stays across the flow {lift}")

    # pick a face: the flow travels along its normal, the angles go back to zero
    top = next(f"Face{i + 1}" for i, f in enumerate(body.Shape.Faces) if f.CenterOfMass.y < -29)   # normal -Y
    FreeCADGui.Selection.clearSelection()
    panel.activate(panel.align)
    FreeCADGui.Selection.addSelection(doc.Name, body.Name, top)
    pump(0.6)
    check(dom.Direction == "-Y" and float(dom.Yaw.getValueAs("deg")) == 0
          and float(dom.AngleOfAttack.getValueAs("deg")) == 0, f"a picked face sets the direction ({dom.Direction})")
    panel.reverse.click()
    pump(0.4)
    check(dom.Direction == "+Y", f"Reverse flips it ({dom.Direction})")
    panel.look.click()
    pump(0.3)
    cam = FreeCADGui.ActiveDocument.ActiveView.getViewDirection()
    check(cam.y > 0.99, f"View from upstream looks along the flow {cam}")
    FreeCADGui.ActiveDocument.ActiveView.saveImage(os.path.join(SHOTS, "view.png"), 1200, 800, "#ffffff")
    panel.yaw.handle.setValue(-20)
    pump(1.0)
    panel.form.grab().save(os.path.join(SHOTS, "panel.png"))
    FreeCADGui.Control.closeDialog()
    pump(0.3)

    keys = [p.label for p in SW.parameters(study)]
    check("Angle of attack" in keys and "Yaw" in keys, f"sweeps can vary the angles {keys}")


try:
    main()
except Exception:  # noqa: BLE001
    log(traceback.format_exc())
    FAILS.append("exception")
log("FAILS", len(FAILS), FAILS)
LOG.close()
os._exit(0)
