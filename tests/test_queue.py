"""Tests für M6 (Warteschlange „Als Nächstes drucken“), entlang der Abnahme in PLAN.md."""

import json
import os
import shutil
import unittest
from unittest import mock

from tests.test_duplicates import bracket
import tests.test_history as th
from tests.test_index import write_binary_stl

from print_manager.finder import filter_files
from print_manager.history import HistoryError
from print_manager.library import META_VERSION


def setUpModule():
    os.makedirs(th.TMP, exist_ok=True)  # test_history räumt den Ordner am Modulende weg


def tearDownModule():
    shutil.rmtree(th.TMP, ignore_errors=True)


class QueueTests(th.Base):
    def test_add_change_and_remove(self):
        meta = self.lib.set_queue("halter.stl", {"material": "  PETG   schwarz ", "count": "3"})
        q = meta["queue"]
        self.assertEqual((q["material"], q["count"], q["note"]), ("PETG schwarz", 3, ""))
        self.assertRegex(q["added"], r"^\d{4}-\d\d-\d\dT")
        # Ändern lässt den Platz in der Reihenfolge stehen
        meta = self.lib.set_queue("halter.stl", {"note": "für Oma"})
        self.assertEqual(meta["queue"], dict(q, note="für Oma"))
        self.assertEqual(self.stored()["files"]["halter.stl"]["queue"], meta["queue"])
        self.assertIsNone(self.lib.set_queue("halter.stl", None)["queue"])
        self.assertNotIn("halter.stl", self.stored()["files"])  # nichts weiter übrig
        self.assertIsNone(self.lib.get_meta("anderes.stl")["queue"])

    def test_invalid_input_is_rejected_without_change(self):
        self.lib.set_queue("halter.stl", {"count": 2})
        before = self.stored()
        for bad in ({"count": 0}, {"count": 1000}, {"count": "viele"}, {"added": "gestern"}, "PLA"):
            with self.assertRaises(HistoryError):
                self.lib.set_queue("halter.stl", bad)
        self.assertEqual(self.stored(), before)

    def test_undo_keeps_old_position(self):
        q = self.lib.set_queue("halter.stl", {"material": "PLA"})["queue"]
        self.lib.set_queue("halter.stl", None)
        again = self.lib.set_queue("halter.stl", q)["queue"]
        self.assertEqual(again, q)

    def test_printing_counts_down_and_leaves_queue(self):
        self.lib.set_queue("halter.stl", {"material": "PLA", "count": 2, "note": "rot"})
        meta, _ = self.lib.add_print("halter.stl", {"date": "2026-12-11", "material": "PLA"}, dequeue=True)
        self.assertEqual((meta["queue"]["count"], meta["queue"]["note"], len(meta["prints"])), (1, "rot", 1))
        meta, _ = self.lib.add_print("halter.stl", {"date": "2026-12-11"}, dequeue=True)
        self.assertIsNone(meta["queue"])
        self.assertEqual(len(meta["prints"]), 2)
        # Ohne dequeue bleibt die Warteschlange unberührt
        self.lib.set_queue("anderes.stl", {})
        meta, _ = self.lib.add_print("anderes.stl", {"date": "2026-12-11"})
        self.assertEqual(meta["queue"]["count"], 1)

    def test_too_many_entries_changes_nothing(self):
        self.lib.set_queue("halter.stl", {"count": 1})
        with mock.patch("print_manager.library.MAX_ENTRIES", 0):
            with self.assertRaises(HistoryError):
                self.lib.add_print("halter.stl", {}, dequeue=True)
        self.assertEqual(self.lib.get_meta("halter.stl")["queue"]["count"], 1)

    def test_meta_api_cannot_set_queue(self):
        meta = self.lib.update_meta("halter.stl", {"notes": "x", "queue": {"count": 5}})
        self.assertIsNone(meta["queue"])

    def test_renamed_file_keeps_queue(self):
        q = self.lib.set_queue("halter.stl", {"material": "ASA"})["queue"]
        os.rename(self.root / "halter.stl", self.root / "umbenannt.stl")
        self.lib.scan()
        self.assertEqual(self.lib.get_meta("umbenannt.stl")["queue"], q)

    def test_search_finds_queue_material_and_note(self):
        self.lib.set_queue("halter.stl", {"material": "Silk-Gold", "note": "Weihnachten"})
        files = self.lib.files()
        self.assertEqual([f["path"] for f in filter_files(files, "silk")], ["halter.stl"])
        self.assertEqual([f["path"] for f in filter_files(files, "weihnachten")], ["halter.stl"])

    def test_duplicates_merge_queue_and_restore(self):
        write_binary_stl(self.root / "kopie.stl", *bracket())
        self.lib.scan()
        q = self.lib.set_queue("kopie.stl", {"material": "PETG", "count": 4})["queue"]
        before = {rel: self.lib.get_meta(rel) for rel in ("halter.stl", "kopie.stl")}
        res = self.lib.discard_duplicates("halter.stl", ["kopie.stl"])
        self.assertEqual(self.lib.get_meta("halter.stl")["queue"], q)
        self.lib.restore_trash(res["id"])
        self.lib.scan()
        self.assertEqual({rel: self.lib.get_meta(rel) for rel in before}, before)

    def test_duplicates_keep_own_queue(self):
        write_binary_stl(self.root / "kopie.stl", *bracket())
        self.lib.scan()
        mine = self.lib.set_queue("halter.stl", {"material": "PLA"})["queue"]
        self.lib.set_queue("kopie.stl", {"material": "PETG"})
        self.lib.discard_duplicates("halter.stl", ["kopie.stl"])
        self.assertEqual(self.lib.get_meta("halter.stl")["queue"], mine)

    def test_hand_edited_queue_is_smoothed_not_lost(self):
        data = {"version": META_VERSION, "files": {"halter.stl": {
            "queue": {"material": "PLA", "count": "zwei", "added": 5, "note": None}}}}
        (self.meta_dir / "library.json").write_text(json.dumps(data))
        q = self.lib.get_meta("halter.stl")["queue"]
        self.assertEqual((q["material"], q["count"], q["note"], q["added"]), ("PLA", 1, "", ""))
        (self.meta_dir / "library.json").write_text(json.dumps({"files": {"halter.stl": {"queue": "ja"}}}))
        self.assertIsNone(self.lib.get_meta("halter.stl")["queue"])


class FormatTests(th.Base):
    """library.json aus M4 (Version 2) wird vor dem ersten Schreiben gesichert."""

    OLD = {"version": 2, "root": "/irgendwo", "files": {
        "halter.stl": {"printed": True, "notes": "alt", "hash": "x", "size": 1,
                       "prints": [{"id": "0123456789ab", "date": "2026-12-01", "material": "PLA",
                                   "result": "gut", "note": "", "photos": []}]}}}

    def setUp(self):
        super().setUp()
        self.raw = json.dumps(self.OLD, indent=1)
        (self.meta_dir / "library.json").write_text(self.raw)

    def test_backup_and_nothing_lost(self):
        self.lib.set_queue("halter.stl", {"material": "PLA"})
        backup = self.meta_dir / "library.vor-warteschlange.json"
        self.assertEqual(backup.read_text(), self.raw)
        stored = self.stored()
        self.assertEqual(stored["version"], META_VERSION)
        entry = stored["files"]["halter.stl"]
        self.assertEqual((entry["notes"], entry["prints"]), ("alt", self.OLD["files"]["halter.stl"]["prints"]))
        self.lib.set_queue("halter.stl", None)
        self.assertEqual(backup.read_text(), self.raw)  # nur einmal
        self.assertFalse((self.meta_dir / "library.vor-druckhistorie.json").exists())

    def test_reading_writes_nothing(self):
        self.assertIsNone(self.lib.get_meta("halter.stl")["queue"])
        self.assertEqual((self.meta_dir / "library.json").read_text(), self.raw)


class QueueApiTests(th.PrintsApiTests):
    # Die Abläufe der Druckhistorie nicht noch einmal laufen lassen
    test_flow = test_from_home_network_only_text_no_photos = test_restore_via_api_local_only = None

    def test_queue_flow(self):
        status, res = self.req("/api/queue?path=a.stl", {"material": "PETG", "count": 2})
        self.assertEqual((status, res["meta"]["queue"]["count"]), (200, 2))
        self.assertEqual(self.req("/api/queue?path=a.stl", {"count": -1})[0], 400)
        self.assertEqual(self.req("/api/queue?path=../x.stl", {})[0], 403)
        self.assertEqual(self.req("/api/queue?path=a.stl", {}, header="")[0], 403)
        files = {f["path"]: f for f in self.req("/api/files")[1]["files"]}
        self.assertEqual(files["a.stl"]["meta"]["queue"]["material"], "PETG")
        self.assertIsNone(files["b.stl"]["meta"]["queue"])

        _, res = self.req("/api/prints?path=a.stl", {"date": "2026-12-11", "dequeue": True})
        self.assertEqual(res["meta"]["queue"]["count"], 1)
        _, res = self.req("/api/prints?path=a.stl", {"date": "2026-12-11", "dequeue": True})
        self.assertIsNone(res["meta"]["queue"])

        self.req("/api/queue?path=b.stl", {})
        status, res = self.req("/api/queue?path=b.stl", {"remove": True})
        self.assertEqual((status, res["meta"]["queue"]), (200, None))

    def test_from_home_network_like_notes(self):
        with mock.patch("print_manager.server.ipaddress.ip_address") as ip:
            ip.return_value.is_loopback = False
            self.assertEqual(self.req("/api/queue?path=a.stl", {"material": "PLA"})[0], 200)
            self.assertEqual(self.req("/api/queue?path=a.stl", {"remove": True})[0], 200)


if __name__ == "__main__":
    unittest.main()
