# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Solid Flow page of Edit > Preferences."""

from __future__ import annotations

from PySide import QtWidgets

from .. import settings
from ..foam.case_writer import LEVEL_NAMES


class PreferencesPage:
    """FreeCAD asks a Python preference page for `form`, `loadSettings` and `saveSettings`."""

    def __init__(self, parent=None):
        from .panels.parts import Group, dspin, push_button, spin

        self.form = QtWidgets.QWidget(parent)
        self.form.setWindowTitle("Solid Flow")
        lay = QtWidgets.QVBoxLayout(self.form)

        new = Group("New studies", "What a new study starts with; each study can change it afterwards")
        self.level = QtWidgets.QComboBox()
        for lv, name in LEVEL_NAMES.items():
            self.level.addItem(f"Level {lv} — {name}", lv)
        new.row("Mesh level", self.level, "The mesh level a new study starts with. 3 suits most first runs.")
        self.cores = spin(0, 0, 256, "Processor cores a new study uses. Automatic picks a number for the "
                          "mesh size.", special="Automatic")
        new.row("Cores", self.cores, self.cores.toolTip())
        lay.addWidget(new)

        view = Group("3D view", "How studies and results show in the 3D view")
        self.labels = view.check("Label lids, inlets and outlets", "Name tags on lids and on inlets and "
                                 "outlets picked on faces (Flow ▸ Show Labels switches them too)", True)
        self.hover = view.check("Show the plotted value under the cursor", "Hover over a cut plot, surface "
                                "plot or trajectory to read the value there", True)
        self.speed = dspin(1.0, 0.1, 10.0, 1, "How fast the markers of new trajectories move: 1 crosses a "
                           "typical trajectory in about 8 seconds", 0.1, " ×")
        view.row("Animation speed", self.speed, self.speed.toolTip())
        self.legend_note = QtWidgets.QLabel("")
        self.legend = push_button("Reset Legend Position", "Put the colour legend back in its default corner "
                                  "of the view", self._reset_legend)
        view.row(self.legend_note, self.legend, self.legend.toolTip())
        lay.addWidget(view)

        start = Group("Start up")
        self.deps = start.check("Check for OpenFOAM when the workbench opens", "Look for a working OpenFOAM "
                                "the first time the workbench opens in a session", True)
        lay.addWidget(start)
        lay.addStretch(1)

    def loadSettings(self):
        p = settings.params()
        self.level.setCurrentIndex(self.level.findData(settings.default_mesh_level()))
        self.cores.setValue(settings.default_cores())
        self.labels.setChecked(p.GetBool("ShowLabels", True))
        self.hover.setChecked(settings.value_hover_on())
        self.speed.setValue(settings.default_animation_speed())
        self.deps.setChecked(settings.check_at_start())
        self.legend_note.setText("")

    def saveSettings(self):
        p = settings.params()
        p.SetInt("DefaultMeshLevel", int(self.level.currentData()))
        p.SetInt("DefaultCores", self.cores.value())
        labels_changed = p.GetBool("ShowLabels", True) != self.labels.isChecked()
        p.SetBool("ShowLabels", self.labels.isChecked())
        p.SetBool("ValueHover", self.hover.isChecked())
        p.SetFloat("DefaultAnimationSpeed", self.speed.value())
        p.SetBool("CheckDependenciesOnStart", self.deps.isChecked())
        if labels_changed:
            try:
                from . import glyphs

                import FreeCAD

                for doc in FreeCAD.listDocuments().values():
                    glyphs.refresh_labels(doc)
            except Exception:  # noqa: BLE001
                pass

    def _reset_legend(self):
        from ..results import legend

        legend.reset_position()
        self.legend_note.setText("Back in the corner.")


def register():
    import FreeCADGui

    FreeCADGui.addPreferencePage(PreferencesPage, "Solid Flow")
