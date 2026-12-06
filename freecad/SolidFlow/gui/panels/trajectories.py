# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flow trajectories panel."""

from __future__ import annotations

from PySide import QtCore

from ...objects.study import is_external, lids, study_of
from .base import accept_lids
from ...results.flowpaths import STYLES
from .parts import ValueSlider, combo, dspin
from .results import ResultPanel

SEEDS_TIP = ("The lids the trajectories start from, usually the inlets: click them in the 3D view or "
             "the tree. Click one again to take it out.")
COUNT_TIP = "Number of trajectories. They are traced again once the slider comes to rest."
COUNTS = [5, 10, 15, 20, 25, 30, 40, 50, 60, 75, 100, 125, 150, 200, 250, 300, 400, 500,
          600, 750, 1000, 1250, 1500, 2000]
SIZE_STEPS = [0.25, 0.35, 0.5, 0.7, 1.0, 1.4, 2.0, 2.8, 4.0, 5.6, 8.0]   # times the automatic size
WIDTH_TIP = "Line width in pixels"
STYLE_TIP = ("Lines; lines with arrows; pipes; arrows only; or spheres. Arrows and spheres are spaced by "
             "travel time, so they crowd where the flow is slow.")
SIZE_TIP = ("Radius of the pipes (spheres and arrows scale with it). Automatic sizes them to the "
            "model; slide right for thicker.")
ANIMATE_TIP = ("Move markers along the trajectories at the speed of the flow there, as particles carried "
               "by it would: spheres, arrows, or short pieces of line or pipe")
SPEED_TIP = "How fast the animation plays: 1 crosses a typical trajectory in about 8 seconds"
PATHS_TIP = "Draw the trajectories faintly under the moving markers"


class TrajectoriesPanel(ResultPanel):
    TITLE = "Flow Trajectories"
    ICON = "Trajectories"

    def build(self):
        study = study_of(self.obj)
        external = is_external(study)
        g = self.group("Start from", "Where the trajectories start, and how many there are")
        self.seeds = self.list(g, "Seeds", "lids", "Click inlet lids", accept_lids(lids(study)), SEEDS_TIP,
                               empty="A grid upstream of the bodies" if external else None)
        self.seeds.set_items([((s.Name, ""), s.Label) for s in self.obj.Seeds])
        self.count = ValueSlider(COUNTS, int(self.obj.Count), str, COUNT_TIP)
        g.row("Number", self.count, COUNT_TIP)
        self.width = dspin(self.obj.LineWidth, 0.5, 8, 1, WIDTH_TIP, 0.5)

        look = self.group("Draw as", "How the trajectories look")
        self.style = combo(STYLES, getattr(self.obj, "Style", "Lines"), STYLE_TIP)
        look.row("Style", self.style, STYLE_TIP)
        look.row("Line width", self.width, WIDTH_TIP)
        size = float(self.obj.Size.Value) if hasattr(self.obj, "Size") else 0.0
        self.size = ValueSlider(_sizes(study, size), round(size, 3), _size_text, SIZE_TIP)
        self.size_row = look.row("Size", self.size, SIZE_TIP)

        self.anim = self.group("Animation", ANIMATE_TIP, checkable=True,
                               checked=bool(getattr(self.obj, "Animate", False)))
        self.speed = dspin(getattr(self.obj, "AnimationSpeed", 1.0), 0.1, 10.0, 2, SPEED_TIP, 0.25, " ×")
        self.anim.row("Speed", self.speed, SPEED_TIP)
        self.paths = self.anim.check("Show the trajectories", PATHS_TIP, getattr(self.obj, "ShowPaths", True))

        disp = self.display_group()
        self.status_line(disp)
        self.width.valueChanged.connect(self.live)
        self.style.currentTextChanged.connect(self.live)
        self.size.settled.connect(self.live)
        self.anim.toggled.connect(self.live)
        self.speed.editingFinished.connect(self.live)
        self.paths.toggled.connect(self.live)
        self.count.settled.connect(self._update)
        self.seeds.changed.connect(self.count.nudge)       # new lids: trace again too
        self._style_rows()
        if not self.obj.DataFile and (self.obj.Seeds or external):
            QtCore.QTimer.singleShot(0, self.resample)

    def _apply_seeds(self):
        seeds = [self.doc.getObject(name) for (name, _s), _t in self.seeds.items]
        self.obj.Seeds = [s for s in seeds if s is not None]
        self.obj.Count = int(self.count.value())

    def _update(self, *_args):
        self._apply_seeds()
        if self.obj.Seeds or is_external(study_of(self.obj)):
            self.resample()

    def _style_rows(self):
        self.size_row.set_visible(self.style.currentText() != "Lines" or self.anim.isChecked())

    def live(self, *args):
        super().live()
        self.obj.LineWidth = self.width.value()
        if hasattr(self.obj, "Style"):
            self._style_rows()
            self.obj.Style = self.style.currentText()
            self.obj.Size = self.size.value()
            self.obj.AnimationSpeed = self.speed.value()
            self.obj.ShowPaths = self.paths.isChecked()
            self.obj.Animate = self.anim.isChecked()

    def apply(self):
        super().apply()
        self._apply_seeds()


def _sizes(study, current: float) -> list:
    """Slider stops for the pipe radius (mm): Automatic (0), then multiples of the radius
    Automatic gives, rounded to two figures."""
    from ...objects.study import focus_box

    bb = focus_box(study)
    auto = 0.004 * (bb.DiagonalLength if bb.isValid() else 100.0)
    stops = {0.0}
    for k in SIZE_STEPS:
        v = auto * k
        stops.add(float(f"{v:.2g}"))
    if current > 0:
        stops.add(round(current, 3))
    return sorted(stops)


def _size_text(v: float) -> str:
    return "Automatic" if v <= 0 else f"{v:g} mm"
