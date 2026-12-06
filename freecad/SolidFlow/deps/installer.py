# SPDX-License-Identifier: LGPL-2.1-or-later
"""Install OpenFOAM for the user, without administrator rights.

Linux (x86-64): the workbench downloads micromamba (a single self-contained executable)
and uses it to create a private environment with the conda-forge ``openfoam`` package.

Windows: the workbench downloads OpenCFD's native Windows build
(``OpenFOAM-v2512-windows-mingw.exe``) and runs its installer silently. Parallel runs
also need Microsoft MPI, which needs administrator rights, so it is offered as a link.

Either way everything goes into FreeCAD's user data folder; nothing outside it is
touched, and removing the folder removes everything. Other systems get instructions for
their package manager instead.
"""

from __future__ import annotations

import glob
import io
import os
import platform
import shutil
import subprocess
import tarfile
import urllib.request

from ..foam import environment as E

OPENFOAM_SPEC = "openfoam=2412"
MICROMAMBA_URLS = (
    "https://micro.mamba.pm/api/micromamba/linux-64/latest",
    # pinned fallback that is known to work
    "https://conda.anaconda.org/conda-forge/linux-64/micromamba-2.9.0-0.tar.bz2",
)
DOWNLOAD_SIZE_TEXT = "about 700 MB download, 2 GB on disk"


WINDOWS_VERSION = "v2512"
WINDOWS_URLS = (
    f"https://dl.openfoam.com/source/{WINDOWS_VERSION}/OpenFOAM-{WINDOWS_VERSION}-windows-mingw.exe",
    f"https://sourceforge.net/projects/openfoam/files/{WINDOWS_VERSION}/"
    f"OpenFOAM-{WINDOWS_VERSION}-windows-mingw.exe/download",
)
WINDOWS_SIZE_TEXT = "a download of a few hundred MB"
MSMPI_URL = "https://github.com/microsoft/Microsoft-MPI/releases"


def windows() -> bool:
    return platform.system() == "Windows" and platform.machine().lower() in ("amd64", "x86_64")


def supported() -> bool:
    return windows() or (platform.system() == "Linux" and platform.machine() in ("x86_64", "AMD64"))


def size_text() -> str:
    return WINDOWS_SIZE_TEXT if windows() else DOWNLOAD_SIZE_TEXT


def version_text() -> str:
    return f"OpenFOAM {WINDOWS_VERSION} (OpenCFD's Windows build)" if windows() else \
        f"OpenFOAM v{OPENFOAM_SPEC.split('=')[1]} from conda-forge"


def tools_dir() -> str:
    return os.path.join(E.user_data_dir(), "micromamba")


def micromamba_path() -> str:
    return os.path.join(tools_dir(), "bin", "micromamba")


def fetch_micromamba(progress=lambda text: None) -> str:
    """Download micromamba once and return its path."""
    exe = micromamba_path()
    if os.path.isfile(exe) and os.access(exe, os.X_OK):
        return exe
    last_error = None
    for url in MICROMAMBA_URLS:
        try:
            progress(f"Downloading micromamba from {url.split('/')[2]} ...")
            with urllib.request.urlopen(url, timeout=60) as resp:
                data = resp.read()
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:bz2") as tar:
                member = tar.getmember("bin/micromamba")
                os.makedirs(os.path.dirname(exe), exist_ok=True)
                with tar.extractfile(member) as src, open(exe, "wb") as dst:
                    shutil.copyfileobj(src, dst)
            os.chmod(exe, 0o755)
            return exe
        except Exception as exc:  # noqa: BLE001 - try the next mirror
            last_error = exc
    raise RuntimeError(f"Could not download micromamba: {last_error}")


def create_command(prefix: str | None = None) -> list[str]:
    prefix = prefix or E.managed_prefix()
    return [micromamba_path(), "create", "--yes", "--prefix", prefix,
            "--root-prefix", os.path.join(tools_dir(), "root"),
            "--channel", "conda-forge", "--override-channels", OPENFOAM_SPEC]


def repair(prefix: str | None = None) -> list[str]:
    """Fix known packaging problems in a conda OpenFOAM environment. Returns what was done."""
    prefix = prefix or E.managed_prefix()
    done = []
    lib = os.path.join(prefix, "lib")
    # The binaries look for the MPI build of libPstream in lib/sys-mpich, but the package
    # ships it as lib/mpich-<version>. Without this link parallel runs abort.
    link = os.path.join(lib, "sys-mpich")
    if not os.path.exists(link):
        cands = [d for d in glob.glob(os.path.join(lib, "mpich*")) if os.path.isfile(os.path.join(d, "libPstream.so"))]
        if cands:
            os.symlink(os.path.basename(cands[0]), link)
            done.append("linked the MPI communication library for parallel runs")
    return done


def run_create(on_line=lambda line: None) -> int:
    """Create the managed environment, streaming micromamba's output to *on_line*."""
    env = dict(os.environ)
    for k in ("PYTHONHOME", "PYTHONPATH", "LD_LIBRARY_PATH"):
        env.pop(k, None)
    proc = subprocess.Popen(create_command(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                            text=True, bufsize=1)
    for line in proc.stdout:
        on_line(line.rstrip())
    return proc.wait()


def uninstall():
    shutil.rmtree(E.managed_prefix(), ignore_errors=True)


# --------------------------------------------------------------------------------------
# Windows
# --------------------------------------------------------------------------------------

def _download(url: str, path: str, progress) -> None:
    with urllib.request.urlopen(url, timeout=60) as resp, open(path + ".part", "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done, shown = 0, -1
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            mb = done >> 20
            if mb // 25 != shown:              # a line every 25 MB
                shown = mb // 25
                progress(f"  {mb} MB" + (f" of {total >> 20} MB" if total else ""))
    if total and done < total:
        raise RuntimeError(f"the download stopped at {done >> 20} of {total >> 20} MB")
    os.replace(path + ".part", path)


def install_windows(progress=lambda text: None) -> E.FoamInstall:
    """Download OpenCFD's Windows build and install it into the workbench's own folder,
    silently and without administrator rights. Returns the installation."""
    target = E.managed_prefix()
    cache = os.path.join(E.user_data_dir(), "downloads")
    os.makedirs(cache, exist_ok=True)
    exe = os.path.join(cache, f"OpenFOAM-{WINDOWS_VERSION}-windows-mingw.exe")
    if not os.path.isfile(exe):
        last = None
        for url in WINDOWS_URLS:
            try:
                progress(f"Downloading OpenFOAM {WINDOWS_VERSION} from {url.split('/')[2]} ...")
                _download(url, exe, progress)
                break
            except Exception as exc:  # noqa: BLE001 - try the next mirror
                last = exc
                progress(f"  that did not work ({exc})")
        else:
            raise RuntimeError(f"Could not download OpenFOAM: {last}")
    progress("Installing (this takes a few minutes, with no window of its own) ...")
    # NSIS: /S silent; /D= the folder, unquoted and last even with spaces in it
    proc = subprocess.run(f'"{exe}" /S /D={target}', capture_output=True, timeout=3600, **E.popen_options())
    if proc.returncode != 0:
        raise RuntimeError(f"The OpenFOAM installer stopped with code {proc.returncode}.")
    found = E.kind_of_path(target)
    if not found:
        raise RuntimeError(f"The installer finished, but there is no OpenFOAM in {target}.")
    inst = E.load(*found)
    if not inst.error:
        try:
            os.remove(exe)                     # the installed copy is enough
        except OSError:
            pass
    return inst
