# SPDX-License-Identifier: LGPL-2.1-or-later
"""Particles carried by the flow, checked against exact answers.

A channel 100 × 20 × 20 mm with slip walls carries air at 0.05 m/s everywhere (plug flow).
Particles of 10 µm (1000 kg/m³) come in evenly over the inlet. Across the channel they drift
at a steady speed v (their Stokes speed under the force on them), so the share caught on the
floor is exactly v·L / (U·H):

* by gravity (down): v = τ g, τ = ρp d² / (18 μ)         -> 29.8 %
* by an electric field, top wall charged to 100 V, floor grounded, open ends at 0 V,
  particles charged +2 pC/µg, gravity along the flow: the field is the exact (series)
  solution for that rectangle, and particles drift at τ (q/m) E across it while gravity
  speeds them along by τ g                               -> 24.0 % (30.4 % if the field
  were uniform end to end)

And the pulse train: the volume of one pulse is the peak flow × on-time × 2/π (half-sine).

Run with:  freecadcmd tests/validate_particles.py      (GWTF_FOAM, PROCS)
"""
import math
import os
import sys
import traceback

sys.stdout.reconfigure(encoding="utf-8")
FAILS = []


def check(ok, what):
    print("PASS" if ok else "FAIL", what, flush=True)
    if not ok:
        FAILS.append(what)


def channel(name, gravity, charged):
    import FreeCAD
    import Part

    from freecad.SolidFlow.foam import spec as S
    from freecad.SolidFlow.objects import regions as R
    from freecad.SolidFlow.objects import study as ST

    doc = FreeCAD.newDocument(name)
    box = doc.addObject("Part::Feature", "Channel")
    box.Shape = Part.makeBox(100, 20, 20)
    doc.recompute()
    study = ST.make_study(doc, [box], name, regime="Laminar", fluid="Air, 20 °C, 1 atm", default_goals=False)
    inlet = ST.make_condition(study, S.INLET_VELOCITY, [(box, ("Face1",))])
    inlet.Velocity = FreeCAD.Units.Quantity("0.05 m/s")
    ST.make_condition(study, S.OUTLET_PRESSURE, [(box, ("Face2",))])
    floor = ST.make_condition(study, S.SLIP_WALL, [(box, ("Face3",))], "Floor")
    top = ST.make_condition(study, S.SLIP_WALL, [(box, ("Face4",))], "Top")
    ST.make_condition(study, S.SLIP_WALL, [(box, ("Face5", "Face6"))], "Sides")
    if charged:
        top.WallCharge, top.SurfaceVoltage = "Charged", 0.1
        floor.WallCharge = "Grounded"
    study.TimeMode = "Transient"
    study.EndTime = 3.0
    study.MaxCourant = 0.8
    study.Saves = 3
    study.GravityDirection = gravity
    study.Mesh.Level = 2
    study.Cores = int(os.environ.get("PROCS", "1"))
    p = R.make_particles(study)
    p.Face = [(box, ("Face1",))]
    p.SizeModel = "One size"
    p.MedianDiameter = 10.0
    p.Density = 1000.0
    p.Start, p.Duration = 0.05, 0.4
    p.Mass, p.Parcels = 1.0, 4000
    p.ClassEdges = []
    p.Charge = 2.0 if charged else 0.0
    doc.recompute()
    return study


def charged_reference(tau, L=0.1, H=0.02, V=100.0, U=0.05, qm=2e-3, g=9.81, n=400):
    """Share caught on the floor: particles entering evenly at x = 0 drift at τ(q/m)E in the
    exact field of a rectangle (top at V, floor and open ends at 0 V), carried along at U + τg."""
    import numpy as np

    ns = np.arange(1, 600, 2)
    a, c = ns * np.pi / L, 4 * V / (ns * np.pi)
    k = tau * qm

    y = (np.arange(n) + 0.5) / n * H          # every particle at once
    x = np.full(n, 1e-7)
    live = np.ones(n, bool)
    caught = np.zeros(n, bool)
    dt = 1e-3
    for _ in range(20000):
        if not live.any():
            break
        yy = np.clip(y[live], 0.0, H)[:, None]
        xx = x[live][:, None]
        e = np.exp(a * (yy - H)) / (1 - np.exp(-2 * a * H))
        sh, ch = e * (1 - np.exp(-2 * a * yy)), e * (1 + np.exp(-2 * a * yy))
        ex = -np.sum(c * a * np.cos(a * xx) * sh, axis=1)
        ey = -np.sum(c * a * np.sin(a * xx) * ch, axis=1)
        x[live] += (U + tau * g + k * ex) * dt
        y[live] += k * ey * dt
        idx = np.flatnonzero(live)
        caught[idx[y[idx] <= 0]] = True
        live[idx[(y[idx] <= 0) | (x[idx] >= L) | (x[idx] < 0)]] = False
    caught = int(caught.sum())
    return 100.0 * caught / n


def floor_share(result):
    fate = result.particles
    names = fate.get("names", {})
    floor = sum(v["stuck_pct"] for k, v in fate["surfaces"].items() if names.get(k, k).startswith("Face3"))
    return floor, fate


def main():
    from freecad.SolidFlow import api
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.foam import spec as S

    # the pulse train
    prof = S.ProfileSpec(S.PROFILE_PULSE, pulses_per_minute=12, on_fraction=0.4, until=12)
    period, on = 5.0, 2.0
    pts = prof.pulse_points()
    vol = sum((t1 - t0) * (f0 + f1) / 2 for (t0, f0), (t1, f1) in zip(pts, pts[1:]) if t1 <= period)
    check(abs(vol - on * 2 / math.pi) < 0.003 * vol and abs(prof.volume_factor() - on * 2 / math.pi) < 1e-12,
          f"one half-sine pulse holds peak × on-time × 2/π: {vol:.4f} against {on * 2 / math.pi:.4f}")
    check(prof.factor(2.5) == 0.0 and abs(prof.factor(1.0) - 1.0) < 1e-12 and pts[-1][0] >= 12,
          "still between pulses, the peak mid-pulse, written for the whole run")

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    tau = 1000 * (10e-6) ** 2 / (18 * 1.825e-5)        # air at 20 °C
    expect_g = tau * 9.81 * 0.1 / (0.05 * 0.02) * 100
    expect_e = charged_reference(tau)

    for name, gravity, charged, expect, tol in (("Settling", "-Y", False, expect_g, 0.10),
                                                ("Charged", "+X", True, expect_e, 0.10)):
        study = channel(name, gravity, charged)
        r = api.run(study, inst=inst)
        check(r.ok, f"{name}: runs: {r.message}")
        if not r.ok:
            continue
        got, fate = floor_share(r)
        lines = "; ".join(f"{k} left {v['left_pct']:.1f} stuck {v['stuck_pct']:.1f}" for k, v in fate["surfaces"].items())
        print(f"  {name}: {lines}; airborne {fate.get('airborne_pct', 0):.2f}", flush=True)
        check(abs(got - expect) <= tol * expect,
              f"{name}: {got:.1f} % caught on the floor against {expect:.1f} % (exact, within {tol:.0%})")
        total = sum(v["left_pct"] + v["stuck_pct"] for v in fate["surfaces"].values()) + fate.get("airborne_pct", 0)
        check(abs(total - 100) < 0.5, f"{name}: every particle accounted for: {total:.2f} %")


try:
    main()
except Exception:  # noqa: BLE001
    traceback.print_exc()
    FAILS.append("exception")
print("FAILS:", FAILS)
print("PARTICLES", "PASS" if not FAILS else "FAIL", flush=True)
sys.stdout.flush()       # os._exit drops what print has not written yet
os._exit(0)
