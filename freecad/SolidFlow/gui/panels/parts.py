# SPDX-License-Identifier: LGPL-2.1-or-later
"""The standard parts every Solid Flow task panel is built from.

Taken from the Solid Design workbench (gui/panel/parts.py), so both workbenches
look and behave alike. Rules, so every panel looks and behaves the same:

- No stylesheets, except on two custom parts: the square icon buttons get
  ``padding: 0`` (themes pad task-panel tool buttons; OpenTheme by 10 px a
  side, which squeezes a 16 px icon in a 26 px button to a dot), and the
  active selection box gets a frame and tint in the theme's selection
  colour. Everything else is a stock Qt widget drawn by the theme; icons are
  monochrome SVGs in the theme's text colour.
- Options sit in QGroupBoxes (``Group``). Each group lays its rows out on a
  two-column grid with equal stretch: labels on the left half, controls on
  the right half.
- An optional group (Heat transfer, Boundary layers) is a checkable QGroupBox;
  unchecked, its contents are hidden, as SolidWorks collapses them.
- Every row and check box carries a tooltip; ``row()`` and ``check()``
  refuse an empty one.
- Things picked in the 3D view or tree go in a ``SelectionField`` (one
  item) or a ``SelectionList`` (several). Both have the same pick button;
  pressed, with the box tinted, means "clicks in the 3D view go here".
"""

import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

MARGIN = 8          # inside a group
H_SPACING = 6
V_SPACING = 6
BUTTON = 26         # square icon buttons, the height of a line edit
# No padding on the square icon buttons (see above). It sets nothing else, so
# the theme's border, hover and pressed look stay.
ICON_BUTTON_CSS = "QToolButton { padding: 0px; }"

# -- icons -------------------------------------------------------------------

# A mouse pointer: "pick in the 3D view" (the DFM workbench's icon).
PICK_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="COLOR"'
    ' stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M5 3l14 8-6.5 1.6L10 19z"/></svg>')

# Two opposed arrows: reverse the direction.
FLIP_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none" stroke="COLOR"'
    ' stroke-width="5" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M16 12V50M6 40l10 12 10-12"/><path d="M48 52V14M38 24l10-12 10 12"/></svg>')

# A cross: clear the list.
ADD_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="COLOR"'
    ' stroke-width="2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>')

CLEAR_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="COLOR"'
    ' stroke-width="2" stroke-linecap="round"><path d="M7 7l10 10M17 7L7 17"/></svg>')


def text_color(role=QtGui.QPalette.WindowText):
    """The theme's text colour. Themes are stylesheets, which only reach a
    widget once it is polished, so a polished probe label is asked."""
    probe = QtWidgets.QLabel()
    probe.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    probe.ensurePolished()
    c = probe.palette().color(role)
    probe.deleteLater()
    return c


def _svg_pixmap(svg, size, ratio=2.0):
    pm = QtGui.QPixmap()
    pm.loadFromData(QtCore.QByteArray(svg.encode()), "SVG")
    if pm.isNull():
        return pm
    pm = pm.scaled(int(size * ratio), int(size * ratio), QtCore.Qt.KeepAspectRatio,
                   QtCore.Qt.SmoothTransformation)
    pm.setDevicePixelRatio(ratio)
    return pm


def svg_icon(svg, size=16, color=None):
    """A monochrome icon from an SVG with COLOR in it, in the theme's text colour,
    faded when disabled."""
    svg = svg.replace("COLOR", (color or text_color()).name())
    icon = QtGui.QIcon(_svg_pixmap(svg, size))
    faded = _svg_pixmap(svg.replace("<svg ", '<svg opacity="0.35" ', 1), size)
    if not faded.isNull():
        icon.addPixmap(faded, QtGui.QIcon.Disabled)
    return icon


def accent():
    """(frame, tint) colours for the active selection box: the theme's selection
    colour, and the field background a little towards it. Read from a styled
    probe list, so they follow any theme."""
    probe = QtWidgets.QListWidget()
    probe.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    probe.ensurePolished()
    pal = probe.palette()
    hl = pal.color(QtGui.QPalette.Highlight)
    base = pal.color(QtGui.QPalette.Base)
    probe.deleteLater()
    t = 0.14
    tint = QtGui.QColor(int(base.red() * (1 - t) + hl.red() * t),
                        int(base.green() * (1 - t) + hl.green() * t),
                        int(base.blue() * (1 - t) + hl.blue() * t))
    return hl.name(), tint.name()


def active_css(cls):
    """The active selection box's look: a frame in the theme's selection colour
    and a light tint, as SolidWorks colours its active box."""
    frame, tint = accent()
    return "%s { border: 1px solid %s; background-color: %s; }" % (cls, frame, tint)


# -- the run monitor ------------------------------------------------------------
# On the panel's own background (no white fields), in shades of the theme's text colour,
# with the theme's selection colour for what is active.

def _rgba(c: QtGui.QColor, alpha: float) -> str:
    return "rgba(%d, %d, %d, %d)" % (c.red(), c.green(), c.blue(), int(255 * alpha))


def muted_color() -> QtGui.QColor:
    """Secondary text: the theme's text colour, faded."""
    c = QtGui.QColor(text_color())
    c.setAlphaF(0.62)
    return c


def monitor_css() -> str:
    """Tabs drawn as an underlined strip, goal tiles, a thin progress bar and small square
    icon buttons, for the run monitor."""
    text, hl = text_color(), accent()[0]
    return """
QToolButton#SFTab { border: none; border-bottom: 2px solid transparent; padding: 4px 1px 5px 1px;
                    margin-right: 14px; background: transparent; color: MUTED; }
QToolButton#SFTab:hover { color: TEXT; }
QToolButton#SFTab:checked { color: TEXT; border-bottom: 2px solid ACCENT; }
QFrame#SFRule { background-color: RULE; border: none; min-height: 1px; max-height: 1px; }
QFrame#SFTile { background-color: TILE; border: none; border-radius: 6px; }
QFrame#SFTile:hover { background-color: TILEHOVER; }
QLabel#SFMuted { color: MUTED; background: transparent; }
QLabel#SFTileValue { background: transparent; }
QProgressBar#SFThin { border: none; border-radius: 3px; background-color: RULE;
                      min-height: 6px; max-height: 6px; }
QProgressBar#SFThin::chunk { border-radius: 3px; background-color: ACCENT; }
QToolButton#SFIconButton { border: 1px solid BORDER; border-radius: 5px; padding: 3px; background: transparent; }
QToolButton#SFIconButton:hover { background-color: TILEHOVER; }
QToolButton#SFIconButton:pressed { background-color: RULE; }
QScrollArea#SFPlain, QScrollArea#SFPlain > QWidget, QScrollArea#SFPlain > QWidget > QWidget
    { background: transparent; border: none; }
""".replace("MUTED", _rgba(text, 0.62)).replace("TEXT", text.name()).replace("ACCENT", hl) \
        .replace("RULE", _rgba(text, 0.14)).replace("TILEHOVER", _rgba(text, 0.10)) \
        .replace("TILE", _rgba(text, 0.055)).replace("BORDER", _rgba(text, 0.28))


GOOD_GREEN = "#2e9e6a"


def style_monitor(widget) -> None:
    widget.setStyleSheet(monitor_css())


def mark_good(label: QtWidgets.QLabel, good: bool) -> None:
    """Green for a goal that has settled; the label's usual colour otherwise."""
    label.setStyleSheet(f"color: {GOOD_GREEN};" if good else "")


# -- the 3D view's floating bars ------------------------------------------------
# Drawn over the model whatever the theme, so they keep their own dark, glassy look (as
# SolidWorks' and Fusion's in-view toolbars do) with the theme's accent for what is active.
HUD_CSS = """
QFrame#SFHud { background-color: rgba(26, 28, 32, 214); border: 1px solid rgba(255, 255, 255, 30);
               border-radius: 19px; }
QFrame#SFHud QToolButton { color: #eef0f3; background: transparent; border: none; border-radius: 14px;
                           padding: 4px; min-width: 20px; min-height: 20px; font-weight: 600; }
QFrame#SFHud QToolButton:hover { background-color: rgba(255, 255, 255, 34); }
QFrame#SFHud QToolButton:pressed { background-color: rgba(255, 255, 255, 56); }
QFrame#SFHud QToolButton::menu-indicator { image: none; width: 0px; }
QFrame#SFHud QLabel { color: #c9ced6; background: transparent; }
QFrame#SFHud QFrame#SFHudRule { background-color: rgba(255, 255, 255, 40); border: none; }
QFrame#SFHud QSlider { background: transparent; }
QFrame#SFHud QSlider::groove:horizontal { height: 4px; border-radius: 2px;
                                          background-color: rgba(255, 255, 255, 46); }
QFrame#SFHud QSlider::sub-page:horizontal { height: 4px; border-radius: 2px; background-color: ACCENT; }
QFrame#SFHud QSlider::handle:horizontal { width: 12px; height: 12px; margin: -4px 0px; border-radius: 6px;
                                          background-color: #ffffff; }
QMenu#SFHudMenu { background-color: rgb(34, 36, 41); color: #eef0f3; border: 1px solid rgba(255, 255, 255, 36);
                  padding: 4px; }
QMenu#SFHudMenu::item { padding: 4px 18px 4px 10px; border-radius: 4px; }
QMenu#SFHudMenu::item:selected { background-color: ACCENT; }
"""
HUD_TEXT = QtGui.QColor("#eef0f3")


def style_hud(frame: QtWidgets.QFrame) -> None:
    """Give a floating 3D-view bar (and its menus, named SFHudMenu) the bars' look."""
    frame.setObjectName("SFHud")
    frame.setStyleSheet(HUD_CSS.replace("ACCENT", accent()[0]))


def hud_menu(parent) -> QtWidgets.QMenu:
    m = QtWidgets.QMenu(parent)
    m.setObjectName("SFHudMenu")
    m.setStyleSheet(HUD_CSS.replace("ACCENT", accent()[0]))
    return m


# -- small widgets -------------------------------------------------------------

def icon_button(svg, tip, checkable=False):
    """A square tool button with a theme-coloured icon."""
    b = QtWidgets.QToolButton()
    b.setIcon(svg_icon(svg))
    b.setIconSize(QtCore.QSize(16, 16))
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setFixedSize(BUTTON, BUTTON)
    b.setStyleSheet(ICON_BUTTON_CSS)
    b.setFocusPolicy(QtCore.Qt.TabFocus)
    return b


def pick_button(tip):
    return icon_button(PICK_SVG, tip, checkable=True)


def flip_button(tip="Reverse direction", checked=False):
    """Pressed while the direction is reversed."""
    b = icon_button(FLIP_SVG, tip, checkable=True)
    b.setChecked(checked)
    return b


def hbox(*widgets, stretch=0):
    """Widgets side by side in one grid cell; the one at *stretch* takes the room
    (``stretch=None``: they share it equally, as X, Y and Z do; a tuple: those share it)."""
    w = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    for i, child in enumerate(widgets):
        grow = stretch is None or i == stretch or (isinstance(stretch, tuple) and i in stretch)
        if grow and isinstance(child, QtWidgets.QAbstractSpinBox):
            # X, Y and Z (or a range's ends) share half a panel: the size hint of a box
            # that takes ±1e12 would widen the whole panel
            child.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
            child.setMinimumWidth(child.fontMetrics().horizontalAdvance("0000.0") + 24)
        lay.addWidget(child, 1 if grow else 0)
    return w


def _tip(widget, tip):
    """Put *tip* on a widget and on its children that have none of their own."""
    if not widget.toolTip():
        widget.setToolTip(tip)
    for child in widget.findChildren(QtWidgets.QWidget):
        if not child.toolTip():
            child.setToolTip(tip)


def help_tip(widget, tip, extra=""):
    """A control's tooltip: what it is (*tip*), then, in a second paragraph, what the current
    choice means (*extra*)."""
    widget.setToolTip(f"{tip}<br><br><i>{extra}</i>" if extra else tip)


def combo(items, current=None, tip=""):
    c = QtWidgets.QComboBox()
    c.addItems(list(items))
    if current in items:
        c.setCurrentIndex(list(items).index(current))
    c.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
    c.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    fit_combo(c)
    if tip:
        c.setToolTip(tip)
    return c


def fit_combo(c):
    """Wide enough to read its longest item (up to 24 characters; the list that opens
    always shows them whole). Call again after adding items."""
    longest = max((len(c.itemText(i)) for i in range(c.count())), default=8)
    c.setMinimumContentsLength(max(8, min(longest, 24)))
    fm = c.fontMetrics()
    widest = max((fm.horizontalAdvance(c.itemText(i)) for i in range(c.count())), default=0)
    c.view().setMinimumWidth(widest + 40)


def checkbox(text, checked=False, tip=""):
    b = QtWidgets.QCheckBox(text)
    b.setChecked(bool(checked))
    if tip:
        b.setToolTip(tip)
    return b


# -- groups --------------------------------------------------------------------

class Row(object):
    """One row of a group: its label (may be None) and its control."""

    def __init__(self, label, widget):
        self.label = label
        self.widget = widget
        self.check = None

    def set_visible(self, on):
        for w in (self.label, self.widget):
            if w is not None:
                w.setVisible(on)

    def set_enabled(self, on):
        for w in (self.label, self.widget):
            if w is not None:
                w.setEnabled(on)


class Group(QtWidgets.QGroupBox):
    """A titled group of rows on a two-column grid with equal stretch.

    ``checkable`` makes it optional: its title gets a check box, and its
    rows are hidden while it is unchecked. Its ``toggled`` signal is
    QGroupBox's own.
    """

    def __init__(self, title, tip="", checkable=False, checked=True, parent=None):
        super(Group, self).__init__(title, parent)
        if tip:
            self.setToolTip(tip)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        outer.setSpacing(0)
        self.body = QtWidgets.QWidget(self)
        self.grid = QtWidgets.QGridLayout(self.body)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(H_SPACING)
        self.grid.setVerticalSpacing(V_SPACING)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        outer.addWidget(self.body)
        self._outer = outer
        self._n = 0
        if checkable:
            self.setCheckable(True)
            self.setChecked(checked)
            self._show_body(checked)
            self.toggled.connect(self._show_body)

    def _show_body(self, on):
        """Unchecked, only the title shows: no empty margin under it."""
        self.body.setVisible(on)
        m = MARGIN if on else 0
        self._outer.setContentsMargins(MARGIN, m, MARGIN, m)

    def set_checked(self, on):
        """Check or uncheck without emitting ``toggled``."""
        self.blockSignals(True)
        self.setChecked(bool(on))
        self.blockSignals(False)
        self._show_body(bool(on))

    def row(self, label, widget, tip):
        """``label`` on the left half, ``widget`` on the right. *tip* is required:
        it goes on both, so hovering either says what the option does."""
        if not tip:
            raise ValueError("Every row needs a tooltip: %r" % label)
        lab = QtWidgets.QLabel(label) if isinstance(label, str) else label
        lab.setToolTip(tip)
        _tip(widget, tip)
        self.grid.addWidget(lab, self._n, 0)
        self.grid.addWidget(widget, self._n, 1)
        self._n += 1
        return Row(lab, widget)

    def wide(self, widget, tip=None):
        """A control across both columns: a list, a switch, a check box."""
        if tip:
            _tip(widget, tip)
        self.grid.addWidget(widget, self._n, 0, 1, 2)
        self._n += 1
        return Row(None, widget)

    def check(self, text, tip, checked=False):
        """A check box across both columns. Returns the check box."""
        if not tip:
            raise ValueError("Every check box needs a tooltip: %r" % text)
        b = checkbox(text, checked, tip)
        b.row = self.wide(b)
        return b

    def check_row(self, text, widget, tip, checked=False):
        """A check box on the left that turns the control on the right on and
        off (Draft, Offset). The row's ``check`` is the check box."""
        b = checkbox(text, checked)
        widget.setEnabled(bool(checked))
        b.toggled.connect(widget.setEnabled)
        row = self.row(b, widget, tip)
        row.check = b
        return row

    def explain(self, text):
        """More about the group, in its tooltip: explanations are read on demand, the panel
        keeps to the controls."""
        base = self.toolTip()
        self.setToolTip(f"{base}\n\n{text}" if base else text)

    def note(self, text):
        """A short muted line, for what a tooltip can't wait to say."""
        lab = QtWidgets.QLabel(text)
        lab.setWordWrap(True)
        lab.setForegroundRole(QtGui.QPalette.PlaceholderText)
        self.wide(lab)
        return lab


# -- choices ---------------------------------------------------------------------

class Switch(QtWidgets.QWidget):
    """Joined buttons, one pressed: Add | Cut, All bodies | Selected bodies."""
    changed = QtCore.Signal(str)

    def __init__(self, options, tips=None, icons=None, parent=None):
        super(Switch, self).__init__(parent)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QtWidgets.QButtonGroup(self)
        self.buttons = {}
        for i, name in enumerate(options):
            b = QtWidgets.QToolButton(self)
            b.setText(name)
            b.setCheckable(True)
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            b.setMinimumHeight(BUTTON)
            if icons and icons.get(name):
                b.setIcon(QtGui.QIcon(icons[name]))
                b.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
            b.setToolTip((tips or {}).get(name) or name)
            self.group.addButton(b, i)
            lay.addWidget(b)
            self.buttons[name] = b
            b.toggled.connect(lambda on, n=name: on and self.changed.emit(n))
        self.buttons[options[0]].setChecked(True)

    def value(self):
        for n, b in self.buttons.items():
            if b.isChecked():
                return n
        return None

    def set_value(self, name):
        """Press *name* without emitting ``changed``."""
        b = self.buttons.get(name)
        if b is not None and not b.isChecked():
            b.blockSignals(True)
            b.setChecked(True)
            b.blockSignals(False)
            for other in self.buttons.values():   # the group unchecks the rest
                if other is not b and other.isChecked():
                    other.blockSignals(True)
                    other.setChecked(False)
                    other.blockSignals(False)

    mode = value
    set_mode = set_value


_loader = [None]


def ui_loader():
    """FreeCAD's widget factory, made once: making one registers every widget
    FreeCAD has, and took about 0.3 s each time a panel made a unit field."""
    if _loader[0] is None:
        _loader[0] = Gui.UiLoader()
    return _loader[0]


def quantity(unit="mm", value=0.0, minimum=0.0, maximum=1e9, obj=None, prop=None, step=1.0):
    """FreeCAD's unit spin box. Bound to *obj*.*prop*, it shows the expression
    button and takes expressions and spreadsheet references."""
    s = ui_loader().createWidget("Gui::QuantitySpinBox")
    s.setProperty("unit", unit)
    s.setProperty("minimum", minimum)
    s.setProperty("maximum", maximum)
    s.setProperty("singleStep", step)
    s.setProperty("rawValue", float(value))
    s.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
    if obj is not None and prop:
        try:
            s.binding = Gui.ExpressionBinding(s).bind(obj, prop)
        except Exception:
            s.binding = None
        s.setProperty("rawValue", float(value))
    return s


class QuantityField(QtWidgets.QWidget):
    """A unit field bound to a property: the expression button shows, and
    expressions and spreadsheet references work."""
    changed = QtCore.Signal(float)

    def __init__(self, obj, prop, unit="mm", minimum=0.0, maximum=1e9, step=1.0, bind=True,
                 parent=None):
        super(QuantityField, self).__init__(parent)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        v = getattr(obj, prop)
        v = v.Value if hasattr(v, "Value") else float(v)
        self.spin = quantity(unit, v, minimum, maximum, obj if bind else None, prop, step)
        self.spin.setParent(self)
        lay.addWidget(self.spin)
        self.obj = obj
        self.prop = prop
        QtCore.QObject.connect(self.spin, QtCore.SIGNAL("valueChanged(double)"), self._emit)

    def _emit(self, v):
        self.changed.emit(float(v))

    def value(self):
        return float(self.spin.property("rawValue"))

    def set_value(self, v):
        self.spin.blockSignals(True)
        self.spin.setProperty("rawValue", float(v))
        self.spin.blockSignals(False)

    def text(self):
        return self.spin.text()

    def has_expression(self):
        try:
            return any(p == self.prop for p, _e in self.obj.ExpressionEngine)
        except Exception:
            return False

    def connect_return(self, fn):
        QtCore.QObject.connect(self.spin, QtCore.SIGNAL("returnPressed()"), fn)


class IntField(QtWidgets.QWidget):
    """An integer field (FreeCAD's IntSpinBox), bound to a property."""
    changed = QtCore.Signal(int)

    def __init__(self, obj, prop, minimum=1, maximum=10000, parent=None):
        super(IntField, self).__init__(parent)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        try:
            self.spin = ui_loader().createWidget("Gui::IntSpinBox")
            self.spin.setParent(self)
        except Exception:
            self.spin = QtWidgets.QSpinBox(self)
        self.spin.setRange(minimum, maximum)
        self.spin.setValue(int(getattr(obj, prop)))
        self.spin.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        try:
            self.spin.binding = Gui.ExpressionBinding(self.spin).bind(obj, prop)
        except Exception:
            pass
        lay.addWidget(self.spin)
        self.spin.valueChanged.connect(lambda v: self.changed.emit(int(v)))

    def value(self):
        return int(self.spin.value())


# -- messages -------------------------------------------------------------------------

class Message(QtWidgets.QWidget):
    """An error, warning or note line with the style's own icon; hidden when empty."""

    ICONS = {"error": QtWidgets.QStyle.SP_MessageBoxCritical,
             "warning": QtWidgets.QStyle.SP_MessageBoxWarning,
             "info": QtWidgets.QStyle.SP_MessageBoxInformation,
             "ok": QtWidgets.QStyle.SP_DialogApplyButton}

    def __init__(self, kind="error", parent=None):
        super(Message, self).__init__(parent)
        self.kind = kind
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(6)
        self.icon = QtWidgets.QLabel()
        self.icon.setAlignment(QtCore.Qt.AlignTop)
        self.text = QtWidgets.QLabel()
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        lay.addWidget(self.icon)
        lay.addWidget(self.text, 1)
        self.hide()

    def set(self, text, kind=None):
        kind = kind or self.kind
        size = self.fontMetrics().height() + 2
        self.icon.setPixmap(self.style().standardIcon(self.ICONS[kind]).pixmap(size, size))
        self.text.setText(text or "")
        self.setVisible(bool(text))

    def value(self):
        return self.text.text() if not self.isHidden() else ""


# -- selection --------------------------------------------------------------------

class _ClickEdit(QtWidgets.QLineEdit):
    """A line edit that says when it is clicked (clicking a box makes it active)."""
    pressed = QtCore.Signal()

    def mousePressEvent(self, ev):
        self.pressed.emit()
        super(_ClickEdit, self).mousePressEvent(ev)


class _ClickList(QtWidgets.QListWidget):
    pressed = QtCore.Signal()
    delete_pressed = QtCore.Signal()

    _DELETE_KEYS = (QtCore.Qt.Key_Delete, QtCore.Qt.Key_Backspace)

    def mousePressEvent(self, ev):
        self.pressed.emit()
        super(_ClickList, self).mousePressEvent(ev)

    def event(self, ev):
        # Delete belongs to the list while it has focus, even when nothing in it
        # is left to remove: otherwise FreeCAD's own Delete shortcut runs and
        # deletes what is selected in the tree (the feature being edited).
        if ev.type() == QtCore.QEvent.ShortcutOverride and ev.key() in self._DELETE_KEYS \
                and not ev.modifiers():
            ev.accept()
            return True
        return super(_ClickList, self).event(ev)

    def keyPressEvent(self, ev):
        if ev.key() in self._DELETE_KEYS and not ev.modifiers():
            self.delete_pressed.emit()
            ev.accept()
            return
        super(_ClickList, self).keyPressEvent(ev)


class _Selection(QtWidgets.QWidget):
    """What a field and a list share: the pick button, the items, the note
    under the box when a pick is refused, and the active look.

    ``accept(sel)`` returns (payload, text) to take a pick, a string saying why
    it is refused, or None when the pick doesn't fit at all (so the panel can
    try another box).
    """
    activated = QtCore.Signal(object)   # the box, to make it the active one
    changed = QtCore.Signal()           # the user changed the items

    multiple = False

    def __init__(self, name, what, hint, accept, tip, empty=None, parent=None):
        super(_Selection, self).__init__(parent)
        self.name = name
        self.what = what
        self.hint = hint
        self.empty = empty
        self.accept_fn = accept
        self.items = []         # [(payload, text)]
        self.active = False
        self.tip = tip
        self.setToolTip(tip)
        self.button = pick_button(tip)
        self.button.clicked.connect(self._button_clicked)
        self.note = Message("warning")

    def _button_clicked(self, _checked=False):
        self.button.setChecked(self.active)    # the panel decides
        self.activated.emit(self)

    def set_placeholder(self, what=None, hint=None, empty=None):
        if what is not None:
            self.what = what
        if hint is not None:
            self.hint = hint
        if empty is not None:
            self.empty = empty or None
        self._refresh()

    def set_active(self, on):
        self.active = on
        self.button.setChecked(on)
        self._style_active(on)
        self._refresh()

    def payloads(self):
        return [p for p, _t in self.items]

    def set_items(self, items):
        """Show *items* (no ``changed``: for loading)."""
        self.items = list(items)
        self._refresh()

    def clear_items(self):
        self.items = []
        self._refresh()
        self.changed.emit()

    clear = clear_items

    def say(self, text):
        self.note.set(text)

    def offer(self, sel):
        """Try a pick. True if taken, a string if refused, None if unrelated."""
        res = self.accept_fn(sel)
        if res is None:
            return None
        if isinstance(res, str):
            self.say(res)
            return res
        payload, text = res
        self.say("")
        for i, (p, _t) in enumerate(self.items):
            if p == payload:
                if self.multiple:       # picking it again takes it out
                    del self.items[i]
                    self._refresh()
                    self.changed.emit()
                return True
        if self.multiple:
            self.items.append((payload, text))
        else:
            self.items = [(payload, text)]
        self._refresh()
        self.changed.emit()
        return True

    def detach(self):
        pass


class SelectionField(_Selection):
    """One picked item: a read-only field and the pick button.

    While picking, the button is pressed, the field is tinted and asks for
    the click.
    """

    def __init__(self, name, what, hint, accept, tip, empty=None, parent=None):
        """*what*: "sketch" (the field reads "No sketch"); *hint*: what to click,
        kept short as the field is half the panel wide ("Click a sketch")."""
        super(SelectionField, self).__init__(name, what, hint, accept, tip, empty, parent)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.edit = _ClickEdit()
        self.edit.setReadOnly(True)
        self.edit.setFocusPolicy(QtCore.Qt.NoFocus)
        self.edit.setToolTip(tip)
        self.edit.pressed.connect(lambda: self.activated.emit(self))
        row.addWidget(self.edit, 1)
        row.addWidget(self.button)
        lay.addLayout(row)
        lay.addWidget(self.note)
        self._refresh()

    def _style_active(self, on):
        self.edit.setStyleSheet(active_css("QLineEdit") if on else "")

    def _refresh(self):
        self.edit.setPlaceholderText(self.hint if self.active else
                                     (self.empty or "No %s" % self.what))
        self.edit.setText(self.items[0][1] if self.items else "")
        self.edit.setCursorPosition(0)
        # The name may not fit half a panel: the tooltip has it whole.
        self.edit.setToolTip("<b>%s</b><br>%s" % (self.items[0][1], self.tip) if self.items
                             else self.tip)


def _preselect(name, sub):
    """Light up object *name*'s *sub* (or the whole object) in the 3D view, as hovering does."""
    try:
        import FreeCAD

        doc = FreeCAD.ActiveDocument
        o = doc.getObject(name) if doc else None
        if o is None:
            return
        Gui.Selection.removePreselection()
        Gui.Selection.setPreselection(o, sub or "")
    except Exception:  # noqa: BLE001 - only a hint
        pass


def _unpreselect():
    try:
        Gui.Selection.removePreselection()
    except Exception:  # noqa: BLE001
        pass


class SelectionList(_Selection):
    """Several picked items: a list that grows with them (2 to 6 rows), the
    pick button and a clear button beside it.

    Picking an item already in the list takes it out again, as in SolidWorks.
    Delete removes the selected rows; right-click offers Remove and Clear.
    """

    multiple = True
    MAX_ROWS = 6

    def __init__(self, name, what, hint, accept, tip, empty=None, parent=None):
        """*what*: "edges"; *hint*: what to click while picking; *empty*: what an
        empty list means, when it means something ("Whole sketch")."""
        super(SelectionList, self).__init__(name, what, hint, accept, tip, empty, parent)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.list = _ClickList()
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.list.setUniformItemSizes(True)
        self.list.setToolTip(tip)
        self.list.pressed.connect(lambda: self.activated.emit(self))
        self.list.setContextMenuPolicy(QtCore.Qt.ActionsContextMenu)
        remove = QtGui.QAction("Remove", self.list)
        remove.setShortcut(QtGui.QKeySequence.Delete)     # shown in the menu; the
        remove.setShortcutContext(QtCore.Qt.WidgetShortcut)  # key itself is the list's
        remove.triggered.connect(self.remove_selected)
        self.list.delete_pressed.connect(self.remove_selected)
        clear_all = QtGui.QAction("Clear", self.list)
        clear_all.triggered.connect(self.clear_items)
        self.list.addAction(remove)
        self.list.addAction(clear_all)
        buttons = QtWidgets.QVBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(4)
        self.clear_button = icon_button(CLEAR_SVG, "Clear the %s" % what)
        self.clear_button.clicked.connect(lambda _c=False: self.clear_items())
        buttons.addWidget(self.button)
        buttons.addWidget(self.clear_button)
        buttons.addStretch(1)
        row.addWidget(self.list, 1)
        row.addLayout(buttons)
        lay.addLayout(row)
        lay.addWidget(self.note)
        # hovering a row lights its face up in the 3D view (and a face hovered in the view
        # lights its row: see hover_row, called by the panel)
        self.list.setMouseTracking(True)
        self.list.itemEntered.connect(self._hover_item)
        self.list.viewport().installEventFilter(self)
        self._hovered = -1
        self._refresh()

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Leave:
            _unpreselect()
        return False

    def _hover_item(self, item):
        r = self.list.row(item)
        if 0 <= r < len(self.items):
            _preselect(*self.items[r][0])

    def hover_row(self, row):
        """Light up row *row* (-1: none), as the 3D view's hover does for faces."""
        if row == self._hovered:
            return
        brush = QtGui.QBrush(self.list.palette().color(QtGui.QPalette.Highlight).lighter(170))
        for r in range(self.list.count()):
            it = self.list.item(r)
            if it is not None and r < len(self.items):
                it.setBackground(brush if r == row else QtGui.QBrush())
        self._hovered = row

    def _style_active(self, on):
        self.list.setStyleSheet(active_css("QListWidget") if on else "")

    def remove_selected(self):
        rows = sorted({i.row() for i in self.list.selectedIndexes()}, reverse=True)
        if not rows or not self.items:
            return
        for r in rows:
            if r < len(self.items):
                del self.items[r]
        self._refresh()
        self.changed.emit()

    def _refresh(self):
        self.list.clear()
        if self.items:
            for _p, text in self.items:
                self.list.addItem(text)
        else:
            text = self.hint if self.active else (self.empty or "No %s selected" % self.what)
            it = QtWidgets.QListWidgetItem(text)
            it.setFlags(QtCore.Qt.NoItemFlags)
            self.list.addItem(it)
        self.clear_button.setEnabled(bool(self.items))
        self._fit()
        # The theme styles the list only once it is shown: measure again then.
        QtCore.QTimer.singleShot(0, self._fit)

    def _fit(self):
        """As tall as its rows, 2 to 6; a scroll bar only past 6."""
        try:
            lst = self.list
            if not self.items and lst.count():   # the theme's colour, once styled
                lst.item(0).setForeground(lst.palette().brush(QtGui.QPalette.PlaceholderText))
            rows = max(2, min(len(self.items), self.MAX_ROWS))
            row_h = lst.sizeHintForRow(0)
            if lst.isVisible() and lst.count():
                row_h = max(row_h, lst.visualItemRect(lst.item(0)).height())
            row_h = max(row_h, self.fontMetrics().height() + 4)
            m = lst.contentsMargins()
            lst.setFixedHeight(row_h * rows + lst.frameWidth() * 2 + m.top() + m.bottom() + 2)
        except RuntimeError:        # deleted before the timer fired
            pass


# A list whose picked row stays plainly picked when it isn't focused (some styles
# draw it white on near-white then), with room round each row's words.
WRAPPED_TREE_CSS = ("QTreeWidget::item { padding: 2px 0px; }"
                    "QTreeWidget::item:selected { background: palette(highlight); "
                    "color: palette(highlighted-text); }")


def wrapped_tree():
    """A tree for rows of wrapped text: no header, picked row kept
    visible, rows as tall as their own words."""
    t = QtWidgets.QTreeWidget()
    t.setHeaderHidden(True)
    t.setWordWrap(True)
    t.setUniformRowHeights(False)
    t.setIndentation(14)
    t.setTextElideMode(QtCore.Qt.ElideNone)
    t.setStyleSheet(WRAPPED_TREE_CSS)
    return t


def panel_form(title, icon=None):
    """The panel's widget: a vertical stack of groups, as in Solid Design and the DFM
    workbench."""
    form = QtWidgets.QWidget()
    form.setWindowTitle(title)
    if icon:
        form.setWindowIcon(QtGui.QIcon(icon))
    lay = QtWidgets.QVBoxLayout(form)
    lay.setContentsMargins(6, 6, 6, 6)
    lay.setSpacing(8)
    return form, lay


def untipped(root):
    """The controls under *root* with no tooltip: every one must say what it does.
    The insides of combo boxes and spin boxes (their list, the fx button) are
    covered by their owner's tooltip."""
    kinds = (QtWidgets.QAbstractButton, QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox,
             QtWidgets.QLineEdit, QtWidgets.QAbstractItemView)
    owners = (QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox)
    out = []
    for w in root.findChildren(QtWidgets.QWidget):
        if not isinstance(w, kinds) or w.toolTip():
            continue
        p = w.parentWidget()
        inside = False
        while p is not None and p is not root:
            if isinstance(p, owners):
                inside = True
                break
            p = p.parentWidget()
        if not inside:
            out.append(w)
    return out


# -- numbers in fixed units (Solid Flow) ---------------------------------------
# FreeCAD's unit box shows the user's unit schema with its global two decimals: water's
# 0.001 Pa·s reads "0.00 Pa*s", air's 0.0257 W/m/K "0.03", 20 m/s "20000 mm/s". Flow
# quantities read in one fixed unit each, so these are plain spin boxes with a suffix.

class SIBox(QtWidgets.QDoubleSpinBox):
    """A value in one fixed SI unit with a readable suffix. *unit* is the FreeCAD unit the
    value is read and written in."""

    def __init__(self, value, unit, suffix, decimals=3, minimum=-1e12, maximum=1e12, tooltip=""):
        super(SIBox, self).__init__()
        self._unit = unit
        self.setDecimals(decimals)
        self.setRange(minimum, maximum)
        self.setSuffix(" %s" % suffix)
        self.setStepType(QtWidgets.QAbstractSpinBox.AdaptiveDecimalStepType)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.set_si(float(value.getValueAs(unit)) if hasattr(value, "getValueAs") else float(value))
        if tooltip:
            self.setToolTip(tooltip)

    def set_si(self, v):
        self.setValue(v)

    def si(self):
        return float(self.value())

    def quantity(self):
        import FreeCAD
        return FreeCAD.Units.Quantity("%r %s" % (self.value(), self._unit))


class SpeedBox(SIBox):
    """A speed in m/s whatever the unit schema."""

    def __init__(self, value, tooltip="", minimum=0.0):
        super(SpeedBox, self).__init__(value, "m/s", "m/s", 3, -1e6 if minimum is None else minimum, 1e6,
                                       tooltip)


class ViscosityBox(SIBox):
    """Dynamic viscosity in mPa·s (centipoise), the unit it reads naturally in."""

    def __init__(self, value, tooltip=""):
        super(ViscosityBox, self).__init__(0.0, "Pa*s", "mPa·s", 4, 0.0001, 1e7, tooltip)
        self.set_pa_s(float(value.getValueAs("Pa*s")) if hasattr(value, "getValueAs") else float(value))

    def set_pa_s(self, v):
        self.setValue(v * 1000.0)

    def set_si(self, v):
        self.set_pa_s(v)

    def si(self):
        return self.value() / 1000.0

    def quantity(self):
        import FreeCAD
        return FreeCAD.Units.Quantity("%r Pa*s" % (self.value() / 1000.0))


def temperature_box(celsius, tooltip=""):
    """A temperature in °C (FreeCAD has kelvin only; flows are set in °C)."""
    box = QtWidgets.QDoubleSpinBox()
    box.setRange(-273.15, 5000.0)
    box.setDecimals(1)
    box.setSuffix(" °C")
    box.setValue(float(celsius))
    box.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
    if tooltip:
        box.setToolTip(tooltip)
    return box


class ValueSlider(QtWidgets.QWidget):
    """A slider over a list of *values*, with the value written beside it.

    ``moved`` follows the handle; ``settled`` comes once the value has stayed put for
    *delay* ms, for work too slow to redo on every step (tracing, rebuilding)."""

    moved = QtCore.Signal(object)
    settled = QtCore.Signal(object)

    def __init__(self, values, current, text=str, tooltip="", delay=450):
        super().__init__()
        values = sorted(set(values))
        if current not in values:
            values = sorted(values + [current])
        self.values, self.text = values, text
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, len(values) - 1)
        self.slider.setPageStep(max(1, len(values) // 8))
        self.slider.setValue(values.index(current))
        self.label = QtWidgets.QLabel(text(current))
        self.label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.label.setMinimumWidth(self.label.fontMetrics().horizontalAdvance(
            max((text(v) for v in values), key=len)) + 4)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.label)
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(delay)
        self.timer.timeout.connect(self._settle)
        self.slider.valueChanged.connect(self._moved)
        self.slider.sliderReleased.connect(self.timer.start)
        self._last = current
        if tooltip:
            self.setToolTip(tooltip)
            self.slider.setToolTip(tooltip)

    def value(self):
        return self.values[self.slider.value()]

    def nudge(self):
        """Emit ``settled`` after the delay even if the value has not changed."""
        self._last = None
        self.timer.start()

    def _moved(self, _i):
        v = self.value()
        self.label.setText(self.text(v))
        self.moved.emit(v)
        self.timer.start()

    def _settle(self):
        if self.slider.isSliderDown():       # still held: wait for the hand to stop or let go
            self.timer.start()
            return
        v = self.value()
        if v != self._last:
            self._last = v
            self.settled.emit(v)


class AngleControl(QtWidgets.QWidget):
    """An angle in degrees set with a dial (round the clock, for a heading) or a slider,
    and a number box beside it for an exact value.

    ``moved`` follows the handle; ``settled`` comes once the angle has rested for *delay*
    ms (and the handle is let go), for the slower work of applying it."""

    moved = QtCore.Signal(float)
    settled = QtCore.Signal(float)

    def __init__(self, value, minimum, maximum, tooltip="", dial=False, delay=400):
        super().__init__()
        if dial:
            self.handle = QtWidgets.QDial()
            self.handle.setWrapping(True)
            self.handle.setNotchesVisible(True)
            self.handle.setNotchTarget(15.0)
            self.handle.setFixedSize(64, 64)
        else:
            self.handle = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            self.handle.setTickPosition(QtWidgets.QSlider.TicksBelow)
            self.handle.setTickInterval(15)
        self.dial = dial
        self.lo, self.hi = minimum, maximum
        self.handle.setRange(int(minimum), int(maximum))
        self.handle.setPageStep(5)
        self.box = dspin(value, minimum, maximum, 1, tooltip, 1, " °")
        self.box.setMaximumWidth(90)
        self.box.setWrapping(dial)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.handle, 1 if not dial else 0)
        lay.addWidget(self.box, 0 if not dial else 1, QtCore.Qt.AlignVCenter)
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(delay)
        self.timer.timeout.connect(self._settle)
        self._set_handle(value)
        self.handle.valueChanged.connect(self._from_handle)
        self.handle.sliderReleased.connect(self.timer.start)
        self.box.valueChanged.connect(self._from_box)
        self._last = round(float(value), 6)
        for w in (self, self.handle):
            w.setToolTip(tooltip)

    def value(self) -> float:
        return float(self.box.value())

    def setValue(self, v: float):
        """Set without emitting anything (the value already applies)."""
        v = max(self.lo, min(self.hi, float(v)))
        self.box.blockSignals(True)
        self.box.setValue(v)
        self.box.blockSignals(False)
        self._set_handle(v)
        self._last = round(v, 6)

    def _set_handle(self, v):
        self.handle.blockSignals(True)
        self.handle.setValue(int(round(v)))
        self.handle.blockSignals(False)

    def _from_handle(self, i):
        self.box.blockSignals(True)
        self.box.setValue(float(i))
        self.box.blockSignals(False)
        self.moved.emit(float(i))
        self.timer.start()

    def _from_box(self, v):
        self._set_handle(v)
        self.moved.emit(float(v))
        self.timer.start()

    def _settle(self):
        if self.handle.isSliderDown():
            self.timer.start()
            return
        v = round(self.value(), 6)
        if v != self._last:
            self._last = v
            self.settled.emit(v)


def spin(value, minimum, maximum, tooltip="", step=1, special=None, suffix=""):
    """An integer spin box filling its cell."""
    b = QtWidgets.QSpinBox()
    b.setRange(minimum, maximum)
    b.setSingleStep(step)
    b.setValue(int(value))
    if special:
        b.setSpecialValueText(special)
    if suffix:
        b.setSuffix(suffix)
    b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
    if tooltip:
        b.setToolTip(tooltip)
    return b


def dspin(value, minimum, maximum, decimals=3, tooltip="", step=1.0, suffix=""):
    """A decimal spin box filling its cell."""
    b = QtWidgets.QDoubleSpinBox()
    b.setRange(minimum, maximum)
    b.setDecimals(decimals)
    b.setSingleStep(step)
    b.setValue(float(value))
    if suffix:
        b.setSuffix(suffix)
    b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
    if tooltip:
        b.setToolTip(tooltip)
    return b


def line_edit(text, tooltip=""):
    e = QtWidgets.QLineEdit(text)
    e.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
    if tooltip:
        e.setToolTip(tooltip)
    return e


def push_button(text, tooltip, slot=None):
    b = QtWidgets.QPushButton(text)
    b.setToolTip(tooltip)
    if slot is not None:
        b.clicked.connect(lambda _c=False: slot())
    return b


def quantity_box(value, unit, tooltip="", minimum=None):
    """FreeCAD's unit spin box (accepts '20 L/min', '1.2 m/s'...). Speeds get a SpeedBox."""
    import FreeCAD
    if unit == "m/s":
        return SpeedBox(value, tooltip, minimum)
    box = ui_loader().createWidget("Gui::QuantitySpinBox")
    box.setProperty("unit", unit)
    box.setProperty("minimum", -1e30 if minimum is None else minimum)
    box.setProperty("maximum", 1e30)
    q = value if hasattr(value, "UserString") else FreeCAD.Units.Quantity("%s %s" % (value, unit))
    box.setProperty("rawValue", float(q.Value))
    box.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
    box._gwtf_unit = unit
    if tooltip:
        box.setToolTip(tooltip)
    return box


def set_quantity(box, q):
    if isinstance(box, SIBox):
        box.set_si(float(q.getValueAs(box._unit)))
        return
    box.setProperty("rawValue", float(q.Value))


def quantity_of(box):
    import FreeCAD
    if isinstance(box, SIBox):
        return box.quantity()
    return FreeCAD.Units.Quantity(float(box.property("rawValue")), FreeCAD.Units.Unit(box._gwtf_unit))


class Status(QtWidgets.QWidget):
    """A result line with an icon: Message's look for good news too (a sealed fluid
    region, a plot up to date)."""

    def __init__(self, parent=None):
        super(Status, self).__init__(parent)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(6)
        self.icon = QtWidgets.QLabel()
        self.icon.setAlignment(QtCore.Qt.AlignTop)
        self.text = QtWidgets.QLabel()
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        lay.addWidget(self.icon)
        lay.addWidget(self.text, 1)

    def set(self, text, kind="info", icon=None):
        size = self.fontMetrics().height() + 2
        if icon is not None:
            pix = QtGui.QIcon(icon).pixmap(size, size)
        else:
            pix = self.style().standardIcon(Message.ICONS.get(kind, Message.ICONS["info"])).pixmap(size, size)
        self.icon.setPixmap(pix)
        self.text.setText(text or "")


# --------------------------------------------------------------------------------------
# Window edge
# --------------------------------------------------------------------------------------

class _Edge(QtWidgets.QWidget):
    """A raised edge drawn round a dialog: a dark outline, a light line inside its top and
    left, and a soft shade inside its bottom and right. A window manager that draws no
    border or shadow (Sway, some X11 ones) otherwise leaves a dialog the same grey as the
    window behind it. Drawn over the dialog's own contents, clicks pass through it."""

    SHADE = 6           # px of soft shade inside the bottom and right edges

    def __init__(self, window):
        super().__init__(window)
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        self.setAttribute(QtCore.Qt.WA_NoSystemBackground)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        window.installEventFilter(self)
        self.setGeometry(window.rect())
        self.raise_()

    def eventFilter(self, obj, ev):
        if obj is self.parentWidget() and ev.type() in (QtCore.QEvent.Resize, QtCore.QEvent.Show,
                                                         QtCore.QEvent.ChildAdded):
            self.setGeometry(obj.rect())
            self.raise_()
        return False

    def paintEvent(self, _ev):
        p = QtGui.QPainter(self)
        r = self.rect()
        w, h = r.width(), r.height()
        pal = self.palette()
        dark = QtGui.QColor(pal.color(QtGui.QPalette.Shadow))
        light = QtGui.QColor(pal.color(QtGui.QPalette.Light))
        # soft shade inside the bottom and right, as if lit from the top left
        for i in range(self.SHADE):
            c = QtGui.QColor(dark)
            c.setAlpha(int(70 * (1 - i / self.SHADE) ** 2))
            p.setPen(c)
            p.drawLine(1 + i, h - 2 - i, w - 2 - i, h - 2 - i)
            p.drawLine(w - 2 - i, 1 + i, w - 2 - i, h - 3 - i)
        # light line inside the top and left
        light.setAlpha(200)
        p.setPen(light)
        p.drawLine(1, 1, w - 3, 1)
        p.drawLine(1, 1, 1, h - 3)
        # the outline
        dark.setAlpha(170)
        p.setPen(dark)
        p.drawRect(0, 0, w - 1, h - 1)
        p.end()


def raised_edge(window):
    """Give *window* (a dialog or wizard of the workbench) a raised edge, so it stands out
    from what is behind it however the desktop draws windows."""
    if getattr(window, "_raised_edge", None) is None:
        window._raised_edge = _Edge(window)
    return window._raised_edge


class PointTable(QtWidgets.QWidget):
    """An editable table of (x, y) number pairs with Add and Remove buttons: a time table, a
    fan curve, a pressure-drop curve. Rows are kept sorted by x when read."""

    changed = QtCore.Signal()

    def __init__(self, headers, points, tip, decimals=6, parent=None):
        super().__init__(parent)
        self.decimals = decimals
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.table = QtWidgets.QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(list(headers))
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(110)
        self.table.setToolTip(tip)
        self.table.itemChanged.connect(lambda *_: self.changed.emit())
        lay.addWidget(self.table)
        add = push_button("Add Point", "Add a row below the selected one", self.add_row)
        remove = push_button("Remove", "Remove the selected rows", self.remove_rows)
        lay.addWidget(hbox(add, remove, stretch=None))
        self.set_points(points)

    def _item(self, value):
        it = QtWidgets.QTableWidgetItem(f"{value:.{self.decimals}g}")
        it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        return it

    def set_points(self, points):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for x, y in points:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, self._item(x))
            self.table.setItem(r, 1, self._item(y))
        self.table.blockSignals(False)
        self.changed.emit()

    def add_row(self):
        pts = self.points()
        x = (pts[-1][0] * 2 if pts and pts[-1][0] > 0 else 1.0) if pts else 0.0
        y = pts[-1][1] if pts else 1.0
        self.set_points(pts + [(x, y)])

    def remove_rows(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows or [self.table.rowCount() - 1]:
            if r >= 0:
                self.table.removeRow(r)
        self.changed.emit()

    def points(self) -> list:
        """The rows as (x, y), sorted by x. A cell that is not a number raises ValueError
        with a sentence saying which."""
        out = []
        for r in range(self.table.rowCount()):
            vals = []
            for c in range(2):
                it = self.table.item(r, c)
                text = it.text().strip().replace(",", ".") if it else ""
                try:
                    vals.append(float(text))
                except ValueError:
                    head = self.table.horizontalHeaderItem(c).text()
                    raise ValueError(f"Row {r + 1} of the table: “{text}” under {head} is not a number.") from None
            out.append(tuple(vals))
        return sorted(out)
