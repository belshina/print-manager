"""Tests für M4 (Druckhistorie mit Foto)."""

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

from print_manager.config import Config
from print_manager.finder import filter_files
from print_manager.history import HistoryError
from print_manager.library import Library
from print_manager.server import AppState, create_server

# Eigener Ordner: test_duplicates räumt den gemeinsamen aus test_index am Modulende weg
TMP = tempfile.mkdtemp(prefix="pm-history-test-")
for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data")):
    os.environ[var] = os.path.join(TMP, sub)

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 64 + b"\xff\xd9"
JPEG2 = b"\xff\xd8\xff\xe1" + b"\x01" * 64 + b"\xff\xd9"


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=TMP))
        write_binary_stl(self.root / "halter.stl", *bracket())
        write_binary_stl(self.root / "anderes.stl", *bracket(hole=9))
        self.lib = Library(str(self.root))
        self.addCleanup(lambda: self.lib.close())
        self.lib.scan()

    def stored(self):
        return json.loads((self.root / ".print-manager" / "library.json").read_text())["files"]

    def photos(self):
        folder = self.root / ".print-manager" / "fotos"
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


class LegacyTests(Base):
    def write_legacy(self, entry):
        (self.root / ".print-manager" / "library.json").write_text(json.dumps(
            {"version": 1, "files": {"halter.stl": entry}}))

    def test_old_checkbox_becomes_entry_without_date(self):
        self.write_legacy({"printed": True, "notes": "alt"})
        meta = self.lib.get_meta("halter.stl")
        self.assertTrue(meta["printed"])
        entry, = meta["history"]
        self.assertEqual((entry["id"], entry["date"], entry["material"], entry["photo"]), ("alt", None, "", None))
        # auch in der Dateiliste, ohne dass library.json schon umgeschrieben wurde
        item, = [f for f in self.lib.files() if f["path"] == "halter.stl"]
        self.assertEqual(item["meta"]["history"], meta["history"])
        self.assertNotIn("history", self.stored()["halter.stl"])

    def test_legacy_entry_can_be_edited_and_is_kept_for_old_versions(self):
        self.write_legacy({"printed": True})
        self.lib.update_print("halter.stl", "alt", {"material": "PLA"})
        stored = self.stored()["halter.stl"]
        self.assertEqual(stored["history"][0]["material"], "PLA")
        self.assertTrue(stored["printed"])  # ältere Versionen sehen weiter „schon gedruckt“

    def test_first_real_entry_replaces_plain_checkbox(self):
        self.write_legacy({"printed": True})
        meta, entry_id = self.lib.add_print("halter.stl", {"date": "2026-12-01", "material": "PETG"})
        self.assertEqual([h["id"] for h in meta["history"]], [entry_id])

    def test_printed_flag_via_api_still_works(self):
        meta = self.lib.update_meta("halter.stl", {"printed": True})
        self.assertEqual([h["date"] for h in meta["history"]], [None])
        _, entry_id = self.lib.add_print("anderes.stl", {"date": "2026-11-02"})
        self.lib.update_meta("anderes.stl", {"printed": True})  # vorhandene Drucke bleiben unverändert
        self.assertEqual([h["id"] for h in self.lib.get_meta("anderes.stl")["history"]], [entry_id])
        meta = self.lib.update_meta("halter.stl", {"printed": False})
        self.assertEqual((meta["printed"], meta["history"]), (False, []))
        self.assertNotIn("halter.stl", self.stored())
        # Haken weg entfernt keine Einträge mit Angaben
        self.assertTrue(self.lib.update_meta("anderes.stl", {"printed": False})["printed"])


class EntryTests(Base):
    def test_several_entries_newest_first(self):
        self.lib.add_print("halter.stl", {"date": "2026-10-01", "material": "PLA", "result": "fehlgeschlagen"})
        self.lib.add_print("halter.stl", {"date": None, "notes": "irgendwann"})
        meta, last = self.lib.add_print("halter.stl", {"date": "2026-12-05", "material": " PETG  schwarz ",
                                                       "result": "gelungen", "notes": "0,2 mm"})
        self.assertEqual([h["date"] for h in meta["history"]], ["2026-12-05", "2026-10-01", None])
        self.assertEqual(meta["history"][0]["material"], "PETG schwarz")
        self.assertTrue(meta["printed"])
        self.assertEqual(self.lib.materials(), ["PETG schwarz", "PLA"])

        meta = self.lib.update_print("halter.stl", last, {"result": "maengel", "date": ""})
        entry = [h for h in meta["history"] if h["id"] == last][0]
        self.assertEqual((entry["result"], entry["date"], entry["notes"]), ("maengel", None, "0,2 mm"))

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
        self.assertEqual((meta["printed"], meta["history"]), (False, []))
        self.assertNotIn("halter.stl", self.stored())

    def test_search_finds_material_and_print_notes(self):
        self.lib.add_print("halter.stl", {"material": "PETG", "notes": "Brim nötig"})
        found = lambda q: [f["path"] for f in filter_files(self.lib.files(), q)]
        self.assertEqual(found("petg"), ["halter.stl"])
        self.assertEqual(found("brim"), ["halter.stl"])


class PhotoTests(Base):
    def test_photo_lives_next_to_library_json(self):
        _, entry_id = self.lib.add_print("halter.stl", {"date": "2026-12-01"})
        meta = self.lib.set_print_photo("halter.stl", entry_id, JPEG)
        name = meta["history"][0]["photo"]
        self.assertRegex(name, r"^[0-9a-f]{16}\.jpg$")
        self.assertEqual((self.root / ".print-manager" / "fotos" / name).read_bytes(), JPEG)

        # Ersetzen löscht das alte Foto, Entfernen das neue
        meta = self.lib.set_print_photo("halter.stl", entry_id, JPEG2)
        new = meta["history"][0]["photo"]
        self.assertEqual(self.photos(), [new])
        meta = self.lib.set_print_photo("halter.stl", entry_id, None)
        self.assertIsNone(meta["history"][0]["photo"])
        self.assertEqual(self.photos(), [])

    def test_deleting_entry_deletes_its_photo_only(self):
        _, a = self.lib.add_print("halter.stl", {"date": "2026-12-01"})
        _, b = self.lib.add_print("halter.stl", {"date": "2026-12-02"})
        self.lib.set_print_photo("halter.stl", a, JPEG)
        keep = self.lib.set_print_photo("halter.stl", b, JPEG2)
        keep = [h["photo"] for h in keep["history"] if h["id"] == b][0]
        self.lib.delete_print("halter.stl", a)
        self.assertEqual(self.photos(), [keep])

    def test_bad_photo_is_rejected_and_nothing_stored(self):
        _, entry_id = self.lib.add_print("halter.stl", {})
        for data in (b"GIF89a....", b"<svg/>", b""):
            with self.assertRaises(HistoryError):
                self.lib.set_print_photo("halter.stl", entry_id, data)
        with self.assertRaises(HistoryError):
            self.lib.set_print_photo("halter.stl", "0123456789ab", JPEG)  # unbekannter Eintrag
        self.assertEqual(self.photos(), [])
        with self.assertRaises(HistoryError):
            self.lib.photos.path("../library.json")

    def test_history_and_photo_follow_moved_file(self):
        _, entry_id = self.lib.add_print("halter.stl", {"date": "2026-12-01", "material": "PLA"})
        name = self.lib.set_print_photo("halter.stl", entry_id, JPEG)["history"][0]["photo"]
        (self.root / "fertig").mkdir()
        os.replace(self.root / "halter.stl", self.root / "fertig" / "wandhalter.stl")
        self.lib.scan()
        meta = self.lib.get_meta("fertig/wandhalter.stl")
        self.assertEqual([(h["material"], h["photo"]) for h in meta["history"]], [("PLA", name)])
        self.assertTrue(self.lib.photos.path(name).is_file())

    def test_duplicates_merge_histories_and_restore(self):
        write_binary_stl(self.root / "kopie.stl", *bracket())
        self.lib.scan()
        _, a = self.lib.add_print("halter.stl", {"date": "2026-11-01", "material": "PLA"})
        _, b = self.lib.add_print("kopie.stl", {"date": "2026-12-01", "material": "PETG"})
        photo = self.lib.set_print_photo("kopie.stl", b, JPEG)["history"][0]["photo"]
        before = self.lib.get_meta("halter.stl")
        res = self.lib.discard_duplicates("halter.stl", ["kopie.stl"])
        merged = self.lib.get_meta("halter.stl")
        self.assertEqual([(h["id"], h["photo"]) for h in merged["history"]], [(b, photo), (a, None)])
        self.assertEqual(self.photos(), [photo])
        self.lib.restore_trash(res["id"])
        self.lib.scan()
        self.assertEqual(self.lib.get_meta("halter.stl"), before)
        self.assertEqual([h["photo"] for h in self.lib.get_meta("kopie.stl")["history"]], [photo])

    def test_read_only_library_keeps_photos_beside_fallback_file(self):
        with mock.patch("print_manager.library.os.access", return_value=False):
            lib = Library(str(self.root))
        self.addCleanup(lib.close)
        self.assertEqual(lib.photos.dir, lib.meta_path.with_name(lib.meta_path.stem + "-fotos"))
        self.assertNotIn(self.root, lib.photos.dir.parents)


class HistoryApiTests(unittest.TestCase):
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
        status, res = self.req("/api/history?path=a.stl", {"date": "2026-12-10", "material": "PETG",
                                                            "result": "gelungen", "notes": "gut"})
        self.assertEqual(status, 200)
        entry_id = res["id"]
        self.assertEqual((res["meta"]["printed"], res["materials"]), (True, ["PETG"]))
        self.assertEqual(self.req("/api/history?path=a.stl", {"date": "morgen"})[0], 400)
        self.assertEqual(self.req("/api/history?path=../x.stl", {})[0], 403)
        self.assertEqual(self.req("/api/history?path=a.stl", {}, header="")[0], 403)

        status, res = self.req("/api/history/photo?path=a.stl&id=" + entry_id, JPEG)
        self.assertEqual(status, 200)
        name = res["meta"]["history"][0]["photo"]
        status, body = self.req("/api/photo?name=" + name, raw=True)
        self.assertEqual((status, body), (200, JPEG))
        self.assertEqual(self.req("/api/photo?name=../library.json", raw=True)[0], 404)
        self.assertEqual(self.req("/api/history/photo?path=a.stl&id=" + entry_id, b"GIF89a")[0], 400)

        files = {f["path"]: f for f in self.req("/api/files")[1]["files"]}
        self.assertEqual(files["a.stl"]["meta"]["history"][0]["photo"], name)
        self.assertEqual(self.req("/api/files?q=petg")[1]["files"][0]["path"], "a.stl")

        status, res = self.req("/api/history?path=a.stl", {"id": entry_id, "result": "maengel"})
        self.assertEqual(res["meta"]["history"][0]["result"], "maengel")
        status, res = self.req("/api/history?path=a.stl", {"id": entry_id, "delete": True})
        self.assertEqual((status, res["meta"]["history"]), (200, []))
        self.assertEqual(self.req("/api/photo?name=" + name, raw=True)[0], 404)

    def test_phone_in_home_network_may_add_prints_but_not_move_files(self):
        with mock.patch("print_manager.server.ipaddress.ip_address") as ip:
            ip.return_value.is_loopback = False
            status, res = self.req("/api/history?path=a.stl", {"date": "2026-12-10"})
            self.assertEqual(status, 200)
            self.assertEqual(self.req("/api/history/photo?path=a.stl&id=" + res["id"], JPEG)[0], 200)
            self.assertEqual(self.req("/api/duplicates/discard", {"keep": "a.stl", "remove": ["b.stl"]})[0], 403)
            self.assertFalse(self.req("/api/state")[1]["local"])


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
