# SPDX-License-Identifier: LGPL-2.1-or-later
"""Particle Injection panel: where particles come in, when, how much, their sizes and charge."""

from __future__ import annotations

from ...foam import spec as S
from ...objects import regions as R
from .base import TaskPanel, accept_axis, accept_geometry, items_from_links, links_from_items
from .parts import PointTable, Switch, combo, dspin, spin

FACE_TIP = "A face or a lid the particles come in over, spread evenly; they start at rest and the flow carries them"
NOZZLE_TIP = "A circular edge or a round face: particles leave its centre in a cone along its axis"
CONE_TIP = "The full angle of the spray cone"
SPEED_TIP = "How fast the particles leave the nozzle"
START_TIP = "When the particles start coming in, after the start of the run"
DURATION_TIP = "How long they keep coming in"
MASS_TIP = "The mass of particles put in, in all"
PARCELS_TIP = ("Packets of particles tracked. Each stands for many particles of one size. More give smoother "
               "statistics (thousands are typical) and take longer.")
DENSITY_TIP = "The density of the particle material"
SIZE_TIP = ("How the mass is spread over particle sizes. Log-normal by mass: the mass median diameter and the "
            "geometric standard deviation, as aerosol sizes are usually quoted. Or normal, Rosin-Rammler, one "
            "size, or a measured table.")
MEDIAN_TIP = "The mass median diameter (log-normal), the mean (normal), the scale (Rosin-Rammler) or the one size"
SPREAD_TIP = ("Log-normal: the geometric standard deviation (above 1). Normal: the standard deviation, µm. "
              "Rosin-Rammler: the shape number n.")
TABLE_TIP = "Measured sizes: each diameter, µm, and the share of the mass at it, %"
CLASSES_TIP = ("Diameters, µm, that split the particles into size classes, separated by spaces. Where the "
               "particles go is reported class by class, as an impactor's stages would.")
CHARGE_TIP = ("Charge per mass, pC/µg, either sign. Felt where walls are charged (Wall conditions ▸ Electric "
              "charge); 0 for uncharged particles.")


class ParticlesPanel(TaskPanel):
    TITLE = "Particle Injection"
    ICON = "Particles"

    def build(self):
        o = self.obj
        g = self.group("Where", "Where the particles come into the flow")
        self.source = Switch([R.FROM_FACE, R.FROM_NOZZLE], {R.FROM_FACE: FACE_TIP, R.FROM_NOZZLE: NOZZLE_TIP})
        self.source.set_value(o.Source)
        g.wide(self.source, "Where the particles come in")
        self.face = self.field(g, "Face", "Face", "face or lid", "Click the face or lid particles come in over",
                               accept_geometry(("face", "lid")), FACE_TIP, empty="None")
        self.face.set_items(items_from_links(o.Face))
        self.nozzle = self.field(g, "Nozzle", "Nozzle", "edge or face", "Click a circular edge or a round face",
                                 accept_axis(), NOZZLE_TIP, empty="None")
        if o.Nozzle:
            src, subs = o.Nozzle
            self.nozzle.set_items(items_from_links([(src, list(subs))]))
        self.reverse = g.check("Point the nozzle the other way", "Spray along the axis the other way", o.Reverse)
        self.cone = dspin(o.ConeAngle, 0.0, 180.0, 1, CONE_TIP, 5, " °")
        self.cone_row = g.row("Cone angle", self.cone, CONE_TIP)
        self.speed = dspin(o.Speed, 0.0, 1e4, 2, SPEED_TIP, 1, " m/s")
        self.speed_row = g.row("Speed", self.speed, SPEED_TIP)
        self.source.changed.connect(self._source)

        t = self.group("When and how much", "When the particles come in, and how many")
        self.start = dspin(o.Start, 0.0, 1e6, 4, START_TIP, 0.05, " s")
        t.row("Start", self.start, START_TIP)
        self.duration = dspin(o.Duration, 1e-6, 1e6, 4, DURATION_TIP, 0.05, " s")
        t.row("Duration", self.duration, DURATION_TIP)
        self.mass = dspin(o.Mass, 1e-9, 1e9, 4, MASS_TIP, 0.1, " mg")
        t.row("Mass", self.mass, MASS_TIP)
        self.parcels = spin(o.Parcels, 50, 10_000_000, PARCELS_TIP, 1000)
        t.row("Parcels", self.parcels, PARCELS_TIP)

        p = self.group("Particles", "What the particles are")
        self.density = dspin(o.Density, 1.0, 1e5, 1, DENSITY_TIP, 100, " kg/m³")
        p.row("Density", self.density, DENSITY_TIP)
        self.size = combo(list(S.PARTICLE_SIZES), o.SizeModel, SIZE_TIP)
        p.row("Sizes", self.size, SIZE_TIP)
        self.median = dspin(o.MedianDiameter, 0.0, 1e5, 3, MEDIAN_TIP, 0.5, " µm")
        self.median_row = p.row("Median", self.median, MEDIAN_TIP)
        self.spread = dspin(o.Spread, 0.0, 1e5, 3, SPREAD_TIP, 0.1)
        self.spread_row = p.row("Spread", self.spread, SPREAD_TIP)
        self.table = PointTable(["Diameter, µm", "Mass, %"], list(zip(o.TableDiameters, o.TableMass)), TABLE_TIP)
        self.table_row = p.wide(self.table, TABLE_TIP)
        self.size.currentTextChanged.connect(self._size)
        self.charge = dspin(o.Charge, -1e6, 1e6, 3, CHARGE_TIP, 1, " pC/µg")
        p.row("Charge", self.charge, CHARGE_TIP)

        r = self.group("Results", "How the results are split")
        from PySide import QtWidgets

        self.classes = QtWidgets.QLineEdit(" ".join(f"{e:g}" for e in o.ClassEdges))
        self.classes.setToolTip(CLASSES_TIP)
        r.row("Size classes", self.classes, CLASSES_TIP)
        self._source(self.source.value())
        self._size(self.size.currentText())

    def _source(self, value):
        nozzle = value == R.FROM_NOZZLE
        self.face.row.set_visible(not nozzle)
        for w in (self.nozzle.row, self.cone_row, self.speed_row):
            w.set_visible(nozzle)
        self.reverse.row.set_visible(nozzle)

    def _size(self, text):
        table = text == "Table by mass"
        self.table_row.set_visible(table)
        self.median_row.set_visible(not table)
        self.spread_row.set_visible(text not in ("Table by mass", "One size"))

    def apply(self):
        o = self.obj
        nozzle = self.source.value() == R.FROM_NOZZLE
        if nozzle and not self.nozzle.items:
            raise ValueError("Pick a circular edge or a round face for the nozzle.")
        if not nozzle and not self.face.items:
            raise ValueError("Pick the face or lid the particles come in over.")
        try:
            edges = [float(x) for x in self.classes.text().replace(",", " ").split()]
        except ValueError:
            raise ValueError("Size classes: give diameters in µm separated by spaces, such as 1 2 3 5 10.") from None
        o.Source = self.source.value()
        o.Face = links_from_items(self.doc, self.face.items) if not nozzle else []
        if self.nozzle.items:
            (name, sub), _text = self.nozzle.items[0]
            o.Nozzle = (self.doc.getObject(name), [sub])
        o.Reverse = self.reverse.isChecked()
        o.ConeAngle, o.Speed = self.cone.value(), self.speed.value()
        o.Start, o.Duration = self.start.value(), self.duration.value()
        o.Mass, o.Parcels, o.Density = self.mass.value(), self.parcels.value(), self.density.value()
        o.SizeModel, o.MedianDiameter, o.Spread = self.size.currentText(), self.median.value(), self.spread.value()
        rows = self.table.points()
        o.TableDiameters, o.TableMass = [r[0] for r in rows], [r[1] for r in rows]
        o.ClassEdges = sorted(e for e in edges if e > 0)
        o.Charge = self.charge.value()


__all__ = ["ParticlesPanel", "R"]
