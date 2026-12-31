"""Downloads übernehmen (M9): Ordner finden, beobachten, Dubletten erkennen, verschieben, API."""

import errno
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

TMP = tempfile.mkdtemp(prefix="pm-downloads-")
for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data")):
    os.environ[var] = os.path.join(TMP, sub)

from print_manager import downloads  # noqa: E402
from print_manager.config import Config  # noqa: E402
from print_manager.library import FILE_TYPES, Library, file_hash  # noqa: E402
from print_manager.server import AppState, create_server  # noqa: E402
from tests.test_designer import cube_stl  # noqa: E402

_n = 0


def fresh_dir(name) -> Path:
    global _n
    _n += 1
    path = Path(TMP) / ("%s-%d" % (name, _n))
    path.mkdir(parents=True)
    return path


def old(path: Path, age=60):
    t = time.time() - age
    os.utime(str(path), (t, t))


class Clock:
    def __init__(self):
        self.t = time.time()

    def __call__(self):
        return self.t


class FolderTests(unittest.TestCase):
    def test_detect_from_user_dirs(self):
        home = fresh_dir("home")
        (home / "Heruntergeladen").mkdir()
        (home / "Downloads").mkdir()
        cfg = home / ".config"
        cfg.mkdir()
        (cfg / "user-dirs.dirs").write_text('# x\nXDG_DOWNLOAD_DIR="$HOME/Heruntergeladen"\n')
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(cfg)}):
            self.assertEqual(downloads.detect_folder(home), home / "Heruntergeladen")
            (cfg / "user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/"\n')  # zeigt auf home: nicht nehmen
            self.assertEqual(downloads.detect_folder(home), home / "Downloads")

    def test_check_folder(self):
        base = fresh_dir("check")
        lib = base / "Sammlung"
        (lib / "Unter").mkdir(parents=True)
        dl = base / "Downloads"
        dl.mkdir()
        self.assertEqual(downloads.check_folder(str(dl), lib), dl.resolve())
        for bad in ("", "relativ/pfad", str(base / "fehlt"), str(lib), str(lib / "Unter"), str(base)):
            with self.assertRaises(downloads.DownloadError, msg=bad):
                downloads.check_folder(bad, lib)

    def test_clean_target(self):
        self.assertEqual(downloads.clean_target(" MakerWorld / Halter/ "), "MakerWorld/Halter")
        self.assertEqual(downloads.clean_target(""), "")
        self.assertEqual(downloads.clean_target(None), "")
        for bad in ("../aus", "a/../../b", ".print-manager", "a/.versteckt", "a\x00b", 5, "/".join("a" * 7)):
            with self.assertRaises(downloads.DownloadError, msg=repr(bad)):
                downloads.clean_target(bad)

    def test_check_name(self):
        self.assertEqual(downloads.check_name("Halter (1).3mf"), "Halter (1).3mf")
        for bad in ("", ".", "..", "../x.stl", "a/b.stl", ".hidden.stl", None, "x" * 300):
            with self.assertRaises(downloads.DownloadError, msg=repr(bad)):
                downloads.check_name(bad)


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.dl = fresh_dir("dl")
        self.clock = Clock()
        self.seen = []
        self.watcher = downloads.Watcher(lambda: self.dl, FILE_TYPES, clock=self.clock)
        self.watcher.on_new = lambda fresh: self.seen.extend(f["name"] for f in fresh)

    def status(self):
        return {i["name"]: i["status"] for i in self.watcher.items()}

    def test_only_print_files_on_top_level(self):
        (self.dl / "a.stl").write_bytes(cube_stl())
        (self.dl / "notiz.txt").write_text("x")
        (self.dl / ".versteckt.stl").write_bytes(cube_stl())
        (self.dl / "unter").mkdir()
        (self.dl / "unter" / "b.stl").write_bytes(cube_stl())
        os.symlink(str(self.dl / "a.stl"), str(self.dl / "link.stl"))
        self.watcher.look()
        self.assertEqual(list(self.status()), ["a.stl"])

    def test_unfinished_downloads_wait(self):
        (self.dl / "voll.stl").write_bytes(cube_stl())
        (self.dl / "firefox.3mf").write_bytes(b"")          # Platzhalter von Firefox
        (self.dl / "firefox.3mf.part").write_bytes(b"halb")
        (self.dl / "chrome.stl").write_bytes(cube_stl(5))
        (self.dl / "chrome.stl.crdownload").write_bytes(b"halb")
        self.watcher.work()
        self.assertEqual(set(self.status().values()), {"lädt"})  # gerade erst geschrieben
        self.clock.t += 10
        self.watcher.work()
        st = self.status()
        self.assertEqual(st["voll.stl"], "bereit")
        self.assertEqual(st["firefox.3mf"], "lädt")
        self.assertEqual(st["chrome.stl"], "lädt")
        (self.dl / "chrome.stl.crdownload").unlink()
        self.watcher.work()
        self.assertEqual(self.status()["chrome.stl"], "bereit")

    def test_existing_files_are_not_announced(self):
        (self.dl / "alt.stl").write_bytes(cube_stl())
        old(self.dl / "alt.stl")
        self.clock.t += 10
        self.watcher.work()
        self.assertEqual(self.seen, [])
        (self.dl / "neu.stl").write_bytes(cube_stl(7))
        self.clock.t = time.time()
        self.watcher.work()
        self.assertEqual(self.seen, [])  # eben erst geschrieben: noch nicht fertig
        self.clock.t += 10
        self.watcher.work()
        self.watcher.work()
        self.assertEqual(self.seen, ["neu.stl"])  # genau einmal
        (self.dl / "neu.stl").unlink()
        self.watcher.work()
        self.assertEqual(list(self.status()), ["alt.stl"])

    def test_broken_file_does_not_stop(self):
        (self.dl / "kaputt.3mf").write_bytes(b"PK kein zip")
        (self.dl / "gut.stl").write_bytes(cube_stl())
        self.clock.t += 10
        self.watcher.work()
        items = {i["name"]: i for i in self.watcher.items()}
        self.assertEqual(items["gut.stl"]["status"], "bereit")
        self.assertEqual(items["kaputt.3mf"]["status"], "bereit")  # importierbar, aber mit Fehlerhinweis
        view = {v["name"]: v for v in downloads.view(self.watcher.items(), {}, {}, set())}
        self.assertTrue(view["kaputt.3mf"]["error"])
        self.assertEqual(view["gut.stl"]["dims"], [10.0, 10.0, 10.0])

    def test_dupes(self):
        lib_root = fresh_dir("lib")
        (lib_root / "Würfel.stl").write_bytes(cube_stl())
        (lib_root / "Würfel2.stl").write_bytes(cube_stl(12))
        lib = Library(str(lib_root), index_path=lib_root.parent / ("idx-%d.sqlite" % _n))
        lib.scan()
        (self.dl / "gleich.stl").write_bytes(cube_stl())                       # identisch
        (self.dl / "form.stl").write_bytes(cube_stl(12, label=b"anderer Kopf"))  # gleiche Form
        (self.dl / "neu.stl").write_bytes(cube_stl(20))
        (self.dl / "neu(1).stl").write_bytes(cube_stl(20))                    # zweimal geladen
        old(self.dl / "neu.stl", 100)
        old(self.dl / "neu(1).stl", 50)
        self.clock.t += 10
        self.watcher.work()
        with lib._lock:
            by_hash, shapes = lib._hashes(), downloads.shape_index(lib._current_rows())
        view = {v["name"]: v for v in downloads.view(self.watcher.items(), by_hash, shapes, set())}
        self.assertEqual(view["gleich.stl"]["dupe"], {"kind": "identisch", "path": "Würfel.stl"})
        self.assertEqual(view["form.stl"]["dupe"], {"kind": "gleiche Form", "path": "Würfel2.stl"})
        self.assertIsNone(view["neu.stl"]["dupe"])
        self.assertEqual(view["neu(1).stl"]["dupe"], {"kind": "doppelt", "name": "neu.stl"})
        hidden = {file_hash(self.dl / "gleich.stl")}
        view = {v["name"]: v for v in downloads.view(self.watcher.items(), by_hash, shapes, hidden)}
        self.assertTrue(view["gleich.stl"]["hidden"])
        lib.close()


class NotifyTests(unittest.TestCase):
    def test_text(self):
        self.assertEqual(downloads.notify_text([{"name": "a.3mf"}])[0], "Neue Druckdatei heruntergeladen")
        title, body = downloads.notify_text([{"name": "n%d.stl" % i} for i in range(7)])
        self.assertTrue(title.startswith("7 neue"))
        self.assertIn("…", body)

    def test_button_opens_view(self):
        opened = threading.Event()
        with mock.patch("print_manager.downloads.shutil.which", return_value="/usr/bin/notify-send"), \
                mock.patch("print_manager.downloads._supports_actions", return_value=True), \
                mock.patch("print_manager.downloads.subprocess.run", return_value=mock.Mock(stdout=b"open\n")) as run:
            self.assertTrue(downloads.notify([{"name": "a.3mf"}], opened.set))
            self.assertTrue(opened.wait(5))
        cmd = run.call_args[0][0]
        self.assertIn("--wait", cmd)
        self.assertTrue(any(c.startswith("--action=open=") for c in cmd))

    def test_closed_without_click(self):
        opened = threading.Event()
        with mock.patch("print_manager.downloads.shutil.which", return_value="/usr/bin/notify-send"), \
                mock.patch("print_manager.downloads._supports_actions", return_value=True), \
                mock.patch("print_manager.downloads.subprocess.run", return_value=mock.Mock(stdout=b"")):
            downloads.notify([{"name": "a.3mf"}], opened.set)
            self.assertFalse(opened.wait(0.5))

    def test_testversion_stays_quiet(self):
        state = AppState(Config(fresh_dir("cfg") / "config.json"))
        with mock.patch("print_manager.server.system.testversion", return_value="PR 7"), \
                mock.patch("print_manager.server.downloads.notify") as note, \
                mock.patch.object(state.downloads, "start"):
            state.start_downloads()
            state.downloads.on_new([{"name": "a.stl"}])
        note.assert_not_called()
        with mock.patch("print_manager.server.system.testversion", return_value=None), \
                mock.patch("print_manager.server.downloads.notify") as note:
            state.downloads.on_new([{"name": "a.stl"}])
        note.assert_called_once()


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.dl = fresh_dir("dl")
        self.lib = fresh_dir("lib")
        self.by_hash = {}

    def run_import(self, name, target="MakerWorld", force=False):
        return downloads.import_file(self.dl, name, self.lib, target, self.by_hash, file_hash, FILE_TYPES, force=force)

    def test_move_and_keep_content(self):
        data = cube_stl()
        (self.dl / "Halter.stl").write_bytes(data)
        res = self.run_import("Halter.stl")
        self.assertEqual(res, {"file": "Halter.stl", "action": "neu", "path": "MakerWorld/Halter.stl"})
        self.assertFalse((self.dl / "Halter.stl").exists())
        self.assertEqual((self.lib / "MakerWorld" / "Halter.stl").read_bytes(), data)

    def test_never_overwrite(self):
        (self.lib / "MakerWorld").mkdir()
        (self.lib / "MakerWorld" / "Halter.stl").write_bytes(b"anderer Inhalt")
        (self.dl / "Halter.stl").write_bytes(cube_stl())
        res = self.run_import("Halter.stl")
        self.assertEqual(res["path"], "MakerWorld/Halter (2).stl")
        self.assertEqual((self.lib / "MakerWorld" / "Halter.stl").read_bytes(), b"anderer Inhalt")

    def test_known_content_stays(self):
        (self.dl / "Halter.stl").write_bytes(cube_stl())
        self.by_hash[file_hash(self.dl / "Halter.stl")] = "Alt/Halter.stl"
        res = self.run_import("Halter.stl")
        self.assertEqual(res["action"], "vorhanden")
        self.assertTrue((self.dl / "Halter.stl").exists())
        res = self.run_import("Halter.stl", force=True)
        self.assertEqual(res["action"], "neu")
        self.assertFalse((self.dl / "Halter.stl").exists())

    def test_identical_unindexed_target(self):
        (self.lib / "MakerWorld").mkdir()
        (self.lib / "MakerWorld" / "Halter.stl").write_bytes(cube_stl())
        (self.dl / "Halter.stl").write_bytes(cube_stl())
        self.assertEqual(self.run_import("Halter.stl")["action"], "vorhanden")
        self.assertTrue((self.dl / "Halter.stl").exists())

    def test_top_level_target(self):
        (self.dl / "a.3mf").write_bytes(b"PK")
        self.assertEqual(self.run_import("a.3mf", target="")["path"], "a.3mf")

    def test_other_drive(self):
        data = cube_stl()
        (self.dl / "Halter.stl").write_bytes(data)
        with mock.patch("os.link", side_effect=OSError(errno.EXDEV, "cross-device")):
            res = self.run_import("Halter.stl")
        self.assertEqual(res["action"], "neu")
        self.assertEqual((self.lib / "MakerWorld" / "Halter.stl").read_bytes(), data)
        self.assertFalse((self.dl / "Halter.stl").exists())

    def test_rejects_bad_input(self):
        (self.dl / "notiz.txt").write_text("x")
        outside = fresh_dir("draussen")
        (outside / "x.stl").write_bytes(cube_stl())
        os.symlink(str(outside / "x.stl"), str(self.dl / "link.stl"))
        for name, target in (("notiz.txt", ""), ("link.stl", ""), ("fehlt.stl", ""), ("../draussen/x.stl", ""),
                             ("x.stl", "../draussen")):
            with self.assertRaises(downloads.DownloadError, msg=name):
                self.run_import(name, target=target)
        self.assertTrue((outside / "x.stl").exists())

    def test_target_symlink_out_of_library(self):
        outside = fresh_dir("draussen")
        os.symlink(str(outside), str(self.lib / "Raus"))
        (self.dl / "a.stl").write_bytes(cube_stl())
        with self.assertRaises(downloads.DownloadError):
            self.run_import("a.stl", target="Raus")
        self.assertTrue((self.dl / "a.stl").exists())


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = fresh_dir("server")
        cls.root = cls.base / "Sammlung"
        cls.root.mkdir()
        (cls.root / "Alt").mkdir()
        (cls.root / "Alt" / "Würfel.stl").write_bytes(cube_stl())
        cls.dl = cls.base / "Downloads"
        cls.dl.mkdir()
        cls.state = AppState(Config(cls.base / "config.json"))
        cls.state.downloads.clock = lambda: time.time() + 10
        cls.server = create_server(cls.state, "127.0.0.1", 0)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.state.open_library(str(cls.root))
        while cls.state.library.scanning or not cls.state.library.last_scan:
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.state.library.close()

    def call(self, path, data=None):
        req = urllib.request.Request(self.url + path, data=None if data is None else json.dumps(data).encode(),
                                     headers={"X-Print-Manager": "1", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                return res.status, json.loads(res.read() or b"{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_flow(self):
        status, res = self.call("/api/settings", {"downloads": {"folder": str(self.root / "Alt")}})
        self.assertEqual(status, 400)  # liegt in der Sammlung
        status, res = self.call("/api/settings", {"downloads": {"folder": str(self.dl), "notify": False}})
        self.assertEqual(status, 200, res)
        self.assertEqual(res["downloads"]["folder"], str(self.dl.resolve()))
        self.assertFalse(res["downloads"]["notify"])

        (self.dl / "Neu.stl").write_bytes(cube_stl(30))
        (self.dl / "Kopie.stl").write_bytes(cube_stl())
        status, res = self.call("/api/downloads")
        self.assertEqual(status, 200, res)
        files = {f["name"]: f for f in res["files"]}
        self.assertEqual(set(files), {"Neu.stl", "Kopie.stl"})
        self.assertEqual(files["Kopie.stl"]["dupe"], {"kind": "identisch", "path": "Alt/Würfel.stl"})
        self.assertIsNone(files["Neu.stl"]["dupe"])
        self.assertIn("Alt", res["targets"])
        self.assertEqual(res["target"], "MakerWorld")
        self.assertEqual(self.call("/api/downloads?brief=1")[1]["count"], 2)

        status, res = self.call("/api/downloads/import", {"names": ["Neu.stl", "Kopie.stl", "../x.stl"],
                                                          "target": "MakerWorld/Halter", "tags": "makerworld, neu"})
        self.assertEqual(status, 200, res)
        actions = {r["file"]: r["action"] for r in res["result"]}
        self.assertEqual(actions, {"Neu.stl": "neu", "Kopie.stl": "vorhanden", "../x.stl": "fehler"})
        self.assertFalse((self.dl / "Neu.stl").exists())
        self.assertTrue((self.root / "MakerWorld" / "Halter" / "Neu.stl").is_file())
        meta = self.state.library.get_meta("MakerWorld/Halter/Neu.stl")
        self.assertEqual(meta["tags"], ["makerworld", "neu"])
        self.assertEqual(self.state.config.downloads_target, "MakerWorld/Halter")

        status, res = self.call("/api/downloads/hide", {"name": "Kopie.stl"})
        self.assertEqual(status, 200, res)
        res = self.call("/api/downloads")[1]
        self.assertTrue(res["files"][0]["hidden"])
        self.assertEqual(self.call("/api/downloads?brief=1")[1]["count"], 0)
        self.call("/api/downloads/hide", {"name": "Kopie.stl", "hidden": False})
        self.assertEqual(self.call("/api/downloads?brief=1")[1]["count"], 1)

        self.assertEqual(self.call("/api/downloads/thumb?name=Kopie.stl")[0], 404)  # STL hat kein Bild
        self.assertEqual(self.call("/api/downloads/thumb?name=..%2Fx.stl")[0], 404)
        status, res = self.call("/api/downloads/import", {"names": ["Kopie.stl"], "target": "../raus"})
        self.assertEqual(status, 400)

        self.call("/api/settings", {"downloads": {"watch": False}})
        status, res = self.call("/api/downloads/import", {"names": ["Kopie.stl"]})
        self.assertEqual(status, 409)
        self.assertEqual(self.call("/api/downloads")[1]["files"], [])
        self.call("/api/settings", {"downloads": {"watch": True}})


if __name__ == "__main__":
    unittest.main()
