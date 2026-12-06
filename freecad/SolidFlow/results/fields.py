# SPDX-License-Identifier: LGPL-2.1-or-later
"""Result quantities, colour maps and number formatting."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

QUANTITIES = [
    "Pressure",
    "Total Pressure",
    "Velocity",
    "Velocity X",
    "Velocity Y",
    "Velocity Z",
    "Temperature",
    "Concentration",
]
FLOW_QUANTITIES = QUANTITIES[:6]
UNITS = {"Pressure": "Pa", "Total Pressure": "Pa", "Velocity": "m/s", "Velocity X": "m/s",
         "Velocity Y": "m/s", "Velocity Z": "m/s", "Temperature": "°C", "Concentration": "%"}

P_ATM = 1e5             # the heat-transfer solver's pressure is absolute, around this
ZERO_CELSIUS = 273.15


def quantities(thermal: bool, scalar: bool = False) -> list:
    """The quantities a result can show: temperature only for studies with heat transfer,
    concentration only for studies that track one."""
    return list(FLOW_QUANTITIES) + (["Temperature"] if thermal else []) + (["Concentration"] if scalar else [])


@dataclass
class Conversion:
    """How a case's OpenFOAM fields become the values shown to the user.

    Without heat transfer pressure is kinematic (p/ρ); with it pressure is absolute (Pa,
    around 1 bar, shown as gauge) and temperature is in kelvin (shown in °C)."""
    rho: float = 1.0
    thermal: bool = False
    scalar: bool = False          # the case tracks a concentration (field C, in percent)

    def from_raw(self, quantity: str, x):
        """A scalar OpenFOAM value (p, total p, |U|, a component, T) as the user sees it."""
        if UNITS.get(quantity) == "Pa":
            return x - P_ATM if self.thermal else x * self.rho
        if quantity == "Temperature":
            return x - ZERO_CELSIUS
        return x

    def to_raw(self, quantity: str, v):
        if UNITS.get(quantity) == "Pa":
            return v + P_ATM if self.thermal else v / self.rho
        if quantity == "Temperature":
            return v + ZERO_CELSIUS
        return v


def conversion(case_dir: str, rho: float) -> Conversion:
    """The conversion for a written case (its gwtf.json says whether it has heat transfer)."""
    import json
    import os

    try:
        with open(os.path.join(case_dir, "gwtf.json"), encoding="utf-8") as f:
            data = json.load(f)
        thermal, scalar = bool(data.get("thermal", False)), bool(data.get("scalar"))
    except (OSError, ValueError, TypeError):
        thermal = scalar = False
    return Conversion(rho, thermal, scalar)


def values(point_data: dict, quantity: str, conv) -> np.ndarray:
    """User-facing values (SI, °C) for *quantity* from OpenFOAM's fields. *conv* is a
    :class:`Conversion` or, for an incompressible case, the density."""
    if not isinstance(conv, Conversion):
        conv = Conversion(float(conv))
    p = point_data.get("p")
    U = point_data.get("U")
    if quantity == "Temperature":
        T = point_data.get("T")
        if T is None:
            n = len(p) if p is not None else len(U)
            return np.full(n, np.nan)
        return np.asarray(T, dtype=float) - ZERO_CELSIUS
    if quantity == "Concentration":
        C = point_data.get("C")
        if C is None:
            n = len(p) if p is not None else len(U)
            return np.full(n, np.nan)
        return np.asarray(C, dtype=float)
    if quantity == "Pressure":
        return conv.from_raw(quantity, p)
    if quantity == "Total Pressure":
        if conv.thermal:
            return p - P_ATM + 0.5 * conv.rho * np.einsum("ij,ij->i", U, U)
        return (p + 0.5 * np.einsum("ij,ij->i", U, U)) * conv.rho
    if quantity == "Velocity":
        return np.linalg.norm(U, axis=1)
    comp = {"Velocity X": 0, "Velocity Y": 1, "Velocity Z": 2}[quantity]
    return U[:, comp]


# --------------------------------------------------------------------------------------
# Colour maps: (position, r, g, b) control points
# --------------------------------------------------------------------------------------

COLORMAPS = {
    # A smoothed rainbow close to what CAD flow tools use, with a darker blue and red ends
    "Rainbow": [(0.0, 0.19, 0.07, 0.55), (0.15, 0.10, 0.35, 0.95), (0.35, 0.08, 0.80, 0.90),
                (0.50, 0.25, 0.90, 0.45), (0.65, 0.80, 0.92, 0.18), (0.82, 0.98, 0.55, 0.10),
                (1.0, 0.75, 0.05, 0.05)],
    "Cool to Warm": [(0.0, 0.23, 0.30, 0.75), (0.25, 0.46, 0.60, 0.95), (0.5, 0.87, 0.87, 0.87),
                     (0.75, 0.94, 0.55, 0.43), (1.0, 0.71, 0.02, 0.15)],
    "Viridis": [(0.0, 0.27, 0.00, 0.33), (0.25, 0.23, 0.32, 0.55), (0.5, 0.13, 0.57, 0.55),
                (0.75, 0.37, 0.79, 0.38), (1.0, 0.99, 0.91, 0.14)],
    "Grey": [(0.0, 0.12, 0.12, 0.12), (1.0, 0.95, 0.95, 0.95)],
}
COLORMAP_NAMES = list(COLORMAPS)
NO_VALUE = (0.62, 0.62, 0.64)          # colour where a quantity has no value (inside a body)


def colors(v: np.ndarray, vmin: float, vmax: float, cmap: str = "Rainbow", bands: int = 0) -> np.ndarray:
    """RGB in [0, 1] for each value. *bands* > 0 gives a stepped (banded) map."""
    pts = COLORMAPS.get(cmap, COLORMAPS["Rainbow"])
    span = vmax - vmin if vmax > vmin else 1.0
    t = np.clip((np.asarray(v, dtype=float) - vmin) / span, 0.0, 1.0)
    if bands > 0:
        t = (np.floor(t * bands - 1e-9).clip(0, bands - 1) + 0.5) / bands
    xs = [q[0] for q in pts]
    rgb = np.stack([np.interp(t, xs, [q[c] for q in pts]) for c in (1, 2, 3)], axis=-1)
    missing = ~np.isfinite(np.asarray(v, dtype=float))
    if missing.any():          # no value here (pressure inside a solid body): neutral grey
        rgb[missing] = NO_VALUE
    return rgb


def nice_range(vmin: float, vmax: float) -> tuple[float, float]:
    if not math.isfinite(vmin) or not math.isfinite(vmax):
        return 0.0, 1.0
    if vmax - vmin < 1e-12 * max(abs(vmin), abs(vmax), 1e-30):
        pad = abs(vmax) * 0.01 or 1.0
        return vmin - pad, vmax + pad
    return vmin, vmax


def ticks(vmin: float, vmax: float, n: int = 6) -> list[float]:
    return [vmin + (vmax - vmin) * i / (n - 1) for i in range(n)]


def format_value(v: float, unit: str, span: float | None = None) -> str:
    """Engineering-friendly text: picks kPa/MPa or mm/s when that reads better."""
    scale, u = 1.0, unit
    ref = abs(span) if span else abs(v)
    if unit == "Pa":
        if ref >= 1e6:
            scale, u = 1e-6, "MPa"
        elif ref >= 1e4:
            scale, u = 1e-3, "kPa"
    elif unit == "m/s" and 0 < ref < 0.1:
        scale, u = 1e3, "mm/s"
    elif unit == "W" and ref >= 1e4:
        scale, u = 1e-3, "kW"
    x = v * scale
    a = abs(x)
    if a == 0:
        s = "0"
    elif a >= 1e5 or a < 0.01:
        s = f"{x:.3g}"
    elif a >= 100:
        s = f"{x:.0f}"
    elif a >= 10:
        s = f"{x:.1f}"
    else:
        s = f"{x:.3g}"
    return f"{s} {u}" if u else s


def display_unit(unit: str, span: float) -> tuple[float, str]:
    """Scale and unit used for a whole legend so ticks share one unit."""
    text = format_value(span, unit)
    u = text.split(" ", 1)[1]
    scale = {"MPa": 1e-6, "kPa": 1e-3, "mm/s": 1e3, "kW": 1e-3}.get(u, 1.0)
    return scale, u


def table_number(x: float) -> str:
    """A number for tables and CSV files: six significant figures, no unit ("—" where there is
    no value, such as the pressure inside a solid body)."""
    if x is None or not math.isfinite(x):
        return "—"
    return f"{x:.6g}"


def format_number(x: float, span: float) -> str:
    """A tick label with just enough decimals for the legend's span."""
    span = abs(span) or abs(x) or 1.0
    decimals = int(max(0, min(4, 2 - math.floor(math.log10(span)))))
    if abs(x) >= 1e5 or (abs(x) < 1e-3 and x != 0 and span < 1e-3):
        return f"{x:.3g}"
    return f"{x:.{decimals}f}"
