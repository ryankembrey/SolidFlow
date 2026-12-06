# SPDX-License-Identifier: LGPL-2.1-or-later
"""A small, dependency-free line chart for the run monitor.

Draws with QPainter on the background of whatever it sits in, and takes its colours from
the application palette, so it matches whatever FreeCAD theme is in use.
"""

from __future__ import annotations

import math

from PySide import QtCore, QtGui, QtWidgets

SERIES_COLOURS = ["#2f6fd6", "#d9534f", "#2e9e6a", "#e08a1e", "#7b5cc4", "#1f9fb5", "#c4469b", "#7f8c8d"]


def _nice_step(span, target=5):
    if span <= 0:
        return 1.0
    raw = span / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


class LineChart(QtWidgets.QWidget):
    def __init__(self, title="", unit="", log_y=False, parent=None):
        super().__init__(parent)
        self.title = title
        self.unit = unit
        self.log_y = log_y
        self.series: dict[str, tuple[list, list]] = {}
        self.band = None                      # (lo, hi) shaded convergence band
        self.status = ""                      # text shown top-right, e.g. "settled"
        self.empty_text = "Waiting for data…"
        self.setMinimumHeight(140)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)

    def set_series(self, name, xs, ys):
        self.series[name] = (list(xs), list(ys))
        self.update()

    def clear(self):
        self.series.clear()
        self.band = None
        self.update()

    def sizeHint(self):
        return QtCore.QSize(360, 180)

    # -- painting ------------------------------------------------------------------------
    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        pal = self.palette()
        text = pal.color(QtGui.QPalette.WindowText)
        grid = QtGui.QColor(text)
        grid.setAlpha(40)
        # no fill: the chart sits on the panel's own background, whatever the theme
        fm = p.fontMetrics()
        left, right, top, bottom = 64, 12, fm.height() + 10, fm.height() + 10
        plot = QtCore.QRectF(left, top, max(10, self.width() - left - right),
                             max(10, self.height() - top - bottom))

        # title + status
        f = p.font()
        f.setBold(True)
        p.setFont(f)
        p.setPen(text)
        status_w = 0
        if self.status:
            status_w = fm.horizontalAdvance(self.status) if hasattr(fm, "horizontalAdvance") else fm.width(self.status)
        bold = QtGui.QFontMetrics(f)
        heading = self.title + (f"  [{self.unit}]" if self.unit else "")
        room = max(20, int(self.width() - status_w - 30))
        p.drawText(QtCore.QPointF(8, fm.ascent() + 4), bold.elidedText(heading, QtCore.Qt.ElideMiddle, room))
        if heading != bold.elidedText(heading, QtCore.Qt.ElideMiddle, room):
            self.setToolTip(heading)
        f.setBold(False)
        p.setFont(f)
        if self.status:
            p.drawText(QtCore.QPointF(self.width() - status_w - 10, fm.ascent() + 4), self.status)

        xs_all = [x for xs, _ in self.series.values() for x in xs]
        ys_all = [y for _, ys in self.series.values() for y in ys if self._ok(y)]
        p.setPen(QtGui.QPen(grid, 1))
        p.drawRect(plot)
        if not xs_all or not ys_all:
            p.setPen(text)
            p.drawText(plot, QtCore.Qt.AlignCenter | QtCore.Qt.TextWordWrap, self.empty_text)
            return
        x0, x1 = min(xs_all), max(xs_all)
        if x1 <= x0:
            x1 = x0 + 1
        if self.log_y:
            vals = [math.log10(y) for y in ys_all if y > 0]
            if not vals:
                return
            y0, y1 = math.floor(min(vals)), math.ceil(max(vals))
            if y1 <= y0:
                y1 = y0 + 1
        else:
            y0, y1 = min(ys_all), max(ys_all)
            if self.band:
                y0, y1 = min(y0, self.band[0]), max(y1, self.band[1])
            pad = (y1 - y0) * 0.08 or abs(y1) * 0.05 or 1.0
            y0, y1 = y0 - pad, y1 + pad

        def X(x):
            return plot.left() + (x - x0) / (x1 - x0) * plot.width()

        def Y(y):
            v = math.log10(y) if self.log_y else y
            return plot.bottom() - (v - y0) / (y1 - y0) * plot.height()

        # grid + labels
        p.setPen(QtGui.QPen(grid, 1))
        if self.log_y:
            ticks = [10 ** e for e in range(int(y0), int(y1) + 1)]
        else:
            step = _nice_step(y1 - y0)
            first = math.ceil(y0 / step) * step
            ticks = [first + k * step for k in range(int((y1 - first) / step) + 1)]
        for t in ticks:
            yy = Y(t)
            p.setPen(QtGui.QPen(grid, 1))
            p.drawLine(QtCore.QPointF(plot.left(), yy), QtCore.QPointF(plot.right(), yy))
            p.setPen(text)
            lab = f"1e{int(round(math.log10(t)))}" if self.log_y else f"{t:.4g}"
            p.drawText(QtCore.QRectF(0, yy - fm.height() / 2, left - 6, fm.height()),
                       QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, lab)
        xstep = _nice_step(x1 - x0, 6)
        xt = math.ceil(x0 / xstep) * xstep
        while xt <= x1 + 1e-9:
            xx = X(xt)
            p.setPen(QtGui.QPen(grid, 1))
            p.drawLine(QtCore.QPointF(xx, plot.top()), QtCore.QPointF(xx, plot.bottom()))
            p.setPen(text)
            p.drawText(QtCore.QRectF(xx - 40, plot.bottom() + 2, 80, fm.height()), QtCore.Qt.AlignHCenter,
                       f"{xt:g}")
            xt += xstep

        if self.band and not self.log_y:
            hl = pal.color(QtGui.QPalette.Highlight)
            hl.setAlpha(45)
            r = QtCore.QRectF(plot.left(), Y(self.band[1]), plot.width(), Y(self.band[0]) - Y(self.band[1]))
            p.fillRect(r.intersected(plot), hl)

        # series
        p.setClipRect(plot)
        legend_y = plot.top() + 4
        for k, (name, (xs, ys)) in enumerate(self.series.items()):
            col = QtGui.QColor(SERIES_COLOURS[k % len(SERIES_COLOURS)])
            p.setPen(QtGui.QPen(col, 1.6))
            path = QtGui.QPainterPath()
            started = False
            stride = max(1, len(xs) // 1500)
            for x, y in list(zip(xs, ys))[::stride]:
                if not self._ok(y) or (self.log_y and y <= 0):
                    started = False
                    continue
                pt = QtCore.QPointF(X(x), Y(y))
                if started:
                    path.lineTo(pt)
                else:
                    path.moveTo(pt)
                    started = True
            p.drawPath(path)
            if len(xs) <= 30:                   # few points (a parameter study): mark them
                p.setBrush(col)
                for x, y in zip(xs, ys):
                    if self._ok(y) and not (self.log_y and y <= 0):
                        p.drawEllipse(QtCore.QPointF(X(x), Y(y)), 3.5, 3.5)
                p.setBrush(QtCore.Qt.NoBrush)
            if len(self.series) > 1:
                p.drawLine(QtCore.QPointF(plot.right() - 70, legend_y + fm.height() / 2),
                           QtCore.QPointF(plot.right() - 56, legend_y + fm.height() / 2))
                p.setPen(text)
                p.drawText(QtCore.QPointF(plot.right() - 52, legend_y + fm.ascent()), name)
                legend_y += fm.height()
        p.end()

    @staticmethod
    def _ok(y):
        return y is not None and not (isinstance(y, float) and (math.isnan(y) or math.isinf(y)))


class BarChart(QtWidgets.QWidget):
    """Bars with value labels, one per item; the highlighted one (a baseline) is drawn solid."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.title = ""
        self.unit = ""
        self.items: list[tuple[str, float | None]] = []
        self.highlight = 0
        self.formatter = lambda v: f"{v:.4g}"
        self.setMinimumHeight(180)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)

    def set_items(self, items, highlight=0):
        self.items = list(items)
        self.highlight = highlight
        self.update()

    def sizeHint(self):
        return QtCore.QSize(420, 220)

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        pal = self.palette()
        text = pal.color(QtGui.QPalette.WindowText)
        fm = p.fontMetrics()
        f = p.font()
        f.setBold(True)
        p.setFont(f)
        p.drawText(QtCore.QPointF(8, fm.ascent() + 4), self.title + (f"  [{self.unit}]" if self.unit else ""))
        f.setBold(False)
        p.setFont(f)
        vals = [v for _, v in self.items if v is not None]
        top, bottom = fm.height() * 2 + 10, fm.height() * 2 + 10
        area = QtCore.QRectF(12, top, max(10, self.width() - 24), max(10, self.height() - top - bottom))
        if not vals:
            p.setPen(text)
            p.drawText(area, QtCore.Qt.AlignCenter, "No values yet")
            return
        lo, hi = min(0.0, min(vals)), max(0.0, max(vals))
        if hi == lo:
            hi = lo + 1.0

        def Y(v):
            return area.bottom() - (v - lo) / (hi - lo) * area.height()

        n = len(self.items)
        slot = area.width() / n
        width = min(slot * 0.6, 90)
        accent = QtGui.QColor(SERIES_COLOURS[0])
        grid = QtGui.QColor(text)
        grid.setAlpha(60)
        p.setPen(QtGui.QPen(grid, 1))
        p.drawLine(QtCore.QPointF(area.left(), Y(0)), QtCore.QPointF(area.right(), Y(0)))
        for k, (name, v) in enumerate(self.items):
            cx = area.left() + slot * (k + 0.5)
            if v is not None:
                col = QtGui.QColor(accent)
                if k != self.highlight:
                    col = col.lighter(150)
                r = QtCore.QRectF(cx - width / 2, min(Y(v), Y(0)), width, abs(Y(v) - Y(0)))
                p.fillRect(r, col)
                p.setPen(text)
                label = self.formatter(v)
                ty = r.top() - 4 if v >= 0 else r.bottom() + fm.ascent() + 2
                p.drawText(QtCore.QRectF(cx - slot / 2, ty - fm.ascent(), slot, fm.height()),
                           QtCore.Qt.AlignHCenter, label)
            p.setPen(text)
            name = fm.elidedText(name, QtCore.Qt.ElideRight, int(slot - 4))
            p.drawText(QtCore.QRectF(cx - slot / 2, area.bottom() + 4, slot, fm.height()), QtCore.Qt.AlignHCenter,
                       name)
        p.end()
