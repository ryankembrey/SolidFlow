# SPDX-License-Identifier: LGPL-2.1-or-later
"""Local refinement panel."""

from __future__ import annotations

from .base import TaskPanel, accept_geometry, items_from_links, links_from_items
from .parts import spin

FACES_TIP = "The faces (or lids) to make the mesh finer around. Click one again to take it out."
LEVELS_TIP = "Each extra level halves the cell size next to these faces"


class RefinementPanel(TaskPanel):
    TITLE = "Local Refinement"
    ICON = "Refinement"

    def build(self):
        g = self.group("Faces", "Where the mesh is made finer")
        self.refs = self.list(g, "References", "faces", "Click faces or lids",
                              accept_geometry(("face", "lid")), FACES_TIP)
        self.refs.set_items(items_from_links(self.obj.References))
        g.explain("Refine round small gaps, sharp edges and the surfaces your goals measure.")
        r = self.group("Refinement", "How much finer the mesh is next to the faces")
        self.levels = spin(self.obj.ExtraLevels, 1, 3, LEVELS_TIP)
        r.row("Extra levels", self.levels, LEVELS_TIP)

    def apply(self):
        if not self.refs.items:
            raise ValueError("Pick the faces to refine around.")
        self.obj.References = links_from_items(self.doc, self.refs.items)
        self.obj.ExtraLevels = self.levels.value()
