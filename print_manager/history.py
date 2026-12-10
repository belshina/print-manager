"""Druckhistorie mit Foto (M4).

Jedes Modell kann mehrere Druck-Einträge haben (Datum, Material, Ergebnis,
Notiz, Foto). Sie stehen in ``library.json`` unter ``history`` beim jeweiligen
Modell; die Fotos liegen als eigene Dateien neben ``library.json`` im Ordner
``fotos/``. Ein Eintrag verweist nur über den Dateinamen auf sein Foto, darum
wandert es mit, wenn die Notizen einer verschobenen Datei neu zugeordnet oder
Dubletten zusammengeführt werden.

Das frühere Häkchen „schon gedruckt“ (``printed: true`` ohne ``history``) gilt
als ein Eintrag ohne Datum. ``printed`` wird weiter mitgeschrieben, damit ältere
Versionen auf anderen Rechnern den Druckstatus noch sehen.
"""

import datetime
import os
import re
import secrets
from pathlib import Path

RESULTS = ("", "gelungen", "maengel", "fehlgeschlagen")
LEGACY_ID = "alt"  # Eintrag aus dem früheren Häkchen „schon gedruckt“
MAX_ENTRIES = 200
MAX_PHOTO = 20 * 1024 * 1024
ENTRY_ID = re.compile(r"^(alt|[0-9a-f]{12})$")
PHOTO_NAME = re.compile(r"^[0-9a-f]{16}\.(jpg|png|webp)$")
PHOTO_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


class HistoryError(ValueError):
    pass


def new_id() -> str:
    return secrets.token_hex(6)


def blank_entry(entry_id: str) -> dict:
    return {"id": entry_id, "date": None, "material": "", "result": "", "notes": "", "photo": None}


def history_of(meta: dict) -> list:
    """Druck-Einträge eines Modells, auch aus dem alten Häkchen."""
    hist = meta.get("history")
    if isinstance(hist, list):
        out = []
        for h in hist:
            if isinstance(h, dict) and ENTRY_ID.match(str(h.get("id", ""))):
                entry = blank_entry(h["id"])
                entry.update({k: h[k] for k in entry if k in h})
                if h.get("created"):
                    entry["created"] = h["created"]
                out.append(entry)
        return out
    if meta.get("printed"):
        return [blank_entry(LEGACY_ID)]
    return []


def is_plain(entry: dict) -> bool:
    """Eintrag ohne jede Angabe, also nur „schon gedruckt“."""
    return not (entry.get("date") or entry.get("material") or entry.get("result")
                or entry.get("notes") or entry.get("photo"))


def sort_key(entry: dict):
    # Neueste zuerst, Einträge ohne Datum ans Ende
    return (entry.get("date") is not None, entry.get("date") or "", entry.get("created") or "")


def sorted_history(hist: list) -> list:
    return sorted(hist, key=sort_key, reverse=True)


def normalize_fields(raw: dict) -> dict:
    """Prüft die vom Nutzer änderbaren Felder eines Eintrags."""
    if not isinstance(raw, dict):
        raise HistoryError("JSON-Objekt erwartet")
    out = {}
    if "date" in raw:
        value = raw["date"]
        if value in (None, ""):
            out["date"] = None
        else:
            try:
                out["date"] = datetime.date.fromisoformat(str(value)[:10]).isoformat()
            except ValueError:
                raise HistoryError("Ungültiges Datum: %s" % value)
    if "material" in raw:
        out["material"] = " ".join(str(raw["material"] or "").split())[:60]
    if "result" in raw:
        result = str(raw["result"] or "")
        if result not in RESULTS:
            raise HistoryError("Unbekanntes Ergebnis: %s" % result)
        out["result"] = result
    if "notes" in raw:
        out["notes"] = str(raw["notes"] or "")[:10_000]
    return out


def merge_histories(*histories) -> list:
    """Einträge mehrerer Modelle zusammenführen (Dubletten), doppelte nur einmal."""
    out, seen = [], set()
    for hist in histories:
        for entry in hist:
            if entry["id"] in seen:
                continue
            seen.add(entry["id"])
            out.append(entry)
    # Mehrere „schon gedruckt“ ohne Angaben sind derselbe Hinweis
    if any(not is_plain(e) for e in out):
        out = [e for e in out if not (e["id"] == LEGACY_ID and is_plain(e))]
    return out


def photo_type(data: bytes):
    """Dateiendung anhand des Inhalts (nicht des angegebenen Typs) oder None."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


class Photos:
    """Fotos der Druckhistorie: ``<Ordner neben library.json>/fotos/``."""

    def __init__(self, folder: Path):
        self.dir = Path(folder)

    def path(self, name: str) -> Path:
        if not PHOTO_NAME.match(name or ""):
            raise HistoryError("Ungültiger Fotoname")
        return self.dir / name

    def save(self, data: bytes) -> str:
        ext = photo_type(data)
        if not ext:
            raise HistoryError("Nur JPEG-, PNG- oder WebP-Fotos möglich")
        if len(data) > MAX_PHOTO:
            raise HistoryError("Foto ist zu groß (höchstens %d MB)" % (MAX_PHOTO // (1024 * 1024)))
        self.dir.mkdir(parents=True, exist_ok=True)
        while True:
            name = "%s.%s" % (secrets.token_hex(8), ext)
            target = self.dir / name
            if not target.exists():
                break
        tmp = self.dir / (".%s.tmp" % name)
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
        return name

    def remove(self, name: str) -> None:
        if not name:
            return
        try:
            self.path(name).unlink()
        except (OSError, HistoryError):
            pass
