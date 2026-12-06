# SPDX-License-Identifier: LGPL-2.1-or-later
"""Where Solid Flow's right-click menus appear.

* The tree: a right-click on Solid Flow items shows only Solid Flow's menu (:mod:`.menus`),
  not FreeCAD's general tree menu (Recompute, Mark to recompute, Expand…).
* The 3D view: FreeCAD builds its own menu; the workbench's ``ContextMenu`` notes what was
  clicked (the Solid Flow object under the cursor, else the selection) and, as that menu
  opens, Solid Flow's entries are put at its top.

One application-wide event filter does both, so it also covers trees and views opened later.
"""

from __future__ import annotations

import time

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from ..objects.base import type_of
from . import menus

_PENDING_FOR = 2.0        # seconds: how long a noted 3D-view context waits for its menu


def _is_tree_viewport(obj) -> bool:
    tree = obj.parent() if isinstance(obj, QtWidgets.QWidget) else None
    return tree is not None and isinstance(tree, QtWidgets.QTreeWidget) and \
        "TreeWidget" in tree.metaObject().className()


def _ours(objs) -> bool:
    return bool(objs) and all(type_of(o).startswith("GWTF_") for o in objs)


class ContextMenus(QtCore.QObject):
    def __init__(self):
        super().__init__()
        self.pending = None          # (time, objects, faces) noted for the 3D view's next menu
        self._keep = []              # menus whose actions were moved into FreeCAD's menu

    # -- the 3D view --------------------------------------------------------------------
    def note_view(self, objs, faces):
        self.pending = (time.monotonic(), list(objs), faces)

    def _fill_view_menu(self, menu):
        _t, objs, faces = self.pending
        self.pending = None
        ours = QtWidgets.QMenu(menu)            # a child of FreeCAD's menu: lives as long as it
        if not menus.fill(ours, objs, faces) or not ours.actions():
            return
        first = menu.actions()[0] if menu.actions() else None
        moved = ours.actions()
        for a in moved:
            ours.removeAction(a)
        menu.insertActions(first, moved)
        if first is not None:
            menu.insertSeparator(first)
        menu.setToolTipsVisible(True)
        self._keep = [ours]
        menu.adjustSize()

    # -- the tree ------------------------------------------------------------------------
    def _tree_menu(self, viewport, event) -> bool:
        tree = viewport.parent()
        item = tree.itemAt(event.pos())
        doc = FreeCAD.ActiveDocument
        if item is None or doc is None:
            return False
        sel = FreeCADGui.Selection.getSelection()
        label = item.text(0)
        if not any(o.Label == label for o in sel):
            hit = [o for o in doc.Objects if o.Label == label]
            if len(hit) != 1:
                return False
            FreeCADGui.Selection.clearSelection()
            FreeCADGui.Selection.addSelection(doc.Name, hit[0].Name)
            sel = hit
        if not _ours(sel):
            return False
        menu = QtWidgets.QMenu(tree)
        if not menus.fill(menu, sel):
            return False
        menu.exec_(event.globalPos())
        return True

    def eventFilter(self, obj, event):
        try:
            et = event.type()
            if et == QtCore.QEvent.ContextMenu and _is_tree_viewport(obj):
                return self._tree_menu(obj, event)
            if et == QtCore.QEvent.Show and self.pending is not None and isinstance(obj, QtWidgets.QMenu) \
                    and not isinstance(obj.parent(), QtWidgets.QMenu):
                if time.monotonic() - self.pending[0] < _PENDING_FOR:
                    self._fill_view_menu(obj)
                else:
                    self.pending = None
        except Exception:  # noqa: BLE001 - a menu must never break the application
            self.pending = None
        return False


_menus: ContextMenus | None = None


def start():
    global _menus
    if _menus is None:
        _menus = ContextMenus()
        QtWidgets.QApplication.instance().installEventFilter(_menus)


def stop():
    global _menus
    if _menus is not None:
        QtWidgets.QApplication.instance().removeEventFilter(_menus)
        _menus = None


def under_cursor():
    """The Solid Flow object under the 3D view's cursor (a glyph, a lid, a plot, or the
    condition set on the face there), or None."""
    from . import viewport

    return viewport.target_under_cursor()


def view_context():
    """Called from the workbench's ContextMenu("View"): note what the menu is about."""
    if _menus is None:
        return
    from . import commands

    target = under_cursor()
    if target is not None:
        objs, faces = [target], False
    else:
        objs = FreeCADGui.Selection.getSelection()
        faces = "faces" in commands.selection_kinds()
    _menus.note_view(objs, faces)
