"""Druckhistorie mit Foto (M4).

Jedes Modell kann mehrere Druckeinträge haben. Sie stehen in ``library.json``
beim Modell als Liste ``prints``:

========== ============================================================
``id``      zufällig, vom Server vergeben
``date``    ``JJJJ-MM-TT`` oder ``None`` (unbekannt)
``material`` Freitext
``result``  ``gut``, ``geht so``, ``misslungen`` oder leer
``note``    Freitext
``photos``  Dateinamen in ``.print-manager/fotos/``
========== ============================================================

Ein Eintrag verweist nur über den Dateinamen auf seine Fotos. Darum wandern sie
mit, wenn die Notizen einer verschobenen Datei neu zugeordnet oder Dubletten
zusammengeführt werden. Entfernte Fotos kommen in den Papierkorb. Was dabei wo
entfernt wurde, hält ``Removed`` fest, damit es sich zurückholen lässt.

Das frühere Häkchen „schon gedruckt“ (``printed: true`` ohne ``prints``) gilt
als ein Eintrag ohne Datum. ``printed`` wird weiter mitgeschrieben und ergibt
sich aus den Einträgen, damit ältere Versionen den Druckstatus noch sehen.
"""

import datetime
import json
import os
import re
import secrets
import shutil
from pathlib import Path

from .config import atomic_write_text
from .extract import image_mime

REMOVED_ID = re.compile(r"^[0-9a-f]{12}$")
RESULTS = ("", "gut", "geht so", "misslungen")
LEGACY_ID = "alt"  # Eintrag aus dem früheren Häkchen „schon gedruckt“
MAX_ENTRIES = 200
MAX_PHOTOS = 20  # je Eintrag
MAX_PHOTO = 10 * 1024 * 1024
ENTRY_ID = re.compile(r"^(alt|[0-9a-f]{12})$")
PHOTO_NAME = re.compile(r"^[0-9a-f]{16}\.(jpg|png)$")
PHOTO_TYPES = {"jpg": "image/jpeg", "png": "image/png"}


class HistoryError(ValueError):
    pass


def new_id() -> str:
    return secrets.token_hex(6)


def blank_print(entry_id: str) -> dict:
    return {"id": entry_id, "date": None, "material": "", "result": "", "note": "", "photos": []}


def _clean_print(raw: dict):
    """Gespeicherten Eintrag lesen; Unbrauchbares wird übergangen, nichts wird erfunden."""
    if not isinstance(raw, dict) or not ENTRY_ID.match(str(raw.get("id", ""))):
        return None
    entry = blank_print(raw["id"])
    try:
        entry.update(normalize_fields({k: raw[k] for k in ("date", "material", "result", "note") if k in raw}))
    except HistoryError:
        # Unlesbares Feld (z. B. von Hand bearbeitet): Text behalten, Rest leer lassen
        entry["note"] = str(raw.get("note") or "")[:10_000]
        entry["material"] = str(raw.get("material") or "")[:60]
    photos = raw.get("photos")
    if isinstance(photos, list):
        entry["photos"] = [p for p in photos if isinstance(p, str) and PHOTO_NAME.match(p)][:MAX_PHOTOS]
    if raw.get("created"):
        entry["created"] = str(raw["created"])[:19]
    return entry


def prints_of(meta: dict) -> list:
    """Druckeinträge eines Modells, auch aus dem alten Häkchen."""
    raw = meta.get("prints")
    if isinstance(raw, list):
        return [e for e in map(_clean_print, raw) if e is not None]
    if meta.get("printed"):
        return [blank_print(LEGACY_ID)]
    return []


def is_plain(entry: dict) -> bool:
    """Eintrag ohne jede Angabe, also nur „schon gedruckt“."""
    return not (entry.get("date") or entry.get("material") or entry.get("result")
                or entry.get("note") or entry.get("photos"))


def sorted_prints(prints: list) -> list:
    # Neueste zuerst, Einträge ohne Datum ans Ende
    return sorted(prints, key=lambda e: (e.get("date") is not None, e.get("date") or "", e.get("created") or ""),
                  reverse=True)


def last_printed(prints: list):
    """Datum des letzten Drucks (für Sortierung) oder None."""
    dates = [e["date"] for e in prints if e.get("date")]
    return max(dates) if dates else None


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
    if "note" in raw:
        out["note"] = str(raw["note"] or "")[:10_000]
    return out


def normalize_prints(raw) -> list:
    """Liste von Einträgen prüfen (beim Zusammenführen von Dubletten)."""
    if not isinstance(raw, list):
        return []
    return [e for e in map(_clean_print, raw) if e is not None][:MAX_ENTRIES]


def merge_prints(*lists) -> list:
    """Einträge mehrerer Modelle zusammenführen (Dubletten), jeden Eintrag nur einmal."""
    out, seen = [], set()
    for prints in lists:
        for entry in prints:
            if entry["id"] in seen:
                continue
            seen.add(entry["id"])
            out.append(entry)
    # Mehrere alte Häkchen ohne Angaben sind derselbe Hinweis
    if any(not is_plain(e) for e in out):
        out = [e for e in out if not (e["id"] == LEGACY_ID and is_plain(e))]
    return out


def photo_type(data: bytes):
    """Dateiendung anhand des Inhalts (nicht des angegebenen Typs) oder None."""
    return {"image/jpeg": "jpg", "image/png": "png"}.get(image_mime(data))


class Photos:
    """Fotos der Druckhistorie; entfernte wandern in einen Papierkorb-Ordner."""

    def __init__(self, folder: Path, trash: Path):
        self.dir = Path(folder)
        self.trash = Path(trash)

    def path(self, name: str) -> Path:
        if not isinstance(name, str) or not PHOTO_NAME.match(name):
            raise HistoryError("Ungültiger Fotoname")
        return self.dir / name

    def save(self, data: bytes) -> str:
        if len(data) > MAX_PHOTO:
            raise HistoryError("Foto ist zu groß (höchstens %d MB)" % (MAX_PHOTO // (1024 * 1024)))
        ext = photo_type(data)
        if not ext:
            raise HistoryError("Nur JPEG- oder PNG-Bilder möglich")
        self.dir.mkdir(parents=True, exist_ok=True)
        while True:
            name = "%s.%s" % (secrets.token_hex(8), ext)
            target = self.dir / name
            if not target.exists() and not (self.trash / name).exists():
                break
        tmp = self.dir / (".%s.tmp" % name)
        try:
            with open(tmp, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, target)
        finally:
            if tmp.exists():
                tmp.unlink()
        return name

    def discard(self, name: str) -> None:
        """Foto in den Papierkorb verschieben (nie löschen)."""
        try:
            src = self.path(name)
        except HistoryError:
            return
        if not src.is_file():
            return
        self.trash.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(self.trash / name))

    def in_trash(self, name: str) -> bool:
        return self.trash.joinpath(self.path(name).name).is_file()

    def restore(self, name: str) -> bool:
        """Foto aus dem Papierkorb zurückholen. True, wenn es danach wieder da ist."""
        target = self.path(name)
        if target.is_file():
            return True
        src = self.trash / name
        if not src.is_file():
            return False
        self.dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(target))
        return True


class Removed:
    """Protokoll gelöschter Druckeinträge und entfernter Fotos, zum Zurückholen.

    Je Vorgang ein Datensatz:

    * ``kind: "print"``: ganzer Eintrag (``entry``, mit seinen Fotos)
    * ``kind: "photo"``: ein Foto (``photo``) aus dem Eintrag ``entry_id``

    Dazu ``path`` und ``hash`` der Datei, damit der Eintrag auch nach Umbenennen
    wieder zur richtigen Datei findet. Zurückgeholte Datensätze fallen weg; die
    Fotodateien selbst liegen im Foto-Papierkorb.
    """

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> list:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            raw = data["removed"]
            if not isinstance(raw, list):
                raise TypeError
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError):
            # defekte Datei sichern statt überschreiben
            try:
                os.replace(str(self.path), "%s.broken-%d" % (self.path, int(datetime.datetime.now().timestamp())))
            except OSError:
                pass
            return []
        return [r for r in map(self._clean, raw) if r is not None]

    @staticmethod
    def _clean(raw):
        """Datensatz prüfen; Pfade und Namen kommen aus einer Datei und sind nicht vertrauenswürdig."""
        if not isinstance(raw, dict) or not REMOVED_ID.match(str(raw.get("id", ""))):
            return None
        path = raw.get("path")
        if not isinstance(path, str) or not path or "\x00" in path:
            return None
        rec = {"id": raw["id"], "time": str(raw.get("time") or "")[:19], "path": path,
               "hash": raw["hash"] if isinstance(raw.get("hash"), str) else None}
        if raw.get("kind") == "print":
            entry = _clean_print(raw.get("entry"))
            if entry is None:
                return None
            rec.update(kind="print", entry=entry)
        elif raw.get("kind") == "photo":
            if not ENTRY_ID.match(str(raw.get("entry_id", ""))) or not PHOTO_NAME.match(str(raw.get("photo", ""))):
                return None
            rec.update(kind="photo", entry_id=raw["entry_id"], photo=raw["photo"])
        else:
            return None
        return rec

    def _write(self, records: list) -> None:
        atomic_write_text(self.path, json.dumps({"version": 1, "removed": records}, indent=1, ensure_ascii=False))

    def add(self, record: dict) -> str:
        record = dict(record, id=new_id(), time=datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"))
        self._write(self.load() + [record])
        return record["id"]

    def get(self, record_id: str) -> dict:
        for rec in self.load():
            if rec["id"] == record_id:
                return rec
        raise HistoryError("Das ist nicht mehr im Papierkorb – bitte die Ansicht aktualisieren.")

    def drop(self, record_id: str) -> None:
        records = self.load()
        rest = [r for r in records if r["id"] != record_id]
        if len(rest) != len(records):
            self._write(rest)
