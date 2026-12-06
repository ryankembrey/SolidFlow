# SPDX-License-Identifier: LGPL-2.1-or-later
"""Capture Plots: a picture of every result plot of a study, each shown on its own."""

from __future__ import annotations

import os
import re

import FreeCADGui
from PySide import QtCore, QtWidgets

from ..objects import study as ST
from ..objects.base import type_of

PLOTS = ("GWTF_CutPlot", "GWTF_SurfacePlot", "GWTF_Isosurface", "GWTF_Trajectories", "GWTF_Probes", "GWTF_XYPlot")


def _safe(name):
    return re.sub(r"\s+", " ", re.sub(r"[^\w .-]+", "", name)).strip() or "plot"


def capture_plots(study, folder=None, size=(1600, 1000)) -> str:
    """Save <folder>/<plot name>.png for each result plot of *study* (shown alone, the view
    as it is), then put the visibilities back. Returns the folder, or "" if nothing to do."""
    doc = study.Document
    plots = [o for o in doc.Objects if type_of(o) in PLOTS and ST.study_of(o) is study]
    if not plots:
        QtWidgets.QMessageBox.information(None, "Capture Plots", "The study has no result plots yet.")
        return ""
    folder = folder or os.path.join(study.CaseFolder or os.path.expanduser("~"), "pictures")
    os.makedirs(folder, exist_ok=True)
    view = FreeCADGui.ActiveDocument.ActiveView
    was = {o.Name: o.ViewObject.Visibility for o in plots}
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        for p in plots:
            for o in plots:
                o.ViewObject.Visibility = o is p
            p.ViewObject.Proxy.rebuild() if hasattr(p.ViewObject.Proxy, "rebuild") else None
            QtWidgets.QApplication.processEvents()
            view.saveImage(os.path.join(folder, _safe(p.Label) + ".png"), size[0], size[1], "Current")
    finally:
        for o in plots:
            o.ViewObject.Visibility = was[o.Name]
        QtWidgets.QApplication.restoreOverrideCursor()
    FreeCADGui.getMainWindow().statusBar().showMessage(f"{len(plots)} pictures saved in {folder}", 8000)
    return folder
