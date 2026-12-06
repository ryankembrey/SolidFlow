# SPDX-License-Identifier: LGPL-2.1-or-later
"""Running a study: write the case, run OpenFOAM in the background, show progress.

The Run Monitor is a dock beside the 3D view. It shows the stages, a live chart
per goal (with the band the goal must settle into), residuals, and the log.
FreeCAD stays usable while the solver runs.
"""

from __future__ import annotations

import json
import os
import re
import time

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from .. import settings
from ..foam import case_writer as W
from ..foam import monitor as M
from ..foam import pipeline as P
from ..objects import build as B
from ..objects import study as ST
from ..objects.study import goals
from .chart import LineChart

STAGES = [("mesh", "Mesh"), ("init", "Initialise"), ("solve", "Solve"), ("post", "Results")]

_controller = None     # one run at a time


def running() -> bool:
    return _controller is not None and _controller.active


# --------------------------------------------------------------------------------------
# Plain-language failure messages
# --------------------------------------------------------------------------------------

# what the solver calls its equations, in the words of the residual chart
RESIDUAL_NAMES = {"p_rgh": "p", "h": "Energy", "h_solid": "Energy (solids)"}


def fatal_error(log_text: str) -> str:
    """The first line of OpenFOAM's FOAM FATAL ERROR message in a log, or "". (A parallel
    run prints it once per process, interleaved, so only the first line is reliable.)"""
    lines = [re.sub(r"^\[\d+\]\s?", "", ln).strip() for ln in log_text.splitlines()]
    for i, ln in enumerate(lines):
        if "FOAM FATAL" not in ln:
            continue
        for nxt in lines[i + 1:i + 8]:
            if not nxt or nxt.startswith("-->") or nxt.startswith("FOAM") or nxt.startswith("From "):
                continue
            nxt = re.sub(r"(openfoam-)?\d{4}\)$", "", nxt).strip()   # the other processes' header
            return nxt.rstrip(".") + "."
    return ""


def explain_failure(step: P.Step, log_text: str) -> str:
    t = step.title
    if "snappyHexMesh" in " ".join(step.argv or []):
        return ("The mesh could not be fitted to the geometry. Try a different mesh level, check the part "
                "for tiny gaps or slivers, or add a local refinement at small features.")
    if "blockMesh" in " ".join(step.argv or []):
        return "The background mesh could not be created (is the part very large or very small?)."
    fatal = fatal_error(log_text)
    if fatal:
        return ("OpenFOAM stopped with an error: " + fatal + " This is a problem with the case the "
                "workbench wrote, not with your model: please report it, with the log below.")
    if step.monitored:
        if "Floating point exception" in log_text or re.search(r"\bnan\b", log_text, re.IGNORECASE):
            return ("The solution diverged. This is usually a mesh problem near a sharp edge or tiny gap, or "
                    "conditions that cannot be met together (for example two velocity inlets and no outlet). "
                    "Try a finer mesh level or check the conditions.")
        if "MPI" in log_text or "mpirun" in log_text:
            return "The parallel run failed. Set Cores to 1 in the study settings and run again."
        return "The solver stopped with an error. The log below shows the details."
    if "decomposePar" in " ".join(step.argv or []):
        return "The mesh could not be split for a parallel run. Set Cores to 1 in the study settings."
    return f"“{t}” failed."


# --------------------------------------------------------------------------------------
# Controller
# --------------------------------------------------------------------------------------

class RunController(QtCore.QObject):
    stage_changed = QtCore.Signal(str, str)        # stage key, step title
    finished = QtCore.Signal(bool, str)

    def __init__(self, study, inst, steps, readers, tolerance, mesh_only=False, case_dir=None):
        super().__init__()
        self.study = study
        self.inst = inst
        self.case_dir = case_dir or study.CaseFolder
        self.steps = steps
        self.readers = readers
        self.tolerance = tolerance
        self.mesh_only = mesh_only
        self.index = -1
        self.proc = None
        self.active = False
        self.parser = None
        self.stopped_by_goals = False
        self.cancelled = False
        self.notes: list[str] = []          # things the user should know (e.g. a mesh retry)
        self.mesh_retried = False
        self.end_iteration = study.MaxIterations
        self.started = time.time()
        self.env = QtCore.QProcessEnvironment()
        for k, v in P.run_env(inst, self.case_dir).items():
            self.env.insert(k, v)

    def start(self):
        self.active = True
        self.started = time.time()
        self._next()

    def _next(self):
        self.index += 1
        if self.cancelled:
            return
        if self.index >= len(self.steps):
            self.active = False
            self.finished.emit(True, "")
            return
        step = self.steps[self.index]
        self.stage_changed.emit(step.stage, step.title)
        if step.action:
            try:
                step.action()
            except Exception as exc:  # noqa: BLE001
                self.active = False
                self.finished.emit(False, f"{step.title}: {exc}")
                return
            QtCore.QTimer.singleShot(0, self._next)
            return
        self.parser = M.LogParser(step.log) if step.monitored else None
        self.proc = QtCore.QProcess(self)
        self.proc.setProcessEnvironment(self.env)
        self.proc.setWorkingDirectory(self.case_dir)
        self.proc.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        self.proc.setStandardOutputFile(step.log)
        cmd = self.inst.command(step.argv, self.case_dir)     # e.g. through wsl.exe, or mpiexec
        self.proc.finished.connect(self._step_done)
        self.proc.errorOccurred.connect(self._error)
        self.proc.start(cmd[0], cmd[1:])

    def _error(self, err):
        if err == QtCore.QProcess.FailedToStart:
            self.active = False
            self.finished.emit(False, f"Could not start {self.steps[self.index].argv[0]}. "
                                      "Check the OpenFOAM installation (Study ▸ Dependencies).")

    def _step_done(self, code, status):
        step = self.steps[self.index]
        if self.cancelled:
            return
        if self.parser:
            self.parser.update()
        if (code != 0 or status != QtCore.QProcess.NormalExit) and not step.optional:
            if "snappyHexMesh" in (step.argv or []) and not self.mesh_retried and W.relax_mesh(self.case_dir):
                # one more try, more forgiving: no boundary layers, looser quality limits
                self.mesh_retried = True
                self.notes.append("The first meshing attempt failed, so the mesh was rebuilt without boundary "
                                  "layers and with looser quality limits. Wall friction and heat transfer are "
                                  "less accurate without layers.")
                self.index = -1
                QtCore.QTimer.singleShot(0, self._next)
                return
            text = ""
            try:
                text = open(step.log, errors="replace").read()[-6000:]
            except OSError:
                pass
            self.active = False
            self.finished.emit(False, explain_failure(step, text))
            return
        self._next()

    def poll(self):
        """Called by the monitor: read the log and goals, stop when goals settle."""
        if self.parser:
            self.parser.update()
            if self.readers and not self.stopped_by_goals:
                watcher = P.GoalWatcher(self.case_dir, self.readers, self.tolerance,
                                        getattr(self, "start_iteration", 0))
                if watcher.all_converged():
                    M.request_stop(self.case_dir)
                    self.stopped_by_goals = True

    def progress(self):
        """(value, maximum, words) for how far the solver is, or None before it starts. A
        transient run counts in seconds to its end time, a steady one in iterations."""
        if not (self.parser and self.parser.iterations):
            return None
        now = self.parser.iterations[-1]
        if getattr(self, "_end_time", None) is None:
            self._end_time = M.end_time(self.case_dir)
        if self._end_time:
            return int(1000 * now / self._end_time), 1000, f"t = {now:.4g} s of {self._end_time:g} s"
        return int(now), int(self.end_iteration), f"Iteration {now}"

    def stop(self):
        """Finish now and keep the current results."""
        if self.parser and self.proc and self.proc.state() != QtCore.QProcess.NotRunning:
            M.request_stop(self.case_dir)

    def cancel(self):
        self.cancelled = True
        self.active = False
        if self.proc and self.proc.state() != QtCore.QProcess.NotRunning:
            from ..foam import environment as E

            if E.WINDOWS:          # mpiexec's solvers, or the tool inside WSL, go too
                self.inst.stop(int(self.proc.processId()), self.case_dir)
            else:
                self.proc.kill()
            self.proc.waitForFinished(3000)
        self.finished.emit(False, "Cancelled.")


# --------------------------------------------------------------------------------------
# Monitor dock
# --------------------------------------------------------------------------------------

STOP_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
            '<rect x="3.5" y="3.5" width="9" height="9" rx="1.5" fill="COLOR"/></svg>')
CANCEL_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none" stroke="COLOR" '
              'stroke-width="1.7" stroke-linecap="round"><path d="M4 4l8 8M12 4l-8 8"/></svg>')
STAGE_TIPS = {"mesh": "Building and checking the mesh", "init": "Preparing the flow field",
              "solve": "Solving until the goals settle", "post": "Collecting results"}


def _muted(text="") -> QtWidgets.QLabel:
    lab = QtWidgets.QLabel(text)
    lab.setObjectName("SFMuted")
    return lab


class TabStrip(QtWidgets.QWidget):
    """Tabs as a row of words over a hairline, the open one underlined, above the pages
    (no framed tab pane in the theme's field colour)."""

    def __init__(self):
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(0)
        self.row = row
        head = QtWidgets.QVBoxLayout()
        head.setSpacing(0)
        head.addLayout(row)
        rule = QtWidgets.QFrame()
        rule.setObjectName("SFRule")
        head.addWidget(rule)
        lay.addLayout(head)
        self.stack = QtWidgets.QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.group = QtWidgets.QButtonGroup(self)
        self.group.setExclusive(True)
        row.addStretch(1)

    def addTab(self, page, name, tip=""):
        b = QtWidgets.QToolButton()
        b.setObjectName("SFTab")
        b.setText(name)
        b.setToolTip(tip)
        b.setCheckable(True)
        b.setCursor(QtCore.Qt.PointingHandCursor)
        k = self.stack.addWidget(page)
        self.group.addButton(b, k)
        b.clicked.connect(lambda _=False, k=k: self.setCurrentIndex(k))
        self.row.insertWidget(self.row.count() - 1, b)
        if k == 0:
            b.setChecked(True)

    def setCurrentIndex(self, k):
        self.stack.setCurrentIndex(k)
        b = self.group.button(k)
        if b is not None:
            b.setChecked(True)

    def currentIndex(self):
        return self.stack.currentIndex()


class GoalTile(QtWidgets.QFrame):
    """One goal at a glance: its name, its value now, and whether it has settled. A click
    opens its chart."""

    clicked = QtCore.Signal()

    def __init__(self, name):
        super().__init__()
        self.setObjectName("SFTile")
        self.setCursor(QtCore.Qt.PointingHandCursor)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(0)
        self.name = _muted(name)
        self.name.setToolTip(name)
        self.value = QtWidgets.QLabel("–")
        self.value.setObjectName("SFTileValue")
        f = self.value.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.2)
        self.value.setFont(f)
        self.state = _muted("waiting")
        for w in (self.name, self.value, self.state):
            w.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
            lay.addWidget(w)

    def set(self, value, state, settled=False):
        self.value.setText(value)
        self.state.setText(state)
        from .panels import parts

        parts.mark_good(self.state, settled)

    def mousePressEvent(self, ev):
        self.clicked.emit()
        super().mousePressEvent(ev)


class MonitorView(QtWidgets.QWidget):
    """What the run monitor shows: the stage and time with Finish Now and Cancel beside
    them, a thin progress bar, a tile per goal, and the goal and residual charts and the
    log under tabs. It lives in a task panel (MonitorPanel); the run itself is kept by
    MonitorState, so the panel can close and open again while the solver goes on."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Run Monitor")
        from ..objects.base import icon
        from .panels import parts

        self.setWindowIcon(QtGui.QIcon(icon("Monitor")))
        parts.style_monitor(self)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(8)

        # Running Study 1 · Solve                       1:00  [■] [✕]
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(6)
        self.title = QtWidgets.QLabel()
        f = self.title.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.15)
        self.title.setFont(f)
        head.addWidget(self.title)
        self.stage = _muted()                      # · Solve, just after the title
        head.addWidget(self.stage)
        head.addStretch(1)
        self.clock = _muted()
        self.clock.setToolTip("Time since the run started")
        head.addWidget(self.clock)
        self.stop_btn = self._icon_button(STOP_SVG, "Finish now: stop at the next iteration and keep the "
                                                    "results so far")
        self.cancel_btn = self._icon_button(CANCEL_SVG, "Cancel the run: stop at once, without results")
        head.addWidget(self.stop_btn)
        head.addWidget(self.cancel_btn)
        lay.addLayout(head)

        # ▓▓▓▓░░░░░░░░░░░░░  50 / 500
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(8)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setObjectName("SFThin")
        self.progress.setTextVisible(False)
        bar.addWidget(self.progress, 1)
        self.count = _muted()
        bar.addWidget(self.count)
        lay.addLayout(bar)
        self.detail = _muted()
        self.detail.setWordWrap(True)
        lay.addWidget(self.detail)

        # a tile per goal, two to a row
        self.tile_host = QtWidgets.QWidget()
        self.tile_grid = QtWidgets.QGridLayout(self.tile_host)
        self.tile_grid.setContentsMargins(0, 0, 0, 0)
        self.tile_grid.setSpacing(6)
        lay.addWidget(self.tile_host)

        self.tabs = TabStrip()
        self.goal_area = QtWidgets.QScrollArea()
        self.goal_area.setObjectName("SFPlain")
        self.goal_area.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.goal_area.setWidgetResizable(True)
        self.goal_host = QtWidgets.QWidget()
        self.goal_layout = QtWidgets.QVBoxLayout(self.goal_host)
        self.goal_layout.setContentsMargins(0, 0, 0, 0)
        self.goal_area.setWidget(self.goal_host)
        self.tabs.addTab(self.goal_area, "Goals", "Each goal as the solver goes, with the band it must settle in")
        self.resid = LineChart("Residuals", "", log_y=True)
        self.tabs.addTab(self.resid, "Residuals", "How far each equation is from solved (smaller is better)")
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        fixed = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        self.log.setFont(fixed)
        self.tabs.addTab(self.log, "Log", "The end of the running tool's output")
        lay.addWidget(self.tabs, 1)
        self.tabs.setMinimumHeight(300)

        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        self.controller = None
        self.charts = []
        self.tiles = []
        self.summary = None

    def _set_title(self, text):
        """The title, shortened in the middle if it would push the time and buttons off."""
        fm = QtGui.QFontMetrics(self.title.font())
        self.title.setText(fm.elidedText(text, QtCore.Qt.ElideMiddle, 230))
        self.title.setToolTip(text)

    def _icon_button(self, svg, tip):
        from .panels import parts

        b = QtWidgets.QToolButton()
        b.setObjectName("SFIconButton")
        b.setIcon(parts.svg_icon(svg, 16))
        b.setIconSize(QtCore.QSize(16, 16))
        b.setToolTip(tip)
        b.setCursor(QtCore.Qt.PointingHandCursor)
        return b

    def attach(self, controller, mesh_only=False, title=None):
        self.controller = controller
        study = controller.study
        self._label = title or study.Label
        self._mesh_only = mesh_only
        self._set_title(title or (("Meshing " if mesh_only else "Running ") + study.Label))
        self._stage_key = None
        self.stage.setText("")
        self.detail.setText("")
        self.detail.setVisible(False)
        self.count.setText("")
        self.progress.setRange(0, 0)
        self.log.clear()
        self.resid.clear()
        for layout in (self.goal_layout, self.tile_grid):
            while layout.count():
                item = layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
        self.charts, self.tiles, self.summary = [], [], None
        for r in controller.readers:
            ch = LineChart(r["name"], r["unit"])
            self.goal_layout.addWidget(ch)
            self.charts.append(ch)
        if not controller.readers:
            note = _muted("No goals: the run stops when the residuals are small. Add goals for a "
                          "reliable answer.")
            note.setWordWrap(True)
            self.goal_layout.addWidget(note)
        self.goal_layout.addStretch(1)
        self._make_tiles(controller.readers, controller.tolerance)
        self.tile_host.setVisible(bool(controller.readers) and not mesh_only)
        self.tabs.setCurrentIndex(0 if controller.readers else 1)
        self._controller = controller
        if not getattr(self, "_buttons_wired", False):
            # wired once; they act on whichever run is current
            self.stop_btn.clicked.connect(lambda: self._controller and self._controller.stop())
            self.cancel_btn.clicked.connect(lambda: self._controller and self._controller.cancel())
            self._buttons_wired = True
        self.stop_btn.setVisible(not mesh_only)        # nothing to keep part way through a mesh
        self.stop_btn.setEnabled(True)
        self.cancel_btn.setVisible(True)
        self.cancel_btn.setEnabled(True)
        self.timer.start()

    def _make_tiles(self, readers, tolerance):
        cells = []
        if len(readers) > 1:
            self.summary = GoalTile("Goals settled")
            self.summary.setToolTip(f"A goal has settled once it stays within {100 * tolerance:g} % "
                                    "over the last iterations")
            self.summary.set(f"0 of {len(readers)}", f"within {100 * tolerance:g} %")
            self.summary.clicked.connect(lambda: self.tabs.setCurrentIndex(0))
            cells.append(self.summary)
        for k, r in enumerate(readers):
            tile = GoalTile(r["name"] + (f"  [{r['unit']}]" if r.get("unit") else ""))
            tile.clicked.connect(lambda k=k: self._show_chart(k))
            self.tiles.append(tile)
            cells.append(tile)
        if len(cells) == 1:                    # one goal: its tile and whether it has settled
            self.summary = GoalTile("Goals settled")
            self.summary.set("0 of 1", f"within {100 * tolerance:g} %")
            self.summary.clicked.connect(lambda: self.tabs.setCurrentIndex(0))
            cells.append(self.summary)
        for i, w in enumerate(cells):
            self.tile_grid.addWidget(w, i // 2, i % 2)
        self.tile_grid.setColumnStretch(0, 1)
        self.tile_grid.setColumnStretch(1, 1)

    def _show_chart(self, k):
        self.tabs.setCurrentIndex(0)
        if 0 <= k < len(self.charts):
            self.goal_area.ensureWidgetVisible(self.charts[k])

    def _show_stage(self, key, done=False):
        names = dict(STAGES)
        self.stage.setText("· " + names.get(key, ""))
        lines, past = [], True
        for k, name in STAGES:
            if self._mesh_only and k != "mesh":
                continue
            if k == key:
                past = False
                mark = "✓" if done else "▸"
            else:
                mark = "✓" if past or done else "·"
            lines.append(f"{mark} {name}: {STAGE_TIPS[k]}")
        self.stage.setToolTip("\n".join(lines))

    def on_stage(self, key, title):
        self._stage_key = key
        self._show_stage(key)
        # what the stage is doing, while the bar cannot say it (the solver's count says enough)
        self.detail.setText(title + "…")
        self.detail.setVisible(key != "solve")
        if key == "solve":
            self.progress.setRange(0, getattr(self.controller, "end_iteration", self.controller.study.MaxIterations))
        else:
            self.progress.setRange(0, 0)
            self.count.setText("")

    def refresh(self):
        c = self.controller
        if c is None:
            return
        c.poll()
        elapsed = int(time.time() - c.started)
        self.clock.setText(f"{elapsed // 60}:{elapsed % 60:02d}")
        step = c.steps[c.index] if 0 <= c.index < len(c.steps) else None
        if step and step.log and os.path.exists(step.log):
            try:
                with open(step.log, errors="replace") as fh:
                    fh.seek(max(0, os.path.getsize(step.log) - 6000))
                    tail = fh.read().splitlines()[-60:]
                self.log.setPlainText("\n".join(tail))
                self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
            except OSError:
                pass
        done = c.progress()
        if done is not None:
            value, maximum, words = done
            self.progress.setRange(0, maximum)
            self.progress.setValue(min(value, maximum))
            steady = words.startswith("Iteration")
            self.count.setText(f"{min(value, maximum)} / {maximum}" if steady else words)
            self.count.setToolTip(f"Iteration {value} of at most {maximum}" if steady else words)
            for name, vals in c.parser.residuals.items():
                self.resid.set_series(RESIDUAL_NAMES.get(name, name), c.parser.iterations[:len(vals)], vals)
        settled_count = 0
        from ..results.fields import format_value

        for k, (ch, r) in enumerate(zip(self.charts, c.readers)):
            its, vals = M.goal_series(c.case_dir, r)
            if not vals:
                continue
            ch.set_series(r["name"], its, vals)
            cur = M.settled_value(vals)
            ref = r.get("ref", 0.0)
            settled = M.is_converged(vals, c.tolerance, ref=ref)
            settled_count += bool(settled)
            swing = M.fluctuation(vals, ref=ref)
            ch.band = M.settled_band(vals, c.tolerance, ref=ref)
            ch.update()
            if k < len(self.tiles):
                word = "settling" if c.active else "not settled"
                state = "✓ settled" if settled else (f"{word} · ± %.2g %%" % (100 * swing)
                                                     if swing > 2 * c.tolerance else word)
                self.tiles[k].set(format_value(cur, r["unit"]), state, settled)
        if self.summary is not None and c.readers:
            n = len(c.readers)
            self.summary.set(f"{settled_count} of {n}", f"within {100 * c.tolerance:g} %", settled_count == n)
        if not c.active:
            self.timer.stop()

    def finish(self, ok, message):
        self.timer.stop()
        label = getattr(self, "_label", "")
        if message == "Cancelled.":
            self._set_title(f"{label} cancelled")
        else:
            self._set_title(f"{label} finished" if ok else f"{label} stopped")
        self.refresh()
        self.progress.setRange(0, 1)
        self.progress.setValue(1 if ok else 0)
        self.stop_btn.setVisible(False)
        self.cancel_btn.setVisible(False)
        if ok:
            self._show_stage(STAGES[0][0] if self._mesh_only else STAGES[-1][0], done=True)
            self.stage.setText("· Done")
        self.detail.setText(message)
        self.detail.setVisible(bool(message))


class MonitorPanel:
    """The run monitor as a FreeCAD task panel. Close hides it; the run goes on, and Run
    Monitor (or the next run) shows it again."""

    def __init__(self, state):
        self.state = state
        self.form = MonitorView()

    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Close

    def isAllowedAlterSelection(self):
        return True

    def isAllowedAlterView(self):
        return True

    def isAllowedAlterDocument(self):
        return True

    def _close(self):
        self.state.view = None
        self.state.panel = None
        FreeCADGui.Control.closeDialog()
        return True

    def reject(self):
        return self._close()

    def accept(self):
        return self._close()


class MonitorState(QtCore.QObject):
    """The run the monitor follows, whether or not its panel is open: the controller, its
    title, the stage it is at and how it ended. The panel shows it when it opens."""

    def __init__(self):
        super().__init__()
        self.controller = None
        self.mesh_only = False
        self.title = None
        self.stage = None            # (key, title)
        self.result = None           # (ok, message)
        self.notes = []
        self.view = None
        self.panel = None
        self._wait = QtCore.QTimer(self)
        self._wait.setInterval(500)
        self._wait.timeout.connect(self._try_open)
        self._status = QtCore.QTimer(self)        # progress in the status bar while the panel is away
        self._status.setInterval(1000)
        self._status.timeout.connect(self._status_tick)

    # -- what the callers use --------------------------------------------------------------
    def attach(self, controller, mesh_only=False, title=None):
        self.controller = controller
        self.mesh_only = mesh_only
        self.title = title
        self.stage = None
        self.result = None
        self.notes = []
        controller.stage_changed.connect(self._on_stage)
        self._status.start()
        _refresh_icon(controller.study)
        if self._alive():
            self._render()

    def finish(self, ok, message):
        self.result = (ok, message)
        self._status.stop()
        study = self.controller.study if self.controller else None
        if study is not None:
            QtCore.QTimer.singleShot(0, lambda: _refresh_icon(study))
        if self._alive():
            self.view.finish(ok, message)
            self._show_notes()
        else:
            _status_message(("Run finished: " if ok else "Run stopped: ") + message.split("\n")[0], 15000)
        try:
            QtWidgets.QApplication.alert(FreeCADGui.getMainWindow())   # flash the taskbar if FreeCAD is behind
        except Exception:  # noqa: BLE001
            pass

    def progress_text(self):
        """One line on where the run is: the stage, the iteration and how many goals settled."""
        c = self.controller
        if c is None or not c.active:
            return ""
        parts = [f"Solid Flow: {self.title or c.study.Label}"]
        if self.stage:
            parts.append(self.stage[1])
        if c.parser:
            try:
                c.parser.update()          # the panel reads the log when it is open; here we do
            except Exception:  # noqa: BLE001
                pass
            done = c.progress()
            if done is not None:
                parts.append(done[2][0].lower() + done[2][1:] if done[2].startswith("Iteration") else done[2])
        if c.readers and not self.mesh_only:
            settled = 0
            for r in c.readers:
                _its, vals = M.goal_series(c.case_dir, r)
                if vals and M.is_converged(vals, c.tolerance, ref=r.get("ref", 0.0)):
                    settled += 1
            parts.append(f"{settled}/{len(c.readers)} goals settled")
        return " · ".join(parts)

    def _status_tick(self):
        if self._alive():
            return                       # the panel shows it all
        text = self.progress_text()
        if text:
            _status_message(text + "  (Run Monitor to watch)", 2000)

    def working(self, text):
        """Say what is being done after the run (updating plots), before finish()."""
        if self._alive():
            self.view.detail.setText(text)
            self.view.detail.setVisible(True)

    def note(self, text):
        """A sentence added under the result (a mesh retry, a note from a batch)."""
        self.notes.append(text)
        if self._alive():
            self._show_notes()

    # -- the panel -------------------------------------------------------------------------
    def show(self):
        if self._alive():
            return
        if FreeCADGui.Control.activeDialog():
            # another panel is open (a parameter study's): show the monitor when it closes
            self._wait.start()
            return
        self._open()

    def _try_open(self):
        if self._alive() or not FreeCADGui.Control.activeDialog():
            self._wait.stop()
            if not self._alive() and self.controller is not None:
                self._open()

    def _open(self):
        self.panel = MonitorPanel(self)
        self.view = self.panel.form
        FreeCADGui.Control.showDialog(self.panel)
        if self.controller is not None:
            self._render()

    def _alive(self):
        if self.view is None:
            return False
        try:
            self.view.isVisible()
            return True
        except RuntimeError:            # FreeCAD deleted the panel's widget
            self.view = None
            self.panel = None
            return False

    def _render(self):
        try:
            self.controller.study.Label
        except (ReferenceError, RuntimeError):     # its document was closed since: forget it
            self.controller, self.result, self.stage = None, None, None
            return
        self.view.attach(self.controller, self.mesh_only, self.title)
        if self.stage:
            self.view.on_stage(*self.stage)
        if self.result:
            self.view.finish(*self.result)
            self._show_notes()

    def _show_notes(self):
        if self.notes and self.result:
            self.view.detail.setText(self.result[1] + " " + " ".join(self.notes))
            self.view.detail.setVisible(True)

    def _on_stage(self, key, title):
        self.stage = (key, title)
        if self._alive():
            self.view.on_stage(key, title)


_state: MonitorState | None = None


def _status_message(text, ms):
    try:
        FreeCADGui.getMainWindow().statusBar().showMessage(text, ms)
    except Exception:  # noqa: BLE001
        pass


def _refresh_icon(study):
    """Redraw the study's tree icon (its badge follows the run)."""
    try:
        study.ViewObject.signalChangeIcon()
    except Exception:  # noqa: BLE001
        pass


def monitor_is_open() -> bool:
    return _state is not None and _state._alive()


def close_monitor():
    """Put the monitor away (the run goes on) so another panel can open in its place."""
    if monitor_is_open():
        _state.panel._close()
        QtWidgets.QApplication.processEvents()


def monitor() -> MonitorState:
    """The run monitor, shown in the task panel (or as soon as the open panel closes)."""
    global _state
    if _state is None:
        _state = MonitorState()
    _state.show()
    return _state


# --------------------------------------------------------------------------------------
# Entry points
# --------------------------------------------------------------------------------------

def _ensure_install():
    inst = settings.install()
    if inst is None:
        from .dialogs.deps import DependencyDialog

        DependencyDialog(blocking=True).exec()
        inst = settings.install(refresh=True)
    return inst


def write_case(study):
    """Validate the study and write its OpenFOAM case. Returns (prepared, info)."""
    from .. import api

    return api.write_case(study)


def run_study(study, mesh_only=False, force=False):
    """Run (or only mesh) *study*. If it can't start, or there are notes to read first, the
    study checklist opens instead (*force* runs past the notes)."""
    global _controller
    if running():
        QtWidgets.QMessageBox.information(None, "Solid Flow", "A study is already running.")
        return
    inst = _ensure_install()
    if inst is None:
        return
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        prepared, info = write_case(study)
    except B.StudyError as exc:
        QtWidgets.QApplication.restoreOverrideCursor()
        _checklist(study, mesh_only, str(exc))
        return
    except Exception as exc:  # noqa: BLE001
        QtWidgets.QApplication.restoreOverrideCursor()
        QtWidgets.QMessageBox.critical(None, "Solid Flow", f"The case could not be written:\n{exc}")
        raise
    QtWidgets.QApplication.restoreOverrideCursor()
    warnings = prepared.warnings + info.warnings
    if warnings and not mesh_only and not force:
        _checklist(study, mesh_only, None, info.warnings)
        return
    case_dir = study.CaseFolder
    steps = P.mesh_steps(case_dir)
    if not mesh_only:
        steps += P.solve_steps(case_dir, prepared.spec.processes)
    _controller = RunController(study, inst, steps, [] if mesh_only else info.goals,
                                prepared.spec.goal_tolerance, mesh_only)
    mon = monitor()
    mon.attach(_controller, mesh_only)
    _controller.finished.connect(lambda ok, msg: _finished(study, info, ok, msg, mesh_only))
    _controller.start()


def _checklist(study, mesh_only, error=None, notes=()):
    """Show the study checklist; if another panel is open, say it in a message instead."""
    from .panels import checklist

    if not checklist.show(study, mesh_only, notes):
        if error:
            QtWidgets.QMessageBox.warning(None, "Study not ready", error)
        else:
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Information, "Before you run",
                                        "\n\n".join(notes) or "Read the study checklist before running.",
                                        QtWidgets.QMessageBox.Ok | QtWidgets.QMessageBox.Cancel)
            box.button(QtWidgets.QMessageBox.Ok).setText("Run Anyway")
            if box.exec() == QtWidgets.QMessageBox.Ok:
                run_study(study, mesh_only, force=True)


def can_continue(study) -> bool:
    from ..results import sample as Smp

    return bool(study.CaseFolder) and os.path.isdir(study.CaseFolder) and \
        Smp.latest_time(study.CaseFolder) is not None and \
        os.path.isfile(os.path.join(study.CaseFolder, "gwtf.json"))


def continue_study(study, extra=None):
    """Solve further from the latest results (another MaxIterations by default)."""
    global _controller
    from ..results import sample as Smp

    if running():
        QtWidgets.QMessageBox.information(None, "Solid Flow", "A study is already running.")
        return
    if not can_continue(study):
        QtWidgets.QMessageBox.information(None, "Continue", "There are no results to continue from. Run the "
                                                            "study first.")
        return
    inst = _ensure_install()
    if inst is None:
        return
    case_dir = study.CaseFolder
    info = W.CaseInfo.load(case_dir)
    if getattr(info, "transient", False):       # carry on for another stretch of the same length
        latest = float(Smp.latest_time(case_dir))
        end = latest + float(extra or study.EndTime)
    else:
        latest = int(round(float(Smp.latest_time(case_dir))))
        end = latest + int(extra or study.MaxIterations)
    processes = W.processes_of(case_dir) if inst.has_mpi() else 1
    steps = P.solve_steps(case_dir, processes, fresh=False, end_time=end)
    _controller = RunController(study, inst, steps, info.goals, study.GoalTolerance / 100.0)
    _controller.end_iteration = end
    _controller.start_iteration = latest
    mon = monitor()
    mon.attach(_controller, title=f"Continuing {study.Label}")
    _controller.finished.connect(lambda ok, msg: _finished(study, info, ok, msg, False))
    _controller.start()


def _finished(study, info, ok, message, mesh_only):
    global _controller
    mon = monitor()
    case_dir = study.CaseFolder
    cm = M.parse_check_mesh(os.path.join(case_dir, "logs", "log.checkMesh"))
    if cm["cells"]:
        study.LastCellCount = cm["cells"]
    if not ok:
        mon.finish(False, message)
        if message != "Cancelled.":
            QtWidgets.QMessageBox.warning(None, "Run stopped", message)
        _controller = None
        return
    notes = " ".join(_controller.notes) if _controller else ""
    if mesh_only:
        study.State = "Meshed"
        verdict = _mesh_verdict(cm) + (" " + notes if notes else "")
        _show_mesh_cut(study)
        mon.finish(True, verdict)
        _controller = None
        return
    parser = apply_goals(study, case_dir, info)
    study.State = "Solved"
    ST.update_result_times(study)
    study.ResultTime = ST.LATEST
    end = _controller.end_iteration if _controller else study.MaxIterations
    reached_limit = parser and parser.iterations and parser.iterations[-1] >= end
    if getattr(info, "transient", False):
        reached = parser.iterations[-1] if parser and parser.iterations else 0
        text = (f"Reached t = {reached:.4g} s in {study.LastIterations:,} time steps on "
                f"{study.LastCellCount:,} cells.")
        reached_limit = False
    else:
        text = f"Finished after {study.LastIterations} iterations on {study.LastCellCount:,} cells."
    if reached_limit and not (_controller and _controller.stopped_by_goals):
        text += " The iteration limit was reached before every goal settled: treat the results with care."
    if notes:
        text += " " + notes
    if getattr(study, "ParticleResults", ""):
        from ..foam import particles as PT

        fate = json.loads(study.ParticleResults)
        text += " Particles: " + "; ".join(PT.summary(fate, fate.get("names"))) + "."
    if any(g.Fluctuation > 2 * study.GoalTolerance for g in goals(study)):
        text += (" Some goals keep swinging (the flow is not quite steady); their values are averages,"
                 " see the Fluctuation column of the goal table.")
    mon.working(text + " Updating result plots…")
    QtWidgets.QApplication.processEvents()
    refresh_results(study)
    mon.finish(True, text)
    _controller = None
    from .dialogs.goaltable import show_goal_table

    if goals(study):
        show_goal_table(study)


def apply_goals(study, case_dir, info):
    """Copy the settled goal values of a finished run into the goal objects."""
    from .. import api

    return api.apply_goals(study, case_dir, info)


def _mesh_verdict(cm) -> str:
    if not cm["cells"]:
        return "The mesh was not created."
    parts = [f"{cm['cells']:,} cells."]
    if cm["ok"]:
        parts.append("Quality checks passed.")
    else:
        parts.append(f"{cm['failed']} quality check(s) failed; the solver may struggle.")
    if cm["max_non_ortho"] > 70:
        parts.append(f"Some cells are badly skewed (non-orthogonality {cm['max_non_ortho']:.0f}°).")
    return " ".join(parts)


def _middle_plane(study):
    """Centre of the fluid and the normal of the plane across its two longest directions.
    External flow: through the bodies, containing the flow and lift directions."""
    from ..objects.study import focus_box, is_external

    bb = focus_box(study)
    if is_external(study) and study.Domain:
        d = FreeCAD.Vector(*study.Domain.Proxy.direction(study.Domain))
        lift = FreeCAD.Vector(*study.Domain.Proxy.lift(study.Domain))
        n = d.cross(lift)
        if n.Length > 0:
            n.normalize()
            return bb.Center, n
    bb = study.FluidVolume.Shape.BoundBox
    dims = sorted([(bb.XLength, FreeCAD.Vector(1, 0, 0)), (bb.YLength, FreeCAD.Vector(0, 1, 0)),
                   (bb.ZLength, FreeCAD.Vector(0, 0, 1))], key=lambda d: d[0])
    return bb.Center, dims[0][1]


def _see_through(study):
    """Make the part see-through so results inside it show, the way flow tools present them."""
    for body in study.FluidVolume.Solids:
        vo = getattr(body, "ViewObject", None)
        if vo is not None and hasattr(vo, "Transparency") and vo.Transparency < 50:
            vo.Transparency = 70


def _show_mesh_cut(study):
    """After Preview Mesh: a cut plot showing the mesh cells (reused if there is one)."""
    from ..objects.base import is_type
    from ..objects.results import make_cut_plot, results_of

    cut = next((o for o in results_of(study) if is_type(o, "GWTF_CutPlot") and o.ShowMesh), None)
    if cut is None:
        origin, normal = _middle_plane(study)
        cut = make_cut_plot(study, origin, normal)
        cut.Label = "Mesh Cut"
        cut.ShowMesh = True
        cut.Contours = False
    _see_through(study)
    cut.Proxy.refresh(cut)
    for o in results_of(study):
        if o is not cut and o.ViewObject:
            o.ViewObject.Visibility = False       # old results no longer match the mesh
    study.Document.recompute()
    FreeCADGui.updateGui()


def refresh_results(study, add_default=True):
    """Redraw the study's result plots from its case (at its Result Time). With
    *add_default*, a study with no result plot of its own yet gets pressure on all its walls,
    with the part made see-through. Plots that are only hidden count: hiding them is a
    choice, so no new plot appears each run. The Mesh Cut that Preview Mesh leaves shows
    no result, so it does not count."""
    from ..objects.base import is_type
    from ..objects.results import make_surface_plot, results_of

    items = [o for o in results_of(study) if hasattr(o.Proxy, "refresh")]      # plots, not sweeps
    own = [o for o in items if not (is_type(o, "GWTF_CutPlot") and getattr(o, "ShowMesh", False)
                                    and o.Label == "Mesh Cut")]
    if add_default and not own:
        sp = make_surface_plot(study)
        sp.Surfaces = "All walls"
        sp.Label = "Surface Plot — Walls"
        items.append(sp)
        _see_through(study)
    for obj in items:
        obj.Proxy.refresh(obj)
    study.Document.recompute()
    FreeCADGui.updateGui()
