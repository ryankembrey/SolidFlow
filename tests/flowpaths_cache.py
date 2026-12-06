# SPDX-License-Identifier: LGPL-2.1-or-later
"""Kept animation frames: one cycle of the trajectories' animation is drawn once and kept,
and each kept frame is the same picture a fresh drawing at that moment gives.

Run with:  freecadcmd tests/flowpaths_cache.py
"""
import math
import os
import sys
import time
import traceback

FAILS = []


def check(ok, what):
    print("PASS" if ok else "FAIL", what)
    if not ok:
        FAILS.append(what)


def coords(node):
    """The points of a frame's coordinate node (its fourth child: hints, colour, binding, points)."""
    import numpy as np
    from pivy import coin

    for i in range(node.getNumChildren()):
        c = node.getChild(i)
        if isinstance(c, coin.SoCoordinate3):
            return np.array([v.getValue() for v in c.point.getValues()])
    return None


def main():
    import numpy as np

    from freecad.SolidFlow.results import flowpaths as FP

    paths = []
    for i in range(60):
        s = np.linspace(0, 1, 300)
        pts = np.column_stack([s * 0.2, 0.01 * np.sin(6 * s + i) + 0.0005 * i, 0.01 * np.cos(4 * s + i)])
        speeds = 1 + 0.5 * np.sin(5 * s + i)
        paths.append(FP.Path(pts, speeds, speeds))

    for style in ("Spheres", "Arrows", "Pipes", "Lines"):
        a = FP.Animation(paths, style, 0.0008, 0.5, 1.5, "Rainbow")
        n = a.frames_for(1.0)
        check(FP.MIN_FRAMES <= n <= FP.MAX_FRAMES and abs(n - a.cycle * FP.FPS) <= 1,
              f"{style}: one frame per screen frame over a {a.cycle:.2f} s cycle: {n}")
        check(a.frames_for(0.25) >= n, f"{style}: slower play keeps more frames ({a.frames_for(0.25)})")
        a.keep_frames(n)
        check(not a.frame(0.0) and a.frame(0.0), f"{style}: a frame is drawn once, then shown as kept")
        t = time.perf_counter()
        while not a.full:
            a.warm(0.02)
        check(len(a.kept) == n and a.switch.getNumChildren() == n,
              f"{style}: warming keeps the whole cycle ({time.perf_counter() - t:.2f} s)")
        t = time.perf_counter()
        ok = all(a.frame(j / 60.0) for j in range(300))
        per = (time.perf_counter() - t) / 300
        check(ok and per < 0.002, f"{style}: five seconds of play needs no drawing: {per * 1e6:.0f} µs a frame")

        i = n // 3
        fresh = FP.Animation(paths, style, 0.0008, 0.5, 1.5, "Rainbow")
        fresh.frame(i * a.gap / a.frames / a.rate)
        p1, p2 = coords(a.switch.getChild(a.kept[i])), coords(fresh.live.root)
        check(p1 is not None and p2 is not None and p1.shape == p2.shape and float(np.abs(p1 - p2).max()) < 1e-6,
              f"{style}: a kept frame is the same picture as a fresh one")
        # the cycle repeats: a whole cycle later shows the same kept frame
        a.frame(0.25)
        shown = a.shown
        a.frame(0.25 + a.cycle)
        check(a.shown == shown, f"{style}: a cycle later the same frame shows")

        a.keep_frames(0)
        check(a.switch is None and a.root.getNumChildren() == 1 and not a.frame(0.1),
              f"{style}: keeping none draws every frame afresh (as Export Animation does)")

    # 500 trajectories of spheres (a stress test): every frame of the cycle still fits
    many = FP.Animation(paths * 9, "Spheres", 0.0008, 0.5, 1.5, "Rainbow")
    n = many.frames_for(1.0)
    want = min(FP.MAX_FRAMES, max(FP.MIN_FRAMES, int(math.ceil(many.cycle * FP.FPS))))
    check(n >= 0.85 * want and n * many.frame_bytes() <= FP.CACHE_MB * 1e6,
          f"540 sphere trajectories keep the cycle: {n} frames (of {want} wanted) of "
          f"{many.frame_bytes() / 1e6:.1f} MB")
    many.keep_frames(n)
    t = time.perf_counter()
    while not many.full:
        many.warm(0.05)
    took = time.perf_counter() - t
    check(len(many.kept) == n and took / n < 0.06, f"and draw it in {took:.1f} s ({1000 * took / n:.0f} ms a frame)")

    # memory: a plot too big to keep keeps nothing, rather than eat the machine's memory
    big = FP.Animation(paths * 40, "Spheres", 0.0008, 0.5, 1.5, "Rainbow")
    need = big.frame_bytes() * FP.MIN_FRAMES / 1e6
    check(big.frames_for(1.0) == 0 or need <= FP.CACHE_MB,
          f"a plot needing {need:.0f} MB for {FP.MIN_FRAMES} frames keeps none")
    mid = FP.Animation(paths * 4, "Spheres", 0.0008, 0.5, 1.5, "Rainbow")
    k = mid.frames_for(0.25)
    check(k == 0 or k * mid.frame_bytes() <= FP.CACHE_MB * 1e6,
          f"kept frames stay within {FP.CACHE_MB:.0f} MB: {k} × {mid.frame_bytes() / 1e6:.1f} MB")


try:
    sys.stdout.reconfigure(encoding="utf-8")
    main()
except Exception:  # noqa: BLE001
    traceback.print_exc()
    FAILS.append("exception")
print("FAILS:", FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
