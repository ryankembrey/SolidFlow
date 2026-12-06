# SPDX-License-Identifier: LGPL-2.1-or-later
"""Write OpenFOAM dictionary files from plain Python data.

Mapping of Python values to OpenFOAM syntax:

* ``dict``            -> ``{ key value; ... }``
* ``list``/``tuple``  -> ``( a b c )``
* ``Vector``          -> ``(x y z)`` (any 3-tuple of numbers is also written this way)
* ``bool``            -> ``true`` / ``false``
* ``Raw("...")``      -> written verbatim (for ``uniform (0 0 0)`` and friends)
* ``None`` values     -> the key is skipped
"""

from __future__ import annotations

import math
import os

HEADER = """/*--------------------------------*- C++ -*----------------------------------*\\
|  Written by Solid Flow (FreeCAD workbench). Edits are overwritten   |
|  the next time the study is written.                                       |
\\*---------------------------------------------------------------------------*/
"""


class Raw(str):
    """A string written to the dictionary exactly as given."""


def fmt_number(x: float) -> str:
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        return str(x)
    if math.isnan(x) or math.isinf(x):
        raise ValueError(f"Cannot write non-finite number {x!r} to an OpenFOAM dictionary")
    if x == 0:
        return "0"
    return f"{x:.9g}"


def vec(v) -> Raw:
    return Raw("(" + " ".join(fmt_number(float(c)) for c in v) + ")")


def uniform(value) -> Raw:
    if isinstance(value, (list, tuple)):
        return Raw("uniform " + vec(value))
    return Raw("uniform " + fmt_number(float(value)))


def _is_number_triplet(v) -> bool:
    return (
        isinstance(v, (list, tuple))
        and len(v) == 3
        and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in v)
    )


def _value(v, indent: int) -> str:
    pad = "    " * indent
    if isinstance(v, Raw):
        return str(v)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return fmt_number(v)
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        return "\n" + pad + "{\n" + _body(v, indent + 1) + pad + "}"
    if isinstance(v, (list, tuple)):
        if _is_number_triplet(v):
            return vec(v)
        items = [_value(x, indent + 1) for x in v]
        if all("\n" not in i for i in items) and sum(len(i) + 1 for i in items) < 80:
            return "(" + " ".join(items) + ")"
        inner = "    " * (indent + 1)
        return "\n" + pad + "(\n" + "".join(inner + i.strip() + "\n" for i in items) + pad + ")"
    raise TypeError(f"Unsupported value type {type(v)!r}")


def _body(d: dict, indent: int) -> str:
    pad = "    " * indent
    out = []
    for key, v in d.items():
        if v is None:
            continue
        if isinstance(v, Raw) and v == "":
            out.append(f"{pad}{key};\n")      # bare keyword, e.g. cache { grad(U); }
            continue
        if isinstance(v, dict):
            out.append(f"{pad}{key}{_value(v, indent)}\n")
        else:
            val = _value(v, indent)
            if val.startswith("\n"):
                out.append(f"{pad}{key}{val};\n")
            else:
                out.append(f"{pad}{key} {val};\n")
    return "".join(out)


def foam_file(cls: str, obj: str, body: dict, location: str | None = None) -> str:
    header = {"version": "2.0", "format": "ascii", "class": cls}
    if location:
        header["location"] = f'"{location}"'
    header["object"] = obj
    text = HEADER + "FoamFile" + _value(header, 0) + "\n\n" + _body(body, 0)
    return text + "\n// ************************************************************************* //\n"


def write(path: str, cls: str, obj: str, body: dict, location: str | None = None) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(foam_file(cls, obj, body, location))
