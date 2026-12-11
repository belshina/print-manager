"""Eigene Teile aus print-designer (M7): Lesen, Übernehmen mit Dublettenprüfung, git pull, API."""

import json
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="pm-designer-")
for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data")):
    os.environ[var] = os.path.join(TMP, sub)

from print_manager import designer  # noqa: E402
from print_manager.config import Config  # noqa: E402
from print_manager.library import Library, file_hash  # noqa: E402
from print_manager.server import AppState, create_server  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


def cube_stl(size=10.0, label=b"") -> bytes:
    """Binäre STL eines Würfels; label ändert nur den Kopf (anderer Hash, gleiche Form)."""
    s = size
    v = [(0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0), (0, 0, s), (s, 0, s), (s, s, s), (0, s, s)]
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    out = label.ljust(80, b"\0")[:80] + struct.pack("<I", len(faces))
    for f in faces:
        out += struct.pack("<3f", 0, 0, 0)
        for i in f:
            out += struct.pack("<3f", *v[i])
        out += b"\0\0"
    return out


SPEC = """# {title}

{example}## Zweck
Hält etwas
fest an der Wand.

## Druckhistorie
| Datum | Version/Parameter | Ergebnis | Notiz |
|---|---|---|---|
| 2026-12-08 | v1 | passt | gut |
"""

BERICHT = """# Bericht: {name}

## Ergebnis

**OK** – druckbereit.

- Maße X × Y × Z: 10.0 × 10.0 × 10.0 mm
- Gewicht (massiv, Obergrenze): ≈ 1 g PETG
- Material: PETG

## Parameter

| Name | Wert |
|---|---|
| `breite` | 10.0 |
| `schraube` | m4 |

## Verwendete Toleranzen
"""


def make_part(repo: Path, name: str, title: str, size=10.0, example=False, step=True):
    folder = repo / "teile" / name
    (folder / "export").mkdir(parents=True, exist_ok=True)
    (folder / "renders").mkdir(exist_ok=True)
    (folder / "spec.md").write_text(SPEC.format(title=title, example="Beispielteil für die Vorlage.\n\n" if example else ""),
                                    encoding="utf-8")
    (folder / "bericht.md").write_text(BERICHT.format(name=name), encoding="utf-8")
    (folder / "modell.py").write_text("from printdesigner.bibliothek import winkel as vorlage\n", encoding="utf-8")
    (folder / "renders" / "ansichten.png").write_bytes(PNG)
    (folder / "export" / (name + ".stl")).write_bytes(cube_stl(size))
    if step:
        (folder / "export" / (name + ".step")).write_text("ISO-10303-21; %s" % name)
    return folder


def make_repo() -> Path:
    repo = Path(tempfile.mkdtemp(dir=TMP)) / "print-designer"
    (repo / "teile").mkdir(parents=True)
    make_part(repo, "winkel-40", "Winkel 40 × 60", example=True)
    make_part(repo, "halter", "Halter", size=20.0)
    return repo


class ReadTests(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()

    def test_check_repo(self):
        self.assertEqual(designer.check_repo(str(self.repo)), self.repo.resolve())
        with self.assertRaises(designer.DesignerError):
            designer.check_repo(str(self.repo / "teile"))  # kein teile/ darin
        with self.assertRaises(designer.DesignerError):
            designer.check_repo("relativ/pfad")
        with self.assertRaises(designer.DesignerError):
            designer.check_repo("")

    def test_list_parts(self):
        parts = designer.list_parts(self.repo)
        self.assertEqual([p["name"] for p in parts], ["halter", "winkel-40"])  # eigene Teile zuerst
        w = parts[1]
        self.assertEqual(w["title"], "Winkel 40 × 60")
        self.assertTrue(w["example"])
        self.assertEqual(w["purpose"], "Hält etwas fest an der Wand.")
        self.assertEqual((w["template"], w["material"], w["status"]), ("winkel", "PETG", "ok"))
        self.assertEqual(w["dims"], "10.0 × 10.0 × 10.0 mm")
        self.assertEqual(w["params"], [{"name": "breite", "value": "10.0"}, {"name": "schraube", "value": "m4"}])
        self.assertEqual(w["history"], [["2026-12-08", "v1", "passt", "gut"]])
        self.assertTrue(w["has_render"])
        self.assertEqual([f["name"] for f in w["files"]], ["winkel-40.step", "winkel-40.stl"])

    def test_untrusted_entries_are_skipped(self):
        teile = self.repo / "teile"
        (teile / ".versteckt").mkdir()
        (teile / "leer").mkdir()
        (teile / "datei.txt").write_text("x")
        outside = Path(tempfile.mkdtemp(dir=TMP))
        make_part(outside, "fremd", "Fremd")
        os.symlink(str(outside / "teile" / "fremd"), str(teile / "link"))
        os.symlink("/etc/passwd", str(teile / "halter" / "export" / "passwd.stl"))
        (teile / "leer" / "spec.md").write_bytes(b"\xff\xfe kaputt")
        names = [p["name"] for p in designer.list_parts(self.repo)]
        self.assertEqual(names, ["halter", "leer", "winkel-40"])
        halter = designer.part_info(teile / "halter")
        self.assertNotIn("passwd.stl", [f["name"] for f in halter["files"]])
        for bad in ("../x", "link", "a/b", "", ".versteckt", "fehlt"):
            with self.assertRaises(designer.DesignerError, msg=bad):
                designer.part_dir(self.repo, bad)

    def test_render(self):
        self.assertEqual(designer.read_render(self.repo, "halter"), PNG)
        (self.repo / "teile" / "halter" / "renders" / "ansichten.png").write_bytes(b"<svg>")
        with self.assertRaises(designer.DesignerError):
            designer.read_render(self.repo, "halter")

    def test_variant_prompt(self):
        part = designer.part_info(self.repo / "teile" / "winkel-40")
        text = designer.variant_prompt(part)
        self.assertTrue(text.startswith("/teil Variante von `teile/winkel-40` (Winkel 40 × 60), Vorlage `winkel`"))
        self.assertIn("Bisher: breite=10.0, schraube=m4", text)


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()
        self.root = Path(tempfile.mkdtemp(dir=TMP)) / "sammlung"
        self.root.mkdir()
        self.lib = Library(str(self.root), index_path=Path(tempfile.mkdtemp(dir=TMP)) / "i.sqlite")
        self.lib.scan()

    def tearDown(self):
        self.lib.close()

    def run_import(self, name):
        with self.lib._lock:
            by_hash = self.lib._hashes()
        result = designer.import_part(self.repo, name, self.lib.root, by_hash, file_hash)
        self.lib.scan()
        return {r["file"]: (r["action"], r.get("path")) for r in result}

    def test_import_then_again(self):
        first = self.run_import("halter")
        self.assertEqual(first["halter.stl"], ("neu", "print-designer/halter/halter.stl"))
        self.assertEqual(first["halter.step"], ("neu", "print-designer/halter/halter.step"))
        src = self.repo / "teile" / "halter" / "export" / "halter.stl"
        self.assertEqual((self.root / "print-designer/halter/halter.stl").read_bytes(), src.read_bytes())
        # Zweiter Download: nichts Neues
        again = self.run_import("halter")
        self.assertEqual({a for a, _ in again.values()}, {"vorhanden"})
        self.assertEqual(sorted(os.listdir(self.root / "print-designer" / "halter")), ["halter.step", "halter.stl"])

    def test_renamed_copy_counts_as_present(self):
        (self.root / "eigene").mkdir()
        shutil.copy(str(self.repo / "teile/halter/export/halter.stl"), str(self.root / "eigene" / "umbenannt.stl"))
        self.lib.scan()
        result = self.run_import("halter")
        self.assertEqual(result["halter.stl"], ("vorhanden", "eigene/umbenannt.stl"))
        self.assertEqual(result["halter.step"][0], "neu")
        self.assertFalse((self.root / "print-designer/halter/halter.stl").exists())

    def test_changed_version_goes_next_to_old(self):
        self.run_import("halter")
        old = (self.root / "print-designer/halter/halter.stl").read_bytes()
        (self.repo / "teile/halter/export/halter.stl").write_bytes(cube_stl(20.0, b"v2"))
        result = self.run_import("halter")
        action, path = result["halter.stl"]
        self.assertEqual(action, "version")
        self.assertRegex(path, r"^print-designer/halter/halter \(\d{4}-\d{2}-\d{2}\)\.stl$")
        self.assertEqual((self.root / "print-designer/halter/halter.stl").read_bytes(), old)  # nie überschrieben
        self.assertEqual(result["halter.step"][0], "vorhanden")
        # Gleiche Form, anderer Inhalt: taucht in der Dubletten-Ansicht auf
        groups = self.lib.duplicates()
        self.assertTrue(any(set(g["paths"]) == {"print-designer/halter/halter.stl", path} for g in groups))
        # Und noch eine Fassung am selben Tag
        (self.repo / "teile/halter/export/halter.stl").write_bytes(cube_stl(20.0, b"v3"))
        self.assertRegex(self.run_import("halter")["halter.stl"][1], r"halter \(\d{4}-\d{2}-\d{2}, 2\)\.stl$")

    def test_unindexed_identical_target_is_not_copied(self):
        target = self.root / "print-designer" / "halter"
        target.mkdir(parents=True)
        shutil.copy(str(self.repo / "teile/halter/export/halter.stl"), str(target / "halter.stl"))
        result = designer.import_part(self.repo, "halter", self.lib.root, {}, file_hash)  # Index kennt sie nicht
        self.assertEqual(result[1]["action"], "vorhanden")
        self.assertEqual(sorted(os.listdir(target)), ["halter.step", "halter.stl"])

    def test_part_without_exports(self):
        shutil.rmtree(str(self.repo / "teile" / "halter" / "export"))
        with self.assertRaises(designer.DesignerError):
            self.run_import("halter")

    def test_status(self):
        self.run_import("halter")
        with self.lib._lock:
            by_hash = self.lib._hashes()
        parts = designer.with_status(designer.list_parts(self.repo), self.repo, by_hash, file_hash)
        state = {p["name"]: p["state"] for p in parts}
        self.assertEqual(state, {"halter": "übernommen", "winkel-40": "neu"})


def git(*args, cwd=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    subprocess.run(["git"] + list(args), cwd=cwd, env=env, check=True, capture_output=True)


@unittest.skipUnless(shutil.which("git"), "git fehlt")
class PullTests(unittest.TestCase):
    def test_pull_brings_new_part(self):
        base = Path(tempfile.mkdtemp(dir=TMP))
        work = make_repo()
        git("init", "-q", "-b", "main", cwd=work)
        git("add", ".", cwd=work)
        git("commit", "-qm", "start", cwd=work)
        git("clone", "-q", "--bare", str(work), str(base / "remote.git"))
        git("clone", "-q", str(base / "remote.git"), str(base / "klon"))
        klon = base / "klon"
        self.assertTrue(designer.git_pull(klon)["unchanged"])
        self.assertEqual(designer.repo_head(klon)["subject"], "start")
        self.assertIsNone(designer.repo_head(make_repo()))
        make_part(work, "neu-teil", "Neues Teil")
        git("add", ".", cwd=work)
        git("commit", "-qm", "neu", cwd=work)
        git("push", "-q", str(base / "remote.git"), "main", cwd=work)
        res = designer.git_pull(klon)
        self.assertFalse(res["unchanged"])
        self.assertIn("neu-teil", [p["name"] for p in designer.list_parts(klon)])
        self.assertEqual(designer.repo_head(klon)["subject"], "neu")

    def test_not_a_clone(self):
        repo = make_repo()
        state = designer.git_state(repo)
        self.assertFalse(state["git"])
        self.assertIn("ZIP", state["reason"])
        self.assertIn("git clone", state["clone"])
        with self.assertRaises(designer.DesignerError):
            designer.git_pull(repo)

    def test_clone_in_subfolder_and_remote_without_credentials(self):
        base = Path(tempfile.mkdtemp(dir=TMP))
        repo = make_repo()
        outer = repo.parent
        git("init", "-q", "-b", "main", cwd=outer)
        git("remote", "add", "origin", "https://nutzer:geheim@example.invalid/print-designer.git", cwd=outer)
        state = designer.git_state(repo)  # .git liegt eine Ebene höher
        self.assertTrue(state["git"])
        self.assertEqual(state["remote"], "https://example.invalid/print-designer.git")
        self.assertFalse((base / "x").exists())


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = make_repo()
        cls.root = Path(tempfile.mkdtemp(dir=TMP)) / "sammlung"
        cls.root.mkdir()
        cls.state = AppState(Config(Path(TMP) / "designer-config.json"))
        cls.state.open_library(str(cls.root), save=False)
        cls.server = create_server(cls.state, "127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.state.library.close()

    def call(self, path, data=None):
        url = "http://127.0.0.1:%d%s" % (self.port, path)
        if data is None:
            r = urllib.request.Request(url)
        else:
            r = urllib.request.Request(url, data=json.dumps(data).encode(), method="POST",
                                       headers={"X-Print-Manager": "1", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=10) as res:
                body = res.read()
                return res.status, json.loads(body) if "json" in res.headers["Content-Type"] else body
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_flow(self):
        status, data = self.call("/api/designer")
        self.assertEqual((status, data["repo"], data["parts"]), (200, None, []))
        self.assertEqual(self.call("/api/designer/render?name=halter")[0], 409)
        status, data = self.call("/api/settings", {"designer": str(self.repo / "teile")})
        self.assertEqual(status, 400)
        self.assertIn("teile/", data["error"])
        status, data = self.call("/api/settings", {"designer": str(self.repo)})
        self.assertEqual((status, data["designer"]), (200, str(self.repo.resolve())))
        self.assertEqual(self.call("/api/state")[1]["designer"], str(self.repo.resolve()))

        status, data = self.call("/api/designer")
        parts = {p["name"]: p for p in data["parts"]}
        self.assertEqual(parts["halter"]["state"], "neu")
        self.assertIn("/teil Variante von `teile/halter`", parts["halter"]["prompt"])
        self.assertEqual(self.call("/api/designer/render?name=halter"), (200, PNG))
        self.assertEqual(self.call("/api/designer/render?name=../halter")[0], 404)

        status, data = self.call("/api/designer/import", {"name": "halter"})
        self.assertEqual(status, 200)
        self.assertEqual({r["action"] for r in data["result"]}, {"neu"})
        meta = self.state.library.get_meta("print-designer/halter/halter.stl")
        self.assertEqual(meta["tags"], ["print-designer"])
        self.assertTrue(meta["notes"].startswith("Aus print-designer: teile/halter – Halter"))
        status, data = self.call("/api/designer/import", {"name": "halter"})
        self.assertEqual({r["action"] for r in data["result"]}, {"vorhanden"})
        self.assertEqual(self.call("/api/designer")[1]["parts"][0]["state"], "übernommen")
        self.assertEqual(self.call("/api/designer/import", {"name": "../../etc"})[0], 400)
        self.assertEqual(self.call("/api/designer/pull", {})[0], 400)  # kein git-Klon

        status, data = self.call("/api/settings", {"designer": ""})
        self.assertEqual((status, data["designer"]), (200, None))


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
