# SPDX-License-Identifier: LGPL-2.1-or-later
"""Transient runs (pimpleFoam), against exact answers.

1. Start-up: a laminar pipe flow ramped up from rest settles to the Hagen-Poiseuille
   pressure drop.
2. Pulsing flow: a volume-flow inlet that follows a sine delivers that flow at every moment,
   and (the fluid being incompressible) the same flow leaves through the outlet.

Run with:  freecadcmd tests/validate_transient.py
Environment: GWTF_FOAM (OpenFOAM), LV (mesh level, default 2), CASE (folder prefix).
"""
import math
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from case_pipe import pipe  # noqa: E402

from freecad.SolidFlow.foam import case_writer as W  # noqa: E402
from freecad.SolidFlow.foam import environment as E  # noqa: E402
from freecad.SolidFlow.foam import monitor as M  # noqa: E402
from freecad.SolidFlow.foam import pipeline as P  # noqa: E402
from freecad.SolidFlow.foam import spec as S  # noqa: E402

D, L = 10.0, 100.0           # mm
rho, nu = 900.0, 1.0e-4      # a light oil: the flow develops in about D²/ν = 1 s
V = 0.5                      # m/s, Re = 50
x1, x2 = 40.0, 80.0          # mm, pressure taps
level = int(os.environ.get("LV", 2))
prefix = os.environ.get("CASE") or tempfile.mkdtemp(prefix="gwtf_transient_")
inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
solid, fluid, patches = pipe(D, L)
FAILS = []


def check(ok, what):
    print("PASS" if ok else "FAIL", what, flush=True)
    if not ok:
        FAILS.append(what)


def run(name, inlet, goals, end_time):
    case = S.CaseSpec(name, rho, nu, "laminar",
                      [inlet, S.BoundarySpec("Outlet", S.OUTLET_PRESSURE, ["Outlet"], 0.0)], goals,
                      S.MeshSpec(level=level, boundary_layers=False), processes=1,
                      transient=S.TransientSpec(end_time=end_time, max_courant=2.0, saves=10))
    d = os.path.join(prefix, name)
    info = W.write_case(d, case, fluid, patches)
    assert info.transient and case.solver == "pimpleFoam"
    r = P.run_headless(inst, d, P.mesh_steps(d))
    assert r["ok"], r
    r = P.run_headless(inst, d, P.solve_steps(d, 1), info.goals, 0.001)
    print(name, "ok", r["ok"], "stopped by goals", r["stopped_by_goals"], "solve s", r["times"].get("Solving"))
    check(r["ok"] and not r["stopped_by_goals"], f"{name}: runs to its end time")
    times = sorted(float(t) for t in os.listdir(d) if _is_time(t))
    check(len(times) >= 10, f"{name}: every save kept ({len(times)} time folders)")
    return d, info


def _is_time(t):
    try:
        return float(t) > 0
    except ValueError:
        return False


def main():
    # 1. start-up to Poiseuille -------------------------------------------------------------------
    ramp = S.ProfileSpec(S.PROFILE_RAMP, ramp_time=0.2)
    d, info = run("startup", S.BoundarySpec("Inlet", S.INLET_VELOCITY, ["Inlet"], V, profile=ramp),
                  [S.GoalSpec("p1", S.GOAL_POINT, S.Q_PRESSURE, point=(x1 * 1e-3, 0, 0)),
                   S.GoalSpec("p2", S.GOAL_POINT, S.Q_PRESSURE, point=(x2 * 1e-3, 0, 0))], end_time=2.0)
    t1, p1 = M.goal_series(d, info.goals[0])
    t2, p2 = M.goal_series(d, info.goals[1])
    expected = 32 * rho * nu * V * (x2 - x1) * 1e-3 / (D * 1e-3) ** 2
    dp = p1[-1] - p2[-1]
    check(isinstance(t1[0], float) and t1[-1] > 1.99, f"goal times are seconds: {t1[0]} … {t1[-1]}")
    early = [a - b for t, a, b in zip(t1, p1, p2) if 0.09 < t < 0.11]
    check(early and early[0] < 0.75 * dp, f"the flow builds up during the ramp: Δp(0.1 s) {early[:1]} < {dp:.1f}")
    err = (dp / expected - 1) * 100
    check(abs(err) < 5, f"Poiseuille pressure drop at 2 s: {dp:.2f} Pa against {expected:.2f} Pa ({err:+.1f} %)")

    # 2. pulsing flow ------------------------------------------------------------------------------
    Q = V * math.pi * (D * 1e-3) ** 2 / 4
    sine = S.ProfileSpec(S.PROFILE_SINE, amplitude=0.3, frequency=2.0)
    d, info = run("pulse", S.BoundarySpec("Inlet", S.INLET_VOLUME_FLOW, ["Inlet"], Q, profile=sine),
                  [S.GoalSpec("qin", S.GOAL_FLOW_RATE, S.Q_VOLUME_FLOW, patches=["Inlet"]),
                   S.GoalSpec("qout", S.GOAL_FLOW_RATE, S.Q_VOLUME_FLOW, patches=["Outlet"])], end_time=1.0)
    ti, qin = M.goal_series(d, info.goals[0])
    to, qout = M.goal_series(d, info.goals[1])
    worst_in = max(abs(abs(q) - Q * sine.factor(t)) / Q for t, q in zip(ti, qin) if t > 0.01)
    check(worst_in < 0.01, f"the inlet follows the sine: worst error {worst_in * 100:.2f} % of the mean flow")
    out = dict(zip(to, qout))
    worst_out = max(abs(abs(out[t]) - abs(q)) / Q for t, q in zip(ti, qin) if t in out and t > 0.05)
    check(worst_out < 0.01, f"what flows in flows out at every moment: worst {worst_out * 100:.2f} % of the mean flow")
    peak = max(abs(q) for q in qin) / Q
    check(abs(peak - 1.3) < 0.02, f"the peak is 1.3 × the mean flow: {peak:.3f}")

    print("FAILS:", FAILS)
    print("TRANSIENT", "PASS" if not FAILS else "FAIL")


try:
    main()
except Exception:  # noqa: BLE001 - show it: freecadcmd would otherwise run the file again
    import traceback

    traceback.print_exc()
    print("TRANSIENT FAIL (exception)", flush=True)
sys.stdout.flush()       # os._exit drops what print has not written yet
os._exit(0)
