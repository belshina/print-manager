"""Suchen und Maßfilter (M2).

Dieselbe Logik steckt in der Oberfläche (static/js/app.js: matchesQuery,
fitsIn); die Python-Fassung wird von /api/files?q=…&fit=… und den Tests genutzt.
"""

import re

FIT_TOLERANCE = 1e-6


def parse_box(text):
    """'200x200x100', '200 × 200 × 100', '200,200,100' → [200.0, 200.0, 100.0]."""
    if text is None:
        return None
    parts = [p for p in re.split(r"[^0-9.,]+", str(text).replace(",", ".")) if p]
    nums = []
    for p in parts:
        try:
            nums.append(float(p))
        except ValueError:
            return None
    if len(nums) != 3 or any(n <= 0 for n in nums):
        return None
    return nums


def fits_in(dims, box, tolerance=FIT_TOLERANCE):
    """Passt ein Modell mit den Maßen dims in den Raum box?

    Die Ausrichtung ist egal: Das Modell darf um 90°-Schritte gedreht werden,
    daher werden die sortierten Kanten verglichen. (Schräges Hineinlegen wird
    nicht berücksichtigt.)
    """
    if not dims or not box or None in dims:
        return False
    return all(d <= b + tolerance for d, b in zip(sorted(dims), sorted(box)))


def search_text(item):
    meta = item.get("meta") or {}
    idx = item.get("index") or {}
    parts = [item.get("path", ""), meta.get("notes", ""), " ".join(meta.get("tags", [])),
             idx.get("title", ""), idx.get("designer", ""), idx.get("description", "")]
    for e in meta.get("prints") or []:  # M4: Material und Notizen der Druckeinträge
        parts += [e.get("material", ""), e.get("note", "")]
    queue = meta.get("queue") or {}  # M6: Warteschlange
    parts += [queue.get("material", ""), queue.get("note", "")]
    return " ".join(p for p in parts if p).lower()


def matches_query(item, query):
    words = str(query or "").lower().split()
    if not words:
        return True
    hay = search_text(item)
    return all(w in hay for w in words)


def filter_files(files, query=None, fit=None):
    box = parse_box(fit) if fit else None
    out = []
    for item in files:
        if not matches_query(item, query):
            continue
        if box is not None:
            idx = item.get("index") or {}
            if not fits_in(idx.get("dims"), box):
                continue
        out.append(item)
    return out
