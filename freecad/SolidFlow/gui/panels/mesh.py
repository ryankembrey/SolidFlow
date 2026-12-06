# SPDX-License-Identifier: LGPL-2.1-or-later
"""Mesh panel: one level slider with a cell and memory estimate."""

from __future__ import annotations

from PySide import QtCore, QtWidgets

from ...foam.case_writer import LEVEL_NAMES
from ...objects.study import study_of
from .base import TaskPanel
from .parts import hbox, spin


class MeshPanel(TaskPanel):
    TITLE = "Mesh"
    ICON = "Mesh"

    LEVEL_TIP = "Higher levels resolve small passages and walls better but take longer"
    LAYERS_TIP = "Thin cells along the walls. Recommended: they make wall friction and pressure drop more accurate."
    COUNT_TIP = "How many layers to grow on the walls (Automatic follows the level)"

    def build(self):
        g = self.group("Resolution", "How fine the mesh is")
        self.level = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.level.setRange(1, 5)
        self.level.setPageStep(1)
        self.level.setTickPosition(QtWidgets.QSlider.TicksBelow)
        self.level.setTickInterval(1)
        self.level.setValue(self.obj.Level)
        g.wide(hbox(QtWidgets.QLabel("Coarse"), self.level, QtWidgets.QLabel("Fine"), stretch=1), self.LEVEL_TIP)
        self.level_text = g.note("")
        self.estimate = g.note("")

        self.layer_box = self.group("Boundary layers", self.LAYERS_TIP, checkable=True,
                                    checked=self.obj.BoundaryLayers)
        self.count = spin(self.obj.LayerCount, 0, 10, self.COUNT_TIP, special="Automatic")
        self.layer_box.row("Layers", self.count, self.COUNT_TIP)
        g.explain("Use Local Refinement on small features, and Preview Mesh to look at the mesh before solving.")
        self.level.valueChanged.connect(self._update)
        self.layer_box.toggled.connect(lambda _on: self._update())
        self._update()

    def _update(self):
        lv = self.level.value()
        self.level_text.setText(f"Level {lv} — {LEVEL_NAMES[lv]}")
        study = study_of(self.obj)
        text = ""
        try:
            from ...foam import case_writer as W

            fv = study.FluidVolume
            if fv and not fv.Shape.isNull() and fv.Shape.Solids:
                fluid = fv.Shape.Solids[0]
                patches = {lid.Name: lid.Shape.Faces for lid in fv.Lids if not lid.Shape.isNull()}
                base, passage = W.sizing(fluid, patches, set(patches), lv)
                cells = W.estimate_cells(fluid.Volume * 1e-9, fluid.Area * 1e-6, base,
                                         W.MESH_LEVELS[lv]["surface"])
                cells = int(cells * (1.4 if self.layer_box.isChecked() else 1.0))
                mem = cells * 1.2e-6      # GB, roughly 1.2 kB per cell for simpleFoam + k-ω SST
                text = (f"About {cells:,} cells (base cell {base * 1000:.2g} mm, smallest opening "
                        f"{passage * 1000:.3g} mm). Needs roughly {max(mem, 0.1):.1f} GB of memory.")
        except Exception:
            text = ""
        self.estimate.setText(text or "Check the fluid volume to see a cell estimate.")

    def apply(self):
        self.obj.Level = self.level.value()
        self.obj.BoundaryLayers = self.layer_box.isChecked()
        self.obj.LayerCount = self.count.value()
        self.obj.Label = f"Mesh — Level {self.obj.Level} ({LEVEL_NAMES[self.obj.Level]})"
