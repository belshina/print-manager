"""Bibliothek: Dateien scannen und Metadaten (Bewertung, Notizen, Tags) verwalten.

Die Metadaten liegen als JSON direkt im zentralen Speicherort
(``<Bibliothek>/.print-manager/library.json``). Dadurch wandern Notizen und
Bewertungen mit, wenn der Ordner z. B. auf einem NAS liegt und von mehreren
Rechnern genutzt wird. Ist der Ordner schreibgeschützt, wird stattdessen
``~/.local/share/print-manager/libraries/<hash>.json`` verwendet.
"""

import hashlib
import json
import os
import shutil
import threading
import time
from pathlib import Path

from .config import atomic_write_text, cache_dir, data_dir
from .duplicates import DuplicateError, Ignored, Trash, find_groups, free_name, merge_meta, move_file
from .history import (LEGACY_ID, MAX_ENTRIES, MAX_PHOTOS, REMOVED_ID, HistoryError, Photos, Removed, blank_print,
                      is_plain, last_printed, new_id, normalize_fields, normalize_prints, prints_of, sorted_prints)
from .index import Index, public_fields
from .print_queue import normalize_queue_fields, now, queue_of

# Endung -> (Typ, im Browser als 3D darstellbar)
FILE_TYPES = {
    ".stl": ("mesh", True),
    ".obj": ("mesh", True),
    ".3mf": ("mesh", True),
    ".ply": ("mesh", True),
    ".amf": ("mesh", True),
    ".gcode": ("gcode", True),
    ".gco": ("gcode", True),
    ".g": ("gcode", True),
    ".bgcode": ("gcode", False),
    ".step": ("cad", False),
    ".stp": ("cad", False),
    ".scad": ("cad", False),
    ".f3d": ("cad", False),
    ".fcstd": ("cad", False),
    ".blend": ("cad", False),
    ".iges": ("cad", False),
    ".igs": ("cad", False),
    ".ctb": ("resin", False),
    ".lys": ("resin", False),
    ".chitubox": ("resin", False),
}

META_DIRNAME = ".print-manager"
META_FILENAME = "library.json"
META_FIELDS = ("rating", "notes", "tags", "printed", "prints", "queue")
META_VERSION = 3  # 2: Druckhistorie (M4), 3: Warteschlange (M6)
# Sicherung vor dem ersten Schreiben im neuen Format, je nach Version der vorhandenen Datei
BACKUP_NAMES = {1: "vor-druckhistorie", 2: "vor-warteschlange"}


def file_hash(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


MAX_TAGS = 30


def clean_tags(tags) -> list:
    """Tags aus Liste oder kommagetrennter Zeichenkette: getrimmt, ohne Dubletten (Groß/klein egal)."""
    if isinstance(tags, str):
        tags = tags.split(",")
    if not isinstance(tags, (list, tuple)):
        return []
    clean = []
    for t in tags:
        t = str(t).strip()[:50]
        if t and t.lower() not in (c.lower() for c in clean):
            clean.append(t)
    return clean


def merge_tags(current: list, add: list = (), remove: list = ()) -> list:
    """Tags ergänzen bzw. einzeln entfernen; alle übrigen bleiben in ihrer Reihenfolge erhalten."""
    gone = {t.lower() for t in remove}
    tags = [t for t in current if t.lower() not in gone]
    for t in add:
        if t.lower() not in (c.lower() for c in tags):
            if len(tags) >= MAX_TAGS:
                raise ValueError("Höchstens %d Tags je Datei" % MAX_TAGS)
            tags.append(t)
    return tags


def normalize_meta(raw: dict) -> dict:
    """Validiert eingehende Metadaten und gibt nur erlaubte Felder zurück."""
    out = {}
    if "rating" in raw:
        try:
            rating = int(raw["rating"] or 0)
        except (TypeError, ValueError):
            rating = 0
        out["rating"] = max(0, min(5, rating))
    if "notes" in raw:
        out["notes"] = str(raw["notes"] or "")[:100_000]
    if "tags" in raw:
        out["tags"] = clean_tags(raw["tags"])[:MAX_TAGS]
    for key in ("add_tags", "remove_tags"):
        if key in raw:
            out[key] = clean_tags(raw[key])[:MAX_TAGS]
    if "printed" in raw:
        out["printed"] = bool(raw["printed"])
    if "prints" in raw:
        out["prints"] = normalize_prints(raw["prints"])
        out["printed"] = bool(out["prints"])
    if "queue" in raw:
        queue = queue_of(raw)
        if queue:
            out["queue"] = queue
    return out


def is_empty_meta(entry: dict) -> bool:
    return not (entry.get("rating") or entry.get("notes") or entry.get("tags") or entry.get("printed")
                or entry.get("prints") or entry.get("queue"))


class Library:
    def __init__(self, root: str, index_path: Path = None):
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise NotADirectoryError(str(self.root))
        self.meta_path = self._choose_meta_path()
        if index_path is None:
            key = hashlib.sha1(str(self.root).encode("utf-8", "surrogateescape")).hexdigest()[:16]
            index_path = cache_dir() / "index" / (key + ".sqlite")
        self.index = Index(index_path)
        self.ignored = Ignored(self.meta_path.with_name(
            "dubletten.json" if self.meta_path.name == META_FILENAME else self.meta_path.stem + ".dubletten.json"))
        self.trash = Trash(self.root)
        # M4: Fotos neben library.json (bzw. neben der Ersatzdatei, wenn der Ordner schreibgeschützt ist),
        # entfernte Fotos in den Papierkorb
        if self.meta_path.name == META_FILENAME:
            self.photos = Photos(self.meta_path.with_name("fotos"), self.trash.dir / "fotos")
            removed_log = self.trash.dir / "druckhistorie.json"
        else:
            folder = self.meta_path.with_name(self.meta_path.stem + "-fotos")
            self.photos = Photos(folder, folder / "papierkorb")
            removed_log = folder / "papierkorb.json"
        # Gelöschte Druckeinträge und entfernte Fotos, damit sie sich zurückholen lassen
        self.removed_log = Removed(removed_log)
        self._disk_version = 0
        self.walk_count = 0
        self._lock = threading.RLock()
        self._files = {}  # relpath -> info dict
        self._meta = {}  # relpath -> meta dict
        self._meta_mtime = None
        self.scanning = False
        self.last_scan = None
        self._load_meta()

    # ------------------------------------------------------------ Metadaten
    def _choose_meta_path(self) -> Path:
        local = self.root / META_DIRNAME / META_FILENAME
        try:
            local.parent.mkdir(exist_ok=True)
            if os.access(local.parent, os.W_OK):
                return local
        except OSError:
            pass
        key = hashlib.sha1(str(self.root).encode()).hexdigest()[:16]
        return data_dir() / "libraries" / (key + ".json")

    def _load_meta(self) -> None:
        try:
            mtime = self.meta_path.stat().st_mtime_ns
        except OSError:
            self._meta, self._meta_mtime = {}, None
            return
        if mtime == self._meta_mtime:
            return
        try:
            with open(self.meta_path, encoding="utf-8") as fh:
                data = json.load(fh)
            files = data.get("files", {}) if isinstance(data, dict) else {}
            self._meta = {k: v for k, v in files.items() if isinstance(v, dict)}
            self._meta_mtime = mtime
            version = data.get("version", 1) if isinstance(data, dict) else 1
            self._disk_version = version if isinstance(version, int) else 1
        except (OSError, ValueError):
            # Defekte Datei nicht überschreiben, bevor sie gesichert wurde
            try:
                os.replace(self.meta_path, str(self.meta_path) + ".broken-%d" % int(time.time()))
            except OSError:
                pass
            self._meta, self._meta_mtime = {}, None

    def _save_meta(self) -> None:
        self._backup_old_format()
        payload = {"version": META_VERSION, "root": str(self.root), "files": self._meta}
        atomic_write_text(self.meta_path, json.dumps(payload, indent=1, ensure_ascii=False, sort_keys=True))
        self._disk_version = META_VERSION
        try:
            self._meta_mtime = self.meta_path.stat().st_mtime_ns
        except OSError:
            self._meta_mtime = None

    def backup_path(self, version: int = None) -> Path:
        name = BACKUP_NAMES.get(self._disk_version if version is None else version, BACKUP_NAMES[1])
        return self.meta_path.with_name(self.meta_path.stem + "." + name + ".json")

    def _backup_old_format(self) -> None:
        """Vor dem ersten Schreiben im neuen Format (M4) die alte Datei einmalig sichern."""
        if self._disk_version >= META_VERSION or not self.meta_path.is_file():
            return
        backup = self.backup_path()
        if not backup.exists():
            # Scheitert die Sicherung, wird auch nicht geschrieben (OSError geht an den Aufrufer)
            shutil.copy2(str(self.meta_path), str(backup))

    def _meta_view(self, rel: str) -> dict:
        entry = self._meta.get(rel, {})
        prints = sorted_prints(prints_of(entry))
        return {
            "rating": entry.get("rating", 0),
            "notes": entry.get("notes", ""),
            "tags": entry.get("tags", []),
            "printed": bool(prints),
            "prints": prints,
            "last_printed": last_printed(prints),
            "queue": queue_of(entry),
            "updated": entry.get("updated"),
        }

    def get_meta(self, rel: str) -> dict:
        with self._lock:
            self._load_meta()
            return self._meta_view(rel)

    def update_meta(self, rel: str, changes: dict) -> dict:
        changes = normalize_meta(changes)
        changes.pop("prints", None)  # Druckeinträge nur über add_print & Co.
        changes.pop("queue", None)  # Warteschlange nur über set_queue
        printed = changes.pop("printed", None)
        # Tags ergänzen/entfernen statt die ganze Liste zu ersetzen: so gehen keine Tags verloren,
        # die inzwischen woanders (anderer Tab, anderer Rechner) dazugekommen sind
        add = changes.pop("add_tags", [])
        remove = changes.pop("remove_tags", [])

        def apply(entry):
            entry.update(changes)
            if add or remove:
                entry["tags"] = merge_tags(entry.get("tags", []), add, remove)
            if printed is None:
                return
            # „Schon gedruckt“ (API, ältere Oberfläche): ein Eintrag ohne Angaben
            prints = prints_of(entry)
            if printed and not prints:
                prints = [blank_print(LEGACY_ID)]
            elif not printed:
                prints = [e for e in prints if not is_plain(e)]
            entry["prints"] = prints
            entry["printed"] = bool(prints)
        return self._change(rel, apply)

    def _change(self, rel: str, change) -> dict:
        """Metadaten einer Datei ändern und speichern; change(entry) bearbeitet eine Kopie des Eintrags."""
        path = self.resolve(rel)
        with self._lock:
            self._load_meta()  # Änderungen anderer Rechner übernehmen
            entry = dict(self._meta.get(rel, {}))
            change(entry)
            entry["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            try:
                st = path.stat()
                if entry.get("size") != st.st_size or not entry.get("hash"):
                    entry["hash"] = file_hash(path)
                entry["size"] = st.st_size
            except OSError:
                pass
            if is_empty_meta(entry):
                self._meta.pop(rel, None)
            else:
                self._meta[rel] = entry
            self._save_meta()
        return self.get_meta(rel)

    # ------------------------------------------------------------ Druckhistorie (M4)
    def _prints_change(self, rel: str, change) -> dict:
        """Wie _change, für die Druckeinträge: change(prints) liefert die neue Liste."""
        def apply(entry):
            prints = change(prints_of(entry))
            if len(prints) > MAX_ENTRIES:
                raise HistoryError("Höchstens %d Einträge je Modell" % MAX_ENTRIES)
            entry["prints"] = prints
            entry["printed"] = bool(prints)
        return self._change(rel, apply)

    @staticmethod
    def _find(prints: list, entry_id: str) -> dict:
        for e in prints:
            if e["id"] == entry_id:
                return e
        raise HistoryError("Diesen Druckeintrag gibt es nicht mehr – bitte die Ansicht aktualisieren.")

    def add_print(self, rel: str, fields: dict, dequeue: bool = False) -> tuple:
        """Neuen Druckeintrag anlegen. Liefert (Metadaten, Eintrags-ID).

        dequeue: ein Stück aus der Warteschlange (M6) abziehen, beim letzten das Modell herausnehmen.
        Beides landet in einem Schreibvorgang.
        """
        fields = normalize_fields(fields)
        entry = blank_print(new_id())
        entry.update(fields)
        entry["created"] = time.strftime("%Y-%m-%dT%H:%M:%S")

        def change(prints):
            # Das alte Häkchen ohne Angaben wird vom ersten richtigen Eintrag abgelöst
            return [e for e in prints if not (e["id"] == LEGACY_ID and is_plain(e))] + [entry]

        def apply(meta):
            prints = change(prints_of(meta))
            if len(prints) > MAX_ENTRIES:
                raise HistoryError("Höchstens %d Einträge je Modell" % MAX_ENTRIES)
            meta["prints"] = prints
            meta["printed"] = True
            queue = queue_of(meta)
            if dequeue and queue:
                if queue["count"] > 1:
                    meta["queue"] = dict(queue, count=queue["count"] - 1)
                else:
                    meta.pop("queue", None)
        return self._change(rel, apply), entry["id"]

    # ------------------------------------------------------------ Warteschlange (M6)
    def set_queue(self, rel: str, fields) -> dict:
        """Modell in die Warteschlange stellen oder Angaben ändern; fields None nimmt es heraus."""
        if fields is not None:
            fields = normalize_queue_fields(fields)

        def apply(entry):
            if fields is None:
                entry.pop("queue", None)
                return
            queue = queue_of(entry) or {"added": now(), "material": "", "count": 1, "note": ""}
            queue.update(fields)
            entry["queue"] = queue
        return self._change(rel, apply)

    def update_print(self, rel: str, entry_id: str, fields: dict) -> dict:
        fields = normalize_fields(fields)

        def change(prints):
            self._find(prints, entry_id).update(fields)
            return prints
        return self._prints_change(rel, change)

    def delete_print(self, rel: str, entry_id: str) -> dict:
        with self._lock:
            self._load_meta()
            entry = self._find(prints_of(self._meta.get(rel, {})), entry_id)
            # Protokoll zuerst: Bricht das Speichern ab, ist der Eintrag noch da (der Datensatz dann überzählig)
            record = self.removed_log.add({"kind": "print", "path": rel, "hash": self._meta[rel].get("hash"),
                                           "entry": entry})

            def change(prints):
                self._find(prints, entry_id)
                return [e for e in prints if e["id"] != entry_id]
            try:
                meta = self._prints_change(rel, change)
            except Exception:
                self.removed_log.drop(record)
                raise
            for name in entry["photos"]:
                self._discard_photo(name)
            return meta

    def add_print_photo(self, rel: str, entry_id: str, data: bytes) -> dict:
        with self._lock:
            self._load_meta()
            entry = self._find(prints_of(self._meta.get(rel, {})), entry_id)  # vor dem Speichern prüfen
            if len(entry["photos"]) >= MAX_PHOTOS:
                raise HistoryError("Höchstens %d Fotos je Eintrag" % MAX_PHOTOS)
        name = self.photos.save(data)

        def change(prints):
            e = self._find(prints, entry_id)
            if len(e["photos"]) >= MAX_PHOTOS:
                raise HistoryError("Höchstens %d Fotos je Eintrag" % MAX_PHOTOS)
            e["photos"] = e["photos"] + [name]
            return prints
        try:
            return self._prints_change(rel, change)
        except Exception:
            self.photos.discard(name)  # nicht zugeordnet: in den Papierkorb statt liegen lassen
            raise

    def remove_print_photo(self, rel: str, entry_id: str, name: str) -> dict:
        with self._lock:
            self._load_meta()
            if name not in self._find(prints_of(self._meta.get(rel, {})), entry_id)["photos"]:
                raise HistoryError("Dieses Foto gehört nicht zu dem Eintrag.")
            record = self.removed_log.add({"kind": "photo", "path": rel, "hash": self._meta[rel].get("hash"),
                                           "entry_id": entry_id, "photo": name})

            def change(prints):
                e = self._find(prints, entry_id)
                if name not in e["photos"]:
                    raise HistoryError("Dieses Foto gehört nicht zu dem Eintrag.")
                e["photos"] = [p for p in e["photos"] if p != name]
                return prints
            try:
                meta = self._prints_change(rel, change)
            except Exception:
                self.removed_log.drop(record)
                raise
            self._discard_photo(name)
            return meta

    def _discard_photo(self, name) -> None:
        """Foto in den Papierkorb, sofern kein anderer Eintrag (z. B. nach Zusammenführen) darauf verweist."""
        with self._lock:
            for entry in self._meta.values():
                if any(name in e["photos"] for e in prints_of(entry)):
                    return
            self.photos.discard(name)

    def _revive_photos(self, meta) -> None:
        """Fotos, auf die zurückgeholte Notizen verweisen, aus dem Foto-Papierkorb holen."""
        for e in prints_of(meta or {}):
            for name in e["photos"]:
                try:
                    self.photos.restore(name)
                except OSError:
                    pass  # Foto bleibt im Papierkorb, der Eintrag zeigt „fehlt“

    # ------------------------------------------------------------ Zurückholen (Lücke aus M4)
    def _file_exists(self, rel: str) -> bool:
        try:
            return self.resolve(rel).is_file()
        except (ValueError, PermissionError, DuplicateError):
            return False

    def _removed_target(self, rec: dict, by_hash: dict = None):
        """Datei, zu der ein Datensatz jetzt gehört, oder None. by_hash: Inhalts-Hash -> Pfad (_hashes())."""
        if rec["kind"] == "photo":
            # Der Eintrag kann umgezogen sein, z. B. beim Zusammenführen von Dubletten
            def has_entry(rel):
                return any(e["id"] == rec["entry_id"] for e in prints_of(self._meta.get(rel, {})))
            if has_entry(rec["path"]) and self._file_exists(rec["path"]):
                return rec["path"]
            return next((rel for rel in sorted(self._meta) if has_entry(rel) and self._file_exists(rel)), None)
        if self._file_exists(rec["path"]):
            return rec["path"]
        if rec["hash"]:  # umbenannt oder verschoben
            rel = (self._hashes() if by_hash is None else by_hash).get(rec["hash"])
            return rel if rel and self._file_exists(rel) else None
        return None

    def _hashes(self) -> dict:
        """Inhalts-Hash -> Pfad für die eingelesenen Dateien (aus Notizen und Index)."""
        out = {}
        for rel, row in sorted(self._current_rows().items(), reverse=True):
            if row["sha1"]:
                out[row["sha1"]] = rel
        for rel in sorted(self._meta, reverse=True):
            if self._meta[rel].get("hash") and rel in self._files:
                out[self._meta[rel]["hash"]] = rel
        return out

    def removed(self, rel: str = None) -> list:
        """Gelöschte Druckeinträge und entfernte Fotos, neueste zuerst; mit rel nur die dieser Datei."""
        with self._lock:
            self._load_meta()
            out, by_hash = [], None
            for rec in reversed(self.removed_log.load()):
                if rec["kind"] == "print" and by_hash is None and not self._file_exists(rec["path"]):
                    by_hash = self._hashes()
                target = self._removed_target(rec, by_hash)
                # Ohne Ziel erscheint der Datensatz bei seinem alten Pfad (mit Hinweis)
                if rel is not None and rel != (target or rec["path"]):
                    continue
                item = {k: rec[k] for k in ("id", "kind", "time", "path")}
                item["target"] = target
                if rec["kind"] == "print":
                    item["entry"] = rec["entry"]
                    photos = rec["entry"]["photos"]
                else:
                    item["entry_id"] = rec["entry_id"]
                    photos = [rec["photo"]]
                item["photos"] = [{"name": n, "trash": self.photos.in_trash(n)} for n in photos]
                if target is None:
                    item["blocked"] = ("Der Druckeintrag zu diesem Foto ist gelöscht. Erst den Eintrag zurückholen."
                                       if rec["kind"] == "photo" else
                                       "Die Datei gibt es hier nicht mehr. Erst die Datei zurückholen.")
                out.append(item)
            return out

    def restore_removed(self, record_id: str) -> tuple:
        """Gelöschten Druckeintrag oder entferntes Foto zurückholen. Liefert (Pfad, Metadaten)."""
        if not isinstance(record_id, str) or not REMOVED_ID.match(record_id):
            raise HistoryError("Unbekannter Papierkorb-Eintrag")
        with self._lock:
            self._load_meta()
            rec = self.removed_log.get(record_id)
            rel = self._removed_target(rec)
            if rel is None:
                raise HistoryError("Der Druckeintrag zu diesem Foto ist gelöscht – erst den Eintrag zurückholen."
                                   if rec["kind"] == "photo" else
                                   "%s gibt es nicht mehr – erst die Datei zurückholen oder den Ordner neu einlesen."
                                   % rec["path"])
            if rec["kind"] == "photo":
                return rel, self._restore_photo(rec, rel)
            return rel, self._restore_print(rec, rel)

    def _restore_print(self, rec: dict, rel: str) -> dict:
        entry = rec["entry"]
        if any(e["id"] == entry["id"] for e in prints_of(self._meta.get(rel, {}))):
            self.removed_log.drop(rec["id"])  # schon wieder da, z. B. von Hand
            return self._meta_view(rel)
        revived = []
        for name in entry["photos"]:
            was_there = self.photos.path(name).is_file()
            if self.photos.restore(name) and not was_there:
                revived.append(name)
        entry = dict(entry, photos=[n for n in entry["photos"] if self.photos.path(n).is_file()])

        def change(prints):
            if any(e["id"] == entry["id"] for e in prints):
                return prints
            if not is_plain(entry):
                prints = [e for e in prints if not (e["id"] == LEGACY_ID and is_plain(e))]
            return prints + [entry]
        try:
            meta = self._prints_change(rel, change)
        except Exception:
            for name in revived:
                self.photos.discard(name)
            raise
        self.removed_log.drop(rec["id"])
        return meta

    def _restore_photo(self, rec: dict, rel: str) -> dict:
        name = rec["photo"]
        entry = self._find(prints_of(self._meta.get(rel, {})), rec["entry_id"])
        if name not in entry["photos"] and len(entry["photos"]) >= MAX_PHOTOS:
            raise HistoryError("Höchstens %d Fotos je Eintrag" % MAX_PHOTOS)
        was_there = self.photos.path(name).is_file()
        if not self.photos.restore(name):
            self.removed_log.drop(rec["id"])
            raise HistoryError("Das Foto liegt nicht mehr im Papierkorb.")

        def change(prints):
            e = self._find(prints, rec["entry_id"])
            if name not in e["photos"]:
                e["photos"] = e["photos"] + [name]
            return prints
        try:
            meta = self._prints_change(rel, change)
        except Exception:
            if not was_there:
                self.photos.discard(name)
            raise
        self.removed_log.drop(rec["id"])
        return meta

    def materials(self) -> list:
        with self._lock:
            self._load_meta()
            seen = {}
            for entry in self._meta.values():
                for e in prints_of(entry):
                    if e["material"]:
                        seen.setdefault(e["material"].lower(), e["material"])
        return sorted(seen.values(), key=str.lower)

    # ------------------------------------------------------------ Dateien
    def resolve(self, rel: str) -> Path:
        """Relativen Pfad sicher in einen absoluten Pfad innerhalb der Bibliothek umwandeln."""
        if not rel or "\x00" in rel:
            raise ValueError("ungültiger Pfad")
        candidate = (self.root / rel).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise PermissionError("Pfad liegt außerhalb der Bibliothek")
        return candidate

    def scan(self) -> int:
        with self._lock:
            if self.scanning:
                return len(self._files)
            self.scanning = True
        try:
            found = {}
            self.walk_count = 0
            for dirpath, dirnames, filenames in os.walk(self.root, onerror=lambda e: None):
                dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
                for name in filenames:
                    if name.startswith("."):
                        continue
                    ext = os.path.splitext(name)[1].lower()
                    if ext not in FILE_TYPES:
                        continue
                    full = Path(dirpath) / name
                    try:
                        st = full.stat()
                    except OSError:
                        continue
                    rel = full.relative_to(self.root).as_posix()
                    kind, previewable = FILE_TYPES[ext]
                    found[rel] = {
                        "path": rel,
                        "name": name,
                        "dir": os.path.dirname(rel),
                        "ext": ext[1:],
                        "kind": kind,
                        "previewable": previewable,
                        "size": st.st_size,
                        "mtime": int(st.st_mtime),
                        "mtime_ns": st.st_mtime_ns,
                    }
                    self.walk_count += 1
            with self._lock:
                self._files = found  # Liste ist sofort sichtbar, Index folgt
            # M1: nur neue oder geänderte Dateien (Größe + Änderungszeit) auswerten
            self.index.update(self.root, {
                rel: {"size": f["size"], "mtime_ns": f["mtime_ns"], "ext": f["ext"]}
                for rel, f in found.items()})
            with self._lock:
                self._load_meta()
                if self._relink_moved(found):
                    self._save_meta()
                self.last_scan = time.time()
            return len(found)
        finally:
            self.scanning = False

    def _relink_moved(self, found: dict) -> bool:
        """Notizen verschobener/umbenannter Dateien anhand des Inhalts-Hashs neu zuordnen."""
        orphans = {}
        for rel, entry in self._meta.items():
            if rel not in found and entry.get("hash") and entry.get("size") is not None:
                orphans.setdefault(entry["size"], []).append(rel)
        if not orphans:
            return False
        changed = False
        for rel, info in found.items():
            if rel in self._meta or info["size"] not in orphans:
                continue
            digest = self.index.sha1(rel)
            if not digest:
                try:
                    digest = file_hash(self.root / rel)
                except OSError:
                    continue
            for old in orphans[info["size"]]:
                if old in self._meta and self._meta[old].get("hash") == digest:
                    self._meta[rel] = self._meta.pop(old)
                    orphans[info["size"]].remove(old)
                    changed = True
                    break
        return changed

    def files(self) -> list:
        with self._lock:
            self._load_meta()
            rows = self.index.rows()
            result = []
            for rel, info in self._files.items():
                item = dict(info)
                item.pop("mtime_ns", None)
                item["meta"] = self._meta_view(rel)
                row = rows.get(rel)
                # Nur aktuelle Index-Einträge verwenden
                if row and row["size"] == info["size"] and row["mtime_ns"] == info["mtime_ns"]:
                    item["index"] = public_fields(row)
                else:
                    item["index"] = None
                result.append(item)
        result.sort(key=lambda f: f["path"].lower())
        return result

    # ------------------------------------------------------------ Dubletten (M3)
    def _current_rows(self) -> dict:
        """Index-Zeilen, die zum aktuellen Dateistand passen."""
        rows = self.index.rows()
        return {rel: rows[rel] for rel, f in self._files.items()
                if rel in rows and rows[rel]["size"] == f["size"] and rows[rel]["mtime_ns"] == f["mtime_ns"]}

    def duplicates(self) -> list:
        with self._lock:
            # Verknüpfungen sind keine Kopien: Würde ihr Ziel aussortiert, wäre der Inhalt weg
            rows = {rel: r for rel, r in self._current_rows().items() if not (self.root / rel).is_symlink()}
            groups = find_groups(rows)
            self.ignored.mark(groups)
            return groups

    def _group_with(self, paths) -> dict:
        wanted = set(paths)
        for group in self.duplicates():
            if wanted <= set(group["paths"]):
                return group
        raise DuplicateError("Diese Dateien bilden keine Dubletten-Gruppe mehr – bitte die Ansicht aktualisieren.")

    def ignore_duplicates(self, paths, ignored=True) -> None:
        with self._lock:
            wanted = set(paths)
            for group in self.duplicates():
                if wanted == set(group["paths"]):
                    return self.ignored.set(group["hashes"], ignored)
            raise DuplicateError("Die Gruppe hat sich geändert – bitte die Ansicht aktualisieren.")

    def _check_idle(self) -> None:
        if self.scanning:
            raise DuplicateError("Der Ordner wird gerade eingelesen – bitte kurz warten.")

    def _check_unchanged(self, rel: str) -> None:
        info = self._files.get(rel)
        try:
            st = (self.root / rel).stat()
        except OSError:
            st = None
        if not info or not st or (st.st_size, st.st_mtime_ns) != (info["size"], info["mtime_ns"]):
            raise DuplicateError("%s wurde inzwischen geändert – bitte den Ordner neu einlesen." % rel)

    def discard_duplicates(self, keep: str, remove: list) -> dict:
        """Dateien in den Papierkorb verschieben, ihre Notizen usw. bei keep zusammenführen."""
        remove = list(dict.fromkeys(remove))
        if not remove or keep in remove:
            raise DuplicateError("Eine Datei behalten und mindestens eine andere auswählen.")
        with self._lock:
            self._check_idle()
            self._group_with([keep] + remove)
            for rel in [keep] + remove:
                self._check_unchanged(rel)
            self._load_meta()
            before = self._meta.get(keep)
            merged = merge_meta(before or {}, [(rel, self._meta.get(rel, {})) for rel in remove])
            after = dict(before or {})
            after.update(normalize_meta(merged))
            if not is_empty_meta(after) and after != before:
                after.update(updated=time.strftime("%Y-%m-%dT%H:%M:%S"), size=self._files[keep]["size"],
                             hash=self.index.sha1(keep))
            else:
                after = before
            moved = []
            try:
                entry = self.trash.new_entry()
                # Protokoll zuerst: So bleibt auch ein abgebrochener Vorgang wiederherstellbar
                self.trash.write(entry, {
                    "version": 1, "time": time.time(), "keep": keep, "keep_before": before, "keep_after": after,
                    "files": [{"path": rel, "size": self._files[rel]["size"], "sha1": self.index.sha1(rel),
                               "meta": self._meta.get(rel)} for rel in remove]})
                for rel in remove:
                    move_file(self.root / rel, self.trash.file_path(entry, rel))
                    moved.append(rel)
                for rel in remove:
                    self._meta.pop(rel, None)
                if after:
                    self._meta[keep] = after
                self._save_meta()
            except OSError as exc:
                for rel in moved:
                    move_file(self.trash.file_path(entry, rel), self.root / rel)
                self._meta_mtime = None
                self._load_meta()  # Stand von der Platte, die Änderung gilt als nicht passiert
                raise DuplicateError("Verschieben nicht möglich, es wurde nichts geändert: %s" % exc)
            self._files = {rel: f for rel, f in self._files.items() if rel not in moved}
            return {"id": entry, "moved": moved}

    def restore_trash(self, entry: str) -> list:
        """Einen Papierkorb-Vorgang rückgängig machen. Liefert [(alter Pfad, neuer Pfad)]."""
        with self._lock:
            self._check_idle()
            data = self.trash.read(entry)
            self._load_meta()
            restored = []
            try:
                for f in data["files"]:
                    target = self.root / f["path"]
                    src = self.trash.file_path(entry, f["path"])
                    if self.root not in target.resolve().parents or self.trash.dir not in src.resolve().parents:
                        raise DuplicateError("Ungültiger Pfad im Papierkorb: %s" % f["path"])
                    if not src.is_file():
                        continue  # schon zurückgeholt oder von Hand entfernt
                    target = free_name(target)
                    move_file(src, target)
                    rel = target.relative_to(self.root).as_posix()
                    if f.get("meta"):
                        self._meta[rel] = f["meta"]
                        # Fotos, die nach dem Zusammenführen mit einem gelöschten Eintrag in den
                        # Papierkorb kamen, gehören wieder zur zurückgeholten Datei
                        self._revive_photos(f["meta"])
                    restored.append((f["path"], rel))
            except OSError as exc:
                raise DuplicateError("Wiederherstellen nicht vollständig möglich: %s" % exc)
            finally:
                # Zusammengeführte Notizen nur zurücknehmen, wenn sie seitdem niemand bearbeitet hat
                keep = data.get("keep")
                if len(restored) == len(data["files"]) and data.get("keep_after") \
                        and self._meta.get(keep) == data["keep_after"]:
                    if data.get("keep_before"):
                        self._meta[keep] = data["keep_before"]
                        self._revive_photos(data["keep_before"])
                    else:
                        self._meta.pop(keep, None)
                if restored:
                    self._save_meta()
            if not restored:
                raise DuplicateError("Im Papierkorb liegt zu diesem Vorgang keine Datei mehr.")
            self.trash.finish(entry)
            return restored

    def close(self) -> None:
        self.index.close()

    def progress(self) -> dict:
        if not self.scanning:
            return {"phase": "idle", "done": 0, "total": 0, "current": ""}
        p = dict(self.index.progress)
        if p["phase"] == "idle":
            return {"phase": "walk", "done": self.walk_count, "total": 0, "current": ""}
        return p

    def index_info(self, rel: str):
        return public_fields(self.index.row(rel))

    def file_info(self, rel: str):
        with self._lock:
            return self._files.get(rel)

    def all_tags(self) -> list:
        with self._lock:
            self._load_meta()
            tags = {}
            for entry in self._meta.values():
                for t in entry.get("tags", []):
                    tags.setdefault(t.lower(), t)
        return sorted(tags.values(), key=str.lower)
