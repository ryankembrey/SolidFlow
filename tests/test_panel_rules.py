# SPDX-License-Identifier: LGPL-2.1-or-later
"""The panel rules that can be checked without a GUI, as in Solid Design (the tooltip rule
is checked in tests/gui_panels.py, on every panel it opens).

- No stylesheets outside gui/panels/parts.py: panels take FreeCAD's theme.
- Panels are built from the parts: no hand-made group boxes, no old pick lists.

Run with:  python3 -m unittest tests/test_panel_rules.py
"""

import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GUI = os.path.join(HERE, "..", "freecad", "SolidFlow", "gui")
PARTS = os.path.join("panels", "parts.py")


def gui_sources():
    for root, _dirs, files in os.walk(GUI):
        for f in files:
            if f.endswith(".py"):
                path = os.path.join(root, f)
                with open(path, encoding="utf-8") as fh:
                    yield os.path.relpath(path, GUI), fh.read()


class TestPanelRules(unittest.TestCase):
    def test_stylesheets_only_in_parts(self):
        offenders = [n for n, text in gui_sources() if "setStyleSheet" in text and n != PARTS]
        self.assertEqual(offenders, [], "setStyleSheet outside panels/parts.py")

    def test_groups_come_from_parts(self):
        offenders = [n for n, text in gui_sources() if re.search(r"QGroupBox\(", text) and n != PARTS]
        self.assertEqual(offenders, [], "a QGroupBox not made by parts.Group")

    def test_old_widgets_gone(self):
        offenders = [n for n, text in gui_sources()
                     if re.search(r"\bReferenceList\b|\bfit_list\b|\b_close_selectors\b|QFormLayout\(", text)]
        self.assertEqual(offenders, [], "the old pick list or form layouts")

    def test_panels_use_the_framework(self):
        panels = os.path.join(GUI, "panels")
        for f in sorted(os.listdir(panels)):
            if not f.endswith(".py") or f in ("__init__.py", "base.py", "parts.py"):
                continue
            with open(os.path.join(panels, f), encoding="utf-8") as fh:
                text = fh.read()
            self.assertNotIn("QtWidgets.QVBoxLayout(w)", text, f"{f} builds its own form")
            self.assertNotIn("QRadioButton", text, f"{f}: use parts.Switch")


if __name__ == "__main__":
    unittest.main()
