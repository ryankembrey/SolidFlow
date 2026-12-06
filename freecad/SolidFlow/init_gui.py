# SPDX-License-Identifier: LGPL-2.1-or-later
"""Workbench registration."""

import os

import FreeCADGui

ICON = os.path.join(os.path.dirname(__file__), "resources", "icons", "Workbench.svg")


class SolidFlowWorkbench(FreeCADGui.Workbench):
    MenuText = "Solid Flow"
    ToolTip = "Flow simulation for designers, solved with OpenFOAM"
    Icon = ICON

    def Initialize(self):
        from freecad.SolidFlow.gui import commands

        commands.register()
        from freecad.SolidFlow.gui import contextmenu, hud, preferences, viewport

        contextmenu.start()                 # Solid Flow's own right-click menus, for good
        viewport.start()                    # double-click in the 3D view to edit
        hud.start()                         # the playback bar while trajectories are in view

        preferences.register()
        for name, cmds in commands.TOOLBARS.items():
            self.appendToolbar(name, cmds)
        self.appendMenu("&Flow", commands.MENU)
        self._checked = False

    def Activated(self):
        from freecad.SolidFlow.gui import hover

        hover.start()                       # the plotted value under the cursor
        if not getattr(self, "_checked", False):
            self._checked = True
            from PySide import QtCore

            from freecad.SolidFlow.gui.dialogs import deps

            QtCore.QTimer.singleShot(400, deps.check_on_activation)

    def Deactivated(self):
        from freecad.SolidFlow.gui import hover

        hover.stop()

    def ContextMenu(self, recipient):
        """The 3D view's menu gets Solid Flow's entries for what is under the cursor (or
        picked); the tree's Solid Flow items get a menu of their own (gui.contextmenu)."""
        if recipient != "View":
            return
        try:
            from freecad.SolidFlow.gui import contextmenu

            contextmenu.view_context()
        except Exception:  # noqa: BLE001 - a context menu never fails
            pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


FreeCADGui.addWorkbench(SolidFlowWorkbench())
