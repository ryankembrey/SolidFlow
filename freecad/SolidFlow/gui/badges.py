# SPDX-License-Identifier: LGPL-2.1-or-later
"""Tree icons with a status badge in the corner: solved, out of date, running, failed."""

from __future__ import annotations

import os

from PySide import QtCore, QtGui

from ..objects.base import icon

BADGES = {
    "solved": ("#3aa655", "✓"),
    "stale": ("#e0a020", "!"),
    "running": ("#3d7bd9", "▶"),
    "failed": ("#d64545", "✕"),
}
_cache: dict = {}


def _folder():
    from ..foam.environment import user_data_dir

    path = os.path.join(user_data_dir(), "icons")
    os.makedirs(path, exist_ok=True)
    return path


def badged(name: str, badge: str | None) -> str:
    """The path of icon *name* with *badge* drawn in its lower right corner (or the plain
    icon when there is no badge). Drawn once and kept in the user's data folder."""
    if not badge or badge not in BADGES:
        return icon(name)
    key = (name, badge)
    if key in _cache and os.path.isfile(_cache[key]):
        return _cache[key]
    try:
        size = 64
        img = QtGui.QImage(size, size, QtGui.QImage.Format_ARGB32)
        img.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(img)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        QtGui.QIcon(icon(name)).paint(p, QtCore.QRect(0, 0, size, size))
        colour, mark = BADGES[badge]
        r = QtCore.QRectF(size * 0.52, size * 0.52, size * 0.46, size * 0.46)
        p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 3))
        p.setBrush(QtGui.QColor(colour))
        p.drawEllipse(r)
        f = p.font()
        f.setPixelSize(int(size * 0.32))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QtGui.QColor("#ffffff"))
        p.drawText(r, QtCore.Qt.AlignCenter, mark)
        p.end()
        path = os.path.join(_folder(), f"{name}_{badge}.png")
        img.save(path)
        _cache[key] = path
        return path
    except Exception:  # noqa: BLE001 - no badge rather than no icon
        return icon(name)


def study_badge(study) -> str | None:
    from . import run

    try:
        c = run._controller
        if c is not None and c.study is study and not getattr(c, "cancelled", False):
            return "running"
    except Exception:  # noqa: BLE001
        pass
    state = getattr(study, "State", "")
    return {"Solved": "solved", "Out of date": "stale", "Failed": "failed"}.get(state)


def plot_badge(obj) -> str | None:
    status = getattr(obj, "Status", "") or ""
    if not status or status.startswith("Up to date"):
        return None
    return "stale"
