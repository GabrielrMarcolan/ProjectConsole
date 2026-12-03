"""11.0.15: LSH really starts the update's setup.

launch_installer gave subprocess a list (["cmd", "/c", '... "setup.exe" /SILENT']):
Python escaped the inner quotes as \\" , which cmd.exe doesn't understand, so the
setup never started. LSH had already closed; at the next opening it downloaded the
update again and closed again, for ever (the 10.22 UPDATE button too)."""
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import updater  # noqa: E402


CSC = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
STAND_IN = """using System; using System.IO; using System.Threading;
class StandIn { static void Main() {
    string exe = System.Reflection.Assembly.GetExecutingAssembly().Location;
    File.WriteAllText(exe + ".ran.txt", Environment.CommandLine);
    Thread.Sleep(15000); } }"""


@unittest.skipUnless(os.name == "nt" and CSC.is_file(), "Windows with the .NET compiler")
class LaunchInstallerTests(unittest.TestCase):
    """A stand-in setup (compiled here) writes the command line it was started with."""

    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp(prefix="lsh-standin-"))
        (cls.build / "standin.cs").write_text(STAND_IN, encoding="utf-8")
        subprocess.run([str(CSC), "-nologo", "-target:winexe", "-out:" + str(cls.build / "standin.exe"),
                        str(cls.build / "standin.cs")], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, True)

    def launch_in(self, folder_prefix):
        folder = Path(tempfile.mkdtemp(prefix=folder_prefix))
        self.addCleanup(shutil.rmtree, folder, True)
        image = f"LSH-Setup_9.9.{os.getpid() % 1000}.exe"
        fake = folder / image
        shutil.copy(self.build / "standin.exe", fake)
        self.addCleanup(time.sleep, 0.5)
        self.addCleanup(subprocess.run, ["taskkill", "/F", "/IM", image], capture_output=True)
        updater.launch_installer(fake)
        log = Path(str(fake) + ".ran.txt")
        end = time.time() + updater.LAUNCH_DELAY + 12
        while not log.exists() and time.time() < end:
            time.sleep(0.3)
        self.assertTrue(log.exists(), "the setup never started")
        return fake, log.read_text(encoding="utf-8", errors="replace")

    def test_the_setup_really_starts_with_its_silent_switches(self):
        fake, command_line = self.launch_in("lsh-update-")
        self.assertIn(f'"{fake}"', command_line)
        for switch in updater.INSTALLER_ARGS:
            self.assertIn(switch, command_line)

    def test_a_user_folder_with_a_space_and_an_accent(self):
        fake, command_line = self.launch_in("lsh update ç ")
        self.assertIn("/SILENT", command_line)


if __name__ == "__main__":
    unittest.main()
