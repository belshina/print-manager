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
import threading
import time
from pathlib import Path

from .config import atomic_write_text, cache_dir, data_dir
from .duplicates import DuplicateError, Ignored, Trash, find_groups, free_name, merge_meta, move_file
from .history import (LEGACY_ID, MAX_ENTRIES, HistoryError, Photos, blank_entry, history_of, is_plain,
                      new_id, normalize_fields, sorted_history)
from .index import Index, public_fields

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
META_FIELDS = ("rating", "notes", "tags", "printed")


def file_hash(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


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
        tags = raw["tags"] or []
        if isinstance(tags, str):
            tags = tags.split(",")
        clean = []
        for t in tags:
            t = str(t).strip()[:50]
            if t and t.lower() not in (c.lower() for c in clean):
                clean.append(t)
        out["tags"] = clean[:30]
    if "printed" in raw:
        out["printed"] = bool(raw["printed"])
    return out


def is_empty_meta(entry: dict) -> bool:
    return not (entry.get("rating") or entry.get("notes") or entry.get("tags") or entry.get("printed")
                or entry.get("history"))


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
        # M4: Fotos neben library.json (bzw. neben der Ersatzdatei, wenn der Ordner schreibgeschützt ist)
        self.photos = Photos(self.meta_path.with_name(
            "fotos" if self.meta_path.name == META_FILENAME else self.meta_path.stem + "-fotos"))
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
        except (OSError, ValueError):
            # Defekte Datei nicht überschreiben, bevor sie gesichert wurde
            try:
                os.replace(self.meta_path, str(self.meta_path) + ".broken-%d" % int(time.time()))
            except OSError:
                pass
            self._meta, self._meta_mtime = {}, None

    def _save_meta(self) -> None:
        payload = {"version": 1, "root": str(self.root), "files": self._meta}
        atomic_write_text(self.meta_path, json.dumps(payload, indent=1, ensure_ascii=False, sort_keys=True))
        try:
            self._meta_mtime = self.meta_path.stat().st_mtime_ns
        except OSError:
            self._meta_mtime = None

    def _meta_view(self, rel: str) -> dict:
        entry = self._meta.get(rel, {})
        history = sorted_history(history_of(entry))
        return {
            "rating": entry.get("rating", 0),
            "notes": entry.get("notes", ""),
            "tags": entry.get("tags", []),
            "printed": bool(history),
            "history": history,
            "updated": entry.get("updated"),
        }

    def get_meta(self, rel: str) -> dict:
        with self._lock:
            self._load_meta()
            return self._meta_view(rel)

    def update_meta(self, rel: str, changes: dict) -> dict:
        changes = normalize_meta(changes)
        printed = changes.pop("printed", None)
        return self._change(rel, lambda entry: self._apply_printed(entry, printed, changes))

    @staticmethod
    def _apply_printed(entry: dict, printed, changes: dict) -> None:
        entry.update(changes)
        if printed is None:
            return
        # „Schon gedruckt“ (ältere Oberfläche, API): ein Eintrag ohne Angaben
        hist = history_of(entry)
        if printed and not hist:
            hist = [blank_entry(LEGACY_ID)]
        elif not printed:
            hist = [h for h in hist if not is_plain(h)]
        entry["history"] = hist
        entry["printed"] = bool(hist)

    def _change(self, rel: str, change) -> dict:
        """Metadaten einer Datei ändern und speichern; change(entry) bearbeitet den Eintrag."""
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
    def _history_change(self, rel: str, change) -> dict:
        """Wie _change, aber für die Druckhistorie: change(hist) liefert die neue Liste."""
        def apply(entry):
            hist = change(history_of(entry))
            if len(hist) > MAX_ENTRIES:
                raise HistoryError("Höchstens %d Einträge je Modell" % MAX_ENTRIES)
            entry["history"] = hist
            entry["printed"] = bool(hist)
        return self._change(rel, apply)

    @staticmethod
    def _find(hist: list, entry_id: str) -> dict:
        for h in hist:
            if h["id"] == entry_id:
                return h
        raise HistoryError("Diesen Druck-Eintrag gibt es nicht mehr – bitte die Ansicht aktualisieren.")

    def add_print(self, rel: str, fields: dict) -> tuple:
        """Neuen Druck-Eintrag anlegen. Liefert (Metadaten, Eintrags-ID)."""
        fields = normalize_fields(fields)
        entry = blank_entry(new_id())
        entry.update(fields)
        entry["created"] = time.strftime("%Y-%m-%dT%H:%M:%S")

        def change(hist):
            # Das alte Häkchen ohne Angaben wird vom ersten richtigen Eintrag abgelöst
            return [h for h in hist if not (h["id"] == LEGACY_ID and is_plain(h))] + [entry]
        return self._history_change(rel, change), entry["id"]

    def update_print(self, rel: str, entry_id: str, fields: dict) -> dict:
        fields = normalize_fields(fields)

        def change(hist):
            self._find(hist, entry_id).update(fields)
            return hist
        return self._history_change(rel, change)

    def delete_print(self, rel: str, entry_id: str) -> dict:
        removed = []

        def change(hist):
            removed.append(self._find(hist, entry_id))
            return [h for h in hist if h["id"] != entry_id]
        meta = self._history_change(rel, change)
        self._drop_photo(removed[0].get("photo"))
        return meta

    def set_print_photo(self, rel: str, entry_id: str, data) -> dict:
        """Foto speichern (data: Bytes) oder entfernen (data: None)."""
        with self._lock:
            self._load_meta()
            self._find(history_of(self._meta.get(rel, {})), entry_id)  # vor dem Speichern prüfen
        name = self.photos.save(data) if data is not None else None
        old = []

        def change(hist):
            entry = self._find(hist, entry_id)
            old.append(entry.get("photo"))
            entry["photo"] = name
            return hist
        try:
            meta = self._history_change(rel, change)
        except Exception:
            self.photos.remove(name)
            raise
        self._drop_photo(old[0])
        return meta

    def _drop_photo(self, name) -> None:
        """Foto löschen, sofern kein anderer Eintrag (z. B. nach Zusammenführen) darauf verweist."""
        if not name:
            return
        with self._lock:
            for entry in self._meta.values():
                if any(h.get("photo") == name for h in history_of(entry)):
                    return
            self.photos.remove(name)

    def materials(self) -> list:
        with self._lock:
            self._load_meta()
            seen = {}
            for entry in self._meta.values():
                for h in history_of(entry):
                    if h.get("material"):
                        seen.setdefault(h["material"].lower(), h["material"])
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
            if merged["history"] or "history" in after:
                after["history"] = merged["history"]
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
