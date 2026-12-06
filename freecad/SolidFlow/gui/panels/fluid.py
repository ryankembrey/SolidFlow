# SPDX-License-Identifier: LGPL-2.1-or-later
"""Fluid panel: pick from the library or type your own properties."""

from __future__ import annotations

import FreeCAD

from ...objects.study import FLUID_NAMES, FLUIDS, THERMAL, has_heat, study_of
from .base import TaskPanel
from .parts import SIBox, ViscosityBox, combo, quantity_box, quantity_of, set_quantity

MATERIAL_TIP = "Library fluids fill in their properties; choose Custom to type your own"
RHO_TIP = "Density of the fluid"
MU_TIP = "Dynamic viscosity. Water at 20 °C is about 1.0 mPa·s, air about 0.018 mPa·s."
CP_TIP = "Specific heat capacity. Water is about 4180 J/(kg·K), air about 1007."
K_TIP = "Thermal conductivity. Water is about 0.6 W/(m·K), air about 0.026."
BETA_TIP = ("How much the fluid expands as it warms, per kelvin; it drives natural convection. "
            "For a gas it is 1 / absolute temperature (0.0034 at 20 °C).")


class FluidPanel(TaskPanel):
    TITLE = "Fluid"
    ICON = "Fluid"

    def build(self):
        g = self.group("Fluid", "What flows through the part")
        self.material = combo(FLUID_NAMES, self.obj.Material, MATERIAL_TIP)
        g.row("Material", self.material, MATERIAL_TIP)
        self.rho = quantity_box(self.obj.Density, "kg/m^3", RHO_TIP, minimum=0)
        g.row("Density", self.rho, RHO_TIP)
        self.mu = ViscosityBox(self.obj.DynamicViscosity, MU_TIP)
        g.row("Dynamic viscosity", self.mu, MU_TIP)

        study = study_of(self.obj)
        self.heat = has_heat(study) if study else False
        h = self.group("Heat", "How the fluid stores, conducts and is moved by heat")
        self.cp = SIBox(self.obj.SpecificHeat, "J/kg/K", "J/(kg·K)", 1, 1.0, 1e6, CP_TIP)
        self.k = SIBox(self.obj.ThermalConductivity, "W/m/K", "W/(m·K)", 4, 1e-4, 1e4, K_TIP)
        self.beta = SIBox(self.obj.ThermalExpansion, "1/K", "1/K", 6, 0.0, 1.0, BETA_TIP)
        h.row("Specific heat", self.cp, CP_TIP)
        h.row("Conductivity", self.k, K_TIP)
        h.row("Thermal expansion", self.beta, BETA_TIP)
        h.setVisible(self.heat)
        if self.heat:
            h.explain("Properties are held constant; with gravity on, density varies with temperature "
                      "through the thermal expansion only (Boussinesq).")
        else:
            g.explain("The flow is treated as incompressible at constant temperature. Switch on heat "
                      "transfer in the study settings to solve for temperature.")
        self.material.currentTextChanged.connect(self._material_changed)
        self._material_changed(self.material.currentText())

    def _material_changed(self, name):
        custom = name == "Custom"
        for b in (self.rho, self.mu, self.cp, self.k, self.beta):
            b.setEnabled(custom)
        if not custom:
            rho, mu = FLUIDS[name]
            set_quantity(self.rho, FreeCAD.Units.Quantity(f"{rho} kg/m^3"))
            set_quantity(self.mu, FreeCAD.Units.Quantity(f"{mu} Pa*s"))
            cp, k, beta = THERMAL[name]
            self.cp.set_si(cp)
            self.k.set_si(k)
            self.beta.set_si(beta)

    def apply(self):
        rho = quantity_of(self.rho)
        mu = quantity_of(self.mu)
        if rho.Value <= 0 or mu.Value <= 0:
            raise ValueError("Density and viscosity must be above zero.")
        self.obj.Material = self.material.currentText()
        if self.obj.Material == "Custom":
            if self.cp.si() <= 0 or self.k.si() <= 0:
                raise ValueError("Specific heat and conductivity must be above zero.")
            self.obj.Density = rho
            self.obj.DynamicViscosity = mu
            self.obj.SpecificHeat = self.cp.quantity()
            self.obj.ThermalConductivity = self.k.quantity()
            self.obj.ThermalExpansion = self.beta.quantity()
            self.obj.Label = "Fluid: Custom"
