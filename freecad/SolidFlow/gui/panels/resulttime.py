# SPDX-License-Identifier: LGPL-2.1-or-later
"""Result Time: step a transient study's plots through its saved moments."""

from __future__ import annotations

import FreeCADGui
from PySide import QtCore, QtWidgets

from ...objects import study as ST
from .base import TaskPanel
from .parts import hbox, push_button

SLIDER_TIP = "Drag to a saved moment; the plots redraw when you let go"
PREV_TIP = "The saved moment before"
NEXT_TIP = "The saved moment after"
LATEST_TIP = "The end of the run"


class ResultTimePanel(TaskPanel):
    TITLE = "Result Time"
    ICON = "Time"
    UNDO = False

    def build(self):
        self.times = ST.update_result_times(self.obj)
        g = self.group("Moment shown", "Every result plot of the study shows this saved moment")
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, max(0, len(self.times) - 1))
        self.slider.setTickPosition(QtWidgets.QSlider.TicksBelow)
        self.slider.setToolTip(SLIDER_TIP)
        g.wide(self.slider, SLIDER_TIP)
        self.label = g.note("")
        self.prev = push_button("◀ Earlier", PREV_TIP, lambda: self._step(-1))
        self.next = push_button("Later ▶", NEXT_TIP, lambda: self._step(1))
        self.latest = push_button("Latest", LATEST_TIP, lambda: self._go(len(self.times) - 1))
        g.wide(hbox(self.prev, self.latest, self.next, stretch=None))
        current = self.obj.ResultTime
        self.slider.setValue(self.times.index(current) if current in self.times else len(self.times) - 1)
        self.slider.valueChanged.connect(self._show_label)
        self.slider.sliderReleased.connect(self._apply)
        self.slider.actionTriggered.connect(lambda *_: None if self.slider.isSliderDown() else
                                            QtCore.QTimer.singleShot(0, self._apply))
        self._show_label()
        if not self.times:
            self.show_warning("This study has no saved moments yet. Run it as a transient study first.")

    def _show_label(self, *_):
        if not self.times:
            self.label.setText("")
            return
        i = self.slider.value()
        self.label.setText(f"t = {float(self.times[i]):g} s   ·   {i + 1} of {len(self.times)}")
        self.prev.setEnabled(i > 0)
        self.next.setEnabled(i < len(self.times) - 1)

    def _step(self, d):
        self._go(self.slider.value() + d)

    def _go(self, i):
        if self.times:
            self.slider.setValue(max(0, min(len(self.times) - 1, i)))
            self._apply()

    def _apply(self):
        if not self.times:
            return
        i = self.slider.value()
        want = ST.LATEST if i == len(self.times) - 1 else self.times[i]
        if self.obj.ResultTime != want:
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.BusyCursor)
            try:
                self.obj.ResultTime = want         # the study redraws its plots at this moment
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()

    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Close

    def apply(self):
        pass


def show(study):
    if FreeCADGui.Control.activeDialog():
        FreeCADGui.Control.closeDialog()
    FreeCADGui.Control.showDialog(ResultTimePanel(study))
