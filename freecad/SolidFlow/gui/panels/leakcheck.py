# SPDX-License-Identifier: LGPL-2.1-or-later
"""Fluid volume panel: choose the bodies and check the fluid region is sealed."""

from __future__ import annotations

import FreeCADGui
from PySide import QtCore, QtWidgets

from ...objects.base import icon
from .base import TaskPanel, accept_bodies
from .parts import Status, combo, push_button

BODIES_TIP = ("Every solid that touches the fluid: the walls round it. Click bodies in the 3D view or "
              "the tree; click one again to take it out.")
CHECK_TIP = "Find the sealed region inside the bodies and the lids"
FLUID_TIP = ("Inside the bodies: they are the walls round the fluid (a pipe, a valve body). The bodies "
             "themselves: you modelled the fluid, and the faces you pick for inlets and outlets are its "
             "ends. Automatic decides from where the inlet and outlet are.")
FIND_TIP = ("List the openings of the part: holes and open sides that join its inside to the outside. "
            "Pick one in the list to see it, then make it an inlet, an outlet or a lid.")
OPENINGS_TIP = "The part's openings; the one picked here is shown in the 3D view"
CLOSE_TIP = ("Close every opening without a lid with a wall, so only the inlets and outlets need lids. "
             "An opening closes by itself when it is a hole in one face, such as the bore at the end "
             "of a pipe; any other opening needs a lid.")


class LeakCheckPanel(TaskPanel):
    TITLE = "Fluid Volume"
    ICON = "FluidVolume"

    def build(self):
        from ..wizard import candidate_bodies

        g = self.group("Bodies holding the fluid", BODIES_TIP)
        self.bodies = self.list(g, "Solids", "bodies", "Click the bodies round the fluid",
                                accept_bodies(candidate_bodies(self.doc)), BODIES_TIP)
        self.bodies.set_items([((o.Name, ""), o.Label) for o in self.obj.Solids])

        from ...objects.study import FLUID_IS

        c = self.group("Leak check", "Whether the bodies and lids close the fluid in")
        self.fluid_is = combo(FLUID_IS, getattr(self.obj, "FluidIs", "Automatic"), FLUID_TIP)
        c.row("Fluid is", self.fluid_is, FLUID_TIP)
        self.close = c.check("Close other openings as walls", CLOSE_TIP, getattr(self.obj, "CloseOpenings", True))
        self.status = Status()
        c.wide(self.status)
        c.wide(push_button("Check Now", CHECK_TIP, self.run_check))
        c.explain("A sealed fluid region shows in blue. If it leaks, add a lid to the open end or close the "
                  "gap in the model.")

        o = self.group("Openings", FIND_TIP)
        o.wide(push_button("Find Openings", FIND_TIP, self.find_openings))
        self.openings = QtWidgets.QListWidget()
        self.openings.setMaximumHeight(130)
        self.openings_row = o.wide(self.openings, OPENINGS_TIP)
        self.make_inlet = push_button("Inlet", "Cap this opening and make it an inlet", lambda: self._make("inlet"))
        self.make_outlet = push_button("Outlet", "Cap this opening and make it an outlet",
                                       lambda: self._make("outlet"))
        self.make_lid = push_button("Lid", "Cap this opening with a lid (a wall until it has a condition)",
                                    lambda: self._make("lid"))
        from .parts import hbox

        self.make_row = o.wide(hbox(self.make_inlet, self.make_outlet, self.make_lid, stretch=None))
        self.openings_row.set_visible(False)
        self.make_row.set_visible(False)
        self.openings.currentRowChanged.connect(self._show_opening)
        self.caps = []
        self._show_status()
        self.obj.ViewObject.Visibility = True

    def _apply_bodies(self):
        objs = [self.doc.getObject(name) for (name, _s), _t in self.bodies.items]
        self.obj.Solids = [o for o in objs if o is not None]
        self.obj.CloseOpenings = self.close.isChecked()
        self.obj.FluidIs = self.fluid_is.currentText()

    def run_check(self):
        if not self.bodies.items:
            self.show_error("Pick the bodies that hold the fluid.")
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self._apply_bodies()
            self.obj.recompute()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._show_status()

    def _show_status(self):
        if not self.obj.Status:
            self.status.set("Not checked yet.", "info")
        elif self.obj.Sealed:
            self.status.set(self.obj.Status, icon=icon("FluidVolume"))
        else:
            self.status.set(self.obj.Status, "warning")

    # -- openings -------------------------------------------------------------------
    def find_openings(self):
        """Every opening of the bodies that joins their inside to the outside, with no lid yet."""
        from ...geometry import fluid as G

        objs = [self.doc.getObject(name) for (name, _s), _t in self.bodies.items]
        solids = [o.Shape for o in objs if o is not None and hasattr(o, "Shape") and not o.Shape.isNull()]
        if not solids:
            self.show_error("Pick the bodies that hold the fluid.")
            return
        lids = [f for lid in self.obj.Lids if hasattr(lid, "Shape") and not lid.Shape.isNull()
                for f in lid.Shape.Faces]
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.caps = sorted(G.opening_caps(solids, lids), key=lambda c: -c.Area)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.openings.clear()
        for k, cap in enumerate(self.caps):
            self.openings.addItem(f"Opening {k + 1}  ·  {cap.Area:,.0f} mm²")
        found = bool(self.caps)
        self.openings_row.set_visible(found)
        self.make_row.set_visible(found)
        self.show_warning("" if found else "No opening without a lid was found.")
        if found:
            self.openings.setCurrentRow(0)

    def _show_opening(self, row):
        if 0 <= row < len(self.caps):
            self.picks.show([self.caps[row]])

    def _make(self, kind):
        row = self.openings.currentRow()
        if not 0 <= row < len(self.caps):
            return
        from ...foam import spec as S
        from ...objects import study as ST
        from .base import FRESH

        study = ST.study_of(self.obj)
        objs = [self.doc.getObject(name) for (name, _s), _t in self.bodies.items]
        label = {"inlet": "Lid: Inlet", "outlet": "Lid: Outlet"}.get(kind, f"Lid: Opening {row + 1}")
        self._apply_bodies()
        lid = ST.lid_for_cap(study, [o for o in objs if o is not None], self.caps[row], label)
        lid.recompute()
        bc = None
        if kind in ("inlet", "outlet"):
            bc = ST.make_condition(study, S.INLET_VELOCITY if kind == "inlet" else S.OUTLET_PRESSURE,
                                   [(lid, ("",))])
        if not self.accept():
            return
        if bc is not None:                    # set its value straight away
            FRESH.add(bc.Name)
            FreeCADGui.ActiveDocument.setEdit(bc.Name)

    def apply(self):
        if not self.bodies.items:
            raise ValueError("Pick the bodies that hold the fluid.")
        self._apply_bodies()
        self.obj.recompute()

    def on_close(self):
        try:
            self.obj.ViewObject.Visibility = False
            FreeCADGui.updateGui()
        except Exception:  # noqa: BLE001 - the object went with Cancel
            pass
