# SPDX-License-Identifier: LGPL-2.1-or-later
"""Goal panel: the numbers that matter, which also decide when the run is done."""

from __future__ import annotations

import FreeCAD

from ...foam import spec as S
from ...objects.study import conducts, has_heat, is_external, study_of, tracks_concentration
from .base import TaskPanel, accept_axis, accept_bodies, accept_geometry, items_from_links, links_from_items
from .parts import checkbox, combo, dspin, help_tip, line_edit

QUANTITIES_FOR = {
    S.GOAL_PRESSURE_DROP: (),
    S.GOAL_SURFACE_AVERAGE: S.SURFACE_QUANTITIES,
    S.GOAL_FLOW_RATE: S.FLOW_QUANTITIES,
    S.GOAL_FORCE: S.FORCE_QUANTITIES,
    S.GOAL_POINT: S.POINT_QUANTITIES,
    S.GOAL_BODY: S.BODY_QUANTITIES,
}
HELP = {
    S.GOAL_PRESSURE_DROP: "Average static pressure on the upstream surface minus the downstream surface.",
    S.GOAL_SURFACE_AVERAGE: "Area-weighted average over the picked surfaces.",
    S.GOAL_FLOW_RATE: "Flow through the picked surfaces (lids or faces).",
    S.GOAL_FORCE: "Pressure plus friction force the fluid puts on the picked walls.",
    S.GOAL_POINT: "Value at a point inside the fluid.",
    S.GOAL_BODY: "Temperature of the picked bodies: the hottest point in them, or their average.",
}


EXTERNAL_TYPES = (S.GOAL_FORCE, S.GOAL_SURFACE_AVERAGE, S.GOAL_POINT)
QUANTITY_HELP = {
    S.Q_TORQUE: "The turning moment of the fluid on the picked walls about an axis: what it takes to drive an "
                "impeller or a stirrer. Pick the rotor's walls.",
    S.Q_CONCENTRATION: "Area-weighted average concentration of the tracked substance on the picked surfaces.",
    S.Q_BULK_CONCENTRATION: "Flow-weighted average concentration through an opening: how much of the tracked "
                            "substance the mixed fluid carries out. Pick lids.",
    S.Q_TEMPERATURE: "Area-weighted average temperature of the picked surfaces.",
    S.Q_BULK_TEMPERATURE: "Flow-weighted average temperature through an opening: the temperature the mixed "
                          "fluid leaves (or arrives) at. Pick lids.",
    S.Q_HEAT_FLOW: "Heat flowing from the picked walls into the fluid, in watts (negative: the fluid warms "
                   "the walls).",
}


class GoalPanel(TaskPanel):
    TITLE = "Goal"
    ICON = "Goal"

    NAME_TIP = "Name shown in the run monitor and goal table"
    TYPE_TIP = "What to measure"
    QUANTITY_TIP = "The quantity measured"
    CRITERION_TIP = "The run stops once every goal with this ticked stays steady"
    A_TIP = "The surfaces measured: lids or faces. Click one again to take it out."
    AXIS_TIP = ("The axis the torque is about: a circular edge or a round face. Leave it empty to use the "
                "study's rotating region's axis.")
    B_TIP = "The surface downstream: the pressure drop is the upstream average minus this one's."
    BODIES_TIP = "The bodies whose temperature is measured: click them in the 3D view or the tree"

    def build(self):
        study = self.study = study_of(self.obj)
        self.external = is_external(study)
        self.heat = has_heat(study)
        self.conc = tracks_concentration(study)
        self.conduction = conducts(study)

        g = self.group("Goal", "What is measured, and whether it decides when the run is done")
        self.name = line_edit(self.obj.Label, self.NAME_TIP)
        g.row("Name", self.name, self.NAME_TIP)
        types = [t for t in (EXTERNAL_TYPES if self.external else S.GOAL_TYPES) if t != S.GOAL_BODY]
        if self.conduction:
            types.append(S.GOAL_BODY)
        self.type = combo(types, self.obj.GoalType, self.TYPE_TIP)
        g.row("Type", self.type, self.TYPE_TIP)
        self.quantity = combo([], None, self.QUANTITY_TIP)
        self.q_row = g.row("Quantity", self.quantity, self.QUANTITY_TIP)
        self.criterion = g.check("Use to decide when the run is finished", self.CRITERION_TIP,
                                 self.obj.UseForConvergence)

        self.box_a = self.group("Surfaces", "Where the goal is measured")
        self.refs_a = self.list(self.box_a, "References", "surfaces", "Click lids or faces",
                                accept_geometry(("face", "lid")), self.A_TIP)
        self.refs_a.set_items(items_from_links(self.obj.References))
        self.box_b = self.group("Downstream surface", self.B_TIP)
        self.refs_b = self.list(self.box_b, "ReferencesB", "surfaces", "Click the downstream lid or faces",
                                accept_geometry(("face", "lid")), self.B_TIP)
        self.refs_b.set_items(items_from_links(self.obj.ReferencesB))

        self.box_p = self.group("Point", "Where in the fluid the value is read")
        self.point = []
        for v, axis in zip(self.obj.Point, "XYZ"):
            tip = f"{axis} coordinate of the point"
            sp = dspin(v, -1e7, 1e7, 3, tip, 1.0, " mm")
            self.box_p.row(axis, sp, tip)
            self.point.append(sp)

        self.box_axis = self.group("Torque axis", self.AXIS_TIP)
        self.axis = self.field(self.box_axis, None, "TorqueAxis", "edge or face",
                               "Click a circular edge or round face (empty: the rotating region's axis)",
                               accept_axis(), self.AXIS_TIP, empty="The rotating region's axis")
        if self.obj.TorqueAxis:
            src, subs = self.obj.TorqueAxis
            self.axis.set_items(items_from_links([(src, list(subs))]))

        self.box_bodies = self.group("Bodies", "The bodies whose temperature is measured")
        solids = list(study.FluidVolume.Solids) if study else []
        self.bodies = self.list(self.box_bodies, "Bodies", "bodies", "Click bodies",
                                accept_bodies(solids), self.BODIES_TIP)
        self.bodies.set_items([((b.Name, ""), b.Label) for b in getattr(self.obj, "Bodies", [])])

        self.type.currentTextChanged.connect(self._type_changed)
        self._type_changed(self.type.currentText(), initial=True)
        self.quantity.currentTextChanged.connect(self._quantity_changed)

    def _quantity_changed(self, q):
        help_tip(self.quantity, self.QUANTITY_TIP, QUANTITY_HELP.get(q, ""))
        help_tip(self.type, self.TYPE_TIP, getattr(self, "type_help", ""))
        self.box_axis.setVisible(q == S.Q_TORQUE)

    def _whole(self, t):
        return self.external and t == S.GOAL_FORCE      # no faces: the force on every body

    def _type_changed(self, t, initial=False):
        qs = S.ALL_FORCE_QUANTITIES if (t == S.GOAL_FORCE and self.external) else QUANTITIES_FOR[t]
        if self.heat and t == S.GOAL_SURFACE_AVERAGE:
            qs = tuple(qs) + (S.Q_TEMPERATURE, S.Q_HEAT_FLOW) + (() if self.external else (S.Q_BULK_TEMPERATURE,))
        elif self.heat and t == S.GOAL_POINT:
            qs = tuple(qs) + S.THERMAL_POINT_QUANTITIES
        if self.conc and t == S.GOAL_SURFACE_AVERAGE:
            qs = tuple(qs) + (S.SCALAR_SURFACE_QUANTITIES if not self.external else (S.Q_CONCENTRATION,))
        elif self.conc and t == S.GOAL_POINT:
            qs = tuple(qs) + S.SCALAR_POINT_QUANTITIES
        cur = self.obj.Quantity if initial else self.quantity.currentText()
        self.quantity.blockSignals(True)
        self.quantity.clear()
        self.quantity.addItems(list(qs))
        if cur in qs:
            self.quantity.setCurrentText(cur)
        self.quantity.blockSignals(False)
        self.q_row.set_visible(bool(qs))
        text = HELP[t]
        if t == S.GOAL_FORCE and self.external:
            text = ("Force of the flow on the picked surfaces, or on every body if none are picked. Drag is "
                    "along the free stream, lift across it; coefficients divide by ½ρU² and the reference "
                    "area of the domain.")
        self.type_help = text
        self._quantity_changed(self.quantity.currentText())
        self.box_a.setTitle("Upstream surface" if t == S.GOAL_PRESSURE_DROP else "Surfaces")
        self.refs_a.set_placeholder(empty="Every body" if self._whole(t) else "")
        self.box_a.setVisible(t not in (S.GOAL_POINT, S.GOAL_BODY))
        self.box_bodies.setVisible(t == S.GOAL_BODY)
        self.box_b.setVisible(t == S.GOAL_PRESSURE_DROP)
        self.box_p.setVisible(t == S.GOAL_POINT)
        if not initial and self.name.text() in S.GOAL_TYPES:
            self.name.setText(t)
        self.refresh_boxes()

    def apply(self):
        t = self.type.currentText()
        bodies = [self.doc.getObject(name) for (name, _s), _t in self.bodies.items]
        bodies = [b for b in bodies if b is not None]
        if t == S.GOAL_BODY and not bodies:
            raise ValueError("Pick the bodies to measure.")
        if t not in (S.GOAL_POINT, S.GOAL_BODY) and not self.refs_a.items and not self._whole(t):
            raise ValueError("Pick the surface to measure.")
        if t == S.GOAL_PRESSURE_DROP and not self.refs_b.items:
            raise ValueError("Pick the downstream surface.")
        self.obj.GoalType = t
        if self.quantity.count():
            self.obj.Quantity = self.quantity.currentText()
        elif t == S.GOAL_PRESSURE_DROP:
            self.obj.Quantity = S.Q_PRESSURE
        self.obj.References = links_from_items(self.doc, self.refs_a.items)
        self.obj.ReferencesB = links_from_items(self.doc, self.refs_b.items)
        self.obj.Point = FreeCAD.Vector(*(sp.value() for sp in self.point))
        self.obj.UseForConvergence = self.criterion.isChecked()
        self.obj.Bodies = bodies if t == S.GOAL_BODY else []
        if self.axis.items and self.quantity.currentText() == S.Q_TORQUE:
            (name, sub), _text = self.axis.items[0]
            self.obj.TorqueAxis = (self.doc.getObject(name), [sub])
        else:
            self.obj.TorqueAxis = None
        self.obj.Label = self.name.text().strip() or t
