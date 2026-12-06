# SPDX-License-Identifier: LGPL-2.1-or-later
"""Plain-data description of a flow study, independent of the FreeCAD document.

The document objects build a :class:`CaseSpec`; the case writer turns it into an
OpenFOAM case. Tests build specs directly. All values are SI (metres, Pa, m/s,
kg/s, m³/s) unless the field name says otherwise.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Boundary condition types ------------------------------------------------------------
INLET_VELOCITY = "Inlet Velocity"
INLET_VOLUME_FLOW = "Inlet Volume Flow"
INLET_MASS_FLOW = "Inlet Mass Flow"
INLET_PRESSURE = "Inlet Total Pressure"
OUTLET_PRESSURE = "Outlet Static Pressure"
OUTLET_OUTFLOW = "Outlet Outflow"
WALL = "Wall"
SLIP_WALL = "Slip Wall"
SYMMETRY = "Symmetry"

BC_TYPES = (INLET_VELOCITY, INLET_VOLUME_FLOW, INLET_MASS_FLOW, INLET_PRESSURE,
            OUTLET_PRESSURE, OUTLET_OUTFLOW, WALL, SLIP_WALL, SYMMETRY)
INLET_TYPES = (INLET_VELOCITY, INLET_VOLUME_FLOW, INLET_MASS_FLOW, INLET_PRESSURE)
PRESSURE_TYPES = (INLET_PRESSURE, OUTLET_PRESSURE)

# Goal types ---------------------------------------------------------------------------
GOAL_SURFACE_AVERAGE = "Surface Average"
GOAL_FLOW_RATE = "Flow Rate"
GOAL_FORCE = "Force"
GOAL_POINT = "Point Value"
GOAL_PRESSURE_DROP = "Pressure Drop"
GOAL_BODY = "Body"            # a solid body's temperature (conduction in solids)
GOAL_TYPES = (GOAL_PRESSURE_DROP, GOAL_SURFACE_AVERAGE, GOAL_FLOW_RATE, GOAL_FORCE, GOAL_POINT, GOAL_BODY)

# Quantities ---------------------------------------------------------------------------
Q_PRESSURE = "Static Pressure"
Q_TOTAL_PRESSURE = "Total Pressure"
Q_VELOCITY = "Velocity Magnitude"
Q_VX, Q_VY, Q_VZ = "Velocity X", "Velocity Y", "Velocity Z"
Q_VOLUME_FLOW = "Volume Flow Rate"
Q_MASS_FLOW = "Mass Flow Rate"
Q_FORCE_MAG = "Force Magnitude"
Q_FX, Q_FY, Q_FZ = "Force X", "Force Y", "Force Z"
Q_DRAG, Q_LIFT = "Drag Force", "Lift Force"                  # along / across the free stream
Q_CD, Q_CL = "Drag Coefficient", "Lift Coefficient"           # divided by ½ρU²A
Q_TORQUE = "Torque"                                           # about the goal's axis, through its point

SURFACE_QUANTITIES = (Q_PRESSURE, Q_TOTAL_PRESSURE, Q_VELOCITY, Q_VX, Q_VY, Q_VZ)
POINT_QUANTITIES = SURFACE_QUANTITIES
FLOW_QUANTITIES = (Q_VOLUME_FLOW, Q_MASS_FLOW)
FORCE_QUANTITIES = (Q_FORCE_MAG, Q_FX, Q_FY, Q_FZ, Q_TORQUE)
EXTERNAL_FORCE_QUANTITIES = (Q_DRAG, Q_LIFT, Q_CD, Q_CL)
ALL_FORCE_QUANTITIES = EXTERNAL_FORCE_QUANTITIES + FORCE_QUANTITIES

# Heat transfer -----------------------------------------------------------------------
Q_TEMPERATURE = "Temperature"
Q_HEAT_FLOW = "Heat Flow Rate"
Q_BULK_TEMPERATURE = "Bulk Temperature"
THERMAL_SURFACE_QUANTITIES = (Q_TEMPERATURE, Q_HEAT_FLOW, Q_BULK_TEMPERATURE)
THERMAL_POINT_QUANTITIES = (Q_TEMPERATURE,)
Q_MAX_TEMPERATURE = "Maximum Temperature"
Q_AVG_TEMPERATURE = "Average Temperature"
BODY_QUANTITIES = (Q_MAX_TEMPERATURE, Q_AVG_TEMPERATURE)
TEMPERATURE_QUANTITIES = (Q_TEMPERATURE, Q_BULK_TEMPERATURE, Q_MAX_TEMPERATURE, Q_AVG_TEMPERATURE)

# What a wall does with heat
ADIABATIC = "Adiabatic"
WALL_TEMPERATURE = "Temperature"
HEAT_FLUX = "Heat Flux"
HEAT_POWER = "Heat Power"
CONVECTION = "Convection"
WALL_THERMAL_TYPES = (ADIABATIC, WALL_TEMPERATURE, HEAT_FLUX, HEAT_POWER, CONVECTION)
ZERO_CELSIUS = 273.15

# Concentration of something carried by the flow (a passive scalar), in percent ---------------
Q_CONCENTRATION = "Concentration"
Q_BULK_CONCENTRATION = "Bulk Concentration"         # flow-weighted, across an outlet
SCALAR_SURFACE_QUANTITIES = (Q_CONCENTRATION, Q_BULK_CONCENTRATION)
SCALAR_POINT_QUANTITIES = (Q_CONCENTRATION,)

UNITS = {
    Q_PRESSURE: "Pa", Q_TOTAL_PRESSURE: "Pa", Q_VELOCITY: "m/s", Q_VX: "m/s", Q_VY: "m/s",
    Q_VZ: "m/s", Q_VOLUME_FLOW: "m³/s", Q_MASS_FLOW: "kg/s", Q_FORCE_MAG: "N", Q_FX: "N",
    Q_FY: "N", Q_FZ: "N", Q_TORQUE: "N·m", Q_DRAG: "N", Q_LIFT: "N", Q_CD: "", Q_CL: "",
    Q_TEMPERATURE: "°C", Q_BULK_TEMPERATURE: "°C", Q_HEAT_FLOW: "W", Q_MAX_TEMPERATURE: "°C",
    Q_AVG_TEMPERATURE: "°C", Q_CONCENTRATION: "%", Q_BULK_CONCENTRATION: "%",
}

# Faces of the external-flow domain (wind tunnel) and what each can be ------------------
DOMAIN_FACES = ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax")
FAR_FIELD, SYMMETRY_PLANE, GROUND = "Far field", "Symmetry", "Wall"
DOMAIN_FACE_KINDS = (FAR_FIELD, SYMMETRY_PLANE, GROUND)


# How a condition's value changes in time (transient runs) --------------------------------
PROFILE_CONSTANT = "Constant"
PROFILE_RAMP = "Ramp up"
PROFILE_SINE = "Sine"
PROFILE_TABLE = "Table"
PROFILE_PULSE = "Pulse train"
PROFILES = (PROFILE_CONSTANT, PROFILE_RAMP, PROFILE_SINE, PROFILE_TABLE, PROFILE_PULSE)
PULSE_SHAPES = ("Half-sine", "Square")


@dataclass
class ProfileSpec:
    """A condition's value over time, as a factor of its set value."""
    kind: str = PROFILE_CONSTANT
    ramp_time: float = 1.0       # s: from nothing to the full value (ramp)
    amplitude: float = 0.1       # ± fraction of the value (sine: 0.1 swings 10 % either way)
    frequency: float = 1.0       # Hz (sine)
    table: list = field(default_factory=list)   # [(time s, factor)], held at its ends (table)
    pulses_per_minute: float = 15.0             # pulse train: pulses a minute
    on_fraction: float = 0.4                    # pulse train: the share of each cycle that flows
    shape: str = "Half-sine"                    # pulse train: PULSE_SHAPES
    until: float = 10.0                         # s: how long the pulse train is written for (the run)

    @property
    def constant(self) -> bool:
        return self.kind == PROFILE_CONSTANT or (self.kind == PROFILE_TABLE and len(self.table) < 2)

    def pulse_points(self) -> list:
        """The pulse train as (time, factor) points up to ``until``: each pulse sampled finely,
        the still part between pulses held at nothing."""
        import math

        period = 60.0 / max(self.pulses_per_minute, 1e-9)
        on = period * min(max(self.on_fraction, 1e-3), 1.0)
        pts, k = [], 0
        while k * period <= self.until + period:
            t0 = k * period
            if self.shape == "Square":
                rise = min(on, period) * 0.02
                pts += [(t0, 0.0), (t0 + rise, 1.0), (t0 + on - rise, 1.0), (t0 + on, 0.0)]
            else:
                pts += [(t0 + on * i / 24, math.sin(math.pi * i / 24)) for i in range(25)]
            k += 1
        out = []
        for t, f in pts:                       # strictly increasing times
            if not out or t > out[-1][0] + 1e-12:
                out.append((t, max(0.0, f)))
        return out

    def volume_factor(self) -> float:
        """Pulse train: the volume of one pulse as a multiple of (peak flow × one second)."""
        import math

        period = 60.0 / max(self.pulses_per_minute, 1e-9)
        on = period * min(max(self.on_fraction, 1e-3), 1.0)
        return on if self.shape == "Square" else on * 2.0 / math.pi

    def factor(self, t: float) -> float:
        """The factor at time *t* (s), as OpenFOAM computes it."""
        import math

        if self.kind == PROFILE_RAMP:
            return min(1.0, max(0.0, t / self.ramp_time)) if self.ramp_time > 0 else 1.0
        if self.kind == PROFILE_SINE:
            return 1.0 + self.amplitude * math.sin(2 * math.pi * self.frequency * t)
        if self.kind == PROFILE_PULSE:
            period = 60.0 / max(self.pulses_per_minute, 1e-9)
            on = period * min(max(self.on_fraction, 1e-3), 1.0)
            tc = t % period
            if tc >= on:
                return 0.0
            return 1.0 if self.shape == "Square" else math.sin(math.pi * tc / on)
        if self.kind == PROFILE_TABLE and len(self.table) >= 2:
            pts = sorted(self.table)
            if t <= pts[0][0]:
                return pts[0][1]
            for (t0, f0), (t1, f1) in zip(pts, pts[1:]):
                if t <= t1:
                    return f0 + (f1 - f0) * (t - t0) / ((t1 - t0) or 1.0)
            return pts[-1][1]
        return 1.0


@dataclass
class BoundarySpec:
    name: str                    # label shown to the user
    bc_type: str
    patches: list[str]           # mesh patch names this condition applies to
    value: float = 0.0           # velocity (m/s), flow (m³/s or kg/s) or gauge pressure (Pa)
    turbulence_intensity: float = 0.05
    # heat transfer (used only when the case has a ThermalSpec)
    temperature: float = 293.15  # K: inflow temperature, wall temperature, or ambient for convection
    thermal: str = ADIABATIC     # walls: one of WALL_THERMAL_TYPES
    heat: float = 0.0            # W/m² (heat flux) or W (heat power), positive into the fluid
    htc: float = 0.0             # W/(m²·K), convection to the ambient temperature
    profile: ProfileSpec = field(default_factory=ProfileSpec)   # transient runs: value over time
    concentration: float = 0.0   # % of the tracked substance in the inflow (when the case has a ScalarSpec)
    # particles (when the case has ParticleSpecs): walls catch them unless they bounce
    bounce: float | None = None  # walls: coefficient of restitution when they bounce, None: they stick
    voltage: float | None = None  # walls: electric potential, V (0: grounded); None: an uncharged insulator


PARTICLE_SIZES = ("Log-normal by mass", "Normal by mass", "Rosin-Rammler by mass", "One size", "Table by mass")


@dataclass
class ParticleSpec:
    """Particles put into the flow: one-way coupled (they do not push the air back), with drag,
    gravity, turbulent dispersion, and an electric force when charged and a field is set."""
    name: str
    patch: str = ""                 # from a face (patch injection) ...
    point: tuple = (0.0, 0.0, 0.0)  # ... or from a nozzle at this point (m)
    direction: tuple = (1.0, 0.0, 0.0)
    cone_angle: float = 20.0        # degrees, full cone
    speed: float = 0.0              # m/s, out of the nozzle (or into the flow from a face)
    start: float = 0.0              # s
    duration: float = 0.1           # s
    mass: float = 1e-6              # kg, in all
    parcels: int = 5000             # tracked packets of particles, in all
    density: float = 1000.0         # kg/m³
    size: str = "Log-normal by mass"
    d50: float = 3e-6               # m: mass median diameter (log-normal), mean (normal), scale (Rosin-Rammler)
    spread: float = 1.8             # GSD (log-normal), standard deviation in m (normal), shape n (Rosin-Rammler)
    table: list = field(default_factory=list)       # [(diameter m, mass fraction)]
    classes: list = field(default_factory=lambda: [1e-6, 2e-6, 3e-6, 5e-6, 10e-6])  # class edges, m
    charge: float = 0.0             # C/kg (1 pC/µg = 1e-3 C/kg)


@dataclass
class GoalSpec:
    name: str
    goal_type: str
    quantity: str = Q_PRESSURE
    patches: list[str] = field(default_factory=list)     # surfaces (first) ...
    patches_b: list[str] = field(default_factory=list)   # ... and second surface for pressure drop
    point: tuple = (0.0, 0.0, 0.0)                       # metres
    criterion: bool = True                               # used to decide convergence
    region: str = ""             # conduction in solids: the region a point goal is in
    bodies: list[str] = field(default_factory=list)      # body goals: solid regions
    axis: tuple = (0.0, 0.0, 1.0)                        # torque goals: about this axis, through `point`


@dataclass
class RefinementSpec:
    name: str
    patches: list[str]
    level: int = 1               # extra levels relative to the surface level


@dataclass
class MeshSpec:
    level: int = 3               # 1 (coarse) .. 5 (fine)
    boundary_layers: bool = True
    layers: int = 3
    refinements: list[RefinementSpec] = field(default_factory=list)


@dataclass
class ExternalSpec:
    """Flow around bodies in a box-shaped domain (all SI)."""
    velocity: tuple                       # free-stream velocity vector, m/s
    domain_min: tuple                     # m
    domain_max: tuple                     # m
    faces: dict = field(default_factory=lambda: {f: FAR_FIELD for f in DOMAIN_FACES})
    lift_direction: tuple = (0.0, 0.0, 1.0)
    reference_area: float = 0.0           # m², for coefficients (frontal area of the bodies)
    reference_length: float = 0.0         # m, the body size the mesh is sized from
    turbulence_intensity: float = 0.01    # free stream

    @property
    def speed(self) -> float:
        return sum(c * c for c in self.velocity) ** 0.5

    @property
    def direction(self) -> tuple:
        s = self.speed or 1.0
        return tuple(c / s for c in self.velocity)


@dataclass
class ThermalSpec:
    """Heat transfer in the fluid (all SI, temperatures in K)."""
    cp: float                          # J/(kg·K)
    conductivity: float                # W/(m·K)
    expansion: float = 0.0             # 1/K, thermal expansion coefficient (buoyancy)
    initial_temperature: float = 293.15
    gravity: tuple = (0.0, 0.0, 0.0)   # m/s²; zero switches buoyancy off

    @property
    def buoyant(self) -> bool:
        return any(abs(c) > 0 for c in self.gravity) and self.expansion > 0


@dataclass
class SolidSpec:
    """A body that conducts heat (conjugate heat transfer). All SI."""
    name: str                          # mesh region name
    density: float                     # kg/m³
    cp: float                          # J/(kg·K)
    conductivity: float                # W/(m·K)
    heat_power: float = 0.0            # W generated inside the body
    label: str = ""                    # what the user calls it


ALL_CELLS = "all"        # a zone that is the whole fluid (no body needed)


@dataclass
class PorousSpec:
    """A porous region of the fluid (a filter, a screen, a heat-exchanger core): Darcy-
    Forchheimer resistance, pressure gradient = μ·d·U + ½·ρ·f·|U|·U."""
    name: str
    zone: str                          # cell zone name (from a body, or ALL_CELLS)
    darcy: float                       # d, 1/m² (viscous resistance)
    forchheimer: float = 0.0           # f, 1/m (inertial resistance)
    direction: tuple | None = None     # None: the same every way; a unit vector: flow only along it
    across_factor: float = 1000.0      # with a direction: how much harder flow across it is

    @staticmethod
    def from_curve(name, zone, points, thickness, mu, rho, direction=None) -> "PorousSpec":
        """Coefficients from measured (velocity m/s, pressure drop Pa) points through a layer
        *thickness* m thick: a least-squares fit of Δp/L = μ·d·U + ½·ρ·f·U²."""
        rows = [(u, dp / thickness) for u, dp in points if u > 0]
        if not rows:
            raise ValueError("A pressure-drop curve needs at least one point with a speed above zero.")
        if len(rows) == 1:                       # one point: all of it viscous
            u, g = rows[0]
            return PorousSpec(name, zone, g / (mu * u), 0.0, direction)
        s11 = sum(u * u for u, _ in rows)
        s12 = sum(u ** 3 for u, _ in rows)
        s22 = sum(u ** 4 for u, _ in rows)
        b1 = sum(u * g for u, g in rows)
        b2 = sum(u * u * g for u, g in rows)
        det = s11 * s22 - s12 * s12
        a = (b1 * s22 - b2 * s12) / det           # gradient = a·U + b·U²
        b = (s11 * b2 - s12 * b1) / det
        return PorousSpec(name, zone, max(a, 0.0) / mu, max(b, 0.0) * 2.0 / rho, direction)


@dataclass
class RotatingSpec:
    """A region of the fluid turning with a rotor (a fan, an impeller, a stirrer), solved in
    the rotor's frame (MRF). Walls inside it turn with it unless listed as still."""
    name: str
    zone: str                          # cell zone (from a body, or ALL_CELLS)
    origin: tuple                      # m, a point on the axis
    axis: tuple                        # unit vector (right-hand rule gives the direction of turning)
    rpm: float
    still_patches: list = field(default_factory=list)   # walls in the zone that do not turn

    @property
    def omega(self) -> float:
        import math

        return self.rpm * 2.0 * math.pi / 60.0


@dataclass
class ScalarSpec:
    """Something carried along by the flow without changing it: dye, a gas, smoke, a
    contaminant. Its concentration (in percent) is convected and diffused."""
    name: str = "Concentration"
    diffusivity: float = 1e-9           # m²/s, molecular (1e-9 for a solute in water, 2e-5 for a gas in air)
    turbulent_schmidt: float = 0.7      # how much faster turbulence mixes it than momentum


@dataclass
class TransientSpec:
    """Follow the flow in time (all in seconds)."""
    end_time: float
    max_courant: float = 1.0      # the time step adapts so the flow crosses at most this many cells per step
    initial_step: float = 0.0     # first time step; 0 picks one from the mesh and the flow speed
    saves: int = 20               # results written this many times, evenly over the run
    average_from: float = -1.0    # time averages of U and p from this time on; negative: none

    @property
    def write_interval(self) -> float:
        return self.end_time / max(1, self.saves)


@dataclass
class CaseSpec:
    name: str
    density: float               # kg/m³
    viscosity: float             # kinematic, m²/s
    turbulence: str = "kOmegaSST"   # an OpenFOAM model name from foam.turbulence.MODELS, or "laminar"
    boundaries: list[BoundarySpec] = field(default_factory=list)
    goals: list[GoalSpec] = field(default_factory=list)
    mesh: MeshSpec = field(default_factory=MeshSpec)
    max_iterations: int = 2000
    goal_tolerance: float = 0.005     # relative band goals must stay inside
    processes: int = 1
    external: ExternalSpec | None = None
    thermal: ThermalSpec | None = None
    solids: list = field(default_factory=list)    # SolidSpec: bodies that conduct heat
    transient: TransientSpec | None = None        # None: solve for the steady state
    scalar: ScalarSpec | None = None              # a concentration carried by the flow
    porous: list = field(default_factory=list)    # PorousSpec: porous regions
    rotating: list = field(default_factory=list)  # RotatingSpec: regions turning with a rotor (MRF)
    particles: list = field(default_factory=list)  # ParticleSpec: particles carried by the flow
    gravity_dir: tuple = (0.0, 0.0, -1.0)          # the way particles fall (and buoyancy acts)

    @property
    def laminar(self) -> bool:
        from .turbulence import model_of

        return model_of(self.turbulence).laminar

    @property
    def conjugate(self) -> bool:
        """Heat conducts through solid bodies as well as the fluid (several mesh regions)."""
        return self.thermal is not None and bool(self.solids)

    @property
    def solver(self) -> str:
        if self.transient is not None:
            if self.conjugate:
                return "chtMultiRegionFoam"
            return "buoyantPimpleFoam" if self.thermal is not None else "pimpleFoam"
        if self.conjugate:
            return "chtMultiRegionSimpleFoam"
        return "buoyantSimpleFoam" if self.thermal is not None else "simpleFoam"
