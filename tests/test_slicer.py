"""In Bambu Studio öffnen: Suche nach Programm/Flatpak, Startbefehl und API."""

import json
import os
import shutil
import stat
import struct
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="pm-slicer-")
for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data")):
    os.environ[var] = os.path.join(TMP, sub)

from print_manager import slicer  # noqa: E402
from print_manager.config import Config  # noqa: E402
from print_manager.server import AppState, create_server  # noqa: E402


def fake_program(folder: Path, name: str, log: Path) -> Path:
    """Kleines Skript, das seine Argumente (eins je Zeile) in ``log`` schreibt."""
    folder.mkdir(parents=True, exist_ok=True)
    prog = folder / name
    prog.write_text('#!/bin/sh\nfor a in "$@"; do printf "%%s\\n" "$a"; done > "%s"\n' % log)
    prog.chmod(prog.stat().st_mode | stat.S_IXUSR)
    return prog


def wait_for(path: Path):
    for _ in range(100):
        if path.exists() and path.read_text():
            return path.read_text().splitlines()
        time.sleep(0.05)
    raise AssertionError("Programm wurde nicht gestartet")


class PathEnv:
    """PATH für die Dauer eines Tests auf einen Ordner setzen."""

    def __init__(self, folder):
        self.folder = str(folder)

    def __enter__(self):
        self.old = os.environ.get("PATH", "")
        os.environ["PATH"] = self.folder

    def __exit__(self, *exc):
        os.environ["PATH"] = self.old


class FindTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=TMP))
        self.log = self.dir / "args.txt"

    def test_nothing_installed(self):
        with PathEnv(self.dir / "leer"):
            self.assertIsNone(slicer.find(dirs=[self.dir / "fp"]))
            self.assertIsNone(slicer.info())

    def test_flatpak_needs_installed_app(self):
        bin_dir = self.dir / "bin"
        fake_program(bin_dir, "flatpak", self.log)
        fp = self.dir / "fp"
        with PathEnv(bin_dir):
            self.assertIsNone(slicer.find(dirs=[fp]))
            (fp / "app" / slicer.FLATPAK_ID / "current").mkdir(parents=True)
            found = slicer.find(dirs=[fp])
        self.assertEqual(found["via"], "flatpak")
        cmd = slicer.command(Path("/sammlung/a b/teil.3mf"), found)
        self.assertEqual(cmd[1:], ["run", "--file-forwarding", slicer.FLATPAK_ID, "@@", "/sammlung/a b/teil.3mf", "@@"])

    def test_native_program_wins(self):
        bin_dir = self.dir / "bin"
        fake_program(bin_dir, "flatpak", self.log)
        fake_program(bin_dir, "bambu-studio", self.log)
        fp = self.dir / "fp"
        (fp / "app" / slicer.FLATPAK_ID / "current").mkdir(parents=True)
        with PathEnv(bin_dir):
            found = slicer.find(dirs=[fp])
        self.assertEqual(found["via"], "programm")
        self.assertEqual(slicer.command(Path("/x/teil.stl"), found), [str(bin_dir / "bambu-studio"), "/x/teil.stl"])

    def test_rejects_unsupported_type(self):
        self.assertIn("Dateityp", slicer.open_file(Path("/x/teil.gcode")))


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(dir=TMP))
        for name in ("teil.stl", "teil.gcode"):
            p = cls.root / "x" / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"\0" * 80 + struct.pack("<I", 0))
        cls.state = AppState(Config(Path(TMP) / "slicer-config.json"))
        cls.state.open_library(str(cls.root), save=False)
        cls.server = create_server(cls.state, "127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.state.library.close()

    def post(self, path):
        r = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), data=b"",
                                   headers={"X-Print-Manager": "1"}, method="POST")
        try:
            with urllib.request.urlopen(r, timeout=5) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def state_info(self):
        with urllib.request.urlopen("http://127.0.0.1:%d/api/state" % self.port, timeout=5) as res:
            return json.loads(res.read())

    def test_open_in_bambu_studio(self):
        bin_dir = Path(tempfile.mkdtemp(dir=TMP))
        log = bin_dir / "args.txt"
        with PathEnv(bin_dir):
            self.assertIsNone(self.state_info()["slicer"])
            self.assertEqual(self.post("/api/open-slicer?path=x/teil.stl")[0], 500)
            fake_program(bin_dir, "bambu-studio", log)
            info = self.state_info()["slicer"]
            self.assertEqual((info["name"], info["via"]), ("Bambu Studio", "programm"))
            self.assertIn("stl", info["types"])
            self.assertEqual(self.post("/api/open-slicer?path=../../etc/passwd")[0], 403)
            self.assertEqual(self.post("/api/open-slicer?path=x/fehlt.stl")[0], 404)
            self.assertEqual(self.post("/api/open-slicer?path=x/teil.gcode")[0], 400)
            self.assertFalse(log.exists())
            self.assertEqual(self.post("/api/open-slicer?path=x/teil.stl"), (200, {"ok": True}))
            self.assertEqual(wait_for(log), [str((self.root / "x" / "teil.stl").resolve())])


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
