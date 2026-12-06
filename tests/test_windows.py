# SPDX-License-Identifier: LGPL-2.1-or-later
"""Windows support, checked on any system: finding OpenCFD's Windows build and OpenFOAM in
WSL, the environment and command lines they get, and case folders OpenFOAM can use.

The Windows build is laid out in a temporary folder as its installer lays it out
(msys64/home/ofuser/OpenFOAM/OpenFOAM-v2512/platforms/win64MingwDPInt32Opt/...), with
empty files for its programs.

Run with:  python3 -m unittest tests/test_windows.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from freecad.SolidFlow.foam import environment as E  # noqa: E402


def make_mingw(root, version="v2512", tools=E.REQUIRED_TOOLS, mpi_dirs=("msmpi", "dummy")):
    project = os.path.join(root, "msys64", "home", "ofuser", "OpenFOAM", f"OpenFOAM-{version}")
    arch = os.path.join(project, "platforms", "win64MingwDPInt32Opt")
    for d in ("bin", "lib", *(os.path.join("lib", m) for m in mpi_dirs)):
        os.makedirs(os.path.join(arch, d), exist_ok=True)
    for t in tools:
        open(os.path.join(arch, "bin", t + ".exe"), "w").close()
    os.makedirs(os.path.join(project, "etc"), exist_ok=True)
    os.makedirs(os.path.join(project, "META-INFO"), exist_ok=True)
    with open(os.path.join(project, "META-INFO", "api-info"), "w") as f:
        f.write(f"api={version[1:]}\npatch=0\n")
    os.makedirs(os.path.join(root, "msys64", "usr", "bin"), exist_ok=True)
    open(os.path.join(root, f"setEnvVariables-{version}.bat"), "w").close()
    return project, arch


class TestMingw(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "ESI-OpenCFD", "OpenFOAM", "v2512")
        self.project, self.arch = make_mingw(self.root)
        self.mpi = os.path.join(self.tmp, "Microsoft MPI", "Bin")
        os.makedirs(self.mpi)
        open(os.path.join(self.mpi, "mpiexec.exe"), "w").close()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_kind_of_path(self):
        for p in (self.root, self.project, os.path.join(self.root, "msys64"),
                  os.path.join(self.root, "setEnvVariables-v2512.bat")):
            self.assertEqual(E.kind_of_path(p), ("mingw", os.path.abspath(self.root)), p)

    def test_environment_with_msmpi(self):
        with mock.patch.dict(os.environ, {"MSMPI_BIN": self.mpi, "PATH": r"C:\Windows\system32"}):
            inst = E.load("mingw", self.root)
        self.assertEqual(inst.error, "")
        self.assertTrue(inst.supported)
        self.assertEqual((inst.project_version, inst.api), ("v2512", 2512))
        self.assertEqual(inst.env["WM_PROJECT_DIR"], self.project)
        path = inst.env["PATH"].split(";")
        lib = os.path.join(self.arch, "lib")
        # the solvers, the MPI communication library before the plain one, then the rest
        self.assertEqual(path[:4], [os.path.join(self.arch, "bin"), os.path.join(lib, "msmpi"), lib, self.mpi])
        self.assertNotIn(os.path.join(lib, "dummy"), path)
        self.assertEqual(path[-1], r"C:\Windows\system32")
        self.assertEqual(inst.missing_tools(), [])
        self.assertTrue(inst.has_mpi())
        self.assertIn("Windows build", inst.label)

    def test_environment_without_msmpi(self):
        with mock.patch.dict(os.environ, {"MSMPI_BIN": "", "ProgramFiles": self.tmp + "/none",
                                          "ProgramW6432": ""}):
            inst = E.load("mingw", self.root)
        path = inst.env["PATH"].split(";")
        lib = os.path.join(self.arch, "lib")
        # without msmpi.dll the MPI build would not load, and no tool would start
        self.assertIn(os.path.join(lib, "dummy"), path)
        self.assertNotIn(os.path.join(lib, "msmpi"), path)
        self.assertFalse(inst.has_mpi())

    def test_commands(self):
        with mock.patch.dict(os.environ, {"MSMPI_BIN": self.mpi}):
            inst = E.load("mingw", self.root)
        exe = os.path.join(self.arch, "bin", "simpleFoam.exe")
        self.assertEqual(inst.command(["simpleFoam"], "C:/case"), [exe])
        self.assertEqual(inst.command(["mpirun", "-np", "4", "simpleFoam", "-parallel"], "C:/case"),
                         [os.path.join(self.mpi, "mpiexec.exe"), "-n", "4", exe, "-parallel"])
        self.assertNotIn("OMPI_ALLOW_RUN_AS_ROOT", inst.process_env())

    def test_missing_program(self):
        os.remove(os.path.join(self.arch, "bin", "snappyHexMesh.exe"))
        inst = E.load("mingw", self.root)
        self.assertEqual(inst.missing_tools(), ["snappyHexMesh"])

    def test_newest_version_first(self):
        make_mingw(self.root, "v2412")
        self.assertTrue(E.mingw_project(self.root).endswith("OpenFOAM-v2512"))

    def test_discovered_where_the_installer_puts_it(self):
        env = {"ProgramFiles": self.tmp, "APPDATA": "", "LOCALAPPDATA": "", "ProgramW6432": ""}
        with mock.patch.dict(os.environ, env), mock.patch.object(E, "managed_prefix", lambda: "/nowhere"):
            self.assertEqual(E._candidate_mingw_roots(), [self.root])

    def test_setting_round_trip(self):
        inst = E.load("mingw", self.root)
        again = E.load_setting(inst.to_setting())
        self.assertEqual((again.kind, again.location, again.project_version), ("mingw", self.root, "v2512"))


class TestWsl(unittest.TestCase):
    def inst(self):
        return E.FoamInstall("wsl", "Ubuntu-24.04:/usr/lib/openfoam/openfoam2512/etc/bashrc",
                             env={"WM_PROJECT_DIR": "/usr/lib/openfoam/openfoam2512", "WM_PROJECT_VERSION": "v2512",
                                  "FOAM_API": "2512"},
                             tools={t: f"/usr/bin/{t}" for t in E.REQUIRED_TOOLS + ("mpirun",)})

    def test_location(self):
        i = self.inst()
        self.assertEqual((i.distro, i.bashrc), ("Ubuntu-24.04", "/usr/lib/openfoam/openfoam2512/etc/bashrc"))
        self.assertEqual(i.label, "OpenFOAM v2512 (WSL Ubuntu-24.04)")
        self.assertTrue(i.supported and i.has_mpi() and not i.missing_tools())

    def test_command(self):
        cmd = self.inst().command(["mpirun", "-np", "2", "simpleFoam", "-parallel"], r"C:\cases\tee")
        self.assertEqual(cmd[1:6], ["-d", "Ubuntu-24.04", "--cd", r"C:\cases\tee", "--exec"])
        self.assertEqual(cmd[6:9], ["bash", "-c", E.WSL_LAUNCH])
        self.assertEqual(cmd[9:], ["bash", "/usr/lib/openfoam/openfoam2512/etc/bashrc",
                                   "mpirun", "-np", "2", "simpleFoam", "-parallel"])

    def test_launch_script(self):
        """What runs inside WSL: reads the OpenFOAM environment, notes its PID, becomes the tool."""
        d = tempfile.mkdtemp()
        try:
            rc = os.path.join(d, "bashrc")
            with open(rc, "w") as f:
                f.write("export WM_PROJECT_DIR=/opt/foam\nfalse\n")       # a bashrc may fail: no matter
            out = subprocess.run(["bash", "-c", E.WSL_LAUNCH, "bash", rc, "bash", "-c",
                                  'echo "$WM_PROJECT_DIR $OMPI_ALLOW_RUN_AS_ROOT $$"'],
                                 cwd=d, capture_output=True, text=True).stdout.split()
            self.assertEqual(out[:2], ["/opt/foam", "1"])
            with open(os.path.join(d, ".solidflow_pid")) as f:
                noted = f.read().strip()
            self.assertEqual(noted, out[2],
                             "the PID noted is the tool's own (exec), for Cancel")
        finally:
            shutil.rmtree(d)

    def test_wsl_output(self):
        self.assertEqual(E._decode("Ubuntu\r\nDebian\r\n".encode("utf-16-le")).split(), ["Ubuntu", "Debian"])
        self.assertEqual(E._decode(b"/usr/lib/openfoam/openfoam2512/etc/bashrc\n").strip(),
                         "/usr/lib/openfoam/openfoam2512/etc/bashrc")

    def test_kind_of_path(self):
        self.assertEqual(E.kind_of_path("wsl:Ubuntu:/opt/x/etc/bashrc"), ("wsl", "Ubuntu:/opt/x/etc/bashrc"))


class TestCaseFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.data = os.path.join(self.tmp, "data")
        self.patch = mock.patch.object(E, "user_data_dir", lambda: self.data)
        self.patch.start()
        os.makedirs(self.data)

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_safe(self):
        self.assertTrue(E.foam_safe("/home/ryan/valve_flow/Study"))
        self.assertTrue(E.foam_safe(r"C:\Users\ryan\valve_flow\Study"))
        for bad in ("/home/ryan/My Projects/valve_flow/Study", r"C:\Users\Ryan Smith\x", "/a/it's/b",
                    "/a/tab\there"):
            self.assertFalse(E.foam_safe(bad), bad)

    def test_unchanged_when_safe(self):
        p = os.path.join(self.tmp, "valve_flow", "Study")
        self.assertEqual(E.safe_dir(p), p)

    def test_moved_when_not(self):
        p = os.path.join(self.tmp, "My Projects", "Pump Housing_flow", "Study001")
        got = E.safe_dir(p)
        self.assertTrue(E.foam_safe(got), got)
        self.assertTrue(got.startswith(os.path.join(self.data, "cases")), got)
        self.assertTrue(got.endswith(os.path.join("Study001")), got)
        self.assertIn("Pump_Housing_flow_", got)
        self.assertEqual(E.safe_dir(p), got, "the same place every time")
        other = os.path.join(self.tmp, "Other Folder", "Pump Housing_flow", "Study001")
        self.assertNotEqual(E.safe_dir(other), got, "another document, another place")

    def test_work_dir(self):
        with mock.patch("tempfile.gettempdir", lambda: os.path.join(self.tmp, "Temp Folder")):
            os.makedirs(os.path.join(self.tmp, "Temp Folder"))
            d = E.work_dir("x_")
        self.assertTrue(E.foam_safe(d) and os.path.isdir(d), d)


class TestNoConsoleWindows(unittest.TestCase):
    def test_flags(self):
        with mock.patch.object(E, "WINDOWS", True):
            self.assertEqual(E.popen_options(), {"creationflags": 0x08000000})
        with mock.patch.object(E, "WINDOWS", False):
            self.assertEqual(E.popen_options(), {})

    def test_every_launch_goes_through_the_install(self):
        """Every place that starts an OpenFOAM tool asks the installation for the command
        (wsl.exe, mpiexec, a full .exe path) and hides its console on Windows."""
        root = os.path.join(os.path.dirname(__file__), "..", "freecad", "SolidFlow")
        for rel in ("foam/pipeline.py", "results/sample.py", "foam/selftest.py", "foam/environment.py"):
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                text = f.read()
            for call in ("subprocess.run(", "subprocess.Popen("):
                start = 0
                while (i := text.find(call, start)) >= 0:
                    block = text[i:text.find("\n\n", i)]
                    start = i + 1
                    if "wsl_exe()" in block or "taskkill" in block or "cmd.exe" in block or "[bash," in block:
                        continue
                    self.assertIn("command(", block, f"{rel}: {block[:80]}")
                    self.assertIn("popen_options()", block, f"{rel}: {block[:80]}")


if __name__ == "__main__":
    unittest.main()
