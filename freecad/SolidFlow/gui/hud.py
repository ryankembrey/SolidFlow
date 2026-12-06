# SPDX-License-Identifier: LGPL-2.1-or-later
"""The playback bar: a small floating bar at the foot of the 3D view while flow trajectories
are in view, to play and pause their moving markers, set their speed and export them, and,
for a transient study, to scrub through its saved moments.

It reads everything from the document each time it looks (a few times a second), so it
needs no hooks in the plots: show a trajectory plot and it appears, hide it and it goes."""

from __future__ import annotations

import FreeCAD
from PySide import QtCore, QtGui, QtWidgets

from ..objects import study as ST
from .panels import parts

PLAY_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
            '<path d="M4.5 2.8v10.4c0 .5.5.8.9.5l8-5.2a.6.6 0 0 0 0-1L5.4 2.3c-.4-.3-.9 0-.9.5z" '
            'fill="COLOR"/></svg>')
PAUSE_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
             '<rect x="3.5" y="2.5" width="3" height="11" rx="1" fill="COLOR"/>'
             '<rect x="9.5" y="2.5" width="3" height="11" rx="1" fill="COLOR"/></svg>')
EXPORT_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none" stroke="COLOR" '
              'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'
              '<path d="M8 2v8M4.8 6.8 8 10l3.2-3.2M2.5 11v1.8c0 .4.3.7.7.7h9.6c.4 0 .7-.3.7-.7V11"/></svg>')
STEP_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
            '<path d="M5 3.2v9.6c0 .4.4.6.7.4l6.6-4.8a.5.5 0 0 0 0-.8L5.7 2.8c-.3-.2-.7 0-.7.4z" fill="COLOR"/>'
            '<rect x="12" y="3" width="1.6" height="10" rx=".8" fill="COLOR"/></svg>')
BACK_SVG = STEP_SVG.replace('viewBox="0 0 16 16">', 'viewBox="0 0 16 16"><g transform="matrix(-1 0 0 1 16 0)">', 1) \
                   .replace("</svg>", "</g></svg>")

SPEEDS = (0.25, 0.5, 1.0, 2.0, 4.0)
MARGIN = 18             # from the foot of the view
LOOK_MS = 400           # how often the bar looks at the document


def _speed_text(f: float) -> str:
    return ("%g" % f).lstrip("0") + "×" if f < 1 else "%g×" % f


def _button(svg, tip) -> QtWidgets.QToolButton:
    b = QtWidgets.QToolButton()
    b.setIcon(parts.svg_icon(svg, 18, parts.HUD_TEXT))
    b.setIconSize(QtCore.QSize(18, 18))
    b.setToolTip(tip)
    b.setCursor(QtCore.Qt.PointingHandCursor)
    b.setAutoRaise(True)
    return b


def _rule() -> QtWidgets.QFrame:
    r = QtWidgets.QFrame()
    r.setObjectName("SFHudRule")
    r.setFixedSize(1, 18)
    return r


class PlaybackBar(QtWidgets.QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        parts.style_hud(self)
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.setCursor(QtCore.Qt.ArrowCursor)
        self.speed_factor = 1.0
        self.study = None
        self.times: list = []
        self._pending = None

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 12, 4)
        lay.setSpacing(4)

        self.play = _button(PLAY_SVG, "Play the flow (moving markers along the trajectories)")
        self.play.setIconSize(QtCore.QSize(20, 20))
        self.play.clicked.connect(self._play)
        lay.addWidget(self.play)

        self.speed = QtWidgets.QToolButton()
        self.speed.setText(_speed_text(1.0))
        self.speed.setToolTip("Playback speed: how fast the markers move, against the flow's own speed")
        self.speed.setCursor(QtCore.Qt.PointingHandCursor)
        self.speed.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.speed.setMinimumWidth(40)
        menu = parts.hud_menu(self.speed)
        group = getattr(QtGui, "QActionGroup", None) or QtWidgets.QActionGroup   # Qt 6, Qt 5
        group = group(menu)
        self._speed_actions = {}
        for f in SPEEDS:
            a = menu.addAction(_speed_text(f))
            a.setCheckable(True)
            a.setChecked(f == 1.0)
            group.addAction(a)
            a.triggered.connect(lambda _=False, f=f: self.set_speed(f))
            self._speed_actions[f] = a
        self.speed.setMenu(menu)
        lay.addWidget(self.speed)

        # the transient study's saved moments
        self.time_rule = _rule()
        lay.addWidget(self.time_rule)
        self.back = _button(BACK_SVG, "The saved moment before")
        self.back.clicked.connect(lambda: self.step(-1))
        lay.addWidget(self.back)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setFixedWidth(170)
        self.slider.setCursor(QtCore.Qt.PointingHandCursor)
        self.slider.setToolTip("The moment the result plots show: drag through the saved moments")
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderReleased.connect(self._commit)
        lay.addWidget(self.slider)
        self.forward = _button(STEP_SVG, "The saved moment after")
        self.forward.clicked.connect(lambda: self.step(1))
        lay.addWidget(self.forward)
        self.time = QtWidgets.QLabel()
        self.time.setMinimumWidth(64)
        lay.addWidget(self.time)
        self._time_widgets = (self.time_rule, self.back, self.slider, self.forward, self.time)

        lay.addWidget(_rule())
        self.export = _button(EXPORT_SVG, "Export the animation as a GIF or an MP4 video")
        self.export.clicked.connect(self._export)
        lay.addWidget(self.export)

        self._commit_timer = QtCore.QTimer(self)
        self._commit_timer.setSingleShot(True)
        self._commit_timer.setInterval(220)
        self._commit_timer.timeout.connect(self._commit)

    # -- what it shows -------------------------------------------------------------
    def update_from(self, trajectories: list, study, times: list) -> None:
        vps = [o.ViewObject.Proxy for o in trajectories]
        playing = any(getattr(vp, "animated", False) and vp.playing for vp in vps)
        self.play.setIcon(parts.svg_icon(PAUSE_SVG if playing else PLAY_SVG, 20, parts.HUD_TEXT))
        self.play.setToolTip("Pause the flow" if playing else
                             "Play the flow (moving markers along the trajectories)")
        self.play.setProperty("playing", playing)
        for w in (self.play, self.speed, self.export):
            w.setVisible(bool(trajectories))
        for vp in vps:
            if abs(getattr(vp, "speed_factor", 1.0) - self.speed_factor) > 1e-9:
                vp.set_speed_factor(self.speed_factor)
        self.trajectories = trajectories

        show_time = len(times) > 1
        for w in self._time_widgets:
            w.setVisible(show_time)
        self.time_rule.setVisible(show_time and bool(trajectories))
        self.study, self.times = (study, times) if show_time else (None, [])
        if show_time and not self.slider.isSliderDown() and not self._commit_timer.isActive():
            self.slider.blockSignals(True)
            self.slider.setRange(0, len(times) - 1)
            self.slider.setValue(self._current_index())
            self.slider.blockSignals(False)
            self._label(self.slider.value())
            self.back.setEnabled(self.slider.value() > 0)
            self.forward.setEnabled(self.slider.value() < len(times) - 1)

    def _current_index(self) -> int:
        t = getattr(self.study, "ResultTime", ST.LATEST)
        return self.times.index(t) if t in self.times else len(self.times) - 1

    def _label(self, i: int) -> None:
        if 0 <= i < len(self.times):
            self.time.setText(f"t = {self.times[i]} s")

    # -- what it does --------------------------------------------------------------
    def _play(self):
        from . import commands

        commands.play_pause(getattr(self, "trajectories", None) or None)
        _refresh_soon()

    def set_speed(self, f: float):
        self.speed_factor = f
        self.speed.setText(_speed_text(f))
        if f in self._speed_actions:
            self._speed_actions[f].setChecked(True)
        for o in getattr(self, "trajectories", []):
            o.ViewObject.Proxy.set_speed_factor(f)

    def step(self, d: int):
        if not self.times:
            return
        i = max(0, min(len(self.times) - 1, self.slider.value() + d))
        self.slider.setValue(i)
        self._commit()

    def _slid(self, i: int):
        self._label(i)
        if not self.slider.isSliderDown():       # keys, wheel, clicks on the groove
            self._commit_timer.start()

    def _commit(self):
        self._commit_timer.stop()
        study, i = self.study, self.slider.value()
        if study is None or not (0 <= i < len(self.times)):
            return
        want = self.times[i] if i < len(self.times) - 1 else ST.LATEST
        if study.ResultTime == want or (want == ST.LATEST and study.ResultTime == self.times[-1]):
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.BusyCursor)
        try:
            study.ResultTime = want              # the study redraws its plots at that moment
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

    def _export(self):
        from . import commands

        objs = getattr(self, "trajectories", [])
        commands.export_animation(objs[0] if objs else None)

    def contextMenuEvent(self, ev):
        ev.accept()                                # not the 3D view's menu under the bar


# -- keeping it in place --------------------------------------------------------------

def _transient_times(study) -> list:
    # (results out of date with the setup still show, as the plots do)
    if study is None or not ST.is_transient(study) or getattr(study, "State", "") not in ("Solved", "Out of date") \
            or not getattr(study, "CaseFolder", ""):
        return []
    try:
        return [t for t in study.getEnumerationsOfProperty("ResultTime") if t != ST.LATEST]
    except Exception:  # noqa: BLE001
        return []


class Hud(QtCore.QObject):
    def __init__(self):
        super().__init__()
        self.bar: PlaybackBar | None = None
        self.view = None
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(LOOK_MS)
        self.timer.timeout.connect(self.refresh)

    def start(self):
        self.timer.start()
        QtCore.QTimer.singleShot(0, self.refresh)

    def stop(self):
        self.timer.stop()
        if self._alive():
            self.bar.hide()

    def _alive(self) -> bool:
        if self.bar is None:
            return False
        try:
            import shiboken6

            return shiboken6.isValid(self.bar)
        except Exception:  # noqa: BLE001
            return True

    def refresh(self):
        try:
            self._refresh()
        except Exception:  # noqa: BLE001 - a convenience, never in the way
            if self._alive():
                self.bar.hide()

    def _refresh(self):
        from ..results import legend
        from . import commands

        gv = legend._active_graphics_view() if FreeCAD.ActiveDocument is not None else None
        trajectories = commands.shown_trajectories() if gv is not None else []
        study = commands._peek_study() if gv is not None else None
        times = _transient_times(study) if study is not None and _has_shown_plots(study) else []
        if gv is None or not (trajectories or len(times) > 1):
            if self._alive():
                self.bar.hide()
            return
        if not self._alive():
            self.bar, self.view = PlaybackBar(), None
        if self.view is None or not legend._same(self.view, gv):
            if self.view is not None:
                try:
                    self.view.removeEventFilter(self)
                except Exception:  # noqa: BLE001 - the old view went away
                    pass
            self.bar.setParent(gv)
            self.view = gv
            gv.installEventFilter(self)
        self.bar.update_from(trajectories, study, times)
        self.place()
        if not self.bar.isVisible():
            self.bar.show()
        self.bar.raise_()

    def place(self):
        if not self._alive() or self.view is None:
            return
        self.bar.adjustSize()
        r = self.view.rect()
        self.bar.move(max(4, (r.width() - self.bar.width()) // 2), max(4, r.height() - self.bar.height() - MARGIN))

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Resize:
            QtCore.QTimer.singleShot(0, self.place)
        return False


def _has_shown_plots(study) -> bool:
    from . import commands

    try:
        return any(o.ViewObject.Visibility for o in commands._plots(study) if o.ViewObject is not None)
    except Exception:  # noqa: BLE001
        return False


_hud: Hud | None = None


def start():
    global _hud
    if _hud is None:
        _hud = Hud()
    _hud.start()


def stop():
    if _hud is not None:
        _hud.stop()


def bar() -> PlaybackBar | None:
    """The bar, when it is showing (for tests)."""
    if _hud is None or not _hud._alive() or not _hud.bar.isVisible():
        return None
    return _hud.bar


def _refresh_soon():
    if _hud is not None:
        QtCore.QTimer.singleShot(60, _hud.refresh)
