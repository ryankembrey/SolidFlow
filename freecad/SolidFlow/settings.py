# SPDX-License-Identifier: LGPL-2.1-or-later
"""Workbench preferences, stored in FreeCAD's parameter tree."""

from __future__ import annotations

import FreeCAD

from .foam import environment as E

PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/SolidFlow"
OLD_PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/GoWithTheFlow"     # before 0.7
_install_cache: dict = {}
_moved = []


def params():
    grp = FreeCAD.ParamGet(PARAM_PATH)
    if not _moved:
        _moved.append(True)
        _move_old_settings(grp)
    return grp


def _move_old_settings(grp):
    """Settings saved under the workbench's old name (Solid Flow) carry over once."""
    try:
        if grp.GetContents():
            return
        old = FreeCAD.ParamGet(OLD_PARAM_PATH)
        setters = {"String": grp.SetString, "Boolean": grp.SetBool, "Integer": grp.SetInt,
                   "Unsigned Long": grp.SetUnsigned, "Float": grp.SetFloat}
        for kind, name, value in old.GetContents() or []:
            if kind in setters:
                setters[kind](name, value)
    except Exception:  # noqa: BLE001 - nothing to carry over
        pass


def saved_install_setting() -> str:
    return params().GetString("FoamInstall", "")


def save_install(inst: E.FoamInstall) -> None:
    params().SetString("FoamInstall", inst.to_setting())
    _install_cache.clear()
    _install_cache["inst"] = inst


def install(refresh: bool = False) -> E.FoamInstall | None:
    """The OpenFOAM installation to use (loaded once per session)."""
    if not refresh and "inst" in _install_cache:
        return _install_cache["inst"]
    text = saved_install_setting()
    inst = E.load_setting(text) if text else None
    if inst is None or inst.error or not inst.supported or inst.missing_tools():
        found = [i for i in E.discover() if not i.error and i.supported and not i.missing_tools()]
        inst = found[0] if found else None
        if inst:
            params().SetString("FoamInstall", inst.to_setting())
    _install_cache["inst"] = inst
    return inst


def selftest_key(inst: E.FoamInstall) -> str:
    return f"SelfTest:{inst.kind}:{inst.location}:{inst.project_version}"


def selftest_passed(inst: E.FoamInstall) -> bool:
    return params().GetBool(selftest_key(inst), False)


def set_selftest(inst: E.FoamInstall, ok: bool) -> None:
    params().SetBool(selftest_key(inst), ok)


def check_at_start() -> bool:
    return params().GetBool("CheckDependenciesOnStart", True)


# -- user defaults (Edit > Preferences > Solid Flow) -------------------------------------------
def default_mesh_level() -> int:
    return min(5, max(1, params().GetInt("DefaultMeshLevel", 3)))


def default_cores() -> int:
    return max(0, params().GetInt("DefaultCores", 0))


def default_animation_speed() -> float:
    return min(10.0, max(0.1, params().GetFloat("DefaultAnimationSpeed", 1.0)))


def value_hover_on() -> bool:
    return params().GetBool("ValueHover", True)
