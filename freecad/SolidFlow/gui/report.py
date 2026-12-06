# SPDX-License-Identifier: LGPL-2.1-or-later
"""One-click report of a study: setup, mesh, goals with their convergence, every result
plot as a picture, and any parameter study. Saved as PDF or as a single web page."""

from __future__ import annotations

import base64
import datetime
import html
import os
import tempfile

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from .. import __version__
from ..foam import case_writer as W
from ..foam import monitor as M
from ..objects.base import type_of
from ..objects.results import results_of
from ..objects.study import (conditions, conducts, flow_model_text, goals, has_heat, is_external, lids,
                             solid_bodies)
from ..objects.sweep import Sweep
from ..results.fields import format_value, table_number
from .chart import LineChart

IMAGE_W, IMAGE_H = 1000, 625


def _e(text) -> str:
    return html.escape(str(text))


def _table(heads, rows) -> str:
    out = ['<table cellspacing="0" cellpadding="4" border="1" width="100%">']
    if heads:
        out.append("<tr>" + "".join(f'<th align="left" bgcolor="#eef0f3">{_e(h)}</th>' for h in heads) + "</tr>")
    for row in rows:
        out.append("<tr>" + "".join(f"<td>{_e(c)}</td>" for c in row) + "</tr>")
    out.append("</table>")
    return "".join(out)


def _chart_png(title, unit, xs, ys, band=None) -> bytes:
    ch = LineChart(title, unit)
    ch.resize(900, 260)
    ch.band = band
    ch.set_series(title, xs, ys)
    img = QtGui.QImage(ch.size(), QtGui.QImage.Format_ARGB32)
    img.fill(QtGui.QColor("white"))
    ch.render(img)
    buf = QtCore.QBuffer()
    buf.open(QtCore.QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def _view_png(objects_to_show, all_results) -> bytes | None:
    """Picture of the 3D view showing only *objects_to_show* among the result plots."""
    gdoc = FreeCADGui.ActiveDocument
    if gdoc is None:
        return None
    view = gdoc.ActiveView
    before = {o.Name: o.ViewObject.Visibility for o in all_results if o.ViewObject}
    try:
        for o in all_results:
            if o.ViewObject:
                o.ViewObject.Visibility = o in objects_to_show
        FreeCADGui.updateGui()
        view.fitAll()
        path = os.path.join(tempfile.gettempdir(), "gwtf_report_view.png")
        view.saveImage(path, IMAGE_W, IMAGE_H, "#ffffff")
        with open(path, "rb") as f:
            return f.read()
    except Exception:  # noqa: BLE001 - a report without one picture beats no report
        return None
    finally:
        for o in all_results:
            if o.ViewObject and o.Name in before:
                o.ViewObject.Visibility = before[o.Name]
        FreeCADGui.updateGui()


def build(study, with_images=True) -> tuple[str, dict]:
    """(HTML, {resource name: PNG bytes})."""
    images: dict[str, bytes] = {}
    doc = study.Document
    parts = []
    title = f"{study.Label} — flow simulation report"
    parts.append(f"<h1>{_e(title)}</h1>")
    when = datetime.datetime.now().strftime("%d %B %Y, %H:%M")
    parts.append(f"<p>{_e(os.path.basename(doc.FileName) or doc.Label)} · {_e(when)} · Solid Flow "
                 f"{_e(__version__)}</p>")

    # summary
    ext = is_external(study)
    fl = study.Fluid
    rho, nu = fl.Proxy.rho(fl), fl.Proxy.nu(fl)
    heat = has_heat(study)
    analysis = f"{study.AnalysisType} flow, steady, incompressible"
    if heat:
        analysis += (", heat transfer" + (", conduction through the bodies" if conducts(study) else "")
                     + (f", gravity towards {study.GravityDirection}" if study.Gravity else ""))
    fluid = f"{fl.Material}: {table_number(rho)} kg/m³, {table_number(rho * nu * 1000)} mPa·s"
    if heat:
        fluid += (f", {table_number(fl.Proxy.cp(fl))} J/(kg·K), {table_number(fl.Proxy.conductivity(fl))} W/(m·K)"
                  + (f", expansion {table_number(fl.Proxy.expansion(fl))} 1/K" if study.Gravity else ""))
    rows = [("Analysis", analysis),
            ("Flow model", flow_model_text(study)),
            ("Fluid", fluid),
            ("Mesh", f"Level {study.Mesh.Level}, {study.LastCellCount:,} cells"
                     + (", boundary layers" if study.Mesh.BoundaryLayers else "")),
            ("Run", f"{study.State}, {study.LastIterations} iterations; goals settle within ±"
                    f"{study.GoalTolerance:g} %")]
    if heat:
        rows.insert(3, ("Fluid temperature", f"{study.InitialTemperature:g} °C at the start"
                        + (" and in the free stream" if ext else "")))
    if study.MeshCheck:
        rows.append(("Mesh check", study.MeshCheck))
    parts.append("<h2>Summary</h2>" + _table(None, rows))

    # setup
    parts.append("<h2>Setup</h2>")
    if ext and study.Domain:
        d = study.Domain
        lo, hi = d.Min, d.Max
        faces = ", ".join(f"{f}: {getattr(d, f)}" for f in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"))
        parts.append(_table(["Domain", ""], [
            ("Free stream", f"{float(d.Speed.getValueAs('m/s')):.4g} m/s towards {d.Direction}"),
            ("Size", f"{hi.x - lo.x:.4g} × {hi.y - lo.y:.4g} × {hi.z - lo.z:.4g} mm"),
            ("Faces", faces),
            ("Reference area", f"{float(d.Proxy.reference_area_m2(d)) * 1e6:.5g} mm²")]))
    else:
        parts.append(_table(["Opening (lid)", ""], [(lid.Label, "") for lid in lids(study)]))
    if conducts(study):
        rows = []
        for sb in solid_bodies(study):
            rho, cp, k, power = sb.Proxy.si(sb)
            rows.append((sb.Body.Label if sb.Body else sb.Label, sb.Material, f"{table_number(k)} W/(m·K)",
                         f"{table_number(power)} W" if power else "—"))
        if rows:
            parts.append("<p></p>" + _table(["Body", "Material", "Conductivity", "Heat power"], rows))
    cond = [(c.Label, c.ConditionType) for c in conditions(study)]
    if cond:
        parts.append("<p></p>" + _table(["Boundary condition", "Type"], cond))

    # goals
    parts.append("<h2>Goals</h2>")
    grows = []
    for g in goals(study):
        has = getattr(g, "HasValue", False) or bool(g.Unit)
        val = (format_value(g.Value, g.Unit) if g.Unit else f"{g.Value:.4g}") if has else "—"
        grows.append((g.Label, g.GoalType + (f" ({g.Quantity})" if g.GoalType != "Pressure Drop" else ""), val,
                      f"± {g.Fluctuation:.2g} %" if has else "—", "Yes" if g.Converged else "No"))
    parts.append(_table(["Goal", "Type", "Value", "Fluctuation", "Settled"], grows))

    case = study.CaseFolder
    if case and os.path.isfile(os.path.join(case, "gwtf.json")):
        info = W.CaseInfo.load(case)
        for k, (g, r) in enumerate(zip(goals(study), info.goals)):
            its, vals = M.goal_series(case, r)
            if vals:
                name = f"goal{k}.png"
                band = M.settled_band(vals, study.GoalTolerance / 100, ref=r.get("ref", 0.0))
                images[name] = _chart_png(g.Label, r["unit"], its, vals, band)
                parts.append(f'<p align="center"><img src="{name}" width="600"></p>')

    # results
    plots = [o for o in results_of(study) if hasattr(o.Proxy, "refresh") and (getattr(o, "DataFile", "")
                                                                                or getattr(o, "Data", ""))]
    if plots:
        parts.append("<h2>Results</h2>")
        kinds = {"GWTF_CutPlot": "Cut plot", "GWTF_SurfacePlot": "Surface plot", "GWTF_Isosurface": "Isosurface",
                 "GWTF_Trajectories": "Flow trajectories", "GWTF_Probes": "Point probes", "GWTF_XYPlot": "XY plot"}
        for k, o in enumerate(plots):
            what = getattr(o, "Quantity", "")
            caption = f"Figure {k + 1}. {_e(o.Label)}: {_e(kinds.get(type_of(o), ''))}"
            caption += f", coloured by {_e(what.lower())}" if what and type_of(o) != "GWTF_Probes" else ""
            png = _view_png([o], results_of(study)) if with_images and FreeCAD.GuiUp else None
            if png:
                name = f"result{k}.png"
                images[name] = png
                parts.append(f'<p align="center"><img src="{name}" width="600"><br><i>{caption}</i></p>')
            else:
                parts.append(f"<p><i>{caption}</i></p>")
            if type_of(o) == "GWTF_Probes":
                from ..objects.results import Probes

                prow = [(n, f"{x:.4g}, {y:.4g}, {z:.4g}",
                         "outside the fluid" if v is None else ", ".join(
                             f"{q}: {table_number(v[q])}" for q in ("Pressure", "Velocity")))
                        for n, x, y, z, v in Probes.table(o)]
                parts.append(_table(["Probe", "Position (mm)", "Values (Pa, m/s)"], prow))

    # parameter studies
    for sw in [o for o in results_of(study) if type_of(o) == "GWTF_Sweep" and o.Data]:
        pts = Sweep.points(sw)
        labels = list(dict.fromkeys(g for pt in pts for g in pt["goals"]))
        parts.append(f"<h2>{_e(sw.Label)}</h2><p>Varying {_e(sw.ParameterLabel)}"
                     f"{' [' + _e(sw.ParameterUnit) + ']' if sw.ParameterUnit else ''}.</p>")
        parts.append(_table([sw.ParameterLabel or "Value"] + labels,
                            [[table_number(pt["value"])] + [table_number(pt["goals"][g]) if g in pt["goals"] else "—"
                                                             for g in labels] for pt in pts]))

    style = ("body{font-family:sans-serif;font-size:10pt;} h1{font-size:18pt;} h2{font-size:13pt;margin-top:18px;}"
             "h3{font-size:11pt;} th,td{font-size:9pt;}")
    return f"<html><head><meta charset='utf-8'><style>{style}</style></head><body>{''.join(parts)}</body></html>", \
        images


def save_pdf(path, html_text, images):
    doc = QtGui.QTextDocument()
    for name, data in images.items():
        img = QtGui.QImage.fromData(QtCore.QByteArray(data), "PNG")
        doc.addResource(QtGui.QTextDocument.ImageResource, QtCore.QUrl(name), img)
    doc.setHtml(html_text)
    writer = QtGui.QPdfWriter(path)
    writer.setPageSize(QtGui.QPageSize(QtGui.QPageSize.A4))
    writer.setPageMargins(QtCore.QMarginsF(15, 15, 15, 15), QtGui.QPageLayout.Millimeter)
    writer.setResolution(150)
    writer.setTitle("Flow simulation report")
    doc.print_(writer)


def save_html(path, html_text, images):
    for name, data in images.items():
        html_text = html_text.replace(f'src="{name}"', f'src="data:image/png;base64,{base64.b64encode(data).decode()}"')
    with open(path, "w", encoding="utf-8") as f:
        f.write(html_text)


def export_report(study, path=None):
    doc = study.Document
    if path is None:
        base = os.path.splitext(doc.FileName)[0] if doc.FileName else os.path.join(os.path.expanduser("~"), doc.Name)
        path, _ = QtWidgets.QFileDialog.getSaveFileName(None, "Save report", f"{base} - {study.Label}.pdf",
                                                        "PDF document (*.pdf);;Web page (*.html)")
        if not path:
            return None
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        text, images = build(study)
        if path.lower().endswith((".html", ".htm")):
            save_html(path, text, images)
        else:
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
            save_pdf(path, text, images)
    finally:
        QtWidgets.QApplication.restoreOverrideCursor()
    return path
