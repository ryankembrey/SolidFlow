# SPDX-License-Identifier: LGPL-2.1-or-later
"""Solid body panel: the material a body conducts heat through, and heat made inside it."""

from __future__ import annotations

from ...objects.study import SOLID_MATERIALS, SOLID_NAMES
from .base import TaskPanel
from .parts import SIBox, combo, line_edit

BODY_TIP = "The body heat conducts through. Add or remove bodies in the study settings."
MATERIAL_TIP = "Library materials fill in their properties; choose Custom to type your own"
K_TIP = "Thermal conductivity. Aluminium is about 170 W/(m·K), steel 50, plastics 0.2."
RHO_TIP = "Density; in a steady result only the conductivity matters"
CP_TIP = "Specific heat capacity; in a steady result only the conductivity matters"
POWER_TIP = ("Heat made inside the body, spread evenly through its volume: a chip, a coil, a resistor. "
             "Zero for a body that only conducts.")


class SolidPanel(TaskPanel):
    TITLE = "Solid Body"
    ICON = "Solid"

    def build(self):
        body = getattr(self.obj, "Body", None)
        g = self.group("Material", "What the body is made of")
        name = line_edit(body.Label if body else "—", BODY_TIP)
        name.setReadOnly(True)
        g.row("Body", name, BODY_TIP)
        self.material = combo(SOLID_NAMES, self.obj.Material, MATERIAL_TIP)
        g.row("Material", self.material, MATERIAL_TIP)
        self.k = SIBox(self.obj.ThermalConductivity, "W/m/K", "W/(m·K)", 3, 1e-4, 1e5, K_TIP)
        self.rho = SIBox(self.obj.Density, "kg/m^3", "kg/m³", 1, 1.0, 1e5, RHO_TIP)
        self.cp = SIBox(self.obj.SpecificHeat, "J/kg/K", "J/(kg·K)", 1, 1.0, 1e6, CP_TIP)
        g.row("Conductivity", self.k, K_TIP)
        g.row("Density", self.rho, RHO_TIP)
        g.row("Specific heat", self.cp, CP_TIP)

        h = self.group("Heat source", "Heat made inside the body")
        self.power = SIBox(self.obj.HeatPower, "W", "W", 3, -1e9, 1e9, POWER_TIP)
        h.row("Heat power", self.power, POWER_TIP)
        h.explain("For heat that enters through a surface instead, put a Wall condition with a heat flux or "
                  "heat power on the body's outside faces.")
        self.material.currentTextChanged.connect(self._material_changed)
        self._material_changed(self.material.currentText())

    def _material_changed(self, name):
        custom = name == "Custom"
        for b in (self.rho, self.cp, self.k):
            b.setEnabled(custom)
        values = SOLID_MATERIALS.get(name)
        if values:
            rho, cp, k = values
            self.rho.set_si(rho)
            self.cp.set_si(cp)
            self.k.set_si(k)

    def apply(self):
        if self.k.si() <= 0 or self.rho.si() <= 0 or self.cp.si() <= 0:
            raise ValueError("Conductivity, density and specific heat must be above zero.")
        self.obj.Material = self.material.currentText()
        if self.obj.Material == "Custom":
            self.obj.Density = self.rho.quantity()
            self.obj.SpecificHeat = self.cp.quantity()
            self.obj.ThermalConductivity = self.k.quantity()
        self.obj.HeatPower = self.power.quantity()
        self.obj.Proxy.relabel(self.obj)
