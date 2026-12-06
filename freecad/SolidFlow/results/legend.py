# SPDX-License-Identifier: LGPL-2.1-or-later
"""Colour legend drawn as an overlay in the 3D view (so it also appears in saved images).

A title, the quantity's unit, a gradient bar and evenly spaced tick labels, at a constant
pixel size. It starts on the right of the view, under the navigation cube (clear of the
model tree when the tree is an overlay on the left), and can be dragged anywhere: where it
is put is kept, as a fraction of the view, for every view and the next session.
"""

from __future__ import annotations

import FreeCADGui
from pivy import coin
from PySide import QtCore, QtWidgets

from .. import settings

from . import fields as F

BAR_W_PX = 22
BAR_H_FRAC = 0.55          # of the view height
MARGIN_PX = 18
LABELS_PX = 80             # room for the tick labels right of the bar
TITLE_PX = 44              # room for the title and unit above the bar
STEPS = 64

_legends: dict = {}        # view id -> Legend


class Legend:
    def __init__(self, view):
        self.view = view
        self.root = coin.SoAnnotation()
        self.root.setName("GWTF_Legend")
        cam = coin.SoOrthographicCamera()
        cam.viewportMapping = coin.SoCamera.LEAVE_ALONE
        cam.position = (0, 0, 5)
        cam.height = 2.0
        cam.aspectRatio = 1.0
        cam.nearDistance = 1
        cam.farDistance = 10
        self.root.addChild(cam)
        lm = coin.SoLightModel()
        lm.model = coin.SoLightModel.BASE_COLOR
        self.root.addChild(lm)
        self.content = coin.SoSeparator()
        self.root.addChild(self.content)
        self.size = (0, 0)
        self.spec = None
        self.attached = False
        self.timer = QtCore.QTimer()
        self.timer.setInterval(400)
        self.timer.timeout.connect(self._check_size)
        self.rect = None            # where it is drawn, in view pixels: (x0, y0, x1, y1)
        self.dragger = None

    # -- public -------------------------------------------------------------------------
    def show(self, title, vmin, vmax, unit, cmap="Rainbow", bands=0):
        self.spec = (title, vmin, vmax, unit, cmap, bands)
        self._build()
        if not self.attached:
            self.view.getSceneGraph().addChild(self.root)
            self.attached = True
            self.timer.start()
            self.dragger = _Dragger(self)

    def hide(self):
        if self.dragger is not None:
            self.dragger.remove()
            self.dragger = None
        if self.attached:
            try:
                self.view.getSceneGraph().removeChild(self.root)
            except Exception:
                pass
            self.attached = False
        self.timer.stop()

    # -- drawing ------------------------------------------------------------------------
    def _check_size(self):
        try:
            size = tuple(self.view.getSize())
        except Exception:
            self.hide()
            return
        if size != self.size:
            self._build()

    def _build(self):
        if not self.spec:
            return
        try:
            w, h = self.view.getSize()
        except Exception:
            w, h = 1000, 700
        w, h = max(w, 100), max(h, 100)
        self.size = (w, h)
        title, vmin, vmax, unit, cmap, bands = self.spec
        self.content.removeAllChildren()

        def x_of(px):
            return -1.0 + 2.0 * px / w

        def y_of(py):          # py measured from the top
            return 1.0 - 2.0 * py / h

        bar_h = BAR_H_FRAC * h
        left_px, top_px = self._place(w, h, bar_h)
        self.rect = (left_px - 6, top_px - TITLE_PX, left_px + BAR_W_PX + LABELS_PX, top_px + bar_h + 8)
        x0, x1 = x_of(left_px), x_of(left_px + BAR_W_PX)
        y_top, y_bot = y_of(top_px), y_of(top_px + bar_h)

        # gradient bar (per-vertex colours along its height)
        vals = [vmin + (vmax - vmin) * i / STEPS for i in range(STEPS + 1)]
        cols = F.colors(vals, vmin, vmax, cmap, bands)
        pts, col_list, idx = [], [], []
        for i in range(STEPS + 1):
            y = y_bot + (y_top - y_bot) * i / STEPS
            pts += [(x0, y, 0), (x1, y, 0)]
            col_list += [tuple(cols[i])] * 2
        for i in range(STEPS):
            a = 2 * i
            idx += [a, a + 1, a + 3, a + 2, -1]
        bar = coin.SoSeparator()
        mat = coin.SoMaterial()
        mat.diffuseColor.setValues(0, len(col_list), col_list)
        bar.addChild(mat)
        bind = coin.SoMaterialBinding()
        bind.value = coin.SoMaterialBinding.PER_VERTEX_INDEXED
        bar.addChild(bind)
        c = coin.SoCoordinate3()
        c.point.setValues(0, len(pts), pts)
        bar.addChild(c)
        fs = coin.SoIndexedFaceSet()
        fs.coordIndex.setValues(0, len(idx), idx)
        fs.materialIndex.setValues(0, len(idx), idx)
        bar.addChild(fs)
        self.content.addChild(bar)

        # outline and tick marks
        frame = coin.SoSeparator()
        m2 = coin.SoMaterial()
        m2.diffuseColor = (0.15, 0.15, 0.15)
        frame.addChild(m2)
        lines = [(x0, y_top, 0), (x1, y_top, 0), (x1, y_bot, 0), (x0, y_bot, 0), (x0, y_top, 0)]
        ticks = F.ticks(vmin, vmax, 6)
        tick_len = 2.0 * 5 / w
        for k in range(len(ticks)):
            y = y_bot + (y_top - y_bot) * k / (len(ticks) - 1)
            lines += [(x1, y, 0), (x1 + tick_len, y, 0)]
        c2 = coin.SoCoordinate3()
        c2.point.setValues(0, len(lines), lines)
        frame.addChild(c2)
        ls = coin.SoLineSet()
        ls.numVertices.setValues(0, 1 + len(ticks), [5] + [2] * len(ticks))
        frame.addChild(ls)
        self.content.addChild(frame)

        # labels
        scale, u = F.display_unit(unit, max(abs(vmin), abs(vmax)))
        text_col = self._text_colour()
        self._text(title, x0, y_of(top_px - 30), text_col, 14, bold=True)
        self._text(f"[{u}]", x0, y_of(top_px - 12), text_col, 12)
        for k, val in enumerate(ticks):
            y = y_bot + (y_top - y_bot) * k / (len(ticks) - 1)
            number = F.format_number(val * scale, (vmax - vmin) * scale)
            self._text(number, x1 + 2.0 * 9 / w, y - 2.0 * 5 / h, text_col, 12)

    def _place(self, w, h, bar_h):
        """The bar's top-left corner in view pixels: where it was dragged, else on the right
        under the navigation cube. Kept inside the view."""
        pos = position()
        if pos is None:
            left = w - MARGIN_PX - BAR_W_PX - LABELS_PX
            top = max(170.0, 0.2 * h)
        else:
            left, top = pos[0] * w, pos[1] * h
        left = min(max(left, 6.0), w - BAR_W_PX - LABELS_PX)
        top = min(max(top, TITLE_PX + 4.0), h - bar_h - 8)
        return left, top

    def move_to(self, left_px, top_px):
        """Put the bar's top-left corner here (view pixels) and keep it for next time."""
        w, h = self.size
        set_position(left_px / w, top_px / h)
        self._build()

    def _text_colour(self):
        # follow the 3D view background: dark text on light backgrounds
        try:
            import FreeCAD

            p = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/View")
            bg = p.GetUnsigned("BackgroundColor2", 0) or p.GetUnsigned("BackgroundColor", 0)
            r, g, b = (bg >> 24) & 255, (bg >> 16) & 255, (bg >> 8) & 255
            lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255
            return (0.08, 0.08, 0.08) if lum > 0.55 else (0.95, 0.95, 0.95)
        except Exception:
            return (0.08, 0.08, 0.08)

    def _text(self, s, x, y, col, size, bold=False):
        sep = coin.SoSeparator()
        m = coin.SoMaterial()
        m.diffuseColor = col
        sep.addChild(m)
        f = coin.SoFont()
        f.name = "Sans:Bold" if bold else "Sans"
        f.size = size
        sep.addChild(f)
        t = coin.SoTranslation()
        t.translation = (x, y, 0)
        sep.addChild(t)
        txt = coin.SoText2()
        txt.string = s
        sep.addChild(txt)
        self.content.addChild(sep)


class _Dragger(QtCore.QObject):
    """Drags the legend with the left mouse button. Watches the 3D view's own widget, so
    the drag happens whatever the navigation style, and the view neither turns nor selects
    while the legend moves. Over the legend the cursor is an open hand."""

    def __init__(self, legend):
        super().__init__()
        self.legend = legend
        self.grab = None             # (dx, dy) from the pointer to the bar's corner
        self.hand = False
        # The legend's view is the active one when it is shown: its Qt widget is found in the
        # main window (not through the view's graphicsView(), whose Python wrapper takes the
        # widget with it when it goes). The filter sits on the application and checks the
        # view's widget at each event, as FreeCAD can give the view a new one.
        self.gview = _active_graphics_view()
        QtWidgets.QApplication.instance().installEventFilter(self)

    @property
    def widget(self):
        try:
            vp = self.gview.viewport() if self.gview is not None else None
            if vp is not None:
                vp.setMouseTracking(True)
            return vp
        except RuntimeError:              # the view is gone
            self.gview = None
            return None

    def remove(self):
        try:
            QtWidgets.QApplication.instance().removeEventFilter(self)
            if self.hand and self.widget is not None:
                self.widget.unsetCursor()
        except RuntimeError:
            pass

    def _to_view(self, ev):
        """The pointer in the view pixels the legend is drawn in (from the top left)."""
        w, h = self.legend.size
        p = ev.position() if hasattr(ev, "position") else ev.pos()
        sx = w / max(self.widget.width(), 1)
        sy = h / max(self.widget.height(), 1)
        return p.x() * sx, p.y() * sy

    def _over(self, x, y):
        r = self.legend.rect
        return r is not None and r[0] <= x <= r[2] and r[1] <= y <= r[3]

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t not in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseMove,
                     QtCore.QEvent.MouseButtonRelease):
            return False
        vp = self.widget
        if vp is None or not _same(obj, vp):
            return False
        try:
            x, y = self._to_view(ev)
        except Exception:  # noqa: BLE001
            return False
        if t == QtCore.QEvent.MouseButtonPress:
            if ev.button() == QtCore.Qt.LeftButton and self._over(x, y):
                r = self.legend.rect
                self.grab = (x - (r[0] + 6), y - (r[1] + TITLE_PX))
                self.widget.setCursor(QtCore.Qt.ClosedHandCursor)
                self.hand = True
                return True
            return False
        if t == QtCore.QEvent.MouseMove:
            if self.grab is not None:
                self.legend.move_to(x - self.grab[0], y - self.grab[1])
                return True
            over = self._over(x, y)
            if over and not self.hand:
                self.widget.setCursor(QtCore.Qt.OpenHandCursor)
                self.hand = True
            elif not over and self.hand:
                self.widget.unsetCursor()
                self.hand = False
            return False
        if self.grab is not None and ev.button() == QtCore.Qt.LeftButton:
            self.grab = None
            self.widget.setCursor(QtCore.Qt.OpenHandCursor)
            return True
        return False


def _active_graphics_view():
    """The QGraphicsView of the active 3D view, from the main window's MDI area."""
    try:
        mw = FreeCADGui.getMainWindow()
        mdi = mw.findChild(QtWidgets.QMdiArea)
        sub = mdi.activeSubWindow() if mdi is not None else None
        if sub is None and mdi is not None:
            sub = mdi.currentSubWindow()        # the main window is not the active one
        if sub is None:
            return None
        return sub.findChild(QtWidgets.QGraphicsView)
    except Exception:  # noqa: BLE001
        return None


def _same(a, b) -> bool:
    if a is b:
        return True
    try:
        import shiboken6

        return shiboken6.getCppPointer(a)[0] == shiboken6.getCppPointer(b)[0]
    except Exception:  # noqa: BLE001
        return False


def position():
    """Where the legend was dragged to, as fractions of the view (left, top), or None."""
    p = settings.params()
    x, y = p.GetFloat("LegendX", -1.0), p.GetFloat("LegendY", -1.0)
    return None if x < 0 or y < 0 else (x, y)


def set_position(fx, fy):
    p = settings.params()
    p.SetFloat("LegendX", float(fx))
    p.SetFloat("LegendY", float(fy))


def _active_view():
    gd = FreeCADGui.ActiveDocument
    if not gd:
        return None
    v = gd.ActiveView
    return v if hasattr(v, "getSceneGraph") else None


def show(title, vmin, vmax, unit, cmap="Rainbow", bands=0):
    view = _active_view()
    if view is None:
        return
    key = id(view)
    if key not in _legends:
        _legends[key] = Legend(view)
    _legends[key].show(title, vmin, vmax, unit, cmap, bands)


def reset_position():
    """Forget where the legend was dragged and put every shown legend back in its corner."""
    p = settings.params()
    p.RemFloat("LegendX")
    p.RemFloat("LegendY")
    for lg in list(_legends.values()):
        try:
            lg._build()
        except Exception:  # noqa: BLE001 - its view has closed
            pass


def hide_all():
    for lg in list(_legends.values()):
        lg.hide()
    _legends.clear()
