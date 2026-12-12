import base64
import json
import os
import shutil
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="pm-test-")
for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data")):
    os.environ[var] = os.path.join(TMP, sub)

from print_manager import extract  # noqa: E402
from print_manager.config import Config  # noqa: E402
from print_manager.library import Library, normalize_meta  # noqa: E402
from print_manager.server import AppState, create_server  # noqa: E402


def png(w=4, h=4, rgb=(255, 0, 0)):
    raw = b"".join(b"\0" + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def write_stl(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * 80 + struct.pack("<I", 0) + data)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=TMP))
        write_stl(self.root / "a" / "teil.stl", b"one")
        write_stl(self.root / "b.STL", b"two")
        write_stl(self.root / ".versteckt" / "c.stl")
        (self.root / "notiz.txt").write_text("x")
        self.lib = Library(str(self.root))
        self.lib.scan()

    def test_scan_finds_print_files_only(self):
        paths = sorted(f["path"] for f in self.lib.files())
        self.assertEqual(paths, ["a/teil.stl", "b.STL"])

    def test_meta_roundtrip_and_storage_in_library(self):
        meta = self.lib.update_meta("a/teil.stl", {"rating": 9, "notes": "gut", "tags": "PLA, Deko, pla", "printed": 1})
        self.assertEqual(meta["rating"], 5)
        self.assertEqual(meta["tags"], ["PLA", "Deko"])
        self.assertTrue(meta["printed"])
        stored = json.loads((self.root / ".print-manager" / "library.json").read_text())
        self.assertEqual(stored["files"]["a/teil.stl"]["notes"], "gut")
        # Neue Instanz liest gespeicherte Daten
        self.assertEqual(Library(str(self.root)).get_meta("a/teil.stl")["notes"], "gut")

    def test_add_tags_keeps_existing_tags(self):
        self.lib.update_meta("a/teil.stl", {"tags": ["PLA", "Deko"]})
        # Ein zweiter Tab/Rechner kennt nur den alten Stand und ergänzt trotzdem nur
        meta = self.lib.update_meta("a/teil.stl", {"add_tags": ["Werkstatt", "pla"]})
        self.assertEqual(meta["tags"], ["PLA", "Deko", "Werkstatt"])
        meta = self.lib.update_meta("a/teil.stl", {"add_tags": "Halter"})
        self.assertEqual(meta["tags"], ["PLA", "Deko", "Werkstatt", "Halter"])
        # Die andere Datei bleibt unberührt
        self.assertEqual(self.lib.get_meta("b.STL")["tags"], [])

    def test_remove_tags_removes_only_named_tag(self):
        self.lib.update_meta("a/teil.stl", {"tags": ["PLA", "Deko", "Werkstatt"]})
        meta = self.lib.update_meta("a/teil.stl", {"remove_tags": ["deko"]})
        self.assertEqual(meta["tags"], ["PLA", "Werkstatt"])
        meta = self.lib.update_meta("a/teil.stl", {"remove_tags": ["gibt es nicht"], "rating": 2})
        self.assertEqual(meta["tags"], ["PLA", "Werkstatt"])
        self.assertEqual(meta["rating"], 2)

    def test_add_tags_beyond_limit_fails_without_losing_tags(self):
        many = ["t%d" % i for i in range(30)]
        self.lib.update_meta("a/teil.stl", {"tags": many})
        with self.assertRaises(ValueError):
            self.lib.update_meta("a/teil.stl", {"add_tags": ["zu viel"]})
        self.assertEqual(self.lib.get_meta("a/teil.stl")["tags"], many)

    def test_clearing_meta_removes_entry(self):
        self.lib.update_meta("b.STL", {"rating": 3})
        self.lib.update_meta("b.STL", {"rating": 0})
        stored = json.loads((self.root / ".print-manager" / "library.json").read_text())
        self.assertNotIn("b.STL", stored["files"])

    def test_notes_follow_moved_file(self):
        self.lib.update_meta("a/teil.stl", {"notes": "wandert mit"})
        (self.root / "neu").mkdir()
        os.rename(self.root / "a" / "teil.stl", self.root / "neu" / "umbenannt.stl")
        self.lib.scan()
        self.assertEqual(self.lib.get_meta("neu/umbenannt.stl")["notes"], "wandert mit")
        self.assertEqual(self.lib.get_meta("a/teil.stl")["notes"], "")

    def test_resolve_blocks_path_traversal(self):
        with self.assertRaises(PermissionError):
            self.lib.resolve("../etc/passwd")
        with self.assertRaises(PermissionError):
            self.lib.resolve("/etc/passwd")

    def test_normalize_meta(self):
        self.assertEqual(normalize_meta({"rating": "x"}), {"rating": 0})
        self.assertEqual(normalize_meta({"rating": -3}), {"rating": 0})
        self.assertEqual(normalize_meta({"unbekannt": 1}), {})


class ExtractTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=TMP))

    def test_gcode_thumbnail_and_info(self):
        b64 = base64.b64encode(png(16, 16)).decode()
        lines = ["; generated by PrusaSlicer 2.8.1 on 2026-01-01 at 10:00:00 UTC",
                 "; thumbnail begin 16x16 %d" % len(b64)]
        lines += ["; " + b64[i:i + 78] for i in range(0, len(b64), 78)]
        lines += ["; thumbnail end", "G1 X1 Y1", "; filament used [g] = 4.20",
                  "; estimated printing time (normal mode) = 1h 5m", "; filament_type = PLA"]
        p = self.dir / "t.gcode"
        p.write_text("\n".join(lines) + "\n")
        self.assertEqual(extract.embedded_thumbnail(p, ".gcode"), png(16, 16))
        info = extract.file_details(p, "gcode")
        self.assertEqual(info["Slicer"], "PrusaSlicer 2.8.1")
        self.assertEqual(info["Druckzeit"], "1h 5m")
        self.assertEqual(info["Filament (g)"], "4.20")
        self.assertEqual(info["Material"], "PLA")

    def test_cura_time(self):
        p = self.dir / "c.gcode"
        p.write_text(";FLAVOR:Marlin\n;TIME:3725\n;Filament used: 1.5m\n;Layer height: 0.12\n")
        info = extract.file_details(p, "gcode")
        self.assertEqual(info["Druckzeit"], "1h 2m")
        self.assertEqual(info["Schichthöhe"], "0.12 mm")

    def test_3mf_thumbnail(self):
        p = self.dir / "m.3mf"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       '<Relationship Target="/Metadata/thumbnail.png" Id="r1" '
                       'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"/></Relationships>')
            z.writestr("Metadata/thumbnail.png", png())
            z.writestr("3D/3dmodel.model", '<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" unit="millimeter">'
                       '<metadata name="Title">Test</metadata><resources/><build/></model>')
        self.assertEqual(extract.embedded_thumbnail(p, "3mf"), png())
        self.assertEqual(extract.file_details(p, "3mf")["Titel"], "Test")

    def test_bgcode_thumbnail_and_meta(self):
        p = self.dir / "b.bgcode"
        img = png(8, 8)
        meta = b"filament used [g]=12.5\nfilament_type=PETG\n"
        comp = zlib.compress(meta)
        with open(p, "wb") as fh:
            fh.write(b"GCDE" + struct.pack("<IH", 1, 1))
            fh.write(struct.pack("<HHI", 5, 0, len(img)) + struct.pack("<HHH", 0, 8, 8) + img + b"\0" * 4)
            fh.write(struct.pack("<HHII", 4, 1, len(meta), len(comp)) + struct.pack("<H", 0) + comp + b"\0" * 4)
        self.assertEqual(extract.embedded_thumbnail(p, "bgcode"), img)
        info = extract.file_details(p, "bgcode")
        self.assertEqual(info["Filament (g)"], "12.5")
        self.assertEqual(info["Material"], "PETG")

    def test_broken_files_do_not_crash(self):
        p = self.dir / "kaputt.3mf"
        p.write_bytes(b"kein zip")
        self.assertIsNone(extract.embedded_thumbnail(p, "3mf"))
        self.assertEqual(extract.file_details(p, "3mf"), {})


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(dir=TMP))
        write_stl(cls.root / "x" / "teil.stl")
        config = Config(Path(TMP) / "server-config.json")
        cls.state = AppState(config)
        cls.server = create_server(cls.state, "127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def req(self, path, data=None, headers=None, method=None):
        url = "http://127.0.0.1:%d%s" % (self.port, path)
        h = {"X-Print-Manager": "1"} if data is not None or method == "POST" else {}
        h.update(headers or {})
        body = json.dumps(data).encode() if isinstance(data, dict) else data
        r = urllib.request.Request(url, data=body, headers=h, method=method)
        try:
            with urllib.request.urlopen(r, timeout=5) as res:
                return res.status, res.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_flow(self):
        status, body = self.req("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Print Manager", body)
        status, _ = self.req("/api/files")
        self.assertEqual(status, 409)  # noch keine Bibliothek

        status, _ = self.req("/api/library", {"path": str(self.root)})
        self.assertEqual(status, 200)
        for _ in range(50):
            if not self.state.library.scanning and self.state.library.last_scan:
                break
            threading.Event().wait(0.05)
        files = json.loads(self.req("/api/files")[1])["files"]
        self.assertEqual([f["path"] for f in files], ["x/teil.stl"])

        status, body = self.req("/api/meta?path=x/teil.stl", {"rating": 4, "notes": "Hallo"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["meta"]["rating"], 4)

        self.assertEqual(self.req("/api/thumb?path=x/teil.stl")[0], 404)
        self.assertEqual(self.req("/api/thumb?path=x/teil.stl", png(), {"Content-Type": "image/png"})[0], 200)
        status, body = self.req("/api/thumb?path=x/teil.stl")
        self.assertEqual((status, body), (200, png()))
        self.assertEqual(self.req("/api/thumb?path=x/teil.stl", b"GIF89a", {"Content-Type": "image/png"})[0], 400)

        self.assertEqual(self.req("/api/file?path=../../etc/passwd")[0], 403)
        self.assertEqual(self.req("/static/../server.py")[0], 404)

    def test_all_frontend_modules_are_served(self):
        # Jede Datei der Import-Map bzw. jeder Import muss ausgeliefert werden
        import re
        static = Path(__file__).resolve().parent.parent / "print_manager" / "static"
        html = (static / "index.html").read_text()
        urls = set(re.findall(r'"(/static/[^"]+\.(?:js|css|svg))"', html))
        urls |= set(re.findall(r'(?:src|href)="(/static/[^"]+)"', html))
        urls.add("/static/vendor/three/build/three.module.js")
        urls.add("/static/vendor/three/build/three.core.js")
        for js in static.rglob("*.js"):
            for imp in re.findall(r"from '(\.{1,2}/[^']+)'", js.read_text()):
                target = (js.parent / imp).resolve()
                urls.add("/static/" + target.relative_to(static).as_posix())
        for url in sorted(urls):
            self.assertEqual(self.req(url)[0], 200, url)

    def test_csrf_and_host_protection(self):
        status, _ = self.req("/api/rescan", b"", headers={"X-Print-Manager": "0"}, method="POST")
        self.assertEqual(status, 403)
        status, _ = self.req("/api/state", headers={"Host": "evil.example:80"})
        self.assertEqual(status, 403)


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
