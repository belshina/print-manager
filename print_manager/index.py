"""Datei-Index (SQLite im lokalen Cache).

Speichert je Datei einmalig berechnete Werte: SHA-1, Maße, Volumen,
Oberfläche, Dreiecks- und Objektzahl, 3MF-Metadaten und Slicer-Infos.
Neu berechnet wird nur, wenn sich Größe oder Änderungszeit einer Datei
ändern. Der Index liegt bewusst NICHT im Speicherort (SQLite auf NAS-/Sync-
Ordnern ist fehleranfällig) und kann jederzeit gelöscht und neu erzeugt werden.
"""

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path

from .extract import file_details
from .geometry import GeometryError, model_stats

# Bei Änderungen an der Auswertung erhöhen → Index wird neu aufgebaut
INDEX_VERSION = 1

COLUMNS = ("size", "mtime_ns", "sha1", "status", "error", "dx", "dy", "dz", "volume", "area",
           "triangles", "objects", "title", "designer", "description", "details", "indexed_at")

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    rel         TEXT PRIMARY KEY,
    size        INTEGER NOT NULL,
    mtime_ns    INTEGER NOT NULL,
    sha1        TEXT,
    status      TEXT NOT NULL,      -- ok | error | nogeometry
    error       TEXT,
    dx REAL, dy REAL, dz REAL,      -- Maße in mm (Druckerkoordinaten)
    volume      REAL,               -- mm³
    area        REAL,               -- mm²
    triangles   INTEGER,
    objects     INTEGER,
    title       TEXT,
    designer    TEXT,
    description TEXT,
    details     TEXT,               -- JSON: Slicer-/3MF-Infos
    indexed_at  REAL
);
CREATE INDEX IF NOT EXISTS files_sha1 ON files(sha1);
CREATE TABLE IF NOT EXISTS info (key TEXT PRIMARY KEY, value TEXT);
"""


def sha1_file(path, chunk=1 << 20):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def analyse_file(path: Path, ext: str) -> dict:
    """Wertet eine Datei aus. Wirft nie – Fehler landen in status/error."""
    row = {"status": "nogeometry", "error": None, "dx": None, "dy": None, "dz": None,
           "volume": None, "area": None, "triangles": None, "objects": None,
           "title": "", "designer": "", "description": "", "details": "{}"}
    try:
        row["sha1"] = sha1_file(path)
    except OSError as exc:
        row.update(status="error", error="Datei nicht lesbar: %s" % exc, sha1=None)
        return row
    try:
        details = file_details(path, ext) or {}
    except Exception as exc:  # noqa: BLE001 – Zusatzinfos dürfen nie den Lauf stoppen
        details = {"Hinweis": "Infos nicht lesbar (%s)" % type(exc).__name__}
    try:
        stats = model_stats(path, ext)
    except GeometryError as exc:
        row.update(status="error", error=str(exc)[:500])
        stats = None
    except Exception as exc:  # noqa: BLE001 – eine defekte Datei bricht den Lauf nicht ab
        row.update(status="error", error="%s: %s" % (type(exc).__name__, str(exc)[:400]))
        stats = None
    if stats:
        row.update(status="ok", dx=stats["size"][0], dy=stats["size"][1], dz=stats["size"][2],
                   volume=stats["volume"], area=stats["area"], triangles=stats["triangles"],
                   objects=stats["objects"], title=stats.get("title", ""),
                   designer=stats.get("designer", ""), description=stats.get("description", ""))
    # Titel/Designer auch aus den 3MF-Infos übernehmen, falls Geometrie fehlschlug
    row["title"] = row["title"] or details.get("Titel", "")
    row["designer"] = row["designer"] or details.get("Designer", "")
    row["description"] = row["description"] or details.get("Beschreibung", "")
    row["details"] = json.dumps(details, ensure_ascii=False)
    return row


class Index:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = self._open()
        self.progress = {"phase": "idle", "done": 0, "total": 0, "current": ""}
        self.last_run = None  # Zähler des letzten Laufs

    def _open(self):
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            row = conn.execute("SELECT value FROM info WHERE key='version'").fetchone()
            if row is None or row["value"] != str(INDEX_VERSION):
                conn.execute("DELETE FROM files")
                conn.execute("INSERT OR REPLACE INTO info VALUES ('version', ?)", (str(INDEX_VERSION),))
                conn.commit()
        except sqlite3.DatabaseError:
            # Defekter Index: einfach neu anlegen (er ist jederzeit neu erzeugbar)
            conn.close()
            for suffix in ("", "-wal", "-shm"):
                Path(str(self.db_path) + suffix).unlink(missing_ok=True)
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=30)
            conn.row_factory = sqlite3.Row
            conn.executescript(SCHEMA)
            conn.execute("INSERT OR REPLACE INTO info VALUES ('version', ?)", (str(INDEX_VERSION),))
            conn.commit()
        return conn

    closed = False

    def close(self):
        with self._lock:
            self.closed = True
            self.conn.close()

    def update(self, root: Path, found: dict, should_stop=lambda: False) -> dict:
        """Gleicht den Index mit den gefundenen Dateien ab.

        found: {rel: {"size": int, "mtime_ns": int, "ext": str}}
        Rückgabe: Zähler {"computed", "unchanged", "removed", "errors"}.
        """
        if self.closed:
            return {"computed": 0, "unchanged": 0, "removed": 0, "errors": 0}
        with self._lock:
            if self.closed:
                return {"computed": 0, "unchanged": 0, "removed": 0, "errors": 0}
            known = {r["rel"]: (r["size"], r["mtime_ns"])
                     for r in self.conn.execute("SELECT rel, size, mtime_ns FROM files")}
        removed = [rel for rel in known if rel not in found]
        todo = [rel for rel, info in found.items()
                if known.get(rel) != (info["size"], info["mtime_ns"])]
        todo.sort()
        counts = {"computed": 0, "unchanged": len(found) - len(todo), "removed": len(removed), "errors": 0}
        if removed:
            with self._lock:
                if self.closed:
                    return counts
                self.conn.executemany("DELETE FROM files WHERE rel=?", [(r,) for r in removed])
                self.conn.commit()
        self.progress = {"phase": "index", "done": 0, "total": len(todo), "current": ""}
        batch = []
        last_commit = time.monotonic()
        for i, rel in enumerate(todo):
            if should_stop() or self.closed:
                break
            info = found[rel]
            self.progress = {"phase": "index", "done": i, "total": len(todo), "current": rel}
            row = analyse_file(root / rel, info["ext"])
            row.update(size=info["size"], mtime_ns=info["mtime_ns"], indexed_at=time.time())
            if row["status"] == "error":
                counts["errors"] += 1
            counts["computed"] += 1
            batch.append((rel,) + tuple(row[c] for c in COLUMNS))
            if len(batch) >= 50 or time.monotonic() - last_commit > 2:
                self._write(batch)
                batch, last_commit = [], time.monotonic()
        self._write(batch)
        self.progress = {"phase": "idle", "done": len(todo), "total": len(todo), "current": ""}
        self.last_run = counts
        return counts

    def _write(self, batch):
        if not batch:
            return
        sql = "INSERT OR REPLACE INTO files (rel, %s) VALUES (%s)" % (
            ", ".join(COLUMNS), ", ".join("?" * (len(COLUMNS) + 1)))
        with self._lock:
            if self.closed:
                return
            self.conn.executemany(sql, batch)
            self.conn.commit()

    def rows(self) -> dict:
        with self._lock:
            if self.closed:
                return {}
            return {r["rel"]: dict(r) for r in self.conn.execute("SELECT * FROM files")}

    def row(self, rel):
        with self._lock:
            if self.closed:
                return None
            r = self.conn.execute("SELECT * FROM files WHERE rel=?", (rel,)).fetchone()
        return dict(r) if r else None

    def sha1(self, rel):
        r = self.row(rel)
        return r["sha1"] if r else None


def public_fields(row):
    """Index-Zeile → kompakte Darstellung für die Oberfläche."""
    if not row:
        return None
    size = [row["dx"], row["dy"], row["dz"]] if row["dx"] is not None else None
    try:
        details = json.loads(row["details"] or "{}")
    except ValueError:
        details = {}
    return {
        "status": row["status"],
        "error": row["error"],
        "sha1": row["sha1"],
        "dims": size,
        "volume": row["volume"],
        "area": row["area"],
        "triangles": row["triangles"],
        "objects": row["objects"],
        "title": row["title"] or "",
        "designer": row["designer"] or "",
        "description": row["description"] or "",
        "details": details,
    }
