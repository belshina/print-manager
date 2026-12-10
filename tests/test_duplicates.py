"""Tests für M3 (Dubletten)."""

import json
import math
import os
import random
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from tests.test_index import NS, TMP, file_fingerprint, mesh_xml, write_3mf, write_ascii_stl, write_binary_stl

from print_manager import library as library_mod
from print_manager.config import Config
from print_manager.duplicates import DuplicateError, merge_meta
from print_manager.library import Library
from print_manager.server import AppState, create_server


def bracket(scale=1.0, hole=3.0):
    """Unregelmäßiger Körper ohne Symmetrie (verzerrte Kugel mit Nase)."""
    n, m = 12, 16

    def p(i, j):
        t, f = math.pi * i / n, 2 * math.pi * j / m
        nose = hole if (i, j % m) == (4, 3) else 0
        return (scale * (14 * math.sin(t) * math.cos(f) + nose), scale * (20 * math.sin(t) * math.sin(f)),
                scale * (26 * math.cos(t) + nose / 2))

    v, f = [], []
    for i in range(n + 1):
        for j in range(m):
            v.append(p(i, j))
    for i in range(n):
        for j in range(m):
            a, b, c, d = i * m + j, (i + 1) * m + j, (i + 1) * m + (j + 1) % m, i * m + (j + 1) % m
            if i < n - 1:
                f.append((a, b, c))
            if i > 0:
                f.append((a, c, d))
    return v, f


def rotated(mesh, a=0.7, b=1.1, shift=80.0, seed=1):
    v, f = mesh
    out = []
    for x, y, z in v:
        x, y = math.cos(a) * x - math.sin(a) * y, math.sin(a) * x + math.cos(a) * y
        y, z = math.cos(b) * y - math.sin(b) * z, math.sin(b) * y + math.cos(b) * z
        out.append((x + shift, y - shift, z + shift))
    f = list(f)
    random.Random(seed).shuffle(f)
    return out, f


def mirrored(mesh):
    v, f = mesh
    return [(-x, y, z) for x, y, z in v], [(a, c, b) for a, b, c in f]


def simple_3mf(path, mesh, note=""):
    write_3mf(path, '<model unit="millimeter" %s><metadata name="Title">%s</metadata><resources>'
                    '<object id="1" type="model">%s</object></resources><build><item objectid="1"/></build></model>'
              % (NS, note, mesh_xml(*mesh)))


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=TMP))
        self.lib = Library(str(self.root))
        self.addCleanup(lambda: self.lib.close())

    def groups(self, kind=None, scan=True):
        if scan:
            self.lib.scan()
        return [g["paths"] for g in self.lib.duplicates() if kind in (None, g["kind"])]


class DetectionTests(Base):
    def test_identical(self):
        write_binary_stl(self.root / "a.stl", *bracket())
        write_binary_stl(self.root / "kopien" / "anderer name.stl", *bracket())
        self.assertEqual(self.groups("identical"), [["a.stl", "kopien/anderer name.stl"]])
        self.assertEqual(len(self.groups()), 1)

    def test_identical_without_geometry_and_empty_files(self):
        for name in ("a.step", "b.step"):
            (self.root / name).write_bytes(b"ISO-10303-21;")
        for name in ("leer1.scad", "leer2.scad"):
            (self.root / name).write_bytes(b"")
        self.assertEqual(self.groups(), [["a.step", "b.step"]])

    def test_rotated_ascii_and_3mf_are_same_shape(self):
        write_binary_stl(self.root / "a.stl", *bracket())
        write_binary_stl(self.root / "gedreht.stl", *rotated(bracket()))
        write_ascii_stl(self.root / "text.stl", *bracket())
        simple_3mf(self.root / "projekt.3mf", bracket())
        self.lib.scan()
        group, = self.lib.duplicates()
        self.assertEqual(group["kind"], "shape")
        self.assertEqual({f["path"]: f["rotated"] for f in group["files"]},
                         {"a.stl": False, "gedreht.stl": True, "text.stl": False, "projekt.3mf": False})

    def test_mirrored_is_only_a_suspicion(self):
        write_binary_stl(self.root / "links.stl", *bracket())
        write_binary_stl(self.root / "rechts.stl", *mirrored(bracket()))
        self.assertEqual(self.groups("shape"), [["links.stl", "rechts.stl"]])
        self.assertEqual(self.groups("identical"), [])

    def test_small_design_change_is_no_duplicate(self):
        write_binary_stl(self.root / "v1.stl", *bracket(hole=3.0))
        write_binary_stl(self.root / "v2.stl", *bracket(hole=3.05))
        self.assertEqual(self.groups(), [])

    def test_scaled(self):
        write_binary_stl(self.root / "gross.stl", *bracket(1.05))
        write_binary_stl(self.root / "a.stl", *bracket())
        write_binary_stl(self.root / "a-kopie.stl", *bracket())
        self.lib.scan()
        identical, scaled = self.lib.duplicates()
        self.assertEqual(identical["paths"], ["a-kopie.stl", "a.stl"])
        self.assertEqual((scaled["kind"], [f["scale"] for f in scaled["files"]]), ("scaled", [1.0, 1.05]))

    def test_scaled_is_found_if_a_rotated_copy_comes_first(self):
        write_binary_stl(self.root / "a-gedreht.stl", *rotated(bracket()))
        write_binary_stl(self.root / "b.stl", *bracket())
        write_binary_stl(self.root / "c-gross.stl", *bracket(1.5))
        self.assertEqual(self.groups("scaled"), [["b.stl", "c-gross.stl"]])

    def test_symlink_is_no_duplicate(self):
        write_binary_stl(self.root / "a.stl", *bracket())
        os.symlink("a.stl", str(self.root / "link.stl"))
        self.assertEqual(self.groups(), [])


class IgnoreTests(Base):
    def test_decision_survives_rename_and_index_rebuild_but_not_a_new_copy(self):
        write_binary_stl(self.root / "links.stl", *bracket())
        write_binary_stl(self.root / "rechts.stl", *mirrored(bracket()))
        self.lib.scan()
        self.lib.ignore_duplicates(["links.stl", "rechts.stl"])
        (self.root / "links.stl").rename(self.root / "halter links.stl")
        self.lib.close()
        self.lib.index.db_path.unlink()
        self.lib = Library(str(self.root))
        self.lib.scan()
        self.assertEqual([g["ignored"] for g in self.lib.duplicates()], [True])
        write_binary_stl(self.root / "neu.stl", *bracket())
        self.lib.scan()
        self.assertEqual([g["ignored"] for g in self.lib.duplicates()], [False])

    def test_can_be_taken_back(self):
        write_binary_stl(self.root / "a.stl", *bracket())
        write_binary_stl(self.root / "b.stl", *bracket())
        self.lib.scan()
        for value in (True, False):
            self.lib.ignore_duplicates(["a.stl", "b.stl"], value)
            self.assertEqual([g["ignored"] for g in self.lib.duplicates()], [value])


class TrashTests(Base):
    def setUp(self):
        super().setUp()
        for name in ("a.stl", "alt/a.stl", "alt/b.stl"):
            write_binary_stl(self.root / name, *bracket())
        write_binary_stl(self.root / "anderes.stl", *bracket(hole=9))
        self.lib.scan()
        self.lib.update_meta("a.stl", {"notes": "PLA gut", "tags": ["Halter"]})
        self.lib.update_meta("alt/a.stl", {"notes": "PETG besser", "tags": ["halter", "Auto"], "rating": 4, "printed": True})

    def test_discard_merges_and_restore_undoes_everything(self):
        files = file_fingerprint(self.root)
        meta = {rel: self.lib.get_meta(rel) for rel in ("a.stl", "alt/a.stl", "alt/b.stl")}
        res = self.lib.discard_duplicates("a.stl", ["alt/a.stl", "alt/b.stl"])
        self.assertFalse((self.root / "alt" / "a.stl").exists())
        merged = self.lib.get_meta("a.stl")
        self.assertEqual(merged["notes"], "PLA gut\n\nAus alt/a.stl:\nPETG besser")
        self.assertEqual((merged["tags"], merged["rating"], merged["printed"]), (["Halter", "Auto"], 4, True))
        self.assertEqual({f["path"] for f in self.lib.files()}, {"a.stl", "anderes.stl"})
        self.lib.scan()  # Papierkorb wird nicht mit eingelesen
        self.assertEqual({f["path"] for f in self.lib.files()}, {"a.stl", "anderes.stl"})
        self.assertEqual([len(e["files"]) for e in self.lib.trash.entries()], [2])

        self.lib.restore_trash(res["id"])
        self.lib.scan()
        self.assertEqual(file_fingerprint(self.root), files)
        self.assertEqual({rel: self.lib.get_meta(rel) for rel in meta}, meta)
        self.assertEqual(self.lib.trash.entries(), [])
        self.assertEqual(list(self.lib.trash.dir.iterdir()), [])

    def test_restore_keeps_later_edits_and_never_overwrites(self):
        res = self.lib.discard_duplicates("a.stl", ["alt/a.stl"])
        self.lib.update_meta("a.stl", {"notes": "neu geschrieben"})
        (self.root / "alt" / "a.stl").write_bytes(b"etwas anderes")
        self.assertEqual(self.lib.restore_trash(res["id"]), [("alt/a.stl", "alt/a (wiederhergestellt).stl")])
        self.assertEqual((self.root / "alt" / "a.stl").read_bytes(), b"etwas anderes")
        self.assertEqual(self.lib.get_meta("a.stl")["notes"], "neu geschrieben")
        self.assertEqual(self.lib.get_meta("alt/a (wiederhergestellt).stl")["notes"], "PETG besser")

    def test_failed_move_is_rolled_back(self):
        files, meta = file_fingerprint(self.root), self.lib.get_meta("a.stl")
        real, calls = library_mod.move_file, []

        def failing(src, dst):
            calls.append(src)
            if len(calls) == 2:
                raise PermissionError(13, "kein Zugriff")
            real(src, dst)

        with mock.patch.object(library_mod, "move_file", failing):
            with self.assertRaises(DuplicateError):
                self.lib.discard_duplicates("a.stl", ["alt/a.stl", "alt/b.stl"])
        self.assertEqual(file_fingerprint(self.root), files)
        self.assertEqual(self.lib.get_meta("a.stl"), meta)

    def test_refuses_unsafe_requests(self):
        files = file_fingerprint(self.root)
        for keep, remove in (("a.stl", ["anderes.stl"]), ("a.stl", ["a.stl"]), ("a.stl", []),
                             ("fehlt.stl", ["a.stl"]), ("a.stl", ["../a.stl"])):
            with self.assertRaises(DuplicateError, msg=(keep, remove)):
                self.lib.discard_duplicates(keep, remove)
        self.lib.scanning = True
        with self.assertRaises(DuplicateError):
            self.lib.discard_duplicates("a.stl", ["alt/a.stl"])
        self.lib.scanning = False
        self.assertEqual(file_fingerprint(self.root), files)
        # behaltene Datei ist seit dem Einlesen verschwunden: die letzte Kopie darf nicht weg
        (self.root / "a.stl").unlink()
        with self.assertRaises(DuplicateError):
            self.lib.discard_duplicates("a.stl", ["alt/a.stl"])
        self.assertTrue((self.root / "alt" / "a.stl").exists())

    def test_manipulated_trash_entries_are_refused(self):
        for entry in ("", "..", "../..", ".x", "fehlt"):
            with self.assertRaises(DuplicateError, msg=entry):
                self.lib.restore_trash(entry)
        res = self.lib.discard_duplicates("a.stl", ["alt/a.stl"])
        data = self.lib.trash.read(res["id"])
        data["files"][0]["path"] = "../../../../raus.stl"
        self.lib.trash.write(res["id"], data)
        with self.assertRaises(DuplicateError):
            self.lib.restore_trash(res["id"])

    def test_merge_keeps_own_rating_and_skips_same_note(self):
        res = merge_meta({"rating": 2, "notes": "gleich"}, [("b", {"rating": 5, "notes": "gleich"})])
        self.assertEqual((res["rating"], res["notes"]), (2, "gleich"))


class DuplicateApiTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=TMP))
        write_binary_stl(self.root / "a.stl", *bracket())
        write_binary_stl(self.root / "b.stl", *bracket())
        self.state = AppState(Config(self.root / "config.json"))
        self.server = create_server(self.state, "127.0.0.1", 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.state.open_library(str(self.root), save=False)
        for _ in range(200):
            if self.state.library.last_scan and not self.state.library.scanning:
                break
            time.sleep(0.02)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.state.library.close()

    def req(self, path, data=None, header="1"):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.server.server_address[1], path),
                                     data=None if data is None else json.dumps(data).encode(),
                                     headers={"X-Print-Manager": header})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_flow(self):
        group, = self.req("/api/duplicates")[1]["groups"]
        self.assertEqual((group["kind"], [f["path"] for f in group["files"]]), ("identical", ["a.stl", "b.stl"]))
        self.assertEqual(self.req("/api/duplicates/discard", {"keep": "a.stl", "remove": ["b.stl"]}, header="")[0], 403)
        self.assertEqual(self.req("/api/duplicates/discard", {"keep": "a.stl", "remove": "b.stl"})[0], 400)
        status, res = self.req("/api/duplicates/discard", {"keep": "a.stl", "remove": ["b.stl"]})
        self.assertEqual((status, res["moved"]), (200, ["b.stl"]))
        self.assertEqual(self.req("/api/duplicates")[1]["groups"], [])
        entry, = self.req("/api/trash")[1]["entries"]
        status, res = self.req("/api/trash/restore", {"id": entry["id"]})
        self.assertEqual((status, res["restored"]), (200, [{"path": "b.stl", "from": "b.stl"}]))
        self.assertEqual(len(self.req("/api/duplicates")[1]["groups"]), 1)
        self.assertEqual(self.req("/api/duplicates/ignore", {"paths": ["a.stl", "b.stl"]})[0], 200)
        self.assertTrue(self.req("/api/duplicates")[1]["groups"][0]["ignored"])


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
