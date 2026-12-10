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
    return not (entry.get("rating") or entry.get("notes") or entry.get("tags") or entry.get("printed"))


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
        return {
            "rating": entry.get("rating", 0),
            "notes": entry.get("notes", ""),
            "tags": entry.get("tags", []),
            "printed": entry.get("printed", False),
            "updated": entry.get("updated"),
        }

    def get_meta(self, rel: str) -> dict:
        with self._lock:
            self._load_meta()
            return self._meta_view(rel)

    def update_meta(self, rel: str, changes: dict) -> dict:
        changes = normalize_meta(changes)
        path = self.resolve(rel)
        with self._lock:
            self._load_meta()  # Änderungen anderer Rechner übernehmen
            entry = dict(self._meta.get(rel, {}))
            entry.update(changes)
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
