# SPDX-License-Identifier: LGPL-2.1-or-later
"""Stand-ins for Windows installs of OpenFOAM, on Linux, with the real OpenFOAM behind them:
OpenCFD's Windows build laid out as its installer lays it out (each tool.exe runs the real
tool), Microsoft MPI's mpiexec.exe (runs mpirun), and a wsl.exe that runs what it is given
here. Used by windows_emulated.py and gui_windows_emulated.py."""
import json
import os

BASE = "/tmp/sf_windows"


def script(path, text):
    with open(path, "w") as f:
        f.write("#!/bin/bash\n" + text)
    os.chmod(path, 0o755)


def make_windows_build(real, version):
    """OpenCFD's Windows build, as its installer lays it out; each tool.exe runs the real tool."""
    root = os.path.join(BASE, "Program Files", "ESI-OpenCFD", "OpenFOAM", version)
    project = os.path.join(root, "msys64", "home", "ofuser", "OpenFOAM", f"OpenFOAM-{version}")
    arch = os.path.join(project, "platforms", "win64MingwDPInt32Opt")
    for d in ("bin", "lib/msmpi", "lib/dummy"):
        os.makedirs(os.path.join(arch, d), exist_ok=True)
    os.makedirs(os.path.join(project, "META-INFO"), exist_ok=True)
    with open(os.path.join(project, "META-INFO", "api-info"), "w") as f:
        f.write(f"api={real.api}\n")
    envfile = os.path.join(BASE, "real.env")
    with open(envfile, "w") as f:
        for k, v in real.process_env().items():
            f.write(f"export {k}={json.dumps(v)}\n")
    bindir = os.path.dirname(real.which("simpleFoam"))
    for tool in os.listdir(bindir):
        if os.access(os.path.join(bindir, tool), os.X_OK) and not tool.startswith(("mpi", "orte", "prte")):
            script(os.path.join(arch, "bin", tool + ".exe"), f'. "{envfile}"\nexec "{bindir}/{tool}" "$@"\n')
    mpi = os.path.join(BASE, "Program Files", "Microsoft MPI", "Bin")
    os.makedirs(mpi, exist_ok=True)
    # mpiexec -n N prog args  ->  mpirun -np N prog args
    script(os.path.join(mpi, "mpiexec.exe"),
           f'. "{envfile}"\n[ "$1" = "-n" ] || exit 9\nn=$2; shift 2\nexec mpirun -np "$n" "$@"\n')
    return root, mpi


def make_wsl(real):
    """A wsl.exe that runs what it is given here, and a distribution with the real OpenFOAM."""
    system = os.path.join(BASE, "Windows", "System32")
    os.makedirs(system, exist_ok=True)
    script(os.path.join(system, "wsl.exe"), r'''
if [ "$1" = "--list" ]; then printf 'F\0a\0k\0e\0U\0b\0u\0n\0t\0u\0\r\0\n\0'; exit 0; fi
[ "$1" = "-d" ] || exit 9
shift 2
if [ "$1" = "--cd" ]; then cd "$2" || exit 8; shift 2; fi
[ "$1" = "--exec" ] || exit 7
shift
exec "$@"
''')
    bashrc = os.path.join(BASE, "wsl-openfoam", "etc", "bashrc")
    os.makedirs(os.path.dirname(bashrc), exist_ok=True)
    with open(bashrc, "w") as f:
        for k, v in real.env.items():
            if k not in ("PWD", "OLDPWD", "SHLVL", "_"):
                f.write(f"export {k}={json.dumps(v)}\n")
    return os.path.join(BASE, "Windows"), bashrc
