# SPDX-License-Identifier: LGPL-2.1-or-later
"""Package-manager instructions for installing OpenFOAM (OpenCFD release) and ParaView."""

from __future__ import annotations

import platform

GUIDE_URL = "https://develop.openfoam.com/Development/openfoam/-/wikis/precompiled"


def os_release() -> dict:
    info = {}
    try:
        with open("/etc/os-release", encoding="utf-8") as f:
            for line in f:
                if "=" in line:
                    k, _, v = line.strip().partition("=")
                    info[k] = v.strip('"')
    except OSError:
        pass
    return info


def detect() -> str:
    system = platform.system()
    if system == "Windows":
        return "windows"
    if system == "Darwin":
        return "macos"
    rel = os_release()
    ids = (rel.get("ID", "") + " " + rel.get("ID_LIKE", "")).lower()
    if any(x in ids for x in ("fedora", "rhel", "centos", "rocky", "almalinux")):
        return "fedora"
    if any(x in ids for x in ("debian", "ubuntu")):
        return "debian"
    if "suse" in ids:
        return "suse"
    if "arch" in ids:
        return "arch"
    return "linux"


def instructions(kind: str | None = None) -> tuple[str, str]:
    """(title, text) with commands to copy. Commands come from the OpenFOAM install guide."""
    kind = kind or detect()
    if kind == "fedora":
        return ("Fedora / RHEL (official OpenCFD packages via COPR)",
                "sudo dnf copr enable openfoam/openfoam\n"
                "sudo dnf install openfoam-selector openfoam\n"
                "sudo dnf install paraview        # optional, for advanced post-processing")
    if kind == "debian":
        return ("Debian / Ubuntu (official OpenCFD repository)",
                "curl -s https://dl.openfoam.com/add-debian-repo.sh | sudo bash\n"
                "sudo apt-get install openfoam2412-default\n"
                "sudo apt-get install paraview    # optional")
    if kind == "windows":
        return ("Windows (OpenCFD's Windows build, or WSL)",
                "OpenCFD's Windows build: run its installer, then click Check Again\n"
                "  https://dl.openfoam.com/source/v2512/OpenFOAM-v2512-windows-mingw.exe\n"
                "For parallel runs, Microsoft MPI (msmpisetup.exe):\n"
                "  https://github.com/microsoft/Microsoft-MPI/releases\n"
                "Or OpenFOAM in WSL: in PowerShell, wsl --install -d Ubuntu, then in Ubuntu:\n"
                "  curl -s https://dl.openfoam.com/add-debian-repo.sh | sudo bash\n"
                "  sudo apt-get install openfoam2412-default")
    if kind == "macos":
        return ("macOS",
                "OpenCFD provides OpenFOAM for macOS as a Docker image. Native support in this workbench\n"
                "is planned; for now run FreeCAD and OpenFOAM in a Linux virtual machine.\n"
                f"Guide: {GUIDE_URL}")
    return ("Linux", "Follow the precompiled-package instructions for your distribution:\n"
                     f"{GUIDE_URL}\n\nOr use “Install OpenFOAM for Me”, which needs no administrator rights.")
