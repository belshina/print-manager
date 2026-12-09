"""Tests für M1 (Index) und M2 (Finden)."""

import hashlib
import json
import math
import os
import shutil
import struct
import tempfile
import threading
import time
import unittest
import urllib.request
import zipfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="pm-index-test-")
for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data")):
    os.environ[var] = os.path.join(TMP, sub)

from print_manager import index as index_mod  # noqa: E402
from print_manager.config import Config  # noqa: E402
from print_manager.finder import filter_files, fits_in, parse_box  # noqa: E402
from print_manager.geometry import GeometryError, model_stats  # noqa: E402
from print_manager.index import Index  # noqa: E402
from print_manager.library import Library  # noqa: E402
from print_manager.server import AppState, create_server  # noqa: E402

NS = 'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"'
NS_P = 'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"'


# ------------------------------------------------------------------ Testdaten
def box_mesh(sx, sy, sz, ox=0.0, oy=0.0, oz=0.0):
    """Quader mit nach außen zeigenden Dreiecken (12 Stück)."""
    v = [(ox + x * sx, oy + y * sy, oz + z * sz) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
    f = [(0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4),
         (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5)]
    return v, f


def write_binary_stl(path, v, f):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"solid-but-binary".ljust(80, b"\0") + struct.pack("<I", len(f)))
        for t in f:
            fh.write(struct.pack("<3f", 0, 0, 0))
            for i in t:
                fh.write(struct.pack("<3f", *v[i]))
            fh.write(b"\0\0")


def write_ascii_stl(path, v, f, name="teil"):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["solid " + name]
    for t in f:
        lines += [" facet normal 0 0 0", "  outer loop"]
        lines += ["   vertex %r %r %r" % v[i] for i in t]
        lines += ["  endloop", " endfacet"]
    lines.append("endsolid " + name)
    path.write_text("\n".join(lines) + "\n")


def mesh_xml(v, f):
    return ("<mesh><vertices>" + "".join('<vertex x="%r" y="%r" z="%r"/>' % p for p in v)
            + "</vertices><triangles>" + "".join('<triangle v1="%d" v2="%d" v3="%d"/>' % t for t in f)
            + "</triangles></mesh>")


def write_3mf(path, model_xml, extra=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("_rels/.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="r0" '
                   'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", model_xml)
        for name, data in (extra or {}).items():
            z.writestr(name, data)


ROT_Z_90 = "0 1 0 -1 0 0 0 0 1 0 0 0"  # x' = -y, y' = x (Zeilenvektor-Konvention von 3MF)


def multi_object_3mf(path, designer="", title=""):
    """Zwei Objekte: ein Quader direkt, ein zweiter über eine Komponente in einer
    anderen Modelldatei (Production Extension), um 90° gedreht und verschoben."""
    v, f = box_mesh(10, 20, 30)
    sub = ('<?xml version="1.0"?><model unit="millimeter" %s><resources>'
           '<object id="7" type="model">%s</object></resources><build/></model>') % (NS, mesh_xml(v, f))
    meta = ""
    if title:
        meta += '<metadata name="Title">%s</metadata>' % title
    if designer:
        meta += '<metadata name="Designer">%s</metadata>' % designer
    main = ('<?xml version="1.0"?><model unit="millimeter" %s %s>%s<resources>'
            '<object id="1" type="model">%s</object>'
            '<object id="2" type="model"><components>'
            '<component p:path="/3D/Objects/sub.model" objectid="7" transform="%s"/>'
            '</components></object></resources>'
            '<build><item objectid="1"/><item objectid="2" transform="1 0 0 0 1 0 0 0 1 50 0 0"/></build>'
            '</model>') % (NS, NS_P, meta, mesh_xml(v, f), ROT_Z_90)
    write_3mf(path, main, {"3D/Objects/sub.model": sub})


def file_fingerprint(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file() and ".print-manager" not in p.parts:
            st = p.stat()
            out[str(p)] = (hashlib.sha1(p.read_bytes()).hexdigest(), st.st_size, st.st_mtime_ns)
    return out


# ------------------------------------------------------------------ Geometrie
class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=TMP))

    def assertBox(self, res, size, volume, area, triangles, objects=1):
        for got, want in zip(res["size"], size):
            self.assertAlmostEqual(got, want, places=3)
        self.assertAlmostEqual(res["volume"], volume, places=2)
        self.assertAlmostEqual(res["area"], area, places=2)
        self.assertEqual(res["triangles"], triangles)
        self.assertEqual(res["objects"], objects)

    def test_binary_stl(self):
        p = self.dir / "b.stl"
        write_binary_stl(p, *box_mesh(10, 20, 30, 5, -7, 2))
        # Kopf beginnt mit "solid" und ist trotzdem binär
        self.assertBox(model_stats(p, "stl"), [10, 20, 30], 6000, 2200, 12)

    def test_ascii_stl(self):
        p = self.dir / "a.stl"
        write_ascii_stl(p, *box_mesh(10, 20, 30))
        self.assertBox(model_stats(p, "stl"), [10, 20, 30], 6000, 2200, 12)

    def test_ascii_stl_with_two_solids(self):
        p = self.dir / "zwei.stl"
        v1, f1 = box_mesh(10, 10, 10)
        v2, f2 = box_mesh(10, 10, 10, 20, 0, 0)
        write_ascii_stl(p, v1, f1, "a")
        with open(p, "a") as fh:
            fh.write(Path(self._ascii(v2, f2)).read_text())
        self.assertBox(model_stats(p, "stl"), [30, 10, 10], 2000, 1200, 24, objects=2)

    def _ascii(self, v, f):
        q = self.dir / "tmp.stl"
        write_ascii_stl(q, v, f, "b")
        return q

    def test_3mf_multiple_objects_and_transforms(self):
        p = self.dir / "multi.3mf"
        multi_object_3mf(p)
        # Objekt 1: x 0..10, y 0..20, z 0..30
        # Objekt 2: gedreht → x -20..0, y 0..10, dann +50 → x 30..50
        self.assertBox(model_stats(p, "3mf"), [50, 20, 30], 12000, 4400, 24, objects=2)

    def test_3mf_units_and_nested_transform(self):
        v, f = box_mesh(1, 2, 3)
        xml = ('<model unit="centimeter" %s><resources><object id="1" type="model">%s</object>'
               '<object id="2" type="model"><components><component objectid="1" transform="2 0 0 0 2 0 0 0 2 0 0 0"/>'
               '</components></object></resources><build><item objectid="2" transform="%s"/></build></model>'
               % (NS, mesh_xml(v, f), ROT_Z_90))
        p = self.dir / "cm.3mf"
        write_3mf(p, xml)
        # 1×2×3 cm, ×2 skaliert, um 90° gedreht → 40 × 20 × 60 mm
        self.assertBox(model_stats(p, "3mf"), [40, 20, 60], 48000, 2 * (800 + 2400 + 1200), 12)

    def test_obj_is_y_up_like_viewer(self):
        v, f = box_mesh(30, 20, 10)
        p = self.dir / "h.obj"
        p.write_text("".join("v %r %r %r\n" % x for x in v)
                     + "".join("f %d %d %d\n" % tuple(i + 1 for i in t) for t in f))
        res = model_stats(p, "obj")
        self.assertEqual(res["size"], [30, 10, 20])  # Höhe = Datei-Y, wie im Viewer
        self.assertAlmostEqual(res["volume"], 6000, places=3)

    def test_broken_files_raise_geometry_error(self):
        cases = {}
        v, f = box_mesh(1, 1, 1)
        p = self.dir / "kurz.stl"
        write_binary_stl(p, v, f)
        p.write_bytes(p.read_bytes()[:-60])  # abgeschnitten, aber Kopf sagt 12 Dreiecke
        cases["kurz.stl"] = "stl"
        (self.dir / "kaputt.3mf").write_bytes(b"PK\x03\x04 kein echtes zip")
        cases["kaputt.3mf"] = "3mf"
        (self.dir / "halb.stl").write_text("solid x\n facet normal 0 0 0\n outer loop\n vertex 1 2 3\n vertex 1 2\n")
        cases["halb.stl"] = "stl"
        write_3mf(self.dir / "index.3mf", '<model %s><resources><object id="1"><mesh><vertices>'
                  '<vertex x="0" y="0" z="0"/></vertices><triangles><triangle v1="0" v2="5" v3="9"/>'
                  '</triangles></mesh></object></resources><build><item objectid="1"/></build></model>' % NS)
        cases["index.3mf"] = "3mf"
        write_3mf(self.dir / "xml.3mf", "<model><resources><object")
        cases["xml.3mf"] = "3mf"
        write_3mf(self.dir / "leer.3mf", "<model %s><resources/><build/></model>" % NS)
        cases["leer.3mf"] = "3mf"
        (self.dir / "nan.obj").write_text("v nan 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        cases["nan.obj"] = "obj"
        for name, ext in cases.items():
            with self.subTest(name), self.assertRaises(GeometryError):
                model_stats(self.dir / name, ext)

    def test_zip_bomb_is_rejected(self):
        p = self.dir / "bombe.3mf"
        write_3mf(p, "<model>" + " " * (12 * 1024 * 1024) + "</model>")
        with self.assertRaises(GeometryError) as ctx:
            model_stats(p, "3mf")
        self.assertIn("Kompression", str(ctx.exception))


# ------------------------------------------------------------------ Index (M1)
class IndexTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=TMP))
        write_binary_stl(self.root / "bin.stl", *box_mesh(10, 20, 30))
        write_ascii_stl(self.root / "sub" / "ascii.stl", *box_mesh(5, 5, 5))
        multi_object_3mf(self.root / "multi.3mf", designer="Erika Muster")
        (self.root / "defekt.stl").write_bytes(b"\0" * 80 + struct.pack("<I", 1000) + b"\1" * 100)
        (self.root / "teil.step").write_text("ISO-10303-21;")
        self.db = Path(tempfile.mkdtemp(dir=TMP)) / "idx.sqlite"
        self.lib = Library(str(self.root), index_path=self.db)

    def tearDown(self):
        self.lib.close()

    def by_path(self):
        return {f["path"]: f for f in self.lib.files()}

    def test_first_scan_indexes_everything_and_survives_broken_file(self):
        self.lib.scan()
        run = self.lib.index.last_run
        self.assertEqual(run["computed"], 5)
        self.assertEqual(run["errors"], 1)
        files = self.by_path()
        self.assertEqual(files["bin.stl"]["index"]["dims"], [10, 20, 30])
        self.assertAlmostEqual(files["bin.stl"]["index"]["volume"], 6000, places=2)
        self.assertEqual(files["sub/ascii.stl"]["index"]["dims"], [5, 5, 5])
        multi = files["multi.3mf"]["index"]
        self.assertEqual((multi["dims"], multi["objects"], multi["designer"]), ([50, 20, 30], 2, "Erika Muster"))
        self.assertEqual(files["defekt.stl"]["index"]["status"], "error")
        self.assertIn("abgeschnitten", files["defekt.stl"]["index"]["error"])
        self.assertEqual(files["teil.step"]["index"]["status"], "nogeometry")
        # SHA-1 für jede Datei (Grundlage für die Dublettensuche in M3)
        self.assertEqual(files["bin.stl"]["index"]["sha1"],
                         hashlib.sha1((self.root / "bin.stl").read_bytes()).hexdigest())
        self.assertTrue(all(f["index"]["sha1"] for f in files.values()))

    def test_second_scan_without_changes_computes_nothing(self):
        self.lib.scan()
        calls = []
        original = index_mod.analyse_file

        def counting(path, ext):
            calls.append(path)
            return original(path, ext)

        index_mod.analyse_file = counting
        try:
            self.lib.scan()
            self.assertEqual(calls, [])
            self.assertEqual(self.lib.index.last_run, {"computed": 0, "unchanged": 5, "removed": 0, "errors": 0})
            # Auch eine neue Library-Instanz (Programmneustart) rechnet nichts neu
            self.lib.close()
            self.lib = Library(str(self.root), index_path=self.db)
            self.lib.scan()
            self.assertEqual(calls, [])

            # Nur die geänderte Datei wird neu berechnet, gelöschte verschwinden
            write_binary_stl(self.root / "bin.stl", *box_mesh(11, 20, 30))
            os.utime(self.root / "bin.stl", ns=(time.time_ns(), time.time_ns() + 10 ** 9))
            (self.root / "teil.step").unlink()
            self.lib.scan()
            self.assertEqual([p.name for p in calls], ["bin.stl"])
            self.assertEqual(self.lib.index.last_run["removed"], 1)
            self.assertEqual(self.by_path()["bin.stl"]["index"]["dims"], [11, 20, 30])
        finally:
            index_mod.analyse_file = original

    def test_original_files_are_never_modified(self):
        before = file_fingerprint(self.root)
        self.lib.scan()
        self.lib.scan()
        self.lib.update_meta("bin.stl", {"rating": 5, "notes": "x"})
        self.assertEqual(file_fingerprint(self.root), before)
        # Der Index liegt nicht im Speicherort
        self.assertFalse(any(p.suffix == ".sqlite" for p in self.root.rglob("*")))

    def test_corrupt_index_is_rebuilt(self):
        self.lib.scan()
        self.lib.close()
        self.db.write_bytes(b"das ist keine datenbank" * 100)
        for suffix in ("-wal", "-shm"):
            Path(str(self.db) + suffix).unlink(missing_ok=True)
        self.lib = Library(str(self.root), index_path=self.db)
        self.lib.scan()
        self.assertEqual(self.lib.index.last_run["computed"], 5)

    def test_index_version_change_triggers_rebuild(self):
        self.lib.scan()
        self.lib.close()
        old = index_mod.INDEX_VERSION
        index_mod.INDEX_VERSION = old + 1
        try:
            self.lib = Library(str(self.root), index_path=self.db)
            self.lib.scan()
            self.assertEqual(self.lib.index.last_run["computed"], 5)
        finally:
            index_mod.INDEX_VERSION = old

    def test_moved_file_keeps_notes_via_index_hash(self):
        self.lib.scan()
        self.lib.update_meta("bin.stl", {"notes": "wandert"})
        os.rename(self.root / "bin.stl", self.root / "sub" / "neu.stl")
        self.lib.scan()
        self.assertEqual(self.lib.get_meta("sub/neu.stl")["notes"], "wandert")


# ------------------------------------------------------------------ Finden (M2)
class FinderTests(unittest.TestCase):
    def test_parse_box(self):
        self.assertEqual(parse_box("200x200x100"), [200, 200, 100])
        self.assertEqual(parse_box("200 × 150,5 × 10"), [200, 150.5, 10])
        self.assertIsNone(parse_box("200x200"))
        self.assertIsNone(parse_box("0x1x1"))

    def test_fit_ignores_orientation(self):
        model = [100, 20, 10]
        self.assertTrue(fits_in(model, [15, 120, 30]))   # liegend/gedreht passt es
        self.assertTrue(fits_in(model, [10, 20, 100]))   # exakt, andere Achsenreihenfolge
        self.assertFalse(fits_in(model, [15, 90, 30]))   # zu kurz
        self.assertFalse(fits_in(model, [9.9, 120, 30]))  # zu schmal
        self.assertFalse(fits_in(None, [1, 1, 1]))

    def test_p1s_marking(self):
        p1s = [256, 256, 256]
        self.assertTrue(fits_in([250, 250, 250], p1s))
        self.assertTrue(fits_in([256, 100, 10], p1s))
        self.assertFalse(fits_in([257, 10, 10], p1s))
        self.assertFalse(fits_in([10, 300, 10], p1s))  # zu groß, egal wie gedreht

    def test_fit_filter_with_rotated_3mf(self):
        """Das 3MF-Teil ist durch eine Transformation gedreht; gefiltert wird mit
        den Maßen nach der Drehung, und die Ausrichtung des Suchraums ist egal."""
        root = Path(tempfile.mkdtemp(dir=TMP))
        v, f = box_mesh(100, 20, 10)
        write_3mf(root / "a1.3mf", '<model %s><resources><object id="1" type="model">%s</object></resources>'
                  '<build><item objectid="1" transform="%s"/></build></model>' % (NS, mesh_xml(v, f), ROT_Z_90))
        write_binary_stl(root / "gross.stl", *box_mesh(300, 10, 10))
        lib = Library(str(root), index_path=Path(tempfile.mkdtemp(dir=TMP)) / "i.sqlite")
        try:
            lib.scan()
            files = lib.files()
            dims = {f["path"]: f["index"]["dims"] for f in files}
            self.assertEqual(dims["a1.3mf"], [20, 100, 10])  # nach der Drehung
            names = lambda fit: [f["path"] for f in filter_files(files, fit=fit)]  # noqa: E731
            self.assertEqual(names("120x15x30"), ["a1.3mf"])
            self.assertEqual(names("30 x 120 x 15"), ["a1.3mf"])
            self.assertEqual(names("90x15x30"), [])
            self.assertEqual(names("310x20x20"), ["a1.3mf", "gross.stl"])
        finally:
            lib.close()

    def test_meaningless_name_found_by_designer_title_or_dims(self):
        """Abnahme M2: Modell mit nichtssagendem Dateinamen wird gefunden."""
        root = Path(tempfile.mkdtemp(dir=TMP))
        multi_object_3mf(root / "x7f3a.3mf", designer="Erika Muster", title="Kabelhalter")
        write_binary_stl(root / "anderes.stl", *box_mesh(80, 80, 80))
        lib = Library(str(root), index_path=Path(tempfile.mkdtemp(dir=TMP)) / "i.sqlite")
        try:
            lib.scan()
            files = lib.files()
            find = lambda **kw: [f["path"] for f in filter_files(files, **kw)]  # noqa: E731
            self.assertEqual(find(query="muster"), ["x7f3a.3mf"])
            self.assertEqual(find(query="kabelhalter erika"), ["x7f3a.3mf"])
            self.assertEqual(find(fit="55x25x35"), ["x7f3a.3mf"])
            self.assertEqual(find(query="nichtvorhanden"), [])
        finally:
            lib.close()


# ------------------------------------------------------------------ API
class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(dir=TMP))
        multi_object_3mf(cls.root / "x7f3a.3mf", designer="Erika Muster")
        write_binary_stl(cls.root / "riesig.stl", *box_mesh(400, 10, 10))
        cls.state = AppState(Config(Path(TMP) / "api-config.json"))
        cls.server = create_server(cls.state, "127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.state.open_library(str(cls.root), save=False)
        for _ in range(200):
            if cls.state.library.last_scan:
                break
            time.sleep(0.02)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.state.library.close()

    def get(self, path):
        with urllib.request.urlopen("http://127.0.0.1:%d%s" % (self.port, path), timeout=5) as r:
            return json.load(r)

    def post(self, path, data):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), data=json.dumps(data).encode(),
                                     headers={"X-Print-Manager": "1", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_files_contain_index_and_filters_work(self):
        files = self.get("/api/files")["files"]
        self.assertEqual({f["path"]: f["index"]["dims"] for f in files},
                         {"x7f3a.3mf": [50, 20, 30], "riesig.stl": [400, 10, 10]})
        self.assertEqual([f["path"] for f in self.get("/api/files?q=muster")["files"]], ["x7f3a.3mf"])
        self.assertEqual([f["path"] for f in self.get("/api/files?fit=30x60x25")["files"]], ["x7f3a.3mf"])
        details = self.get("/api/details?path=x7f3a.3mf")
        self.assertEqual(details["index"]["objects"], 2)

    def test_state_reports_progress_and_printer(self):
        st = self.get("/api/state")
        self.assertEqual(st["progress"]["phase"], "idle")
        self.assertEqual(st["last_index"]["computed"], 2)
        self.assertEqual(st["printer"], {"name": "P1S", "x": 256, "y": 256, "z": 256})

    def test_printer_settings(self):
        status, res = self.post("/api/settings", {"printer": {"name": "A1 mini", "x": 180, "y": 180, "z": 180}})
        self.assertEqual(status, 200)
        self.assertEqual(res["printer"]["x"], 180)
        status, res = self.post("/api/settings", {"printer": {"x": -5}})
        self.assertEqual(status, 400)
        status, res = self.post("/api/settings", {"printer": {"name": "P1S", "x": 256, "y": 256, "z": 256}})
        self.assertEqual(status, 200)


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
