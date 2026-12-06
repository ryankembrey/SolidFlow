# SPDX-License-Identifier: LGPL-2.1-or-later
"""Values that change in time, written as OpenFOAM ``Function1`` entries.

A :class:`~.spec.ProfileSpec` says how a condition's value changes as a factor of its set
value. :func:`function1` turns ``value × factor(t)`` into the entry a boundary condition
reads (``volumetricFlowRate``, ``p0``, ``uniformValue``, ``ramp``...). Only built-in
Function1 types are used, so nothing needs compiling (the Windows build cannot).
"""

from __future__ import annotations

from . import spec as S
from .dictionaries import Raw, fmt_number


def _pairs(points) -> Raw:
    return Raw("(" + " ".join(f"({fmt_number(float(t))} {fmt_number(float(v))})" for t, v in points) + ")")


def function1(profile: S.ProfileSpec, value: float):
    """``value × factor(t)`` as a Function1 entry: a number when it never changes."""
    if profile is None or profile.constant:
        return value
    if profile.kind == S.PROFILE_RAMP:
        ramp = max(profile.ramp_time, 1e-9)
        return Raw(f"table {_pairs([(0.0, 0.0), (ramp, value)])}")
    if profile.kind == S.PROFILE_SINE:
        # OpenFOAM's sine: amplitude·sin(2π·frequency·t)·scale + level
        return {"type": "sine", "amplitude": profile.amplitude * value, "frequency": profile.frequency,
                "scale": 1, "level": value}
    if profile.kind == S.PROFILE_PULSE:
        return Raw(f"table {_pairs([(t, f * value) for t, f in profile.pulse_points()])}")
    pts = sorted((float(t), float(f) * value) for t, f in profile.table)
    return Raw(f"table {_pairs(pts)}")


def varies(b: S.BoundarySpec) -> bool:
    return b.profile is not None and not b.profile.constant
