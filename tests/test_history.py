"""Tests für M4 (Druckhistorie mit Foto), entlang der Abnahme in PLAN.md."""

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from tests.test_duplicates import bracket
from tests.test_index import write_binary_stl
from tests.test_print_manager import png

from print_manager.config import Config
from print_manager.finder import filter_files
from print_manager.history import MAX_PHOTO, HistoryError
from print_manager.library import Library
from print_manager.server import AppState, create_server

# Eigener Ordner: test_duplicates räumt den gemeinsamen aus test_index am Modulende weg
TMP = tempfile.mkdtemp(prefix="pm-history-test-")

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 64 + b"\xff\xd9"
JPEG2 = b"\xff\xd8\xff\xe1" + b"\x01" * 64 + b"\xff\xd9"


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=TMP))
        write_binary_stl(self.root / "halter.stl", *bracket())
        write_binary_stl(self.root / "anderes.stl", *bracket(hole=9))
        self.lib = Library(str(self.root), index_path=Path(tempfile.mkdtemp(dir=TMP)) / "i.sqlite")
        self.addCleanup(lambda: self.lib.close())
        self.lib.scan()

    @property
    def meta_dir(self):
        return self.root / ".print-manager"

    def stored(self):
        return json.loads((self.meta_dir / "library.json").read_text())

    def listing(self, folder):
        folder = self.meta_dir / folder
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def photo_of(self, meta, entry_id):
        return [e for e in meta["prints"] if e["id"] == entry_id][0]["photos"]


class LegacyTests(Base):
    OLD = {"version": 1, "root": "/irgendwo", "files": {
        "halter.stl": {"printed": True, "notes": "alt", "rating": 4, "tags": ["PLA"], "hash": "x", "size": 1},
        "anderes.stl": {"notes": "nur Notiz"}}}

    def setUp(self):
        super().setUp()
        self.raw = json.dumps(self.OLD, indent=1)
        (self.meta_dir / "library.json").write_text(self.raw)

    def test_old_checkbox_becomes_entry_without_date(self):
        meta = self.lib.get_meta("halter.stl")
        self.assertTrue(meta["printed"])
        entry, = meta["prints"]
        self.assertEqual((entry["id"], entry["date"], entry["material"], entry["photos"]), ("alt", None, "", []))
        self.assertEqual((meta["notes"], meta["rating"], meta["tags"]), ("alt", 4, ["PLA"]))
        self.assertEqual(self.lib.get_meta("anderes.stl")["prints"], [])
        # Lesen schreibt nichts
        self.assertEqual((self.meta_dir / "library.json").read_text(), self.raw)

    def test_backup_before_first_write_in_new_format(self):
        self.lib.update_print("halter.stl", "alt", {"material": "PLA"})
        backup = self.meta_dir / "library.vor-druckhistorie.json"
        self.assertEqual(backup.read_text(), self.raw)
        stored = self.stored()
        self.assertEqual(stored["version"], 2)
        self.assertEqual(stored["files"]["halter.stl"]["prints"][0]["material"], "PLA")
        self.assertTrue(stored["files"]["halter.stl"]["printed"])  # für ältere Versionen
        self.assertEqual(stored["files"]["anderes.stl"], self.OLD["files"]["anderes.stl"])
        # nur einmal: spätere Schreibvorgänge lassen die Sicherung in Ruhe
        self.lib.add_print("anderes.stl", {"date": "2026-12-01"})
        self.assertEqual(backup.read_text(), self.raw)

    def test_no_write_if_backup_fails(self):
        with mock.patch("print_manager.library.shutil.copy2", side_effect=OSError("voll")):
            with self.assertRaises(OSError):
                self.lib.add_print("halter.stl", {"date": "2026-12-01"})
        self.assertEqual((self.meta_dir / "library.json").read_text(), self.raw)

    def test_first_real_entry_replaces_plain_checkbox(self):
        meta, entry_id = self.lib.add_print("halter.stl", {"date": "2026-12-01", "material": "PETG"})
        self.assertEqual([e["id"] for e in meta["prints"]], [entry_id])

    def test_printed_flag_via_api_still_works(self):
        meta = self.lib.update_meta("anderes.stl", {"printed": True})
        self.assertEqual([e["date"] for e in meta["prints"]], [None])
        meta = self.lib.update_meta("anderes.stl", {"printed": False})
        self.assertEqual((meta["printed"], meta["prints"]), (False, []))
        _, entry_id = self.lib.add_print("halter.stl", {"date": "2026-11-02"})
        self.assertTrue(self.lib.update_meta("halter.stl", {"printed": False})["printed"])  # Einträge bleiben
        # Druckeinträge lassen sich nicht über /api/meta überschreiben
        meta = self.lib.update_meta("halter.stl", {"prints": [], "notes": "neu"})
        self.assertEqual([e["id"] for e in meta["prints"]], [entry_id])


class EntryTests(Base):
    def test_several_entries_newest_first(self):
        self.lib.add_print("halter.stl", {"date": "2026-10-01", "material": "PLA", "result": "misslungen"})
        self.lib.add_print("halter.stl", {"date": None, "note": "irgendwann"})
        meta, last = self.lib.add_print("halter.stl", {"date": "2026-12-05", "material": " PETG  schwarz ",
                                                       "result": "gut", "note": "0,2 mm"})
        self.assertEqual([e["date"] for e in meta["prints"]], ["2026-12-05", "2026-10-01", None])
        self.assertEqual((meta["prints"][0]["material"], meta["last_printed"]), ("PETG schwarz", "2026-12-05"))
        self.assertTrue(meta["printed"])
        self.assertEqual(self.lib.materials(), ["PETG schwarz", "PLA"])

        meta = self.lib.update_print("halter.stl", last, {"result": "geht so", "date": ""})
        entry = [e for e in meta["prints"] if e["id"] == last][0]
        self.assertEqual((entry["result"], entry["date"], entry["note"]), ("geht so", None, "0,2 mm"))
        self.assertEqual(meta["last_printed"], "2026-10-01")

    def test_invalid_input_is_rejected_without_change(self):
        _, entry_id = self.lib.add_print("halter.stl", {"date": "2026-12-01"})
        before = self.stored()
        for fields in ({"date": "gestern"}, {"date": "2026-02-30"}, {"result": "super"}):
            with self.assertRaises(HistoryError):
                self.lib.update_print("halter.stl", entry_id, fields)
        with self.assertRaises(HistoryError):
            self.lib.update_print("halter.stl", "0123456789ab", {"material": "PLA"})
        with self.assertRaises(HistoryError):
            self.lib.delete_print("anderes.stl", entry_id)  # gehört zu einer anderen Datei
        self.assertEqual(self.stored(), before)

    def test_delete_last_entry(self):
        _, entry_id = self.lib.add_print("halter.stl", {"date": "2026-12-01"})
        meta = self.lib.delete_print("halter.stl", entry_id)
        self.assertEqual((meta["printed"], meta["prints"]), (False, []))
        self.assertNotIn("halter.stl", self.stored()["files"])

    def test_search_finds_material_and_print_notes(self):
        self.lib.add_print("halter.stl", {"material": "PETG", "note": "Brim nötig"})
        found = lambda q: [f["path"] for f in filter_files(self.lib.files(), q)]
        self.assertEqual(found("petg"), ["halter.stl"])
        self.assertEqual(found("brim"), ["halter.stl"])

    def test_renamed_file_keeps_history_and_photos(self):
        _, entry_id = self.lib.add_print("halter.stl", {"date": "2026-12-01", "material": "PLA"})
        name, = self.photo_of(self.lib.add_print_photo("halter.stl", entry_id, JPEG), entry_id)
        (self.root / "fertig").mkdir()
        os.replace(self.root / "halter.stl", self.root / "fertig" / "wandhalter.stl")
        self.lib.scan()
        meta = self.lib.get_meta("fertig/wandhalter.stl")
        self.assertEqual([(e["material"], e["photos"]) for e in meta["prints"]], [("PLA", [name])])
        self.assertTrue(self.lib.photos.path(name).is_file())


class PhotoTests(Base):
    def test_add_remove_and_delete_move_photos_to_trash(self):
        _, a = self.lib.add_print("halter.stl", {"date": "2026-12-01"})
        self.lib.add_print_photo("halter.stl", a, JPEG)
        meta = self.lib.add_print_photo("halter.stl", a, png())
        first, second = self.photo_of(meta, a)
        self.assertRegex(first, r"^[0-9a-f]{16}\.jpg$")
        self.assertRegex(second, r"^[0-9a-f]{16}\.png$")
        self.assertEqual((self.meta_dir / "fotos" / first).read_bytes(), JPEG)

        meta = self.lib.remove_print_photo("halter.stl", a, first)
        self.assertEqual(self.photo_of(meta, a), [second])
        self.assertEqual(self.listing("fotos"), [second])
        self.assertEqual(self.listing("papierkorb/fotos"), [first])
        self.assertEqual((self.meta_dir / "papierkorb" / "fotos" / first).read_bytes(), JPEG)

        self.lib.delete_print("halter.stl", a)
        self.assertEqual(self.listing("fotos"), [])
        self.assertEqual(self.listing("papierkorb/fotos"), sorted([first, second]))
        self.assertEqual(self.lib.trash.entries(), [])  # stört den Dubletten-Papierkorb nicht

    def test_bad_or_too_big_photo_is_rejected_and_nothing_stored(self):
        _, entry_id = self.lib.add_print("halter.stl", {})
        for data in (b"GIF89a....", b"<svg/>", b"", b"\xff\xd8\xff" + b"\0" * MAX_PHOTO):
            with self.assertRaises(HistoryError):
                self.lib.add_print_photo("halter.stl", entry_id, data)
        with self.assertRaises(HistoryError):
            self.lib.add_print_photo("halter.stl", "0123456789ab", JPEG)  # unbekannter Eintrag
        with self.assertRaises(HistoryError):
            self.lib.remove_print_photo("halter.stl", entry_id, "0123456789abcdef.jpg")
        self.assertEqual(self.listing("fotos"), [])
        for bad in ("../library.json", "x.jpg", "0123456789abcdef.svg"):
            with self.assertRaises(HistoryError):
                self.lib.photos.path(bad)

    def test_duplicates_merge_prints_and_restore_everything(self):
        write_binary_stl(self.root / "kopie.stl", *bracket())
        self.lib.scan()
        _, a = self.lib.add_print("halter.stl", {"date": "2026-11-01", "material": "PLA"})
        _, b = self.lib.add_print("kopie.stl", {"date": "2026-12-01", "material": "PETG", "result": "gut"})
        photo, = self.photo_of(self.lib.add_print_photo("kopie.stl", b, JPEG), b)
        before = {rel: self.lib.get_meta(rel) for rel in ("halter.stl", "kopie.stl")}
        res = self.lib.discard_duplicates("halter.stl", ["kopie.stl"])
        merged = self.lib.get_meta("halter.stl")
        self.assertEqual([(e["id"], e["photos"]) for e in merged["prints"]], [(b, [photo]), (a, [])])
        self.assertEqual(self.listing("fotos"), [photo])
        self.lib.restore_trash(res["id"])
        self.lib.scan()
        self.assertEqual({rel: self.lib.get_meta(rel) for rel in before}, before)
        self.assertEqual(self.listing("fotos"), [photo])

    def test_read_only_library_keeps_photos_beside_fallback_file(self):
        with mock.patch("print_manager.library.os.access", return_value=False):
            lib = Library(str(self.root), index_path=Path(tempfile.mkdtemp(dir=TMP)) / "i.sqlite")
        self.addCleanup(lib.close)
        self.assertEqual(lib.photos.dir, lib.meta_path.with_name(lib.meta_path.stem + "-fotos"))
        self.assertNotIn(self.root, lib.photos.dir.parents)
        self.assertNotIn(self.root, lib.photos.trash.parents)


class PrintsApiTests(unittest.TestCase):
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

    def req(self, path, data=None, header="1", raw=False):
        body = data if isinstance(data, bytes) else None if data is None else json.dumps(data).encode()
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.server.server_address[1], path),
                                     data=body, headers={"X-Print-Manager": header})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, (r.read() if raw else json.load(r))
        except urllib.error.HTTPError as e:
            return e.code, (e.read() if raw else json.load(e))

    def test_flow(self):
        status, res = self.req("/api/prints?path=a.stl", {"date": "2026-12-10", "material": "PETG",
                                                          "result": "gut", "note": "gut"})
        self.assertEqual(status, 200)
        entry_id = res["id"]
        self.assertEqual((res["meta"]["printed"], res["materials"]), (True, ["PETG"]))
        self.assertEqual(self.req("/api/prints?path=a.stl", {"date": "morgen"})[0], 400)
        self.assertEqual(self.req("/api/prints?path=../x.stl", {})[0], 403)
        self.assertEqual(self.req("/api/prints?path=a.stl", {}, header="")[0], 403)

        status, res = self.req("/api/prints/photo?path=a.stl&id=" + entry_id, JPEG)
        self.assertEqual(status, 200)
        name, = res["meta"]["prints"][0]["photos"]
        status, body = self.req("/api/photo?name=" + name, raw=True)
        self.assertEqual((status, body), (200, JPEG))
        self.assertEqual(self.req("/api/photo?name=../library.json", raw=True)[0], 404)
        self.assertEqual(self.req("/api/prints/photo?path=a.stl&id=" + entry_id, b"GIF89a")[0], 400)

        files = {f["path"]: f for f in self.req("/api/files")[1]["files"]}
        self.assertEqual(files["a.stl"]["meta"]["prints"][0]["photos"], [name])
        self.assertEqual(self.req("/api/files?q=petg")[1]["files"][0]["path"], "a.stl")

        status, res = self.req("/api/prints?path=a.stl", {"id": entry_id, "result": "geht so"})
        self.assertEqual(res["meta"]["prints"][0]["result"], "geht so")
        status, res = self.req("/api/prints/photo?path=a.stl&id=%s&remove=%s" % (entry_id, name), b"")
        self.assertEqual((status, res["meta"]["prints"][0]["photos"]), (200, []))
        self.assertEqual(self.req("/api/photo?name=" + name, raw=True)[0], 404)  # liegt im Papierkorb
        status, res = self.req("/api/prints?path=a.stl", {"id": entry_id, "delete": True})
        self.assertEqual((status, res["meta"]["prints"]), (200, []))

    def test_from_home_network_only_text_no_photos(self):
        _, res = self.req("/api/prints?path=a.stl", {"date": "2026-12-09"})
        with mock.patch("print_manager.server.ipaddress.ip_address") as ip:
            ip.return_value.is_loopback = False
            status, res2 = self.req("/api/prints?path=a.stl", {"date": "2026-12-10"})
            self.assertEqual(status, 200)  # Text wie Notizen und Tags
            self.assertEqual(self.req("/api/prints/photo?path=a.stl&id=" + res2["id"], JPEG)[0], 403)
            self.assertEqual(self.req("/api/prints?path=a.stl", {"id": res["id"], "delete": True})[0], 403)
            self.assertEqual(self.req("/api/duplicates/discard", {"keep": "a.stl", "remove": ["b.stl"]})[0], 403)
        self.assertEqual(len(self.state.library.get_meta("a.stl")["prints"]), 2)


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
