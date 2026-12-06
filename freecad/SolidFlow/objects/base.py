# SPDX-License-Identifier: LGPL-2.1-or-later
"""Shared helpers for the workbench's document objects."""

from __future__ import annotations

import os
import re

import FreeCAD

ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "icons")


def icon(name: str) -> str:
    return os.path.join(ICON_DIR, name if name.endswith(".svg") else name + ".svg")


# References to faces of the user's parts may point inside a PartDesign Body or an App::Part,
# while the study lives outside it; FreeCAD's ordinary links refuse that ("links are out of
# scope"), so face references use the Global link types, which allow it.
GLOBAL_LINKS = {"App::PropertyLinkSubList": "App::PropertyLinkSubListGlobal"}


def add_property(obj, ptype: str, name: str, group: str, doc: str, value=None, mode: int | None = None):
    """Add a property if it is missing (so older files keep loading), then set it. A property
    saved with an older link type is converted, keeping its value."""
    ptype = GLOBAL_LINKS.get(ptype, ptype)
    if name in obj.PropertiesList and obj.getTypeIdOfProperty(name) != ptype \
            and "Link" in ptype and "Link" in obj.getTypeIdOfProperty(name):
        old = getattr(obj, name)
        obj.removeProperty(name)
        obj.addProperty(ptype, name, group, doc)
        try:
            setattr(obj, name, old)
        except Exception:  # noqa: BLE001 - an unconvertible value is dropped, not fatal
            pass
    if name not in obj.PropertiesList:
        obj.addProperty(ptype, name, group, doc)
        if value is not None:
            setattr(obj, name, value)
    if mode is not None:
        obj.setEditorMode(name, mode)


def resolve_pick(obj, sub: str):
    """A face picked on a PartDesign feature, as a face of its Body.

    Clicking a Body in the 3D view selects its last feature (say Pocket), whose shape sits
    in the Body's own coordinates. Studies work with the Body (its shape is where the part
    really is), so the pick is moved to the Body: the same face name when the feature is
    the Body's tip, otherwise the Body face that lies on the picked one."""
    try:
        group = obj.getParentGeoFeatureGroup()
    except Exception:  # noqa: BLE001
        group = None
    if group is None or group.TypeId != "PartDesign::Body" or obj is group:
        return obj, sub
    if not sub:
        return group, sub
    if getattr(group, "Tip", None) is obj:
        return group, sub
    try:
        picked = obj.Shape.getElement(sub)
        target = picked.copy()
        target.Placement = group.Placement.multiply(picked.Placement)
    except Exception:  # noqa: BLE001
        return obj, sub
    kind = "Face" if sub.startswith("Face") else "Edge"
    elements = group.Shape.Faces if kind == "Face" else group.Shape.Edges
    size = max(group.Shape.BoundBox.DiagonalLength, 1e-9)
    for i, el in enumerate(elements):
        if kind == "Face" and abs(el.Area - target.Area) > 1e-6 * max(target.Area, 1e-9):
            continue
        if kind == "Edge" and abs(el.Length - target.Length) > 1e-6 * size:
            continue
        c = el.CenterOfMass if kind == "Face" else el.valueAt(0.5 * (el.FirstParameter + el.LastParameter))
        t = target.CenterOfMass if kind == "Face" else target.valueAt(
            0.5 * (target.FirstParameter + target.LastParameter))
        if (c - t).Length < 1e-6 * size:
            return group, f"{kind}{i + 1}"
    return obj, sub          # the face is gone from the finished body; keep the feature's


def adopt_bodies(obj, prop: str):
    """Move references saved on PartDesign features to their Body (files from before 0.6.1)."""
    if prop not in obj.PropertiesList:
        return
    refs = getattr(obj, prop)
    new, changed = [], False
    for o, subs in refs:
        subs = tuple(subs) if subs else ("",)
        for s in subs:
            no, ns = resolve_pick(o, s)
            changed |= no is not o or ns != s
            new.append((no, ns))
    if not changed:
        return
    grouped: dict = {}
    for o, s in new:
        grouped.setdefault(o, [])
        if s:
            grouped[o].append(s)
    setattr(obj, prop, [(o, tuple(ss) if ss else ("",)) for o, ss in grouped.items()])


READ_ONLY = 1
HIDDEN = 2


class Proxy:
    """Base for FeaturePython proxies. Subclasses set TYPE and implement ``setup``."""

    TYPE = "GWTF_Base"

    def __init__(self, obj):
        obj.Proxy = self
        self.Type = self.TYPE
        self.setup(obj)

    def setup(self, obj):
        pass

    def onDocumentRestored(self, obj):
        self.setup(obj)      # adds any properties introduced by newer versions
        for prop in ("References", "ReferencesB"):
            try:
                adopt_bodies(obj, prop)
            except Exception:  # noqa: BLE001 - leave the references as they were
                pass

    def execute(self, obj):
        pass

    def dumps(self):
        return {"Type": self.TYPE}

    def loads(self, state):
        if state:
            self.Type = state.get("Type", self.TYPE)
        return None

    # FreeCAD < 0.22 used these names
    __getstate__ = dumps

    def __setstate__(self, state):
        return self.loads(state)


EMPTY_MODE = "Default"


class ViewProxy:
    def setupContextMenu(self, vobj, menu):
        """FreeCAD's tree menu when Solid Flow's own (gui.contextmenu) is not in place: the
        same entries, after FreeCAD's."""
        try:
            from ..gui import commands, menus

            if commands.INSTANCES:
                menu.addSeparator()
                menus.fill(menu, [vobj.Object])
        except Exception:  # noqa: BLE001 - a menu never fails
            pass

    """Base view provider: icon, claimed children, double-click to edit."""

    ICON = "Study"

    def __init__(self, vobj):
        vobj.Proxy = self
        self.Object = vobj.Object

    def attach(self, vobj):
        self.Object = vobj.Object
        self.ViewObject = vobj

    def getIcon(self):
        return icon(self.ICON)

    def claimChildren(self):
        return []

    def setEdit(self, vobj, mode=0):
        if mode != 0:
            return None
        from ..gui import run

        run.close_monitor()                 # the run monitor gives way to the panel asked for
        panel = self.task_panel(vobj.Object)
        if panel is None:
            return False
        import FreeCADGui

        FreeCADGui.Control.showDialog(panel)
        return True

    def unsetEdit(self, vobj, mode=0):
        import FreeCADGui

        FreeCADGui.Control.closeDialog()
        return True

    def doubleClicked(self, vobj):
        import FreeCADGui

        from ..gui import run

        if FreeCADGui.Control.activeDialog() and not run.monitor_is_open():
            return False
        run.close_monitor()
        vobj.Document.setEdit(vobj.Object.Name)
        return True

    def task_panel(self, obj):
        return None

    def onDelete(self, vobj, subelements):
        # Deleting a container deletes what it owns.
        doc = vobj.Object.Document
        for child in self.claimChildren():
            if child and child.Document == doc and child.Name in [o.Name for o in doc.Objects]:
                try:
                    if hasattr(child, "ViewObject") and child.ViewObject and hasattr(child.ViewObject, "Proxy"):
                        proxy = child.ViewObject.Proxy
                        if hasattr(proxy, "onDelete"):
                            proxy.onDelete(child.ViewObject, [])
                    doc.removeObject(child.Name)
                except Exception:
                    pass
        return True

    def dumps(self):
        return None

    def loads(self, state):
        return None

    __getstate__ = dumps

    def __setstate__(self, state):
        return None


class ViewSettings(ViewProxy):
    """A view provider for an object that draws nothing (the study, its folders, the fluid,
    goals, the mesh). Without a display mode FreeCAD counts such an object as hidden and
    greys it out in the tree, so it gets an empty one and shows as visible."""

    def attach(self, vobj):
        super().attach(vobj)
        from pivy import coin

        self._empty = coin.SoGroup()
        vobj.addDisplayMode(self._empty, EMPTY_MODE)

    def getDisplayModes(self, vobj):
        return [EMPTY_MODE]

    def getDefaultDisplayMode(self):
        return EMPTY_MODE

    def setDisplayMode(self, mode):
        return mode
def type_of(obj) -> str:
    proxy = getattr(obj, "Proxy", None)
    return getattr(proxy, "Type", "") if proxy is not None else ""


def is_type(obj, *types) -> bool:
    return type_of(obj) in types


def patch_name(label: str, taken: set) -> str:
    """Turn a user label into a valid, unique OpenFOAM patch name."""
    for prefix in ("Lid:", "Lid -", "Lid"):
        if label.startswith(prefix) and len(label) > len(prefix):
            label = label[len(prefix):]
            break
    name = re.sub(r"[^A-Za-z0-9_]+", "_", label.strip()).strip("_") or "patch"
    if not name[0].isalpha():
        name = "p_" + name
    base, n = name, 2
    while name in taken or name in ("walls", "background"):
        name = f"{base}_{n}"
        n += 1
    taken.add(name)
    return name


def fmt_quantity(value: float, unit: str) -> str:
    """Show a value with FreeCAD's user unit schema (falls back to SI)."""
    try:
        q = FreeCAD.Units.Quantity(f"{value} {unit}")
        return q.UserString
    except Exception:
        return f"{value:.4g} {unit}"


def clean_label(label: str) -> str:
    """A label without the 001-style suffix FreeCAD adds to keep labels unique (copies of
    a study's conditions and goals get one)."""
    import re

    stripped = re.sub(r"\d{3}$", "", label).rstrip()
    return stripped or label
