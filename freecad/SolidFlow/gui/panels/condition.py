# SPDX-License-Identifier: LGPL-2.1-or-later
"""Boundary condition panel: one tool, a type list, and the value that type needs."""

from __future__ import annotations

from PySide import QtWidgets

from ...foam import spec as S
from ...objects.study import (conditions, has_heat, is_external, is_transient, make_condition, study_of,
                               tracks_concentration)
from .base import FRESH, TaskPanel, accept_geometry, items_from_links, links_from_items, remove_object
from .parts import PointTable, SIBox, help_tip, combo, dspin, push_button, quantity_box, quantity_of, temperature_box

HELP = {
    S.INLET_VELOCITY: "Fluid enters at this speed, square to the opening.",
    S.INLET_VOLUME_FLOW: "Fluid enters at this volume flow rate, spread evenly over the opening. "
                         "Type units you like, e.g. 12 L/min.",
    S.INLET_MASS_FLOW: "Fluid enters at this mass flow rate, spread evenly over the opening.",
    S.INLET_PRESSURE: "The total pressure here is held at this value; the flow rate follows from it.",
    S.OUTLET_PRESSURE: "The static pressure here is held at this value (0 = the reference pressure). "
                       "This is the usual outlet.",
    S.OUTLET_OUTFLOW: "Flow leaves without being forced. Only use this when another opening fixes the "
                      "pressure.",
    S.WALL: "Fluid sticks to the wall (no-slip). Every face without a condition is already a wall.",
    S.SLIP_WALL: "Fluid slides along the wall without friction.",
    S.SYMMETRY: "A flat plane of symmetry: nothing crosses it. Must be flat.",
}

THERMAL_HELP = {
    S.ADIABATIC: "No heat crosses the wall (perfect insulation). Walls without a condition are adiabatic.",
    S.WALL_TEMPERATURE: "The wall is held at this temperature.",
    S.HEAT_FLUX: "This much heat per square metre enters the fluid (negative: the wall takes heat out).",
    S.HEAT_POWER: "This much heat in total enters the fluid through these faces, spread over their area "
                  "(negative: cooling).",
    S.CONVECTION: "The wall loses or gains heat to surroundings at the ambient temperature, through the "
                  "heat transfer coefficient (still air: 5–10 W/(m²·K); a fan: 20–100).",
}


class ConditionPanel(TaskPanel):
    TITLE = "Boundary Condition"
    ICON = "BoundaryCondition"

    FACES_TIP = ("Lids (openings) for inlets and outlets, or wall faces. Click one again to take it "
                 "out; Delete removes the highlighted rows.")
    TYPE_TIP = "What happens at the selected faces"
    V_TIP = "Speed into the part, square to the opening"
    Q_TIP = "Volume flow rate; type the units you like, e.g. 12 L/min or 0.2 l/s"
    M_TIP = "Mass flow rate, e.g. 0.5 kg/s"
    P_TIP = "Gauge pressure, e.g. 0 Pa or 2 bar"
    TI_TIP = "How turbulent the incoming flow is. 5 % suits flow from a pipe or fan; 1 % very calm flow."
    WALL_TIP = "What the wall does with heat"
    T_TIP = "Temperature, in °C"
    FLUX_TIP = "Heat flux into the fluid, e.g. 500 W/m²; negative to cool"
    POWER_TIP = "Total heat into the fluid through these faces, e.g. 15 W; negative to cool"
    CONC_TIP = "How much of the tracked substance the incoming fluid carries, percent"
    VARY_TIP = ("How the value changes over the run: Constant, Ramp up from nothing (a gentle start), Sine "
                "(a pulsing flow), or a Table of your own points")
    RAMP_TIP = "Seconds from nothing to the full value; it then stays there"
    AMP_TIP = "How far the value swings either way, as a percentage of it"
    FREQ_TIP = "Cycles per second"
    PULSE_RATE_TIP = "Pulse train: pulses a minute. The value above is the peak of each pulse."
    PULSE_ON_TIP = ("Pulse train: the part of each cycle that flows; between pulses there is no flow. A half-sine "
                    "pulse moves peak × flowing time × 2/π (a square one peak × flowing time).")
    PULSE_SHAPE_TIP = "Half-sine: each pulse rises and falls smoothly. Square: on and off."
    PWALL_TIP = "Particles that reach this wall stick to it, or bounce off"
    REST_TIP = "Bounce: the share of its speed across the wall a particle keeps (1: no loss)"
    CHARGE_TIP = ("Uncharged: an insulator with no charge on it. Grounded: conductive or anti-static, at 0 V. "
                  "Charged: held at a surface voltage, which pulls or pushes charged particles.")
    VOLT_TIP = ("The surface voltage, as a field meter reads it. Rubbed plastics can reach several kV, of either "
                "sign. Openings are at 0 V.")
    TABLE_TIP = ("The value at each time, as a multiple of the value above (1 = the value, 0.5 = half). "
                 "Between points it changes in a straight line; before the first and after the last it holds.")
    HTC_TIP = "Heat transfer coefficient between the wall and the surroundings"

    def build(self):
        study = study_of(self.obj)
        external = is_external(study)
        sel = self.group("Faces", "Where the condition applies")
        self.refs = self.list(sel, "References", "faces", "Click lids or wall faces",
                              accept_geometry(("face", "lid")), self.FACES_TIP)
        self.refs.set_items(items_from_links(self.obj.References))

        kind = self.group("Type", "What kind of condition this is")
        types = [t for t in S.BC_TYPES if not external or t in (S.WALL, S.SLIP_WALL, S.SYMMETRY)]
        self.type = combo(types, self.obj.ConditionType, self.TYPE_TIP)
        kind.row("Condition", self.type, self.TYPE_TIP)

        self.value_box = self.group("Value", "How much flows in, or the pressure held")
        self.velocity = quantity_box(self.obj.Velocity, "m/s", self.V_TIP, minimum=0)
        self.volume = quantity_box(self.obj.VolumeFlowRate, "m^3/s", self.Q_TIP, minimum=0)
        self.mass = quantity_box(self.obj.MassFlowRate, "kg/s", self.M_TIP, minimum=0)
        self.pressure = quantity_box(self.obj.Pressure, "Pa", self.P_TIP)
        self.rows = {"v": self.value_box.row("Velocity", self.velocity, self.V_TIP),
                     "q": self.value_box.row("Volume flow rate", self.volume, self.Q_TIP),
                     "m": self.value_box.row("Mass flow rate", self.mass, self.M_TIP),
                     "p": self.value_box.row("Pressure", self.pressure, self.P_TIP)}

        self.conc_on = tracks_concentration(study)
        self.conc_box = self.group(study.ConcentrationName if self.conc_on else "Concentration",
                                   "How much of the tracked substance comes in")
        self.concentration = dspin(self.obj.Concentration, 0, 100, 3, self.CONC_TIP, 1, " %")
        self.conc_box.row("Concentration", self.concentration, self.CONC_TIP)

        self.transient = is_transient(study)
        from ...objects.regions import particle_injections

        self.particles_on = bool(particle_injections(study))
        self.time_box = self.group("Change in time", "How the value changes during a transient run")
        self.vary = combo(list(S.PROFILES), self.obj.TimeVariation, self.VARY_TIP)
        self.time_box.row("Value", self.vary, self.VARY_TIP)
        self.ramp = dspin(self.obj.RampTime, 1e-6, 1e6, 4, self.RAMP_TIP, 0.1, " s")
        self.amplitude = dspin(self.obj.Amplitude, 0, 1000, 1, self.AMP_TIP, 5, " %")
        self.frequency = dspin(self.obj.Frequency, 1e-6, 1e6, 4, self.FREQ_TIP, 0.5, " Hz")
        self.table = PointTable(("Time (s)", "× value"), list(zip(self.obj.TableTimes, self.obj.TableFactors))
                                or [(0.0, 0.0), (1.0, 1.0)], self.TABLE_TIP)
        self.time_rows = {S.PROFILE_RAMP: [self.time_box.row("Ramp time", self.ramp, self.RAMP_TIP)],
                          S.PROFILE_SINE: [self.time_box.row("Swing", self.amplitude, self.AMP_TIP),
                                           self.time_box.row("Frequency", self.frequency, self.FREQ_TIP)],
                          S.PROFILE_TABLE: [self.time_box.wide(self.table, self.TABLE_TIP)]}
        self.pulse_rate = dspin(getattr(self.obj, "PulseRate", 15.0), 1e-3, 1e5, 2, self.PULSE_RATE_TIP, 1, " /min")
        self.pulse_on = dspin(getattr(self.obj, "PulseOn", 40.0), 0.1, 100.0, 1, self.PULSE_ON_TIP, 5, " %")
        self.pulse_shape = combo(list(S.PULSE_SHAPES), getattr(self.obj, "PulseShape", S.PULSE_SHAPES[0]),
                                 self.PULSE_SHAPE_TIP)
        self.time_rows[S.PROFILE_PULSE] = [self.time_box.row("Pulses", self.pulse_rate, self.PULSE_RATE_TIP),
                                           self.time_box.row("Flowing", self.pulse_on, self.PULSE_ON_TIP),
                                           self.time_box.row("Shape", self.pulse_shape, self.PULSE_SHAPE_TIP)]

        self.particle_box = self.group("Particles and charge",
                                       "What particles do at this wall, and the wall's electric charge")
        self.particle_wall = combo(["Stick", "Bounce"], getattr(self.obj, "ParticleWall", "Stick"),
                                   self.PWALL_TIP)
        self.particle_box.row("Particles", self.particle_wall, self.PWALL_TIP)
        self.restitution = dspin(getattr(self.obj, "Restitution", 0.8), 0.0, 1.0, 2, self.REST_TIP, 0.1)
        self.rest_row = self.particle_box.row("Restitution", self.restitution, self.REST_TIP)
        self.charge = combo(["Uncharged", "Grounded", "Charged"], getattr(self.obj, "WallCharge", "Uncharged"),
                            self.CHARGE_TIP)
        self.particle_box.row("Charge", self.charge, self.CHARGE_TIP)
        self.voltage = dspin(getattr(self.obj, "SurfaceVoltage", 1.0), -1000.0, 1000.0, 3, self.VOLT_TIP, 0.5, " kV")
        self.volt_row = self.particle_box.row("Surface voltage", self.voltage, self.VOLT_TIP)
        for w in (self.particle_wall, self.charge):
            w.currentTextChanged.connect(lambda *_: self._type_changed(self.type.currentText()))
        self.vary.currentTextChanged.connect(lambda *_: self._type_changed(self.type.currentText()))

        self.turb_box = self.group("Incoming turbulence", "How turbulent the fluid coming in is")
        self.intensity = dspin(self.obj.TurbulenceIntensity, 0.1, 50.0, 1, self.TI_TIP, 0.5, " %")
        self.turb_box.row("Intensity", self.intensity, self.TI_TIP)

        self.heat_on = has_heat(study)
        self.heat_box = self.group("Heat", "Temperature or heat at these faces")
        self.thermal = combo(list(S.WALL_THERMAL_TYPES), self.obj.Thermal, self.WALL_TIP)
        self.temperature = temperature_box(self.obj.Temperature, self.T_TIP)
        self.flux = SIBox(self.obj.HeatFlux, "W/m^2", "W/m²", 2, -1e9, 1e9, self.FLUX_TIP)
        self.power = SIBox(self.obj.HeatPower, "W", "W", 3, -1e9, 1e9, self.POWER_TIP)
        self.htc = SIBox(self.obj.HeatTransferCoefficient, "W/m^2/K", "W/(m²·K)", 2, 0.0, 1e8, self.HTC_TIP)
        hb = self.heat_box
        self.heat_rows = {"kind": hb.row("Wall", self.thermal, self.WALL_TIP)}
        self.heat_rows["t"] = hb.row("Temperature", self.temperature, self.T_TIP)
        self.heat_rows["q"] = hb.row("Heat flux", self.flux, self.FLUX_TIP)
        self.heat_rows["P"] = hb.row("Heat power", self.power, self.POWER_TIP)
        self.heat_rows["h"] = hb.row("Coefficient", self.htc, self.HTC_TIP)
        self.temp_label = self.heat_rows["t"].label

        self.thermal.currentTextChanged.connect(lambda *_: self._type_changed(self.type.currentText()))
        self.type.currentTextChanged.connect(self._type_changed)
        self._type_changed(self.type.currentText())

        # A new condition can be followed by more without closing the panel (as Solid
        # Design's and SolidWorks' constraint lists work): Add keeps this one and starts the
        # next; the list shows what has been added.
        self._show_fluid(study)
        self.first = self.obj
        self.added = []
        self._skip_apply = False
        if self.obj.Name in FRESH:
            more = self.group("Add another", "Keep this condition and set up the next one")
            more.wide(push_button("Add", self.ADD_TIP, self.add_another))
            self.added_list = QtWidgets.QListWidget()
            self.added_list.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
            self.added_list.setMaximumHeight(110)
            self.added_row = more.wide(self.added_list, "The conditions added so far")
            self.added_row.set_visible(False)
            more.explain("Add (Ctrl+Enter) keeps this condition and clears the faces for the next. OK keeps "
                         "them all (and the one being set up, if it has faces); Cancel keeps none.")
            import FreeCADGui
            from PySide import QtGui

            self._add_key = QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Return"), FreeCADGui.getMainWindow())
            self._add_key.activated.connect(self.add_another)

    ADD_TIP = "Keep this condition and start another (an outlet, a wall…) in the same panel (Ctrl+Enter)"

    def add_another(self):
        """Keep the condition being set up and start the next one, with the same settings
        (after an inlet, an outlet if the study has none yet) and no faces."""
        try:
            self.apply()
        except ValueError as exc:
            self.show_error(str(exc))
            return
        self.show_error("")
        self.added.append(self.obj)
        FRESH.discard(self.obj.Name)
        self.added_list.addItem(f"{self.obj.Label}  ·  {self.refs_text()}")
        self.added_row.set_visible(True)
        t = self.type.currentText()
        study = study_of(self.obj)
        has_outlet = any(c.ConditionType in (S.OUTLET_PRESSURE, S.OUTLET_OUTFLOW) for c in conditions(study))
        if t in S.INLET_TYPES and not has_outlet and S.OUTLET_PRESSURE in [self.type.itemText(i)
                                                                          for i in range(self.type.count())]:
            t = S.OUTLET_PRESSURE
        new = make_condition(study, t, [])
        FRESH.add(new.Name)
        self.obj = new
        self.type.setCurrentText(t)
        self.refs.set_items([])
        self._preview()
        self.activate(self.refs)

    def refs_text(self):
        return ", ".join(t for _p, t in self.refs.items)

    def _show_fluid(self, study):
        """The fluid region, faintly, while conditions are picked: what the fluid touches."""
        self._fluid_was = None
        fv = getattr(study, "FluidVolume", None)
        if fv is None or not getattr(fv, "Sealed", False) or fv.Shape.isNull() or is_external(study):
            return
        vo = fv.ViewObject
        self._fluid_was = (vo.Visibility, vo.Transparency)
        vo.Transparency = 88
        vo.Visibility = True

    def on_close(self):
        key = getattr(self, "_add_key", None)
        if key is not None:
            key.setEnabled(False)
            key.deleteLater()
            self._add_key = None
        if getattr(self, "_fluid_was", None):
            fv = study_of(self.first).FluidVolume
            try:
                fv.ViewObject.Visibility, fv.ViewObject.Transparency = self._fluid_was
            except Exception:  # noqa: BLE001
                pass

    def accept(self):
        ok = self._accept()
        if ok is True:
            self._closing_goal()
        return ok

    def _closing_goal(self):
        """The study's first goal comes by itself: once it has an inlet and an outlet, a
        pressure drop between them."""
        from ...objects.study import default_goal, goals

        try:
            study = study_of(self.first)
            if study is None or goals(study):
                return False
            doc = study.Document
            doc.openTransaction("Add goal")
            g = default_goal(study)
            doc.commitTransaction()
            if g is not None:
                import FreeCADGui

                FreeCADGui.getMainWindow().statusBar().showMessage(
                    "Added a goal: the pressure drop from the inlet to the outlet.", 8000)
                return True
        except Exception:  # noqa: BLE001 - a goal made for you is a convenience, never a failure
            pass
        return False

    def _accept(self):
        if self.added and not self.refs.items and not self._closing:
            # nothing picked for the next one: keep the ones added, drop the empty one
            stray = self.obj
            self.obj = self.added[-1]
            FRESH.discard(stray.Name)
            remove_object(stray)
            self._skip_apply = True
        return super().accept()

    def reject(self):
        if self.added and not self._closing:
            # Cancel keeps none: the ones made in this panel go with the transaction, and the
            # first (made before the panel opened) is taken away as a new object
            for o in self.added[1:] + [self.obj]:
                FRESH.discard(getattr(o, "Name", ""))
            self.obj = self.first
            FRESH.add(self.first.Name)
        return super().reject()

    def picks_changed(self):
        self._preview()

    def _preview(self):
        """Show the condition as it is set: its colour and its flow arrows."""
        try:
            # only what really changed: an unchanged write still marks a solved study out of date
            if self.obj.ConditionType != self.type.currentText():
                self.obj.ConditionType = self.type.currentText()
            refs = links_from_items(self.doc, self.refs.items)
            if _links_key(refs) != _links_key(self.obj.References):
                self.obj.References = refs
        except Exception:  # noqa: BLE001 - a preview never stops the panel
            pass
        self._check_contact()

    def _check_contact(self):
        """Say if a picked face isn't against the fluid (as the last leak check found it):
        the condition is used on exactly the faces picked, so it would act nowhere."""
        from ...geometry import fluid as G

        study = study_of(self.obj)
        fv = getattr(study, "FluidVolume", None) if study else None
        fluid = fv.Shape if fv is not None and getattr(fv, "Sealed", False) else None
        away = []
        if fluid is not None and not fluid.isNull():
            for (name, sub), text in self.refs.items:
                o = self.doc.getObject(name)
                if o is None or not sub.startswith("Face"):
                    continue
                try:
                    if not G.touches_fluid(fluid, o.Shape.getElement(sub)):
                        away.append(text)
                except Exception:  # noqa: BLE001
                    continue
        self.show_warning(
            ("The fluid doesn't touch " + ", ".join(away) + ", so the condition would act nowhere there. "
             "Pick a face the fluid is against, or put a Lid over an opening and pick the lid.")
            if away else "")

    def _type_changed(self, t):
        self._preview()
        help_tip(self.type, self.TYPE_TIP, HELP.get(t, ""))
        show = {"v": t == S.INLET_VELOCITY, "q": t == S.INLET_VOLUME_FLOW, "m": t == S.INLET_MASS_FLOW,
                "p": t in S.PRESSURE_TYPES}
        for key, row in self.rows.items():
            row.set_visible(show[key])
        self.value_box.setVisible(any(show.values()))
        varies = self.transient and t in S.INLET_TYPES + S.PRESSURE_TYPES
        self.time_box.setVisible(varies)
        for kind, rows in self.time_rows.items():
            for row in rows:
                row.set_visible(varies and self.vary.currentText() == kind)
        self.turb_box.setVisible(t in S.INLET_TYPES)
        walls = t in (S.WALL, S.SLIP_WALL) and self.particles_on
        self.particle_box.setVisible(walls)
        self.rest_row.set_visible(walls and self.particle_wall.currentText() == "Bounce")
        self.volt_row.set_visible(walls and self.charge.currentText() == "Charged")
        self.conc_box.setVisible(self.conc_on and t in S.INLET_TYPES)
        self._heat_rows(t)

    def _heat_rows(self, t):
        wall = t == S.WALL
        kind = self.thermal.currentText()
        show = {"kind": wall,
                "t": t in S.INLET_TYPES or (wall and kind in (S.WALL_TEMPERATURE, S.CONVECTION)),
                "q": wall and kind == S.HEAT_FLUX, "P": wall and kind == S.HEAT_POWER,
                "h": wall and kind == S.CONVECTION}
        self.temp_label.setText({S.CONVECTION: "Ambient temperature"}.get(kind, "Wall temperature")
                                if wall else "Inflow temperature")
        help_tip(self.thermal, self.WALL_TIP, THERMAL_HELP.get(kind, ""))
        for key, row in self.heat_rows.items():
            row.set_visible(show[key])
        self.heat_box.setVisible(self.heat_on and any(show.values()))

    def apply(self):
        if self._skip_apply:
            return
        if not self.refs.items:
            raise ValueError("Pick the lid or faces this condition applies to.")
        t = self.type.currentText()
        if t == S.INLET_VELOCITY and quantity_of(self.velocity).Value <= 0:
            raise ValueError("The inlet velocity must be above zero.")
        if t == S.INLET_VOLUME_FLOW and quantity_of(self.volume).Value <= 0:
            raise ValueError("The volume flow rate must be above zero.")
        if t == S.INLET_MASS_FLOW and quantity_of(self.mass).Value <= 0:
            raise ValueError("The mass flow rate must be above zero.")
        self.obj.ConditionType = t
        self.obj.References = links_from_items(self.doc, self.refs.items)
        self.obj.Velocity = quantity_of(self.velocity)
        self.obj.VolumeFlowRate = quantity_of(self.volume)
        self.obj.MassFlowRate = float(quantity_of(self.mass).getValueAs("kg/s"))
        self.obj.Pressure = quantity_of(self.pressure)
        self.obj.TurbulenceIntensity = self.intensity.value()
        self.obj.Concentration = self.concentration.value()
        self.obj.TimeVariation = self.vary.currentText()
        self.obj.RampTime = self.ramp.value()
        self.obj.Amplitude = self.amplitude.value()
        self.obj.Frequency = self.frequency.value()
        self.obj.PulseRate, self.obj.PulseOn = self.pulse_rate.value(), self.pulse_on.value()
        self.obj.PulseShape = self.pulse_shape.currentText()
        self.obj.ParticleWall, self.obj.Restitution = self.particle_wall.currentText(), self.restitution.value()
        self.obj.WallCharge, self.obj.SurfaceVoltage = self.charge.currentText(), self.voltage.value()
        if self.vary.currentText() == S.PROFILE_TABLE:
            pts = self.table.points()
            if len(pts) < 2:
                raise ValueError("The table needs at least two points.")
            self.obj.TableTimes = [p[0] for p in pts]
            self.obj.TableFactors = [p[1] for p in pts]
        self.obj.Thermal = self.thermal.currentText()
        self.obj.Temperature = self.temperature.value()
        self.obj.HeatFlux = self.flux.quantity()
        self.obj.HeatPower = self.power.quantity()
        self.obj.HeatTransferCoefficient = self.htc.quantity()
        self.obj.Proxy.relabel(self.obj)


def _links_key(links) -> list:
    """A LinkSubList in a form that compares: [(object name, (sub, …)), …]."""
    out = []
    for o, subs in links or []:
        subs = (subs,) if isinstance(subs, str) else tuple(subs or ())
        out.append((getattr(o, "Name", o), subs))
    return out
