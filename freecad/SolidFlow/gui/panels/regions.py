# SPDX-License-Identifier: LGPL-2.1-or-later
"""Porous Medium and Rotating Region panels."""

from __future__ import annotations

from ...objects import regions as R
from ...objects.study import study_of
from .base import TaskPanel, accept_axis, accept_geometry, accept_solid, items_from_links, links_from_items
from .parts import PointTable, Switch, combo, dspin, line_edit, quantity_box, quantity_of

BODY_TIP = ("A closed body outlining the region. The cells whose centres are inside it make the region; model it "
            "as a separate body that overlaps the fluid (it is not part of the part).")
WHOLE_TIP = "The region is all of the fluid: no body needed"


def _number(edit, what, minimum=0.0) -> float:
    try:
        v = float(edit.text().strip().replace(",", "."))
    except ValueError:
        raise ValueError(f"{what} must be a number, such as 1e7.") from None
    if v < minimum:
        raise ValueError(f"{what} cannot be below {minimum:g}.")
    return v


def _study_bodies(obj):
    study = study_of(obj)
    fv = getattr(study, "FluidVolume", None)
    return list(getattr(fv, "Solids", []) or []) if fv else []


class _RegionPanel(TaskPanel):
    def region_group(self):
        g = self.group("Region", "Where in the fluid this applies")
        self.body = self.field(g, "Body", "Body", "body", "Click the body that outlines the region",
                               accept_solid(_study_bodies(self.obj)), BODY_TIP, empty="None")
        if self.obj.Body is not None:
            self.body.set_items(items_from_links([(self.obj.Body, [""])]))
        self.whole = g.check("The whole fluid", WHOLE_TIP, self.obj.WholeFluid)
        self.whole.toggled.connect(self._whole_changed)
        self._whole_changed(self.whole.isChecked())
        return g

    def _whole_changed(self, on):
        self.body.row.set_enabled(not on)

    def apply_region(self):
        whole = self.whole.isChecked()
        if not whole and not self.body.items:
            raise ValueError("Pick the body that outlines the region, or tick The whole fluid.")
        self.obj.WholeFluid = whole
        if self.body.items:
            (name, _sub), _text = self.body.items[0]
            self.obj.Body = self.doc.getObject(name)
        else:
            self.obj.Body = None


class PorousPanel(_RegionPanel):
    TITLE = "Porous Medium"
    ICON = "Porous"
    MODE_TIPS = {R.COEFFICIENTS: "Darcy-Forchheimer coefficients, from a datasheet or a handbook",
                 R.CURVE: "Measured pressure drops at a few speeds through a sample of known thickness"}
    D_TIP = ("Viscous resistance d, 1/m²: the part of the pressure drop that grows with speed. Pressure gradient = "
             "μ·d·U + ½·ρ·f·U². A fine filter: about 1e9; a coarse mesh screen: about 1e6.")
    F_TIP = "Inertial resistance f, 1/m: the part that grows with speed squared (perforated plates, packed beds)"
    CURVE_TIP = ("Approach speed (flow divided by the frontal area) and the pressure drop across the sample at that "
                 "speed. Two or more points fit both coefficients; one point gives a purely viscous medium.")
    THICK_TIP = "Thickness of the sample the curve was measured on, in the flow direction"
    DIR_TIP = ("Every way: the same resistance in all directions (foam, a packed bed). Along X, Y or Z: flow goes "
               "that way only (a honeycomb, a flow straightener); across it is 1000 times harder.")

    def build(self):
        self.region_group()
        g = self.group("Resistance", "How hard it is to push the fluid through")
        self.mode = Switch(R.POROUS_MODES, self.MODE_TIPS)
        self.mode.set_value(self.obj.Mode)
        g.wide(self.mode)
        self.d = line_edit(f"{self.obj.ViscousResistance:.4g}", self.D_TIP)
        self.f = line_edit(f"{self.obj.InertialResistance:.4g}", self.F_TIP)
        self.coeff_rows = [g.row("Viscous d (1/m²)", self.d, self.D_TIP),
                           g.row("Inertial f (1/m)", self.f, self.F_TIP)]
        pts = list(zip(self.obj.CurveSpeeds, self.obj.CurvePressureDrops)) or [(0.5, 50.0), (1.0, 150.0)]
        self.curve = PointTable(("Speed (m/s)", "Pressure drop (Pa)"), pts, self.CURVE_TIP)
        self.thickness = quantity_box(self.obj.Thickness, "mm", self.THICK_TIP, minimum=0)
        self.curve_rows = [g.wide(self.curve, self.CURVE_TIP), g.row("Sample thickness", self.thickness,
                                                                     self.THICK_TIP)]
        self.direction = combo(list(R.POROUS_DIRECTIONS), self.obj.Direction, self.DIR_TIP)
        g.row("Direction", self.direction, self.DIR_TIP)
        self.mode.changed.connect(self._mode_changed)
        self._mode_changed(self.mode.value())

    def _mode_changed(self, mode):
        for r in self.coeff_rows:
            r.set_visible(mode == R.COEFFICIENTS)
        for r in self.curve_rows:
            r.set_visible(mode == R.CURVE)

    def apply(self):
        mode = self.mode.value()
        if mode == R.COEFFICIENTS:
            d, f = _number(self.d, "The viscous resistance"), _number(self.f, "The inertial resistance")
            if d == 0 and f == 0:
                raise ValueError("Give a viscous or an inertial resistance (or both).")
        else:
            pts = self.curve.points()
            if not pts or all(u <= 0 for u, _dp in pts):
                raise ValueError("The curve needs at least one point with a speed above zero.")
            if quantity_of(self.thickness).Value <= 0:
                raise ValueError("Give the thickness of the sample the curve was measured on.")
        self.apply_region()
        self.obj.Mode = mode
        if mode == R.COEFFICIENTS:
            self.obj.ViscousResistance, self.obj.InertialResistance = d, f
        else:
            self.obj.CurveSpeeds = [p[0] for p in pts]
            self.obj.CurvePressureDrops = [p[1] for p in pts]
            self.obj.Thickness = quantity_of(self.thickness)
        self.obj.Direction = self.direction.currentText()


class RotatingPanel(_RegionPanel):
    TITLE = "Rotating Region"
    ICON = "Rotating"
    AXIS_TIP = "A circular edge or a round face of the rotor or the casing: the region turns about its axis"
    SPEED_TIP = "Revolutions per minute"
    REVERSE_TIP = "Turn the other way. By default it turns anticlockwise looking against the axis' direction."
    STILL_TIP = ("Walls inside the region that stand still (a casing, a housing, baffles). Every other wall inside "
                 "it turns with the rotor.")

    def build(self):
        self.region_group()
        g = self.group("Rotation", "What turns, about which axis and how fast")
        self.axis = self.field(g, "Axis", "Axis", "edge or face", "Click a circular edge or a round face",
                               accept_axis(), self.AXIS_TIP, empty="None")
        if self.obj.Axis:
            src, subs = self.obj.Axis
            self.axis.set_items(items_from_links([(src, list(subs))]))
        self.speed = dspin(self.obj.Speed, 0.0, 1e6, 1, self.SPEED_TIP, 100, " rpm")
        g.row("Speed", self.speed, self.SPEED_TIP)
        self.reverse = g.check("Turn the other way", self.REVERSE_TIP, self.obj.Reverse)
        s = self.group("Still walls", "Walls inside the region that do not turn")
        self.still = self.list(s, "StillWalls", "faces", "Click wall faces that stand still",
                               accept_geometry(("face",), "a wall face"), self.STILL_TIP)
        self.still.set_items(items_from_links(self.obj.StillWalls))

    def apply(self):
        if not self.axis.items:
            raise ValueError("Pick a circular edge or a round face for the axis.")
        if self.speed.value() <= 0:
            raise ValueError("Give the rotor a speed.")
        self.apply_region()
        (name, sub), _text = self.axis.items[0]
        self.obj.Axis = (self.doc.getObject(name), [sub])
        self.obj.Speed = self.speed.value()
        self.obj.Reverse = self.reverse.isChecked()
        self.obj.StillWalls = links_from_items(self.doc, self.still.items)


__all__ = ["PorousPanel", "RotatingPanel"]
