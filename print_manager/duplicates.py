"""Dubletten (M3): Erkennung, „Kein Duplikat“ und Papierkorb.

Erkennung in drei Stufen, ausschließlich aus den Indexdaten:

* ``identical``: gleicher SHA-1, also garantiert derselbe Inhalt
* ``shape``: gleiche Dreieckszahl, gleiches Volumen, gleiche Oberfläche. Das
  erkennt auch gedrehte, verschobene oder neu exportierte Modelle, ist aber nur
  ein Verdacht: Gespiegelte Teile liefern dieselben Werte.
* ``scaled``: gleiche Proportionen, andere Größe

Gelöscht wird nie etwas. Aussortierte Dateien wandern in
``<Bibliothek>/.print-manager/papierkorb/<Vorgang>/`` und lassen sich von dort
samt Notizen, Tags und Bewertung wiederherstellen.
"""

import errno
import json
import os
import shutil
import time
from collections import Counter
from pathlib import Path

from .config import atomic_write_text
from .history import merge_prints, prints_of
from .print_queue import merge_queue

# Relative Toleranz für Volumen und Oberfläche. Gemessen an Testkörpern: Rundung
# beim Export (32-Bit-Zahlen in STL, Text in 3MF) macht bis etwa 3e-6 aus, ein um
# 0,05 mm verschobener Punkt an einem 50-mm-Teil schon mehr als 3e-5.
SHAPE_TOLERANCE = 1e-5
DIMS_TOLERANCE = 1e-4
MIN_SCALE = 1e-3  # kleinere Abweichungen sind Varianten, keine Skalierung

TRASH_DIRNAME = "papierkorb"
MANIFEST = "vorgang.json"


class DuplicateError(ValueError):
    """Aktion nicht möglich; die Meldung ist für die Oberfläche bestimmt."""


def _close(a, b, tolerance):
    return abs(a - b) <= tolerance * max(abs(a), abs(b))


def _has_shape(row):
    return bool(row["status"] == "ok" and row["triangles"] and row["area"] and row["volume"]
                and row["dx"] is not None)


def _dims(row):
    return sorted((row["dx"], row["dy"], row["dz"]))


def same_shape(a, b, tolerance=SHAPE_TOLERANCE):
    return (a["triangles"] == b["triangles"] and _close(a["volume"], b["volume"], tolerance)
            and _close(a["area"], b["area"], tolerance))


def scale_factor(a, b):
    """Faktor, um den b größer ist als a, falls beide sonst gleich sind; sonst None."""
    if a["triangles"] != b["triangles"]:
        return None
    factor = (b["volume"] / a["volume"]) ** (1 / 3)
    if abs(factor - 1) < MIN_SCALE or not _close(a["area"] * factor ** 2, b["area"], 2 * SHAPE_TOLERANCE):
        return None
    if not all(_close(x * factor, y, DIMS_TOLERANCE) for x, y in zip(_dims(a), _dims(b))):
        return None
    return factor


def _cluster(items, key, window, linked):
    """Elemente über die (transitive) Beziehung linked(a, b) zusammenfassen.

    Verglichen werden nur Elemente, deren key um höchstens window (relativ)
    auseinanderliegt. Das hält auch große Sammlungen schnell.
    """
    items = sorted(items, key=key)
    keys = [key(i) for i in items]
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, item in enumerate(items):
        for j in range(i + 1, len(items)):
            if not _close(keys[i], keys[j], window):
                break
            if linked(item, items[j]):
                parent[find(j)] = find(i)
    clusters = {}
    for i, item in enumerate(items):
        clusters.setdefault(find(i), []).append(item)
    return list(clusters.values())


def find_groups(rows):
    """rows: {rel: Index-Zeile} → Liste von Gruppen, sicherste Stufe zuerst."""
    by_hash = {}
    for rel in sorted(rows, key=str.lower):
        if rows[rel]["sha1"] and rows[rel]["size"]:
            by_hash.setdefault(rows[rel]["sha1"], []).append(rel)

    groups, by_triangles = [], {}
    for rels in by_hash.values():
        row = rows[rels[0]]
        if _has_shape(row):
            by_triangles.setdefault(row["triangles"], []).append(rels)
        elif len(rels) > 1:
            groups.append({"kind": "identical", "paths": rels})

    def row_of(rels):
        return rows[rels[0]]

    def scaled(a, b):
        return scale_factor(row_of(a), row_of(b)) is not None

    for hash_sets in by_triangles.values():
        shapes = _cluster(hash_sets, lambda a: row_of(a)["volume"], SHAPE_TOLERANCE,
                          lambda a, b: same_shape(row_of(a), row_of(b)))
        for shape in shapes:
            paths = sorted((rel for rels in shape for rel in rels), key=str.lower)
            if len(paths) > 1:
                groups.append({"kind": "identical" if len(shape) == 1 else "shape", "paths": paths})
        # Oberfläche^1,5 / Volumen ist unabhängig von der Größe
        for sizes in _cluster(shapes, lambda a: row_of(a[0])["area"] ** 1.5 / row_of(a[0])["volume"], 1e-4,
                              lambda a, b: any(scaled(x, y) for x in a for y in b)):
            if len(sizes) > 1:
                # Je Größe genügt ein Vertreter, gleiche Dateien stehen schon in ihrer eigenen
                # Gruppe. Bevorzugt einer, der nicht gedreht ist und sich daher vergleichen lässt.
                paths = []
                for shape in sizes:
                    others = [y for s in sizes if s is not shape for y in s]
                    paths.append(next((x for x in shape if any(scaled(x, y) for y in others)), shape[0])[0])
                paths.sort(key=lambda rel: rows[rel]["volume"])
                groups.append({"kind": "scaled", "paths": paths})

    for group in groups:
        _annotate(group, rows)
    order = {"identical": 0, "shape": 1, "scaled": 2}
    groups.sort(key=lambda g: (order[g["kind"]], g["paths"][0].lower()))
    return groups


def _annotate(group, rows):
    paths = group["paths"]
    first = rows[paths[0]]
    letters, files = {}, []
    for rel in paths:
        row = rows[rel]
        item = {"path": rel, "content": letters.setdefault(row["sha1"], len(letters) + 1)}
        if group["kind"] == "shape":
            item["rotated"] = not all(_close(x, y, 1e-3) for x, y in zip(_dims(first), _dims(row)))
        elif group["kind"] == "scaled":
            item["scale"] = round((row["volume"] / first["volume"]) ** (1 / 3), 4)
        files.append(item)
    group["files"] = files
    group["hashes"] = sorted(rows[rel]["sha1"] for rel in paths)


def merge_meta(keep, others):
    """Notizen, Tags, Bewertung, Druckhistorie und Warteschlange zusammenführen.

    others: Liste von (Pfad, Metadaten). Eine vorhandene Bewertung der
    behaltenen Datei hat Vorrang, sonst zählt die beste der übrigen. Ebenso
    die Warteschlange (M6): die der behaltenen Datei, sonst die älteste.
    """
    prints = merge_prints(prints_of(keep), *(prints_of(m) for _, m in others))
    out = {
        "rating": keep.get("rating") or max([m.get("rating") or 0 for _, m in others] or [0]),
        "printed": bool(prints),
        "prints": prints,
        "tags": list(keep.get("tags") or []),
        "notes": keep.get("notes") or "",
    }
    queue = merge_queue(keep, others)
    if queue:
        out["queue"] = queue
    for rel, meta in others:
        for tag in meta.get("tags") or []:
            if tag.lower() not in (t.lower() for t in out["tags"]):
                out["tags"].append(tag)
        note = (meta.get("notes") or "").strip()
        if note and note not in out["notes"]:
            out["notes"] = (out["notes"].rstrip() + "\n\nAus %s:\n%s" % (rel, note)
                            if out["notes"].strip() else note)
    return out


# ------------------------------------------------------------------ „Kein Duplikat“
class Ignored:
    """Merkt sich Gruppen, die keine Dubletten sind.

    Gespeichert werden Prüfsummen statt Pfade, damit die Entscheidung auch
    Umbenennen und Verschieben übersteht. Kommt eine weitere Datei zur Gruppe
    hinzu, erscheint sie wieder.
    """

    def __init__(self, path: Path):
        self.path = Path(path)

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return [[str(h) for h in e] for e in data["ignored"] if isinstance(e, list)]
        except FileNotFoundError:
            return []
        except (ValueError, KeyError, TypeError):
            # defekte Datei sichern statt überschreiben
            os.replace(str(self.path), "%s.broken-%d" % (self.path, int(time.time())))
            return []

    @staticmethod
    def _covers(entry, hashes):
        return not Counter(hashes) - Counter(entry)

    def mark(self, groups):
        entries = self._load()
        for group in groups:
            group["ignored"] = any(self._covers(e, group["hashes"]) for e in entries)

    def set(self, hashes, ignored):
        entries = self._load()
        if ignored:
            if not any(self._covers(e, hashes) for e in entries):
                entries = [e for e in entries if not self._covers(hashes, e)] + [sorted(hashes)]
        else:
            entries = [e for e in entries if not self._covers(e, hashes)]
        atomic_write_text(self.path, json.dumps({"version": 1, "ignored": entries}, indent=1))


# ------------------------------------------------------------------ Papierkorb
def move_file(src: Path, dst: Path):
    """Verschieben, ohne je eine vorhandene Datei zu überschreiben."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(str(dst)):
        raise FileExistsError(errno.EEXIST, "Ziel existiert bereits", str(dst))
    try:
        os.rename(str(src), str(dst))
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.move(str(src), str(dst))  # Unterordner liegt auf einem anderen Laufwerk


def free_name(path: Path) -> Path:
    """Freier Dateiname, falls am alten Ort inzwischen etwas anderes liegt."""
    candidate, n = path, 1
    while os.path.lexists(str(candidate)):
        suffix = " (wiederhergestellt%s)" % ("" if n == 1 else " %d" % n)
        candidate = path.with_name(path.stem + suffix + path.suffix)
        n += 1
    return candidate


class Trash:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.dir = self.root / ".print-manager" / TRASH_DIRNAME

    def new_entry(self) -> str:
        base = time.strftime("%Y-%m-%d_%H-%M-%S")
        name, n = base, 2
        while True:
            try:
                (self.dir / name).mkdir(parents=True)
                return name
            except FileExistsError:
                name, n = "%s_%d" % (base, n), n + 1

    def file_path(self, entry_id, rel) -> Path:
        return self.dir / entry_id / "dateien" / rel

    def write(self, entry_id, data):
        atomic_write_text(self.dir / entry_id / MANIFEST, json.dumps(data, indent=1, ensure_ascii=False))

    def read(self, entry_id):
        # nur direkte Unterordner des Papierkorbs, keine Pfade
        if not entry_id or entry_id != os.path.basename(entry_id) or entry_id.startswith("."):
            raise DuplicateError("Unbekannter Papierkorb-Eintrag")
        try:
            data = json.loads((self.dir / entry_id / MANIFEST).read_text(encoding="utf-8"))
            if not isinstance(data["files"], list):
                raise ValueError
            return data
        except (OSError, ValueError, KeyError, TypeError):
            raise DuplicateError("Papierkorb-Eintrag nicht lesbar: %s" % entry_id)

    def entries(self):
        try:
            names = sorted((e.name for e in os.scandir(str(self.dir)) if e.is_dir()), reverse=True)
        except OSError:
            return []
        out = []
        for name in names:
            try:
                data = self.read(name)
            except DuplicateError:
                continue
            files = [f for f in data["files"] if self.file_path(name, f["path"]).is_file()]
            if files:
                out.append({"id": name, "time": data.get("time"), "keep": data.get("keep"),
                            "files": [{"path": f["path"], "size": f.get("size", 0)} for f in files]})
        return out

    def finish(self, entry_id):
        """Leeren Vorgang wegräumen. Löscht nur die Verwaltungsdatei und leere Ordner."""
        base = self.dir / entry_id
        for dirpath, _dirs, _files in os.walk(str(base), topdown=False):
            if Path(dirpath) != base:
                try:
                    os.rmdir(dirpath)
                except OSError:
                    return  # es liegt noch etwas darin
        try:
            (base / MANIFEST).unlink()
            os.rmdir(str(base))
        except OSError:
            pass
