# SPDX-License-Identifier: LGPL-2.1-or-later
"""Clone a study: every setting, lid, condition, goal, refinement and result plot, with
references remapped to the clone's own lids. Results data is not copied; the clone gets
its own case folder when it runs."""

from __future__ import annotations

from . import study as ST
from .base import type_of

# properties that belong to one run, or are wiring, never copied
SKIP = {"Label", "Label2", "Proxy", "ExpressionEngine", "Visibility", "Shape", "Placement", "CaseFolder",
        "State", "LastCellCount", "LastIterations", "MeshCheck", "Value", "Unit", "Converged", "Fluctuation",
        "HasValue", "DataFile", "Data", "Status", "Sealed", "FrontalArea", "Bodies", "Solids", "Lids",
        "Items", "Refinements", "FluidVolume", "Domain", "Fluid", "Mesh", "Conditions", "Goals", "Results",
        "Min", "Max"}


def _remap(refs, mapping):
    return [(mapping.get(o.Name, o), subs) for o, subs in refs]


def copy_properties(src, dst, mapping=None, skip=()):
    """Copy plain (non-link) properties src -> dst; LinkSubLists are remapped through *mapping*."""
    mapping = mapping or {}
    for prop in src.PropertiesList:
        if prop in SKIP or prop in skip or prop not in dst.PropertiesList:
            continue
        ptype = src.getTypeIdOfProperty(prop)
        try:
            if ptype.startswith("App::PropertyLinkSubList"):
                setattr(dst, prop, _remap(getattr(src, prop), mapping))
            elif ptype.startswith("App::PropertyLinkList"):
                setattr(dst, prop, [mapping.get(o.Name, o) for o in getattr(src, prop)])
            elif "Link" in ptype:
                continue
            elif ptype == "App::PropertyEnumeration":
                setattr(dst, prop, getattr(src, prop))
            else:
                setattr(dst, prop, getattr(src, prop))
        except Exception:  # noqa: BLE001 - a property that cannot be set is left at its default
            pass


def clone_study(study, name=None):
    from . import results as RS

    doc = study.Document
    fv = study.FluidVolume
    dom = study.Domain
    new = ST.make_study(doc, list(fv.Solids), name or f"{study.Label} (copy)", study.FlowRegime,
                        study.Fluid.Material, analysis=study.AnalysisType,
                        direction=dom.Direction if dom else "+X", default_goals=False)
    copy_properties(study, new)
    copy_properties(study.Fluid, new.Fluid)
    copy_properties(study.Mesh, new.Mesh)
    if dom is not None and new.Domain is not None:
        copy_properties(dom, new.Domain)
        if not dom.AutoSize:
            new.Domain.Min, new.Domain.Max = dom.Min, dom.Max
    if ST.conducts(study):
        by_body = {o.Body.Name: o for o in ST.solid_bodies(study) if o.Body is not None}
        for nsb in ST.ensure_solids(new):
            src = by_body.get(nsb.Body.Name)
            if src is not None:
                copy_properties(src, nsb)
                nsb.Proxy.relabel(nsb)
    mapping = {}
    for lid in ST.lids(study):
        nl = ST.make_lid(new, list(lid.References), lid.Label)
        mapping[lid.Name] = nl
    for bc in ST.conditions(study):
        nb = ST.make_condition(new, bc.ConditionType, _remap(bc.References, mapping), bc.Label)
        copy_properties(bc, nb, mapping)
    for g in ST.goals(study):
        ng = ST.make_goal(new, g.GoalType, g.Label)
        copy_properties(g, ng, mapping)
        if hasattr(g, "Bodies"):
            ng.Bodies = list(g.Bodies)          # the bodies are shared, not copied
    for r in study.Mesh.Refinements:
        nr = ST.make_refinement(new, _remap(r.References, mapping))
        nr.Label = r.Label
        copy_properties(r, nr, mapping)
    makers = {"GWTF_CutPlot": lambda o: RS.make_cut_plot(new, o.Origin, o.Normal),
              "GWTF_SurfacePlot": lambda o: RS.make_surface_plot(new),
              "GWTF_Isosurface": lambda o: RS.make_isosurface(new, o.IsoQuantity, o.IsoValue),
              "GWTF_Trajectories": lambda o: RS.make_trajectories(new, [mapping.get(x.Name, x) for x in o.Seeds]),
              "GWTF_Probes": lambda o: RS.make_probes(new, list(o.Points)),
              "GWTF_XYPlot": lambda o: RS.make_xy_plot(new, o.Start, o.End)}
    for o in RS.results_of(study):
        make = makers.get(type_of(o))
        if make is None:
            continue
        no = make(o)
        no.Label = o.Label
        copy_properties(o, no, mapping, skip={"Seeds"})
    doc.recompute()
    return new
