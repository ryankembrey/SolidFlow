# SPDX-License-Identifier: LGPL-2.1-or-later
"""Export Animation: a trajectory plot's animation saved as a GIF or an MP4."""

from __future__ import annotations

import os

import FreeCADGui
from PySide import QtCore, QtWidgets

from ...results.flowpaths import STYLES
from .. import animexport as AX
from .base import TaskPanel
from .parts import Status, Switch, combo, dspin, hbox, line_edit, push_button

FORMAT_TIPS = {AX.GIF: "Plays anywhere: chat, email, slides, web pages. Loops by itself. Larger files, 256 colours.",
               AX.MP4: "A video: full colour, smooth and small. Plays in browsers, slides and media players."}
STYLE_TIP = "What moves along the trajectories: spheres, arrows, or short pieces of line or pipe"
SPEED_TIP = "How fast the markers move: 1 crosses a typical trajectory in about 8 seconds"
PATHS_TIP = "Draw the trajectories faintly under the moving markers"
SIZE_TIP = "Width of the video in pixels. The height follows the shape of the 3D view."
FPS_TIP = "Frames per second: more is smoother and makes a larger file"
LENGTH_TIP = ("How long the video lasts. It is made of whole loops (the markers back where they started), "
              "so it plays round without a jump.")
QUALITY_TIP = ("How smooth the edges are. High draws each frame at twice the size and scales it down; "
               "Best at three times (slower). Draft is quick, for a look.")
FILE_TIP = "Where the video is saved"
BROWSE_TIP = "Choose where to save the video"
EXPORT_TIP = "Make the video now (the 3D view as it is: turn and zoom it first)"
OPEN_TIP = "Show the saved video in its folder"
SIZES = [("View size", 0), ("960 px wide", 960), ("1280 px wide", 1280), ("1920 px wide (Full HD)", 1920),
         ("2560 px wide", 2560), ("3840 px wide (4K)", 3840)]


class ExportAnimationPanel(TaskPanel):
    UNDO = False
    TITLE = "Export Animation"
    ICON = "Video"

    def __init__(self, obj):
        self._busy = False
        self._stop = False
        self.saved = ""
        super().__init__(obj, title="Export Animation")

    # -- building ---------------------------------------------------------------------
    def build(self):
        args = getattr(self.obj.ViewObject.Proxy, "export_args", None) or {}
        anim = self.group("Animation", "What moves, and how fast. The plot itself is not changed.")
        current = args.get("style") or getattr(self.obj, "Style", "Spheres")
        self.style = combo(STYLES, current if current in STYLES else "Spheres", STYLE_TIP)
        anim.row("Markers", self.style, STYLE_TIP)
        self.speed = dspin(float(args.get("speed") or getattr(self.obj, "AnimationSpeed", 1.0)), 0.1, 10.0, 2,
                           SPEED_TIP, 0.25, " ×")
        anim.row("Speed", self.speed, SPEED_TIP)
        self.paths = anim.check("Show the trajectories", PATHS_TIP, bool(args.get("show_paths", True)))

        video = self.group("Video", "The file to make")
        self.format = Switch(list(AX.FORMATS), FORMAT_TIPS)
        video.wide(self.format)
        self.size = QtWidgets.QComboBox()
        for text, w in SIZES:
            self.size.addItem(text, w)
        self.size.setCurrentIndex(2)
        video.row("Size", self.size, SIZE_TIP)
        self.fps = QtWidgets.QComboBox()
        video.row("Frame rate", self.fps, FPS_TIP)
        self.length = dspin(AX.loop_seconds(self.speed.value()), 0.1, 120.0, 2, LENGTH_TIP, 0.5, " s")
        self.length_row = video.row("Length", self.length, LENGTH_TIP)
        self.quality = combo(list(AX.QUALITY), "High", QUALITY_TIP)
        video.row("Quality", self.quality, QUALITY_TIP)
        self.info = Status()
        video.wide(self.info)

        out = self.group("Save as", "Where the video goes")
        self.path = line_edit(AX.default_path(self.obj, AX.GIF), FILE_TIP)
        self.browse = push_button("Browse…", BROWSE_TIP, self._browse)
        out.wide(hbox(self.path, self.browse), FILE_TIP)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setVisible(False)
        out.wide(self.progress)
        self.export_btn = push_button("Export", EXPORT_TIP, self._export)
        self.open_btn = push_button("Open Folder", OPEN_TIP, lambda: AX.open_folder(self.saved))
        self.open_btn.setVisible(False)
        out.wide(hbox(self.open_btn, self.export_btn, stretch=None))

        self.format.changed.connect(self._format_changed)
        for sig in (self.size.currentIndexChanged, self.fps.currentIndexChanged, self.quality.currentIndexChanged):
            sig.connect(lambda *_: self._update_info())
        self.length.valueChanged.connect(lambda *_: self._update_info())
        self.speed.valueChanged.connect(self._speed_changed)
        self._format_changed(AX.GIF)

    # -- reacting -----------------------------------------------------------------------
    def _format_changed(self, fmt):
        self.fps.blockSignals(True)
        self.fps.clear()
        for f in AX.FPS[fmt]:
            self.fps.addItem(f"{f} fps", f)
        self.fps.setCurrentIndex(self.fps.findData(50 if fmt == AX.GIF else 60))
        self.fps.blockSignals(False)
        loop = AX.loop_seconds(self.speed.value())
        self.length.blockSignals(True)
        self.length.setValue(loop if fmt == AX.GIF else loop * max(1, round(8.0 / loop)))
        self.length.blockSignals(False)
        self.length_row.set_visible(fmt == AX.MP4)      # a GIF is one loop, played round for ever
        path = self.path.text().strip()
        if path:
            self.path.setText(os.path.splitext(path)[0] + (".gif" if fmt == AX.GIF else ".mp4"))
        missing = AX.can_make(fmt)
        self.export_btn.setEnabled(not missing)
        self.show_error(missing)
        self._update_info()

    def _speed_changed(self, *_):
        loop = AX.loop_seconds(self.speed.value())
        self.length.setSingleStep(loop)
        self._update_info()

    def _settings(self):
        fmt = self.format.value()
        return dict(fmt=fmt, width=self.size.currentData(), fps=self.fps.currentData() or AX.FPS[fmt][0],
                    seconds=self.length.value(), quality=self.quality.currentText(),
                    style=self.style.currentText(), speed=self.speed.value(), show_paths=self.paths.isChecked())

    def _update_info(self):
        s = self._settings()
        view = FreeCADGui.ActiveDocument.ActiveView if FreeCADGui.ActiveDocument else None
        if view is None or not hasattr(view, "getSize"):
            self.info.set("Open the 3D view to export.", "warning")
            return
        w, h = AX.frame_size(view, s["width"])
        gif = s["fmt"] == AX.GIF
        count, dt, loops = AX.plan(s["speed"], 0 if gif else s["seconds"], s["fps"])
        secs = count * dt
        if gif:
            text = f"{w} × {h} px · {count} frames · a {secs:.2f} s loop, played round for ever without a jump"
        else:
            extra = f", rounded from {s['seconds']:.2f} s" if abs(secs - s["seconds"]) > 0.05 else ""
            text = f"{w} × {h} px · {count} frames · {secs:.2f} s ({loops} loop{'s' * (loops > 1)}{extra})"
        self.info.set(f"{text} · about {AX.estimate(count, w, h, s['fmt'])}")

    def _browse(self):
        fmt = self.format.value()
        filt = "GIF (*.gif)" if fmt == AX.GIF else "MP4 video (*.mp4)"
        path, _f = QtWidgets.QFileDialog.getSaveFileName(self.widget, "Save Animation", self.path.text(), filt)
        if path:
            ext = ".gif" if fmt == AX.GIF else ".mp4"
            self.path.setText(path if path.lower().endswith(ext) else path + ext)

    # -- exporting ------------------------------------------------------------------------
    def _progress(self, done, total, text):
        self.progress.setMaximum(total)
        self.progress.setValue(done)
        self.progress.setFormat(text + "  %p%")
        QtWidgets.QApplication.processEvents()
        if self._stop:
            raise AX.Cancelled()

    def _export(self):
        if self._busy:
            return
        path = self.path.text().strip()
        if not path:
            self.show_error("Say where to save the video.")
            return
        s = self._settings()
        self.show_error("")
        self._busy, self._stop = True, False
        self.export_btn.setEnabled(False)
        self.open_btn.setVisible(False)
        self.progress.setVisible(True)
        self.info.set("Exporting… Close stops it.")
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.BusyCursor)
        try:
            AX.export(self.obj, path, progress=self._progress, **s)
        except AX.Cancelled:
            self.info.set("Stopped: nothing was saved.", "warning")
            return
        except AX.ExportError as exc:
            self.show_error(str(exc))
            self._update_info()
            return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
            self._busy = False
            self.progress.setVisible(False)
            self.export_btn.setEnabled(True)
        self.saved = path
        size = os.path.getsize(path) if os.path.isfile(path) else 0
        self.info.set(f"Saved {os.path.basename(path)} ({size / 1e6:.1f} MB) in {os.path.dirname(path)}", "ok")
        self.open_btn.setVisible(True)
        try:
            FreeCADGui.getMainWindow().statusBar().showMessage(f"Animation saved: {path}", 10000)
        except Exception:  # noqa: BLE001
            pass

    # -- closing --------------------------------------------------------------------------
    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Close

    def reject(self):
        if self._busy:                        # Close while exporting stops the export first
            self._stop = True
            return False
        return super().reject()


def show(obj):
    from .. import run

    run.close_monitor()
    if FreeCADGui.Control.activeDialog():
        FreeCADGui.Control.closeDialog()
    FreeCADGui.Control.showDialog(ExportAnimationPanel(obj))
