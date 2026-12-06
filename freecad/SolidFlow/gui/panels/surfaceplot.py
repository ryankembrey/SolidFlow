# SPDX-License-Identifier: LGPL-2.1-or-later
"""Surface plot panel."""

from __future__ import annotations

from PySide import QtCore

from ...objects.results import SURFACE_CHOICES
from .base import accept_geometry, items_from_links, links_from_items
from .parts import combo, spin
from .results import ResultPanel

SURFACES_TIP = "Which surfaces of the fluid to colour"
FACES_TIP = ("The faces to colour: lids, or faces a condition or goal is on. Click one again to take "
             "it out; the plot follows each pick.")
SHADED_TIP = "Light the surface so its shape reads"
TRANSP_TIP = "See-through surfaces let cut plots and trajectories show inside"


class SurfacePlotPanel(ResultPanel):
    TITLE = "Surface Plot"
    ICON = "SurfacePlot"

    def build(self):
        g = self.group("Surfaces", "Which surfaces are coloured, and how they look")
        self.surfaces = combo(SURFACE_CHOICES, self.obj.Surfaces, SURFACES_TIP)
        g.row("Show on", self.surfaces, SURFACES_TIP)
        self.refs = self.list(g, "References", "faces", "Click lids or faces",
                              accept_geometry(("face", "lid")), FACES_TIP)
        self.refs.set_items(items_from_links(self.obj.References))
        self.shaded = g.check("Shaded", SHADED_TIP, self.obj.Shaded)
        self.transp = spin(int(self.obj.Transparency * 100), 0, 90, TRANSP_TIP, 5, suffix=" %")
        g.row("Transparency", self.transp, TRANSP_TIP)
        disp = self.display_group()
        self.status_line(disp)
        self._timer = QtCore.QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(500)            # several quick picks: one resample
        self._timer.timeout.connect(self._refs_changed)
        self.surfaces.currentTextChanged.connect(self._surfaces_changed)
        self.refs.row.set_visible(self.obj.Surfaces == "Picked faces")
        self.shaded.toggled.connect(self.live)
        self.transp.valueChanged.connect(self.live)
        if not self.obj.DataFile:
            QtCore.QTimer.singleShot(0, self.resample)

    def _surfaces_changed(self, text):
        picked = text == "Picked faces"
        self.refs.row.set_visible(picked)
        self.obj.Surfaces = text
        self.refresh_boxes()
        if picked and not self.refs.items:
            return
        self.resample()

    def picks_changed(self):
        self._timer.start()

    def _refs_changed(self):
        if self._closing:
            return
        self.obj.References = links_from_items(self.doc, self.refs.items)
        if self.obj.Surfaces == "Picked faces" and self.refs.items:
            self.resample()

    def live(self, *args):
        super().live()
        self.obj.Shaded = self.shaded.isChecked()
        self.obj.Transparency = self.transp.value() / 100.0

    def apply(self):
        if self.obj.Surfaces == "Picked faces":
            if not self.refs.items:
                raise ValueError("Pick the faces to colour.")
            refs = links_from_items(self.doc, self.refs.items)
            old = [(o.Name, tuple(s)) for o, s in self.obj.References]
            if [(o.Name, tuple(s)) for o, s in refs] != old:
                self.obj.References = refs
                self.resample()
        super().apply()
