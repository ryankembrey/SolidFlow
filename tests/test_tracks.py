# SPDX-License-Identifier: LGPL-2.1-or-later
"""Trajectories carried on past walls (results/tracks.py), without OpenFOAM.

Run with:  python3 -m unittest tests/test_tracks.py
"""
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from freecad.SolidFlow.results import tracks as T  # noqa: E402
from freecad.SolidFlow.results import vtk_legacy as VTK  # noqa: E402

HEADER = 'FoamFile\n{\n    format      %s;\n    class       volVectorField;\n    object      C;\n}\n\n'


def c_file(binary: bool) -> str:
    cells = np.array([[0.0, 0, 0], [1, 0, 0], [2, 0, 0]])
    wall = np.array([[0.0, 1, 0], [1, 1, 0]])

    def lst(a):
        if binary:
            return b"nonuniform List<vector> \n%d\n(" % len(a) + a.astype("<f8").tobytes() + b")"
        return ("nonuniform List<vector> \n%d\n(\n" % len(a)
                + "\n".join("(%g %g %g)" % tuple(p) for p in a) + "\n)\n").encode()

    data = (HEADER % ("binary" if binary else "ascii")).encode() + b"internalField   " + lst(cells) + b";\n"
    data += (b"boundaryField\n{\n    walls\n    {\n        type            calculated;\n        value           "
             + lst(wall) + b";\n    }\n    Outlet\n    {\n        type            calculated;\n"
             b"        value           uniform (3 0 0);\n    }\n    empty_\n    {\n        type empty;\n    }\n}\n")
    fd, path = tempfile.mkstemp()
    os.write(fd, data)
    os.close(fd)
    return path


class Tracks(unittest.TestCase):
    def test_reads_ascii_and_binary(self):
        for binary in (False, True):
            cells, patches = T.read_centres(c_file(binary))
            self.assertEqual(cells.shape, (3, 3))
            self.assertEqual(sorted(patches), ["Outlet", "walls"])
            self.assertTrue(np.allclose(patches["walls"][1], [1, 1, 0]))
            self.assertTrue(np.allclose(patches["Outlet"][0], [3, 0, 0]))

    def test_restarts_at_walls_until_an_opening(self):
        # a channel along x: cells on the centre line, walls above and below, outlet at x = 10
        xs = np.arange(0.0, 10.0, 0.5)
        cells = np.array([[x, 0.0, 0.0] for x in xs])
        walls = np.array([[x, s, 0.0] for x in xs for s in (-1.0, 1.0)])
        b = T.Boundary(cells, {"walls": walls, "Outlet": np.array([[10.0, 0, 0]])}, {"walls"})

        def segment(p0, length=3.0):
            # drifts up into the wall over *length*, or ends at the outlet
            x1 = min(p0[0] + length, 10.0)
            pts = np.array([[x, p0[1] + (1.0 - p0[1]) * (x - p0[0]) / length if x1 < 10 else 0.0, 0]
                            for x in np.linspace(p0[0], x1, 7)])
            return pts

        def trace(seeds):
            parts = [VTK.PolyData(segment(s), lines=[np.arange(7)], point_data={"p": np.zeros(7)})
                     for s in seeds]
            return VTK.merge(parts)

        start = VTK.PolyData(segment(np.array([0.0, 0, 0])), lines=[np.arange(7)],
                             point_data={"p": np.zeros(7)})
        out = T.continue_tracks(start, trace, b)
        self.assertEqual(len(out.lines), 1)
        end = out.points[out.lines[0][-1]]
        self.assertAlmostEqual(end[0], 10.0)
        self.assertEqual(len(out.point_data["p"]), len(out.points))


if __name__ == "__main__":
    unittest.main()
