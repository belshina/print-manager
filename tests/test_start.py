import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


class StartTests(unittest.TestCase):
    """Fremde Python-Dateien im aktuellen Ordner dürfen beim Start nicht ausgeführt werden."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pm-start-")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home mit leerzeichen"
        self.cwd = Path(tmp.name) / "downloads"
        self.home.mkdir()
        self.cwd.mkdir()
        for name in ("json.py", "argparse.py"):
            (self.cwd / name).write_text("raise SystemExit('FREMDER CODE')\n", encoding="utf-8")
        (self.cwd / "print_manager").mkdir()
        (self.cwd / "print_manager" / "__init__.py").write_text(
            "raise SystemExit('FREMDER CODE')\n", encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("XDG_") and k != "PYTHONPATH"}
        self.env["HOME"] = str(self.home)

    def run_cmd(self, *cmd):
        return subprocess.run([str(c) for c in cmd], cwd=str(self.cwd), env=self.env, timeout=60,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)

    def assert_starts(self, script):
        res = self.run_cmd(script, "--version")
        self.assertNotIn("FREMDER CODE", res.stdout)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("print-manager", res.stdout)

    def test_start_from_repo(self):
        self.assert_starts(REPO / "print-manager")

    def test_start_installed(self):
        res = self.run_cmd(REPO / "install.sh")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assert_starts(self.home / ".local" / "bin" / "print-manager")


if __name__ == "__main__":
    unittest.main()
