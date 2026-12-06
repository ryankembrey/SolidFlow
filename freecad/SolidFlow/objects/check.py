# SPDX-License-Identifier: LGPL-2.1-or-later
"""What a study still needs before it can run, item by item, each with a way to fix it.

The checklist panel (gui/panels/checklist.py) shows these, and a run that can't start
opens it instead of a message box.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..foam import spec as S
from .study import conditions, goals, is_external

OK, WARN, ERROR, INFO = "ok", "warning", "error", "info"


@dataclass
class Check:
    title: str
    state: str                    # OK, WARN, ERROR or INFO
    detail: str = ""
    fix: str = ""                 # what the fix button says ("" for none)
    action: str = ""              # what it does: see gui/panels/checklist.py
    obj: object = None            # the object the action is about


def _inlets(study):
    return [c for c in conditions(study) if c.ConditionType in S.INLET_TYPES]


def _outlets(study):
    return [c for c in conditions(study) if c.ConditionType in (S.OUTLET_PRESSURE, S.OUTLET_OUTFLOW)]


def checks(study, deep=True) -> list:
    """The checklist for *study*. With *deep*, the fluid region is rebuilt and the case
    prepared (as a run would), which can take a few seconds."""
    from .build import StudyError, prepare

    out = []
    fv = study.FluidVolume
    external = is_external(study)
    if not fv.Solids:
        out.append(Check("Geometry", ERROR, "The study has no bodies.", "Pick Bodies", "edit", fv))
    else:
        names = ", ".join(o.Label for o in fv.Solids)
        out.append(Check("Geometry", OK, names, "Change", "edit", fv))

    if not external:
        if deep and fv.Solids:
            fv.recompute()
        if fv.Solids:
            if fv.Sealed:
                out.append(Check("Fluid region", OK, fv.Status, "Leak Check", "edit", fv))
            else:
                out.append(Check("Fluid region", ERROR, fv.Status or "Not checked yet.", "Leak Check", "edit", fv))
        ins, outs = _inlets(study), _outlets(study)
        natural = getattr(study, "HeatTransfer", False) and getattr(study, "Gravity", False)
        if ins:
            out.append(Check("Inlet", OK, ", ".join(c.Label for c in ins), "Add Another", "inlet"))
        else:
            out.append(Check("Inlet", INFO if natural else ERROR,
                             "None: natural convection needs none." if natural else
                             "Where the fluid comes in: pick its face, or a lid over the opening.",
                             "Add Inlet", "inlet"))
        if outs:
            out.append(Check("Outlet", OK, ", ".join(c.Label for c in outs), "Add Another", "outlet"))
        else:
            out.append(Check("Outlet", INFO if natural else (WARN if ins and any(c.ConditionType == S.INLET_PRESSURE
                                                                            for c in ins) else ERROR),
                             "None: natural convection needs none." if natural else
                             "Where the fluid leaves: usually a static pressure of 0.",
                             "Add Outlet", "outlet"))
    else:
        dom = study.Domain
        state = OK if dom is not None and not getattr(dom, "Status", "") else ERROR
        out.append(Check("Domain", state, getattr(dom, "Status", "") or "The flow round the bodies.",
                         "Edit Domain", "edit", dom))

    out.append(Check("Fluid", OK, study.Fluid.Label.replace("Fluid: ", ""), "Change", "edit", study.Fluid))

    gs = goals(study)
    if gs:
        out.append(Check("Goals", OK, ", ".join(g.Label for g in gs), "Add Another", "goal"))
    else:
        out.append(Check("Goals", WARN, "None: the run stops on residuals alone, which is less reliable. "
                                        "A pressure drop or a flow rate is a good first goal.", "Add Goal", "goal"))

    if deep and (external or fv.Sealed) and not any(c.state == ERROR for c in out):
        try:
            prepared = prepare(study)
        except StudyError as exc:
            obj = getattr(exc, "obj", None)
            out.append(Check("Ready to run", ERROR, str(exc), "Fix" if obj is not None else "",
                             "edit" if obj is not None else "", obj))
        except Exception as exc:  # noqa: BLE001 - shown, not raised: the checklist must open
            out.append(Check("Ready to run", ERROR, f"The case could not be prepared: {exc}"))
        else:
            for w in prepared.warnings:
                out.append(Check("Note", WARN, w))
            out.append(Check("Ready to run", OK, f"Mesh level {study.Mesh.Level}. "
                             + ("Run when you're ready." if not prepared.warnings else
                                "Read the notes above, then run."), "Run", "run"))
    return out


def blocking(items) -> bool:
    return any(c.state == ERROR for c in items)
