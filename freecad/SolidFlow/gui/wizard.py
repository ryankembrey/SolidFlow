# SPDX-License-Identifier: LGPL-2.1-or-later
"""New Study wizard: four short pages that end with a complete study."""

from __future__ import annotations

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from ..objects.base import icon, type_of
from ..objects.study import DIRECTIONS, FLUID_NAMES, FLUIDS, REGIMES, SOLID_NAMES, make_study, studies
from .panels import parts
from .panels.parts import ViscosityBox, quantity_box, quantity_of, set_quantity


def candidate_bodies(doc):
    out = []
    for o in doc.Objects:
        if not hasattr(o, "Shape") or type_of(o).startswith("GWTF_") or o.Shape.isNull():
            continue
        if not o.Shape.Solids:
            continue
        if any(hasattr(p, "Shape") and p.TypeId != "App::Part" and not type_of(p).startswith("GWTF_")
               for p in o.InList):
            continue                       # used by another feature (or inside a Body): offer the result
        out.append(o)
    return out


def _page_layout(page):
    lay = QtWidgets.QVBoxLayout(page)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    return lay


class GeometryPage(QtWidgets.QWizardPage):
    NAME_TIP = "Name shown in the model tree"
    BODIES_TIP = ("Internal flow: every solid that forms walls round the fluid. External flow: the solids "
                  "the fluid flows round.")

    def __init__(self, doc):
        super().__init__()
        self.setTitle("Geometry")
        self.setSubTitle("Name the study and tick the bodies that hold the fluid, or that the fluid flows "
                         "around.")
        lay = _page_layout(self)
        g = parts.Group("Study", "The name of the study")
        n = len(studies(doc)) + 1
        self.name = parts.line_edit(f"Study {n}", self.NAME_TIP)
        g.row("Name", self.name, self.NAME_TIP)
        self.list = QtWidgets.QListWidget()
        sel = {s.Object.Name for s in FreeCADGui.Selection.getSelectionEx()}
        for o in candidate_bodies(doc):
            it = QtWidgets.QListWidgetItem(o.Label)
            it.setData(QtCore.Qt.UserRole, o.Name)
            it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable)
            checked = o.Name in sel if sel else getattr(o, "Visibility", True)
            it.setCheckState(QtCore.Qt.Checked if checked else QtCore.Qt.Unchecked)
            self.list.addItem(it)
        lay.addWidget(g)
        b = parts.Group("Bodies", self.BODIES_TIP)
        b.wide(self.list, self.BODIES_TIP)
        lay.addWidget(b)
        lay.addStretch(1)
        self.list.itemChanged.connect(lambda *_: self.completeChanged.emit())

    def chosen(self):
        return [self.list.item(i).data(QtCore.Qt.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == QtCore.Qt.Checked]

    def isComplete(self):
        return bool(self.chosen())


class AnalysisPage(QtWidgets.QWizardPage):
    KIND_TIPS = {"Internal": "Flow through the part, in at one opening and out at another",
                 "External": "Flow round the part, as in a wind tunnel"}
    FLOW_TIPS = {"Turbulent": "Most pipes, ducts, valves and fans",
                 "Laminar": "Slow or very viscous flow (Reynolds number below about 2000)"}
    SPEED_TIP = "Speed of the oncoming flow"
    DIR_TIP = ("Direction the flow travels in. Turn it later in Domain: any direction, a yaw dial and an "
               "angle of attack.")
    HEAT_TIP = "Solve for temperature as well as the flow: heated or cooled walls, fluid flowing in warm or cold"
    CONDUCTION_TIP = ("Conjugate heat transfer: heat flows through the solid parts too (a heat sink, a housing). "
                      "Every body gets this material; change any of them later.")
    GRAVITY_TIP = ("Buoyancy: warm fluid rises (natural convection). Needed when the flow is driven, or strongly "
                   "affected, by heating. The direction is the way gravity pulls.")

    def __init__(self):
        super().__init__()
        self.setTitle("Analysis")
        self.setSubTitle("Where the fluid flows and what kind of flow it is.")
        lay = _page_layout(self)
        kind = parts.Group("Analysis type", "Flow through the part or round it")
        self.kind = parts.Switch(list(self.KIND_TIPS), self.KIND_TIPS)
        kind.wide(self.kind, "Internal: flow through the part. External: flow round it.")
        self.speed = quantity_box(FreeCAD.Units.Quantity("10 m/s"), "m/s", self.SPEED_TIP, minimum=0)
        self.speed_row = kind.row("Speed", self.speed, self.SPEED_TIP)
        self.direction = parts.combo(list(DIRECTIONS), None, self.DIR_TIP)
        self.dir_row = kind.row("Flows towards", self.direction, self.DIR_TIP)
        lay.addWidget(kind)

        flow = parts.Group("Flow", "Turbulent or laminar")
        self.regime = parts.Switch(list(self.FLOW_TIPS), self.FLOW_TIPS)
        flow.wide(self.regime, "Turbulent suits most engineering flows; laminar is for slow, viscous flow")
        lay.addWidget(flow)

        physics = parts.Group("Physics", "What else is solved besides the flow")
        self.heat = physics.check("Heat transfer", self.HEAT_TIP)
        self.material = parts.combo([m for m in SOLID_NAMES if m != "Custom"], None, self.CONDUCTION_TIP)
        self.conduction = physics.check_row("Conduction", self.material, self.CONDUCTION_TIP).check
        self.gdir = parts.combo(list(DIRECTIONS), "-Z", self.GRAVITY_TIP)
        self.gravity = physics.check_row("Gravity", self.gdir, self.GRAVITY_TIP).check
        lay.addWidget(physics)
        lay.addStretch(1)
        self.kind.changed.connect(lambda *_: self._physics())
        self.heat.toggled.connect(self._physics)
        self.gravity.toggled.connect(self._physics)
        self.conduction.toggled.connect(self._physics)
        self._physics()

    @property
    def is_external(self):
        return self.kind.value() == "External"

    @property
    def is_laminar(self):
        return self.regime.value() == "Laminar"

    def _physics(self, *args):
        ext = self.is_external
        self.speed_row.set_visible(ext)
        self.dir_row.set_visible(ext)
        heat = self.heat.isChecked()
        self.gravity.setEnabled(heat)
        self.conduction.setEnabled(heat and not ext)
        if not self.conduction.isEnabled():
            self.conduction.setChecked(False)
        if not heat:
            self.gravity.setChecked(False)
        self.gdir.setEnabled(self.gravity.isChecked())
        self.material.setEnabled(self.conduction.isChecked())


class FluidPage(QtWidgets.QWizardPage):
    MATERIAL_TIP = "Library fluids fill in density and viscosity; choose Custom to type your own"
    RHO_TIP = "Density of the fluid"
    MU_TIP = "Dynamic viscosity. Water at 20 °C is about 1.0 mPa·s, air about 0.018 mPa·s."

    def initializePage(self):
        # external flow is mostly air; internal mostly water (until the user picks)
        wiz = self.wizard()
        if not self._touched and wiz is not None:
            self.material.blockSignals(True)
            self.material.setCurrentText("Air, 20 °C, 1 atm" if wiz.ana.is_external else FLUID_NAMES[0])
            self.material.blockSignals(False)
            self._changed(self.material.currentText())

    def _touch(self, *args):
        self._touched = True

    def __init__(self):
        super().__init__()
        self.setTitle("Fluid")
        self.setSubTitle("Pick a fluid from the library, or enter its properties.")
        lay = _page_layout(self)
        g = parts.Group("Fluid", "What flows")
        self.material = parts.combo(FLUID_NAMES, None, self.MATERIAL_TIP)
        g.row("Fluid", self.material, self.MATERIAL_TIP)
        self.rho = quantity_box(FreeCAD.Units.Quantity("998.2 kg/m^3"), "kg/m^3", self.RHO_TIP, minimum=0)
        self.mu = ViscosityBox(FreeCAD.Units.Quantity("1.002e-3 Pa*s"), self.MU_TIP)
        g.row("Density", self.rho, self.RHO_TIP)
        g.row("Dynamic viscosity", self.mu, self.MU_TIP)
        lay.addWidget(g)
        lay.addStretch(1)
        self.material.currentTextChanged.connect(self._changed)
        self._touched = False
        self.material.activated.connect(self._touch)
        self._changed(self.material.currentText())

    def _changed(self, name):
        custom = name == "Custom"
        self.rho.setEnabled(custom)
        self.mu.setEnabled(custom)
        if not custom:
            r, m = FLUIDS[name]
            set_quantity(self.rho, FreeCAD.Units.Quantity(f"{r} kg/m^3"))
            set_quantity(self.mu, FreeCAD.Units.Quantity(f"{m} Pa*s"))


class SummaryPage(QtWidgets.QWizardPage):
    def __init__(self):
        super().__init__()
        self.setTitle("Ready")
        self.setSubTitle("The study will be created with these settings. You can change any of them later.")
        lay = QtWidgets.QVBoxLayout(self)
        self.text = QtWidgets.QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(QtCore.Qt.RichText)
        lay.addWidget(self.text)
        self.next = QtWidgets.QLabel()
        self.next.setWordWrap(True)
        lay.addWidget(self.next)
        lay.addStretch(1)


class NewStudyWizard(QtWidgets.QWizard):
    def __init__(self, doc):
        super().__init__(FreeCADGui.getMainWindow())
        parts.raised_edge(self)      # stands out on desktops that draw no window shadow
        self.doc = doc
        self.setWindowTitle("New Flow Study")
        self.setWindowIcon(QtGui.QIcon(icon("NewStudy")))
        self.setOption(QtWidgets.QWizard.NoBackButtonOnStartPage, True)
        self.setPixmap(QtWidgets.QWizard.LogoPixmap, QtGui.QIcon(icon("Workbench")).pixmap(48, 48))
        self.geo = GeometryPage(doc)
        self.ana = AnalysisPage()
        self.flu = FluidPage()
        self.sum = SummaryPage()
        for p in (self.geo, self.ana, self.flu, self.sum):
            self.addPage(p)
        self.currentIdChanged.connect(self._page)
        self.resize(560, 460)

    def _page(self, pid):
        if self.page(pid) is self.sum:
            bodies = ", ".join(self.doc.getObject(n).Label for n in self.geo.chosen())
            regime = REGIMES[1] if self.ana.is_laminar else REGIMES[0]
            ext = self.ana.is_external
            heat = self.ana.heat.isChecked()
            grav = self.ana.gravity.isChecked()
            analysis = (f"External, {float(quantity_of(self.ana.speed).getValueAs('m/s')):.4g} m/s towards "
                        f"{self.ana.direction.currentText()}, steady, incompressible" if ext
                        else "Internal, steady, incompressible")
            cond = self.ana.conduction.isChecked()
            if heat:
                analysis += ", with heat transfer" + (
                    f", conduction through the bodies ({self.ana.material.currentText()})" if cond else "") + (
                    f" and gravity towards {self.ana.gdir.currentText()}" if grav else "")
            heat_step = ("<li>Heat the parts that are hot: a <b>Boundary Condition</b> of type Wall on their "
                         "faces, with a temperature, heat flux or heat power.</li>") if heat else ""
            if heat and self.ana.conduction.isChecked():
                heat_step = ("<li>Under <b>Solid Bodies</b>, give each body its material, and a heat power to the "
                             "ones that make heat (a chip, a coil).</li>"
                             "<li>Faces on the outside of the bodies are insulated; a Wall condition there can "
                             "cool them to the surroundings instead.</li>")
            if ext:
                steps = ("<li>Check the <b>Domain</b> around the part: its size, and any symmetry plane or "
                         f"floor.</li>{heat_step}"
                         "<li>Goals for the drag and drag coefficient are added; add any others you need"
                         + (", such as the heat flow from the hot faces" if heat else "") + ".</li>")
            elif heat and grav:
                steps = ("<li>If fluid flows in and out, add a <b>Boundary Condition</b> on the end face of "
                         "each opening it uses (a sealed enclosure needs none). Other openings are closed "
                         "as walls.</li>"
                         f"{heat_step}"
                         "<li>Add <b>Goals</b>: the heat flow from the hot faces, or their temperature.</li>")
            else:
                steps = ("<li>Add a <b>Boundary Condition</b> on the end face of the opening the fluid comes "
                         "in through: an inlet" + (" (with the temperature the fluid arrives at)" if heat else "")
                         + ". Then one on the opening it leaves through: an outlet. A lid caps each; every "
                         "other opening is closed as a wall.</li>"
                         f"{heat_step}"
                         "<li>Add <b>Goals</b> for the numbers you care about, such as the pressure drop"
                         + (" or the outlet temperature" if heat else "") + ".</li>")
            self.sum.next.setText(f"<b>Next steps</b><ol>{steps}<li><b>Run</b>.</li></ol>")
            from ..foam.case_writer import LEVEL_NAMES
            from .. import settings

            _lv = settings.default_mesh_level()
            self.sum.text.setText(
                f"<table><tr><td><b>Name</b></td><td>{self.geo.name.text()}</td></tr>"
                f"<tr><td><b>Bodies</b></td><td>{bodies}</td></tr>"
                f"<tr><td><b>Analysis</b></td><td>{analysis}</td></tr>"
                f"<tr><td><b>Flow</b></td><td>{regime}</td></tr>"
                f"<tr><td><b>Fluid</b></td><td>{self.flu.material.currentText()} "
                f"({float(quantity_of(self.flu.rho).getValueAs('kg/m^3')):.6g} kg/m³, {self.flu.mu.value():.4g} mPa·s)</td></tr>"
                f"<tr><td><b>Mesh</b></td><td>Level {_lv} ({LEVEL_NAMES[_lv]}) with boundary layers</td></tr></table>")

    def create(self):
        doc = self.doc
        doc.openTransaction("New flow study")
        solids = [doc.getObject(n) for n in self.geo.chosen()]
        regime = REGIMES[1] if self.ana.is_laminar else REGIMES[0]
        rho = quantity_of(self.flu.rho).getValueAs("kg/m^3")
        mu = quantity_of(self.flu.mu).getValueAs("Pa*s")
        ext = self.ana.is_external
        study = make_study(doc, solids, self.geo.name.text().strip() or "Study", regime,
                           self.flu.material.currentText(), float(rho), float(mu),
                           analysis="External" if ext else "Internal",
                           speed=float(quantity_of(self.ana.speed).getValueAs("m/s")),
                           direction=self.ana.direction.currentText(),
                           heat_transfer=self.ana.heat.isChecked(),
                           conduction=self.ana.conduction.isChecked(),
                           solid_material=self.ana.material.currentText(),
                           gravity=self.ana.gdir.currentText() if self.ana.gravity.isChecked() else None)
        doc.commitTransaction()
        doc.recompute()
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(study)
        return study


def run_wizard():
    doc = FreeCAD.ActiveDocument
    if doc is None:
        QtWidgets.QMessageBox.information(None, "New Flow Study", "Open or create a document with your part first.")
        return None
    if not candidate_bodies(doc):
        QtWidgets.QMessageBox.information(None, "New Flow Study", "The document has no solid bodies to study.")
        return None
    wiz = NewStudyWizard(doc)
    if wiz.exec() == QtWidgets.QDialog.Accepted:
        return wiz.create()
    return None
