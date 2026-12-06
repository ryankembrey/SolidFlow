# SPDX-License-Identifier: LGPL-2.1-or-later
"""Study settings panel."""

from __future__ import annotations

import os

from PySide import QtCore, QtGui

from ...foam import turbulence as TURB
from ...objects.study import DIRECTIONS, REGIMES, TIME_MODES, TURBULENCE_MODELS, is_external
from .base import TaskPanel
from .parts import Switch, combo, dspin, line_edit, push_button, spin, temperature_box

NAME_TIP = "Name of the study"
REGIME_TIP = ("Turbulent suits most engineering flows. Laminar is for slow, viscous flow "
              "(Reynolds number below about 2000).")
MODEL_TIP = "How turbulence is modelled. k-ω SST suits most flows; hover over a model for when to pick it."
TIME_TIPS = {"Steady": "The flow as it settles: one answer, reached by iterating",
             "Transient": "The flow followed in time: start-up, pulsing inflow, vortex shedding, filling"}
END_TIP = "How long to follow the flow, in seconds of real time"
COURANT_TIP = ("The time step adapts so the flow crosses at most this many cells per step. 1 is safe; up to 5 "
               "suits k-ω SST and k-ε; keep 1 for LES and DES.")
SAVES_TIP = "Results are saved this many times, evenly over the run; plots can show each one"
AVERAGE_TIP = ("Average velocity and pressure over time from this moment on (after the start-up has passed). "
               "Goals then report their average over the same stretch.")
CONC_TIP = ("Follow something the flow carries without changing it: dye, a gas, smoke, a contaminant. "
            "Each inlet then says how much of it comes in.")
CONC_NAME_TIP = "What is tracked, e.g. Dye, CO₂, Smoke: plots and goals use this name"
DIFF_TIP = ("How fast it spreads on its own, m²/s: about 1e-9 for something dissolved in water, 2e-5 for a gas "
            "in air. In turbulent flow, turbulence mixes it far faster anyway.")
HEAT_TIP = ("Solve for temperature: heated or cooled walls, fluid flowing in warmer or colder, "
            "natural convection")
T0_TIP = ("Temperature of the fluid at the start; also of the surroundings: the free stream round a "
          "body, and anything flowing back in through an outlet")
CONDUCTION_TIP = ("Heat also flows through the solid parts (conjugate heat transfer): each body gets a "
                  "material under Solid Bodies, and can make heat of its own. The mesh then fills the "
                  "bodies as well as the fluid.")
CONDUCTION_OFF_TIP = ("Conduction through the bodies works for internal flow so far. Heat the bodies' "
                      "surfaces with Wall conditions instead.")
GRAVITY_TIP = ("Buoyancy: warm fluid rises and cool fluid sinks (natural convection). Needed when there "
               "is little or no forced flow. The direction is the way gravity pulls; in most CAD models "
               "down is −Z.")
TOL_TIP = "The run finishes when every goal stays within this band. Smaller is more exact but takes longer."
MAXIT_TIP = "Safety limit: the run stops here even if the goals are still moving"
CORES_TIP = "Processor cores to use. Automatic picks a number that suits the mesh size."
OPEN_TIP = "Show the OpenFOAM case in your file manager"


class StudyPanel(TaskPanel):
    TITLE = "Study"
    ICON = "Study"

    def build(self):
        external = is_external(self.obj)
        g = self.group("Study", "The name of the study and the kind of flow")
        self.name = line_edit(self.obj.Label, NAME_TIP)
        g.row("Name", self.name, NAME_TIP)
        self.regime = combo(REGIMES, self.obj.FlowRegime, REGIME_TIP)
        g.row("Flow", self.regime, REGIME_TIP)
        self.model = combo(TURBULENCE_MODELS, self.obj.TurbulenceModel, MODEL_TIP)
        for i, label in enumerate(TURBULENCE_MODELS):
            self.model.setItemData(i, TURB.model_of(label).tip, QtCore.Qt.ToolTipRole)
        self.model_row = g.row("Turbulence model", self.model, MODEL_TIP)
        self.regime.currentTextChanged.connect(self._regime_changed)
        self._regime_changed(self.regime.currentText())

        t = self.group("Time", "Steady or followed in time")
        self.time_mode = Switch(TIME_MODES, TIME_TIPS)
        self.time_mode.set_value(self.obj.TimeMode)
        t.wide(self.time_mode)
        self.end = dspin(self.obj.EndTime, 1e-6, 1e6, 4, END_TIP, 0.1, " s")
        self.time_rows = [t.row("End time", self.end, END_TIP)]
        self.courant = dspin(self.obj.MaxCourant, 0.1, 20, 1, COURANT_TIP, 0.5)
        self.time_rows.append(t.row("Courant number", self.courant, COURANT_TIP))
        self.saves = spin(self.obj.Saves, 1, 2000, SAVES_TIP)
        self.time_rows.append(t.row("Saves", self.saves, SAVES_TIP))
        self.avg_from = dspin(self.obj.AverageFrom, 0, 1e6, 4, AVERAGE_TIP, 0.1, " s")
        avg = t.check_row("Time averages from", self.avg_from, AVERAGE_TIP, self.obj.TimeAverages)
        self.averages = avg.check
        self.time_rows.append(avg)
        self.time_mode.changed.connect(self._time_changed)

        self.heat = self.group("Heat transfer", HEAT_TIP, checkable=True, checked=self.obj.HeatTransfer)
        self.t0 = temperature_box(self.obj.InitialTemperature, T0_TIP)
        self.heat.row("Free-stream temperature" if external else "Fluid temperature", self.t0, T0_TIP)
        self.conduction = self.heat.check("Conduction through the bodies",
                                          CONDUCTION_OFF_TIP if external else CONDUCTION_TIP,
                                          self.obj.SolidConduction)
        if external:
            self.conduction.setEnabled(False)
        self.gdir = combo(list(DIRECTIONS), self.obj.GravityDirection, GRAVITY_TIP)
        row = self.heat.check_row("Gravity", self.gdir, GRAVITY_TIP, self.obj.Gravity)
        self.gravity = row.check

        self.conc = self.group("Concentration", CONC_TIP, checkable=True, checked=self.obj.TrackConcentration)
        self.conc_name = line_edit(self.obj.ConcentrationName, CONC_NAME_TIP)
        self.conc.row("Name", self.conc_name, CONC_NAME_TIP)
        self.diffusivity = line_edit(f"{self.obj.Diffusivity:.3g}", DIFF_TIP)
        self.conc.row("Diffusivity (m²/s)", self.diffusivity, DIFF_TIP)

        s = self.group("Finishing the run", "When the solver stops, and how many cores it uses")
        self.tol = dspin(self.obj.GoalTolerance, 0.01, 10, 2, TOL_TIP, 0.1, " %")
        self.steady_rows = [s.row("Goals settle within", self.tol, TOL_TIP)]
        self.maxit = spin(self.obj.MaxIterations, 50, 100000, MAXIT_TIP, 100)
        self.steady_rows.append(s.row("Iteration limit", self.maxit, MAXIT_TIP))
        self.cores = spin(self.obj.Cores, 0, max(1, os.cpu_count() or 1), CORES_TIP, special="Automatic")
        s.row("Cores", self.cores, CORES_TIP)

        self._time_changed(self.time_mode.value())

        c = self.group("Case", "Where the OpenFOAM case is written, and how far it got")
        c.note(f"State: {self.obj.State}"
               + (f" — {self.obj.LastCellCount:,} cells, {self.obj.LastIterations} iterations"
                  if self.obj.LastCellCount else ""))
        if self.obj.CaseFolder:
            path = c.note(self.obj.CaseFolder)
            path.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            folder = self.obj.CaseFolder
            c.wide(push_button("Open Case Folder", OPEN_TIP, lambda: QtGui.QDesktopServices.openUrl(
                QtCore.QUrl.fromLocalFile(folder))))
        else:
            c.note("Not written yet")
            c.explain("The OpenFOAM case is written next to your .FCStd file when the study first runs.")

    def _regime_changed(self, text):
        self.model_row.set_visible(text == REGIMES[0])

    def _time_changed(self, mode):
        """Transient shows its time rows and hides the steady run's; LES and DES are offered
        only for transient runs."""
        transient = mode == TIME_MODES[1]
        for r in self.time_rows:
            r.set_visible(transient)
        for r in getattr(self, "steady_rows", []):
            r.set_visible(not transient)
        model = self.model.model()
        for i, label in enumerate(TURBULENCE_MODELS):
            item = model.item(i)
            if item is not None:
                item.setEnabled(transient or not TURB.model_of(label).transient_only)
        if not transient and TURB.model_of(self.model.currentText()).transient_only:
            self.model.setCurrentText(TURB.MODELS[TURB.DEFAULT].label)

    def apply(self):
        model = TURB.model_of(self.model.currentText())
        transient = self.time_mode.value() == TIME_MODES[1]
        if self.regime.currentText() == REGIMES[0] and model.transient_only and not transient:
            raise ValueError(f"{model.label} needs a transient run. Choose a model such as k-ω SST for a "
                             "steady run.")
        try:
            diffusivity = float(self.diffusivity.text().strip().replace(",", "."))
        except ValueError:
            raise ValueError("The diffusivity must be a number in m²/s, such as 1e-9.") from None
        if diffusivity < 0:
            raise ValueError("The diffusivity cannot be negative.")
        self.obj.TrackConcentration = self.conc.isChecked()
        self.obj.ConcentrationName = self.conc_name.text().strip() or "Concentration"
        self.obj.Diffusivity = diffusivity
        self.obj.Label = self.name.text().strip() or "Study"
        self.obj.FlowRegime = self.regime.currentText()
        self.obj.TurbulenceModel = self.model.currentText()
        self.obj.TimeMode = self.time_mode.value()
        self.obj.EndTime = self.end.value()
        self.obj.MaxCourant = self.courant.value()
        self.obj.Saves = self.saves.value()
        self.obj.TimeAverages = self.averages.isChecked()
        self.obj.AverageFrom = self.avg_from.value()
        self.obj.HeatTransfer = self.heat.isChecked()
        self.obj.InitialTemperature = self.t0.value()
        self.obj.SolidConduction = self.conduction.isChecked()
        if self.obj.HeatTransfer and self.obj.SolidConduction:
            from ...objects.study import ensure_solids

            ensure_solids(self.obj)
        self.obj.Gravity = self.gravity.isChecked()
        self.obj.GravityDirection = self.gdir.currentText()
        self.obj.GoalTolerance = self.tol.value()
        self.obj.MaxIterations = self.maxit.value()
        self.obj.Cores = self.cores.value()
