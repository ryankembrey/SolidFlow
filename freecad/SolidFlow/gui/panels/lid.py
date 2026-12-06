# SPDX-License-Identifier: LGPL-2.1-or-later
"""Lid panel: cap an opening without modelling anything."""

from __future__ import annotations

from .base import TaskPanel, accept_geometry, items_from_links, links_from_items
from .parts import Status, line_edit

OPENING_TIP = ("A flat face round the opening, or the edges that go round it. The lid covers the "
               "opening the face goes round: the bore of a pipe's end face, the mouth of a U-shaped "
               "face. A face with no opening in it is used as it is. Click one again to take it out.")


class LidPanel(TaskPanel):
    TITLE = "Lid"
    ICON = "Lid"

    def build(self):
        g = self.group("Opening", "Which opening this lid caps, and what it is called")
        tip = "Names this opening in conditions, goals and results, e.g. Inlet"
        self.name = line_edit(self.obj.Label.replace("Lid: ", "", 1), tip)
        g.row("Name", self.name, tip)
        self.refs = self.list(g, "References", "faces or edges", "Click the end face or the edges round the opening",
                              accept_geometry(("face", "edge"), "a face or the edges of the opening"), OPENING_TIP)
        self.refs.set_items(items_from_links(self.obj.References))
        self.covers = Status()
        g.wide(self.covers)
        g.explain("A lid covers an opening so the fluid is sealed in. To cap the end of a pipe or a channel, "
                  "pick the face round its opening; for an opening that isn't flat, pick the edges round it. "
               "Nothing in your model is changed. An inlet or outlet can also go straight on a face the "
               "fluid touches, with no lid.")
        self._say_covers()

    def picks_changed(self):
        self.obj.References = links_from_items(self.doc, self.refs.items)
        self.obj.recompute()
        self._say_covers()

    def _say_covers(self):
        """Say what the lid covers: the opening the face goes round, or the face itself."""
        shape = self.obj.Shape
        if not self.refs.items or shape.isNull() or not shape.Faces:
            self.covers.set("")
            self.covers.setVisible(False)
            return
        picked = []
        for (name, sub), _t in self.refs.items:
            o = self.doc.getObject(name)
            if o is not None and sub.startswith("Face"):
                try:
                    picked.append(o.Shape.getElement(sub))
                except Exception:  # noqa: BLE001
                    pass
        itself = any(abs(f.Area - c.Area) <= 1e-6 * max(f.Area, 1e-9) and f.distToShape(c)[0] < 1e-6
                     for f in picked for c in shape.Faces)
        area = sum(c.Area for c in shape.Faces)
        if itself:
            self.covers.set(f"The lid is the face you picked ({area:,.0f} mm²): it has no opening in it.",
                            "info")
        else:
            self.covers.set(f"Covers the opening the picked face goes round ({area:,.0f} mm², shown on the "
                            "model).", "info")
        self.covers.setVisible(True)

    def apply(self):
        if not self.refs.items:
            raise ValueError("Pick the face or edges of the opening.")
        name = self.name.text().strip() or "Opening"
        self.obj.Label = f"Lid: {name}"
        self.obj.References = links_from_items(self.doc, self.refs.items)
        self.obj.recompute()
        if self.obj.Shape.isNull() or not self.obj.Shape.Faces:
            raise ValueError("No opening was found in what you picked. A flat face needs a hole in it, "
                             "or pick the edge loop of the opening.")
