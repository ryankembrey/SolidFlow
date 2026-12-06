# SPDX-License-Identifier: LGPL-2.1-or-later
"""Find OpenFOAM installations, build the environment they need, and run their tools.

Solid Flow supports the OpenCFD release of OpenFOAM (openfoam.com, versions named
``v2412``, ``v2512`` ...). The OpenFOAM Foundation release (openfoam.org, versions
``11``, ``12`` ...) uses different solvers and dictionaries, so it is detected but
reported as unsupported.

Five kinds of installation are understood:

* ``bashrc``  - a classic install with ``etc/bashrc`` (system packages, source builds,
                the Fedora COPR and Debian packages)
* ``conda``   - a conda/mamba environment with the conda-forge ``openfoam`` package (what
                the built-in installer makes on Linux)
* ``current`` - FreeCAD was started from a shell where OpenFOAM was already sourced
* ``mingw``   - Windows: OpenCFD's native build (``OpenFOAM-v2512-windows-mingw.exe``),
                Windows programs in ``msys64/home/ofuser/OpenFOAM/OpenFOAM-v2512``,
                run in parallel with Microsoft MPI (what the built-in installer makes on
                Windows)
* ``wsl``     - Windows: OpenFOAM installed in a WSL (Windows Subsystem for Linux)
                distribution; each tool runs there through ``wsl.exe``

Everything that starts an OpenFOAM tool goes through :meth:`FoamInstall.command` (the
program and arguments for this kind of install), :meth:`FoamInstall.process_env` and
:func:`popen_options`, so the rest of the workbench never asks which kind it has.
"""

from __future__ import annotations

import functools
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field

MIN_API = 2306          # oldest OpenCFD release we accept
TESTED_APIS = (2412, 2506, 2512)
WINDOWS = os.name == "nt"

REQUIRED_TOOLS = (
    "blockMesh",
    "snappyHexMesh",
    "checkMesh",
    "potentialFoam",
    "simpleFoam",
    "buoyantSimpleFoam",
    "postProcess",
    "decomposePar",
    "reconstructPar",
)
OPTIONAL_TOOLS = ("mpirun",)

# Inside WSL: read the OpenFOAM environment ($1), note our PID for Cancel, then become the tool.
WSL_LAUNCH = ('. "$1" >/dev/null 2>&1; shift; '
              'export OMPI_ALLOW_RUN_AS_ROOT=1 OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1 '
              'OMPI_MCA_rmaps_base_oversubscribe=1; '
              'echo $$ > .solidflow_pid 2>/dev/null; exec "$@"')


def user_data_dir() -> str:
    """Folder for files the workbench manages for the user (managed OpenFOAM, caches)."""
    try:
        import FreeCAD  # noqa: F401

        base = FreeCAD.getUserAppDataDir()
    except Exception:  # running outside FreeCAD (tests)
        if WINDOWS:
            base = os.environ.get("APPDATA") or os.path.expanduser("~")
        else:
            base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    path = os.path.join(base, "SolidFlow")
    old = os.path.join(base, "GoWithTheFlow")     # the workbench's name before 0.7
    if not os.path.isdir(path) and os.path.isdir(old):
        return old      # keep using it: a conda environment can't be moved
    os.makedirs(path, exist_ok=True)
    return path


def managed_prefix() -> str:
    """Where the built-in installer puts OpenFOAM: a conda environment on Linux, OpenCFD's
    Windows build on Windows."""
    return os.path.join(user_data_dir(), "openfoam-windows" if WINDOWS else "openfoam-env")


# --------------------------------------------------------------------------------------
# Folders OpenFOAM can work in
# --------------------------------------------------------------------------------------
# OpenFOAM drops spaces and quotes from file names (fileName::stripInvalid), so a case in
# "C:/Users/Ryan Smith/Documents" (or "~/My Projects") is looked for in a folder that does
# not exist. The Windows build also reads paths in the system code page, so letters
# outside ASCII are not safe there either.

def foam_safe(path: str) -> bool:
    """Whether OpenFOAM can use *path* as it is."""
    if any(c.isspace() or c in "\"'" for c in path):
        return False
    return path.isascii() or not WINDOWS


def _short_path(path: str) -> str:
    """Windows: the 8.3 short form of an existing folder (C:/Users/RYANSM~1/...), which has
    no spaces when the volume keeps short names; else the path as it is."""
    if not WINDOWS:
        return path
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf))
        return buf.value if 0 < n < len(buf) else path
    except Exception:  # noqa: BLE001
        return path


def safe_root() -> str:
    """A folder OpenFOAM can work in, for cases whose own place it cannot use."""
    candidates = [os.path.join(user_data_dir(), "cases")]
    if WINDOWS:
        drive = os.environ.get("SystemDrive", "C:") + os.sep
        candidates.append(os.path.join(drive, "SolidFlow", "cases"))
    else:
        candidates.append(os.path.join("/tmp", f"solidflow-{os.getuid()}"))
    for c in candidates:
        try:
            os.makedirs(c, exist_ok=True)
        except OSError:
            continue
        for form in (c, _short_path(c)):
            if foam_safe(form) and os.access(form, os.W_OK):
                return form
    raise RuntimeError("There is no folder OpenFOAM can work in: every place tried has a space or a "
                       "special character in its path. Save the document in a folder without spaces.")


def safe_dir(wanted: str) -> str:
    """*wanted* if OpenFOAM can use it; else its short form (Windows), else a folder of the
    same name under :func:`safe_root`, the same one every time for the same *wanted*."""
    if foam_safe(wanted):
        return wanted
    try:
        os.makedirs(wanted, exist_ok=True)
        short = _short_path(wanted)
        if foam_safe(short):
            return short
    except OSError:
        pass
    tag = hashlib.sha1(os.path.normcase(os.path.abspath(wanted)).encode("utf-8")).hexdigest()[:8]
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.basename(os.path.dirname(wanted)) or "case").strip("_")
    leaf = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.basename(wanted)).strip("_") or "case"
    return os.path.join(safe_root(), f"{stem or 'case'}_{tag}", leaf)


def work_dir(prefix: str) -> str:
    """A new scratch folder OpenFOAM can work in (self-test, sweeps of unsaved documents)."""
    import tempfile

    base = tempfile.gettempdir()
    if not foam_safe(base):
        base = _short_path(base)
    if not foam_safe(base):
        base = os.path.join(safe_root(), "tmp")
        os.makedirs(base, exist_ok=True)
    return tempfile.mkdtemp(prefix=prefix, dir=base)


# --------------------------------------------------------------------------------------
# Starting programs
# --------------------------------------------------------------------------------------

def popen_options() -> dict:
    """Keyword arguments for subprocess: on Windows, no console window flashing up for each
    tool (FreeCAD has no console of its own)."""
    if WINDOWS:
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def kill_tree(pid: int) -> None:
    """End a process and everything it started (mpiexec and its solvers, on Windows)."""
    if not pid:
        return
    if WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, **popen_options())
        return
    import signal

    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def _which_in(tool: str, path: str, sep: str, exts=("",)) -> str | None:
    for d in path.split(sep):
        d = d.strip().strip('"')
        if not d:
            continue
        for ext in exts:
            cand = os.path.join(d, tool + ext)
            if os.path.isfile(cand):
                return cand
    return None


def wsl_exe() -> str:
    system = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "wsl.exe")
    return system if os.path.isfile(system) else (shutil.which("wsl") or "wsl.exe")


def _decode(raw: bytes) -> str:
    """wsl.exe's own messages are UTF-16; what runs inside it prints UTF-8."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or (len(raw) > 1 and raw[1:2] == b"\x00"):
        return raw.decode("utf-16-le", errors="replace").lstrip("\ufeff")
    return raw.decode("utf-8", errors="replace")


@dataclass
class FoamInstall:
    kind: str                       # "bashrc", "conda", "current", "mingw" or "wsl"
    location: str                   # bashrc file, conda prefix, Windows build folder, "distro:bashrc", ""
    env: dict = field(default_factory=dict, repr=False)     # OpenFOAM's environment (inside WSL for wsl)
    error: str = ""
    tools: dict = field(default_factory=dict, repr=False)   # wsl: tool -> path inside the distribution

    # -- facts read from the environment -------------------------------------------------
    @property
    def project_version(self) -> str:
        return self.env.get("WM_PROJECT_VERSION", "")

    @property
    def api(self) -> int:
        try:
            return int(self.env.get("FOAM_API", "0"))
        except ValueError:
            return 0

    @property
    def flavour(self) -> str:
        v = self.project_version
        if v.startswith("v") or self.api >= 1000:
            return "openfoam.com"
        if v:
            return "openfoam.org"
        return "unknown"

    @property
    def distro(self) -> str:
        return self.location.split(":", 1)[0] if self.kind == "wsl" else ""

    @property
    def bashrc(self) -> str:
        if self.kind == "wsl":
            return self.location.split(":", 1)[1] if ":" in self.location else ""
        return self.location if self.kind == "bashrc" else ""

    @property
    def label(self) -> str:
        ver = self.project_version or "unknown version"
        if self.kind == "wsl":
            where = f"WSL {self.distro}"
        elif self.kind == "mingw":
            where = f"Windows build, {self.location}"
        else:
            where = {"bashrc": self.location, "conda": self.location, "current": "current shell"}[self.kind]
        if self.location and self.location == managed_prefix():
            where = "installed by Solid Flow"
        return f"OpenFOAM {ver} ({where})"

    @property
    def supported(self) -> bool:
        return self.flavour == "openfoam.com" and self.api >= MIN_API

    @property
    def tested(self) -> bool:
        return self.api in TESTED_APIS

    def which(self, tool: str) -> str | None:
        """Where *tool* is (a path inside WSL for a WSL install), or None."""
        if self.kind == "wsl":
            return self.tools.get(tool)
        path = self.env.get("PATH", "")
        if self.kind == "mingw":
            return _which_in(tool, path, ";", (".exe", ".bat", ""))
        return shutil.which(tool, path=path)

    def missing_tools(self) -> list[str]:
        return [t for t in REQUIRED_TOOLS if not self.which(t)]

    def mpi_launcher(self) -> str | None:
        return self.which("mpiexec" if self.kind == "mingw" else "mpirun")

    def has_mpi(self) -> bool:
        return self.mpi_launcher() is not None

    def to_setting(self) -> str:
        return json.dumps({"kind": self.kind, "location": self.location})

    # -- running tools ---------------------------------------------------------------------
    def command(self, argv: list[str], cwd: str) -> list[str]:
        """The program and arguments that run OpenFOAM tool *argv* in folder *cwd* with this
        installation. Parallel runs are written ``["mpirun", "-np", N, solver, ...]`` and
        become Microsoft MPI's ``mpiexec -n N`` for the Windows build."""
        argv = [str(a) for a in argv]
        if argv and argv[0] == "mpirun":
            n, rest = argv[2], argv[3:]
            if self.kind == "mingw":
                return [self.mpi_launcher() or "mpiexec", "-n", n, self.which(rest[0]) or rest[0], *rest[1:]]
            argv = ["mpirun", "-np", n, *rest]
        if self.kind == "wsl":
            return [wsl_exe(), "-d", self.distro, "--cd", cwd, "--exec", "bash", "-c", WSL_LAUNCH,
                    "bash", self.bashrc, *argv]
        return [self.which(argv[0]) or argv[0], *argv[1:]]

    def process_env(self, cwd: str = "") -> dict:
        """The environment to start a tool with (for WSL: Windows' own; WSL_LAUNCH reads
        OpenFOAM's inside)."""
        if self.kind == "wsl":
            env = dict(os.environ)
        else:
            # Under a C/POSIX locale Python can only pass ASCII-encodable variables to a
            # child process; drop any that would not survive rather than failing the run.
            env = {}
            for k, v in self.env.items():
                try:
                    os.fsencode(k), os.fsencode(v)
                except UnicodeEncodeError:
                    continue
                env[k] = v
            if self.kind != "mingw":
                env.setdefault("OMPI_ALLOW_RUN_AS_ROOT", "1")
                env.setdefault("OMPI_ALLOW_RUN_AS_ROOT_CONFIRM", "1")
                env.setdefault("OMPI_MCA_rmaps_base_oversubscribe", "1")
        if cwd and not WINDOWS:
            env["PWD"] = cwd
        return env

    def stop(self, pid: int, cwd: str) -> None:
        """Cancel the tool started as process *pid* in *cwd*, with whatever it started."""
        if self.kind == "wsl":
            # wsl.exe going does not end what runs inside: end it there, by the PID it noted
            subprocess.run([wsl_exe(), "-d", self.distro, "--cd", cwd, "--exec", "bash", "-c",
                            "p=$(cat .solidflow_pid 2>/dev/null) && kill -TERM $p; sleep 1; "
                            "[ -n \"$p\" ] && kill -KILL $p 2>/dev/null; true"],
                           capture_output=True, timeout=30, **popen_options())
        kill_tree(pid)


# --------------------------------------------------------------------------------------
# Environment capture
# --------------------------------------------------------------------------------------

def _parse_env0(out: bytes, marker: str) -> dict:
    idx = out.find(marker.encode() + b"\0")
    if idx < 0:
        return {}
    env = {}
    for item in out[idx + len(marker) + 1:].split(b"\0"):
        if b"=" in item:
            k, _, v = item.partition(b"=")
            env[k.decode(errors="replace")] = v.decode(errors="replace")
    return env


def _capture(script: str, timeout: float = 60.0) -> dict:
    """Run *script* in bash and return the resulting environment."""
    bash = shutil.which("bash") or "/bin/bash"
    marker = "__GWTF_ENV__"
    full = f"{script}\nprintf '%s\\0' {marker}\nenv -0\n"
    base_env = {k: v for k, v in os.environ.items() if not k.startswith(("WM_", "FOAM_"))}
    # FreeCAD bundles (AppImage, conda) put their own Python first: keep it out of OpenFOAM's way.
    for k in ("PYTHONHOME", "PYTHONPATH", "LD_LIBRARY_PATH", "QT_PLUGIN_PATH"):
        base_env.pop(k, None)
    proc = subprocess.run(
        [bash, "--noprofile", "--norc", "-c", full],
        capture_output=True, env=base_env, timeout=timeout,
    )
    env = _parse_env0(proc.stdout, marker)
    if not env:
        raise RuntimeError(proc.stderr.decode(errors="replace").strip() or "could not read environment")
    return env


def _bashrc_script(bashrc: str) -> str:
    # OpenFOAM's bashrc returns non-zero for harmless reasons; never abort on it.
    return f'set +e\n. "{bashrc}" > /dev/null 2>&1 || true'


def _conda_script(prefix: str) -> str:
    return (
        "set +e\n"
        f'export CONDA_PREFIX="{prefix}"\n'
        f'export PATH="{prefix}/bin:$PATH"\n'
        f'for f in "{prefix}"/etc/conda/activate.d/*.sh; do [ -r "$f" ] && . "$f" > /dev/null 2>&1; done\n'
        # conda-forge ships the MPI build of libPstream next to a dummy one; make sure
        # parallel runs find the real one first.
        f'for d in "{prefix}"/lib/*mpi*/ "{prefix}"/lib/*mpich*/; do\n'
        '  [ -e "$d/libPstream.so" ] && export LD_LIBRARY_PATH="${d%/}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\n'
        "done\n"
        "true"
    )


# -- the Windows build -----------------------------------------------------------------

def mingw_project(root: str) -> str | None:
    """The OpenFOAM-vNNNN folder of a Windows build installed in *root*."""
    found = sorted(glob.glob(os.path.join(root, "msys64", "home", "ofuser", "OpenFOAM", "OpenFOAM-v*")),
                   key=lambda p: _api_of_name(p), reverse=True)
    return next((p for p in found if glob.glob(os.path.join(p, "platforms", "*Mingw*"))), None)


def _api_of_name(path: str) -> int:
    m = re.search(r"v(\d{4})", os.path.basename(path.rstrip("/\\")))
    return int(m.group(1)) if m else 0


def _msmpi_bin() -> str | None:
    """Microsoft MPI's folder (with mpiexec.exe), if it is installed."""
    cands = [os.environ.get("MSMPI_BIN", "")]
    for pf in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramW6432", "")):
        if pf:
            cands.append(os.path.join(pf, "Microsoft MPI", "Bin"))
    return next((c for c in cands if c and os.path.isfile(os.path.join(c, "mpiexec.exe"))), None)


def _mingw_bat_env(root: str, version: str) -> dict:
    """Variables OpenCFD's setEnvVariables-vNNNN.bat sets, when it can be run (Windows)."""
    bat = os.path.join(root, f"setEnvVariables-{version}.bat")
    if not (WINDOWS and os.path.isfile(bat)):
        return {}
    try:
        proc = subprocess.run(f'cmd.exe /d /s /c ""{bat}" >nul 2>&1 & set"', capture_output=True,
                              timeout=60, **popen_options())
        env = {}
        for line in proc.stdout.decode("mbcs" if WINDOWS else "utf-8", errors="replace").splitlines():
            k, sep, v = line.partition("=")
            if sep and k:
                env[k] = v
        return env
    except Exception:  # noqa: BLE001 - the folders below are enough on their own
        return {}


def _mingw_env(root: str) -> dict:
    """The environment for the Windows build in *root*: the variables OpenFOAM reads, and a
    PATH with its programs and libraries first. The MPI build of the communication library
    goes first only when Microsoft MPI is installed: without msmpi.dll it would not load,
    and every tool would fail to start, parallel or not."""
    project = mingw_project(root)
    if project is None:
        raise RuntimeError(f"No OpenFOAM Windows build in {root} (looked for msys64/home/ofuser/OpenFOAM).")
    platforms = sorted(glob.glob(os.path.join(project, "platforms", "*Mingw*Opt")),
                       key=lambda p: ("DPInt32" not in p, p))
    if not platforms:
        raise RuntimeError(f"{project} has no Windows programs (platforms/*Mingw*Opt).")
    arch = platforms[0]
    version = os.path.basename(project).replace("OpenFOAM-", "")
    api = _api_of_name(project)
    try:
        with open(os.path.join(project, "META-INFO", "api-info"), encoding="utf-8") as f:
            info = f.read()
        api = int(re.search(r"api\s*=\s*(\d+)", info).group(1))
    except (OSError, AttributeError, ValueError):
        pass
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("WM_", "FOAM_"))}
    env.update(_mingw_bat_env(root, version))
    appbin, libbin = os.path.join(arch, "bin"), os.path.join(arch, "lib")
    msmpi = _msmpi_bin()
    pstream = [os.path.join(libbin, d) for d in (("msmpi", "sys-msmpi", "mpi") if msmpi else ("dummy",))]
    third = glob.glob(os.path.join(root, "msys64", "home", "ofuser", "OpenFOAM", "ThirdParty-*", "platforms",
                                   "*Mingw*", "lib"))
    first = [appbin, *pstream, libbin, *third] + ([msmpi] if msmpi else [])
    first = [d for d in first if os.path.isdir(d)]
    rest = [d for d in env.get("PATH", env.get("Path", "")).split(";") if d and d not in first]
    env.pop("Path", None)
    env["PATH"] = ";".join(first + rest)
    env.update({
        "WM_PROJECT": "OpenFOAM",
        "WM_PROJECT_VERSION": version,
        "WM_PROJECT_DIR": project,
        "WM_OPTIONS": os.path.basename(arch),
        "FOAM_API": str(api),
        "FOAM_ETC": os.path.join(project, "etc"),
        "FOAM_APPBIN": appbin,
        "FOAM_LIBBIN": libbin,
    })
    env.setdefault("WM_PROJECT_USER_DIR", os.path.join(user_data_dir(), "openfoam-user"))
    return env


# -- WSL ---------------------------------------------------------------------------------

def _wsl(args: list[str], timeout: float = 120.0) -> subprocess.CompletedProcess:
    return subprocess.run([wsl_exe(), *args], capture_output=True, timeout=timeout, **popen_options())


def wsl_distros() -> list[str]:
    """The WSL distributions installed (none off Windows)."""
    if not WINDOWS:
        return []
    try:
        out = _decode(_wsl(["--list", "--quiet"], timeout=30).stdout)
    except Exception:  # noqa: BLE001 - no WSL
        return []
    names = [n.strip().strip("\x00") for n in out.splitlines()]
    return [n for n in names if n and not n.lower().startswith(("docker-desktop", "podman-machine"))]


WSL_FIND = ("ls -d /usr/lib/openfoam/openfoam*/etc/bashrc /opt/OpenFOAM/OpenFOAM-v*/etc/bashrc "
            "/opt/OpenFOAM-v*/etc/bashrc /opt/openfoam*/etc/bashrc /usr/local/OpenFOAM/OpenFOAM-v*/etc/bashrc "
            "$HOME/OpenFOAM/OpenFOAM-v*/etc/bashrc $HOME/openfoam/OpenFOAM-v*/etc/bashrc 2>/dev/null")


def wsl_bashrcs(distro: str) -> list[str]:
    try:
        out = _decode(_wsl(["-d", distro, "--exec", "bash", "-c", WSL_FIND]).stdout)
    except Exception:  # noqa: BLE001
        return []
    return sorted({line.strip() for line in out.splitlines() if line.strip().endswith("/etc/bashrc")}, reverse=True)


def _wsl_load(inst: "FoamInstall") -> None:
    marker = "__GWTF_ENV__"
    tools = " ".join(REQUIRED_TOOLS + OPTIONAL_TOOLS)
    script = (f"{_bashrc_script(inst.bashrc)}\n"
              f"for t in {tools}; do p=$(command -v $t) && printf 'TOOL %s %s\\n' $t \"$p\"; done\n"
              f"printf '%s\\0' {marker}\nenv -0\n")
    proc = _wsl(["-d", inst.distro, "--exec", "bash", "-c", script])
    head = proc.stdout.split(marker.encode())[0].decode("utf-8", errors="replace")
    inst.tools = {parts[1]: parts[2] for parts in (ln.split(" ", 2) for ln in head.splitlines())
                  if len(parts) == 3 and parts[0] == "TOOL"}
    inst.env = _parse_env0(proc.stdout, marker)
    if not inst.env:
        raise RuntimeError(_decode(proc.stderr).strip() or f"could not read OpenFOAM's environment in {inst.distro}")


def load(kind: str, location: str) -> FoamInstall:
    inst = FoamInstall(kind, location)
    try:
        if kind == "bashrc":
            inst.env = _capture(_bashrc_script(location))
        elif kind == "conda":
            inst.env = _capture(_conda_script(location))
        elif kind == "current":
            inst.env = dict(os.environ)
        elif kind == "mingw":
            inst.env = _mingw_env(location)
        elif kind == "wsl":
            _wsl_load(inst)
        else:
            raise ValueError(kind)
        if not inst.env.get("WM_PROJECT_DIR"):
            inst.error = "This does not look like an OpenFOAM installation (WM_PROJECT_DIR is not set)."
    except Exception as exc:  # noqa: BLE001 - shown to the user
        inst.error = str(exc)
    return inst


def load_setting(text: str) -> FoamInstall | None:
    try:
        d = json.loads(text)
        return load(d["kind"], d["location"])
    except Exception:
        return None


def kind_of_path(path: str) -> tuple[str, str] | None:
    """Work out what kind of installation a user-chosen path is: an OpenFOAM folder or its
    etc/bashrc, a conda environment, a Windows build (its folder, the OpenFOAM folder inside
    it, or its setEnvVariables .bat), or ``wsl:<distribution>[:<bashrc>]``."""
    path = path.strip()
    if path.lower().startswith("wsl:"):
        rest = path[4:]
        distro, _, rc = rest.partition(":")
        rc = rc or next(iter(wsl_bashrcs(distro)), "")
        return ("wsl", f"{distro}:{rc}") if distro and rc else None
    path = os.path.expanduser(path)
    if os.path.isfile(path) and os.path.basename(path) == "bashrc":
        return "bashrc", path
    if os.path.isfile(path) and re.match(r"setEnvVariables.*\.bat$", os.path.basename(path), re.I):
        path = os.path.dirname(path)
    if os.path.isdir(path):
        # a Windows build: its own folder, or anywhere inside it (msys64, OpenFOAM-vNNNN)
        probe = os.path.abspath(path)
        for _ in range(6):
            if mingw_project(probe):
                return "mingw", probe
            parent = os.path.dirname(probe)
            if parent == probe:
                break
            probe = parent
        if glob.glob(os.path.join(path, "etc", "conda", "activate.d", "openfoam*")):
            return "conda", path
        rc = os.path.join(path, "etc", "bashrc")
        if os.path.isfile(rc):
            return "bashrc", rc
    return None


# --------------------------------------------------------------------------------------
# Discovery
# --------------------------------------------------------------------------------------

def _candidate_bashrcs() -> list[str]:
    home = os.path.expanduser("~")
    patterns = [
        "/usr/lib/openfoam/openfoam*/etc/bashrc",      # openfoam.com deb/rpm packages
        "/usr/lib64/openfoam/openfoam*/etc/bashrc",
        "/opt/OpenFOAM/OpenFOAM-v*/etc/bashrc",
        "/opt/OpenFOAM-v*/etc/bashrc",
        "/opt/openfoam*/etc/bashrc",                    # openfoam.org packages (reported as unsupported)
        "/usr/local/OpenFOAM/OpenFOAM-v*/etc/bashrc",
        os.path.join(home, "OpenFOAM", "OpenFOAM-v*", "etc", "bashrc"),
        os.path.join(home, "openfoam", "OpenFOAM-v*", "etc", "bashrc"),
    ]
    found = []
    for p in patterns:
        found.extend(sorted(glob.glob(p), reverse=True))
    return found


def _candidate_conda_prefixes() -> list[str]:
    home = os.path.expanduser("~")
    roots = [
        os.path.join(home, d)
        for d in ("miniforge3", "mambaforge", "miniconda3", "anaconda3", ".conda", "micromamba", ".local/share/mamba")
    ] + ["/opt/conda", "/opt/miniforge3"]
    prefixes = [] if WINDOWS else [managed_prefix()]
    if os.environ.get("CONDA_PREFIX"):
        prefixes.append(os.environ["CONDA_PREFIX"])
    for r in roots:
        prefixes.extend(glob.glob(os.path.join(r, "envs", "*")))
    return [
        p for p in dict.fromkeys(prefixes)
        if glob.glob(os.path.join(p, "etc", "conda", "activate.d", "openfoam*"))
    ]


def _candidate_mingw_roots() -> list[str]:
    """Where OpenCFD's Windows installer (and Scoop) put the build: one folder per version."""
    bases = [managed_prefix()]
    for var in ("ProgramFiles", "ProgramW6432", "APPDATA", "LOCALAPPDATA"):
        if os.environ.get(var):
            bases.append(os.path.join(os.environ[var], "ESI-OpenCFD", "OpenFOAM", "v*"))
    drive = os.environ.get("SystemDrive", "C:") + os.sep
    bases += [os.path.join(drive, "ESI-OpenCFD", "OpenFOAM", "v*"), os.path.join(drive, "OpenFOAM", "v*"),
              os.path.join(os.path.expanduser("~"), "scoop", "apps", "openfoam", "current")]
    roots = []
    for b in bases:
        roots.extend(sorted(glob.glob(b), key=_api_of_name, reverse=True))
    return [r for r in dict.fromkeys(roots) if mingw_project(r)]


def discover() -> list[FoamInstall]:
    """Return every installation we can find, best first."""
    found: list[FoamInstall] = []
    if os.environ.get("WM_PROJECT_DIR") and shutil.which("simpleFoam"):
        found.append(load("current", ""))
    if WINDOWS:
        for root in _candidate_mingw_roots():
            found.append(load("mingw", root))
        for distro in wsl_distros():
            for rc in wsl_bashrcs(distro):
                found.append(load("wsl", f"{distro}:{rc}"))
    else:
        for prefix in _candidate_conda_prefixes():
            found.append(load("conda", prefix))
        for rc in _candidate_bashrcs():
            found.append(load("bashrc", rc))

    def rank(i: FoamInstall):
        # the native Windows build before WSL: no file sharing between Windows and Linux
        return (not i.error, i.supported, not i.missing_tools() if not i.error else False, i.tested,
                i.kind != "wsl", i.api)

    return sorted(found, key=rank, reverse=True)


# --------------------------------------------------------------------------------------
# Running tools
# --------------------------------------------------------------------------------------

def run(inst: FoamInstall, argv: list[str], cwd: str, log_path: str | None = None,
        timeout: float | None = None) -> int:
    """Run an OpenFOAM tool synchronously (used by tests and scripts)."""
    log = open(log_path, "w", encoding="utf-8") if log_path else subprocess.DEVNULL
    try:
        proc = subprocess.run(inst.command(argv, cwd), cwd=cwd, env=inst.process_env(cwd), stdout=log,
                              stderr=subprocess.STDOUT, timeout=timeout, **popen_options())
        return proc.returncode
    finally:
        if log_path:
            log.close()


@functools.lru_cache(maxsize=1)
def find_paraview() -> str | None:
    """ParaView's program: on the PATH, or (Windows) in its usual install folder. Looked
    for once a session (menus ask often)."""
    found = shutil.which("paraview")
    if found or not WINDOWS:
        return found
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    cands = sorted(glob.glob(os.path.join(pf, "ParaView*", "bin", "paraview.exe")), reverse=True)
    return cands[0] if cands else None


def platform_summary() -> str:
    import platform

    return f"{platform.system()} {platform.machine()} (Python {sys.version.split()[0]})"
