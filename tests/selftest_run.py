# SPDX-License-Identifier: LGPL-2.1-or-later
"""The accuracy check from a shell: the laminar duct, serial and (with MPI) parallel, on the
OpenFOAM named by SOLIDFLOW_FOAM (or the one set up in the workbench). Exit status 0 when it
passes.

Run with:  SOLIDFLOW_FOAM=... freecadcmd tests/selftest_run.py
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
status = 1
try:
    from freecad.SolidFlow import api
    from freecad.SolidFlow.foam import selftest as T

    inst = api.install()
    print(inst.label, "| MPI:", inst.mpi_launcher(), flush=True)
    res = T.run(inst)
    print("SELFTEST", "PASS" if res.ok else "FAIL", res.message, "| parallel:", res.parallel_ok, flush=True)
    status = 0 if res.ok and res.parallel_ok is not False else 1
except Exception:  # noqa: BLE001 - freecadcmd would otherwise run the file again
    import traceback

    traceback.print_exc()
sys.stdout.flush()
os._exit(status)
