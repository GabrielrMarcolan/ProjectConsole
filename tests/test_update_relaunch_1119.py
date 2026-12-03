"""11.0.19: the update showed "Failed to load Python DLL '...\\_MEI...\\python314.dll'"
twice (it still updated).

LSH.exe is a PyInstaller one-file program: it unpacks itself into %TEMP%\\_MEI...
and tells its own Python process where, through _PYI_* environment variables.
Everything LSH starts inherits them: the setup inherited them and passed them to
the new LSH.exe it opened. Same path as the old one, so the new LSH thought it
was the old one's inner process and loaded Python from the old _MEI folder, which
was deleted when the old LSH closed. LSH now starts other programs with those
variables removed (process_env.independent). The same held for LSH --host and the
TEST COPY windows (they used the folder of the window that started them).

Also: the "Update now?" question no longer lists the release's changes."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import hosting  # noqa: E402
import process_env  # noqa: E402
import qt_auto_update  # noqa: E402
import test_copy  # noqa: E402
import updater  # noqa: E402

FROZEN_PARENT = {
    "_PYI_ARCHIVE_FILE": r"C:\Program Files\LSH\LSH.exe",
    "_PYI_APPLICATION_HOME_DIR": r"C:\Users\x\AppData\Local\Temp\_MEI0000377c2",
    "_PYI_PARENT_PROCESS_LEVEL": "1",
}


class IndependentEnvironmentTests(unittest.TestCase):
    def test_the_unpack_folder_of_this_lsh_is_not_passed_on(self):
        env = process_env.independent(dict(FROZEN_PARENT, PATH=r"C:\Windows", LSH_TEST="1"))
        self.assertFalse([name for name in env if name.upper().startswith("_PYI_")])
        self.assertEqual(env["PYINSTALLER_RESET_ENVIRONMENT"], "1")
        self.assertEqual(env["PATH"], r"C:\Windows")
        self.assertEqual(env["LSH_TEST"], "1")

    def test_the_environment_of_this_lsh_is_left_alone(self):
        original = dict(FROZEN_PARENT)
        process_env.independent(original)
        self.assertEqual(original, FROZEN_PARENT)

    def test_without_an_argument_it_copies_os_environ(self):
        with mock.patch.dict(os.environ, FROZEN_PARENT):
            env = process_env.independent()
            self.assertIn("_PYI_ARCHIVE_FILE", os.environ)
        self.assertNotIn("_PYI_ARCHIVE_FILE", env)


class ProgramsLshStartsTests(unittest.TestCase):
    def test_lsh_host(self):
        popen = mock.Mock()
        with mock.patch.dict(os.environ, FROZEN_PARENT), \
                mock.patch.object(hosting.HostServer, "initialized", return_value=True), \
                mock.patch.object(hosting, "host_process_running", return_value=False), \
                mock.patch.object(hosting.subprocess, "Popen", popen):
            self.assertTrue(hosting.ensure_host_process())
        self.assertFalse("_PYI_APPLICATION_HOME_DIR" in popen.call_args.kwargs["env"])

    def test_test_copy_windows(self):
        popen = mock.Mock()
        with mock.patch.dict(os.environ, FROZEN_PARENT), \
                mock.patch.object(test_copy, "window_profile", return_value=tempfile.gettempdir()), \
                mock.patch.object(test_copy, "prepare_window_preferences"):
            test_copy.launch_window("token", "kai", popen=popen)
        env = popen.call_args.kwargs["env"]
        self.assertFalse("_PYI_APPLICATION_HOME_DIR" in env)
        self.assertEqual(env[test_copy.TICKET_ENV], "token")


CSC = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
STAND_IN = """using System; using System.IO; using System.Threading;
class StandIn { static void Main() {
    string exe = System.Reflection.Assembly.GetExecutingAssembly().Location;
    string home = Environment.GetEnvironmentVariable("_PYI_APPLICATION_HOME_DIR") ?? "";
    File.WriteAllText(exe + ".env.txt", "home=" + home);
    Thread.Sleep(15000); } }"""


@unittest.skipUnless(os.name == "nt" and CSC.is_file(), "Windows with the .NET compiler")
class SetupEnvironmentTests(unittest.TestCase):
    """A stand-in setup (compiled here), started the real way (through cmd.exe),
    writes the unpack folder it was told about: none."""

    def test_the_setup_is_not_told_about_the_unpack_folder(self):
        build = Path(tempfile.mkdtemp(prefix="lsh-standin-env-"))
        self.addCleanup(shutil.rmtree, build, True)
        (build / "standin.cs").write_text(STAND_IN, encoding="utf-8")
        image = f"LSH-Setup_9.8.{os.getpid() % 1000}.exe"
        subprocess.run([str(CSC), "-nologo", "-target:winexe", "-out:" + str(build / image),
                        str(build / "standin.cs")], check=True, capture_output=True)
        self.addCleanup(time.sleep, 0.5)
        self.addCleanup(subprocess.run, ["taskkill", "/F", "/IM", image], capture_output=True)
        with mock.patch.dict(os.environ, FROZEN_PARENT):
            updater.launch_installer(build / image)
        log = Path(str(build / image) + ".env.txt")
        end = time.time() + updater.LAUNCH_DELAY + 12
        while not log.exists() and time.time() < end:
            time.sleep(0.3)
        self.assertTrue(log.exists(), "the setup never started")
        self.assertEqual(log.read_text(encoding="utf-8"), "home=")


class SimpleQuestionTests(unittest.TestCase):
    RELEASE = {"version": "11.0.20", "notes": "Long list of every change: fixed A, fixed B, new C."}

    def test_it_only_asks(self):
        text = qt_auto_update.ask_text(self.RELEASE, "11.0.19")
        self.assertIn("11.0.20", text)
        self.assertIn("11.0.19", text)
        self.assertIn("Update now?", text)
        self.assertNotIn("fixed A", text)
        self.assertLessEqual(len(text.splitlines()), 3)


if __name__ == "__main__":
    unittest.main()
