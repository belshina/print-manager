"""Warteschlange „Als Nächstes drucken“ (M6).

Ein Modell steht in der Warteschlange, wenn es in ``library.json`` ein Feld
``queue`` hat:

=========== ============================================================
``added``    Zeitpunkt der Aufnahme, ``JJJJ-MM-TTTHH:MM:SS``, bestimmt die Reihenfolge
``material`` Freitext, danach wird die Warteschlange gruppiert
``count``    Stückzahl, 1 bis 999
``note``     Freitext, z. B. Farbe, Platte, für wen
=========== ============================================================

Weil das Feld bei den übrigen Notizen steht, wandert es mit, wenn eine Datei
umbenannt oder verschoben wird, und kommt beim Zurückholen einer Dublette mit.
Ein Druckeintrag mit ``dequeue`` zählt die Stückzahl herunter und nimmt das
Modell beim letzten Stück aus der Warteschlange.
"""

import re
import time

from .history import HistoryError

MAX_COUNT = 999
ADDED = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def normalize_queue_fields(raw: dict) -> dict:
    """Prüft die vom Nutzer änderbaren Felder; Unbrauchbares wird abgelehnt."""
    if not isinstance(raw, dict):
        raise HistoryError("JSON-Objekt erwartet")
    out = {}
    if "material" in raw:
        out["material"] = " ".join(str(raw["material"] or "").split())[:60]
    if "count" in raw:
        try:
            count = int(raw["count"])
        except (TypeError, ValueError):
            raise HistoryError("Ungültige Stückzahl: %s" % raw["count"])
        if not 1 <= count <= MAX_COUNT:
            raise HistoryError("Stückzahl 1 bis %d" % MAX_COUNT)
        out["count"] = count
    if "note" in raw:
        out["note"] = str(raw["note"] or "")[:2000]
    if raw.get("added"):  # nur zum Rückgängigmachen: alter Platz in der Reihenfolge
        added = str(raw["added"])
        if not ADDED.match(added):
            raise HistoryError("Ungültiger Zeitpunkt: %s" % added)
        out["added"] = added
    return out


def queue_of(meta: dict):
    """Warteschlangen-Eintrag eines Modells oder None. Von Hand Verbogenes wird geglättet, nicht verworfen."""
    raw = meta.get("queue") if isinstance(meta, dict) else None
    if not isinstance(raw, dict):
        return None
    out = {"added": "", "material": "", "count": 1, "note": ""}
    for key in ("material", "count", "note", "added"):
        try:
            out.update(normalize_queue_fields({key: raw.get(key)}))
        except HistoryError:
            pass
    return out


def merge_queue(keep: dict, others: list):
    """Dubletten zusammenführen: Die Warteschlange der behaltenen Datei gilt, sonst die älteste der übrigen."""
    mine = queue_of(keep)
    if mine:
        return mine
    found = [q for q in (queue_of(m) for _, m in others) if q]
    return min(found, key=lambda q: q["added"]) if found else None
