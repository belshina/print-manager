"""Eingebettete Vorschaubilder und Druckinformationen aus Slicer-Dateien lesen.

Unterstützt:
* 3MF (PrusaSlicer, Bambu Studio, OrcaSlicer, Cura …): Vorschaubild aus dem ZIP
* G-Code (PrusaSlicer, OrcaSlicer, Bambu, Cura mit Thumbnail-Plugin): Base64-PNG/JPG
* Binärer G-Code (.bgcode, Prusa): Thumbnail-Blöcke und Metadaten
"""

import base64
import re
import struct
import zipfile
import zlib
import xml.etree.ElementTree as ET
from pathlib import Path

PNG_SIG = b"\x89PNG\r\n\x1a\n"
JPG_SIG = b"\xff\xd8"

HEAD_BYTES = 4 * 1024 * 1024
TAIL_BYTES = 256 * 1024


def image_mime(data: bytes):
    if data.startswith(PNG_SIG):
        return "image/png"
    if data.startswith(JPG_SIG):
        return "image/jpeg"
    return None


# ------------------------------------------------------------------ 3MF
def thumbnail_from_3mf(path: Path):
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            candidates = []
            # 1) Offizielle Beziehung aus _rels/.rels
            try:
                rels = ET.fromstring(zf.read("_rels/.rels"))
                for rel in rels:
                    if rel.get("Type", "").endswith("/thumbnail"):
                        target = rel.get("Target", "").lstrip("/")
                        if target in names:
                            candidates.append(target)
            except (KeyError, ET.ParseError):
                pass
            # 2) Bekannte Ablageorte der Slicer
            for name in names:
                low = name.lower()
                if not low.endswith((".png", ".jpg", ".jpeg")):
                    continue
                if "thumbnail" in low or re.search(r"metadata/plate_\d+\.png$", low) or "top_" in low:
                    if "_small" in low or "no_light" in low or "pick_" in low:
                        continue
                    candidates.append(name)
            best = None
            for name in dict.fromkeys(candidates):
                data = zf.read(name)
                if image_mime(data) and (best is None or len(data) > len(best)):
                    best = data
                    if name.lower().endswith("plate_1.png"):
                        break
            return best
    except (zipfile.BadZipFile, OSError, KeyError):
        return None


def info_from_3mf(path: Path) -> dict:
    info = {}
    try:
        with zipfile.ZipFile(path) as zf:
            model_names = [n for n in zf.namelist() if n.lower().endswith(".model")]
            main = "3D/3dmodel.model" if "3D/3dmodel.model" in model_names else (model_names[:1] or [None])[0]
            if not main:
                return info
            root = ET.fromstring(zf.read(main))
            unit = root.get("unit")
            if unit:
                info["Einheit"] = unit
            labels = {"title": "Titel", "designer": "Designer", "description": "Beschreibung",
                      "license": "Lizenz", "application": "Erstellt mit", "copyright": "Copyright"}
            for el in root:
                if el.tag.split("}")[-1] == "metadata":
                    key = (el.get("name") or "").split(":")[-1].lower()
                    if key in labels and (el.text or "").strip():
                        info[labels[key]] = el.text.strip()[:300]
            plates = [n for n in zf.namelist() if re.search(r"Metadata/plate_\d+\.gcode$", n)]
            if plates:
                info["Enthält G-Code"] = "%d Platte(n)" % len(plates)
    except (zipfile.BadZipFile, OSError, KeyError, ET.ParseError):
        pass
    return info


# ------------------------------------------------------------------ G-Code (Text)
_THUMB_RE = re.compile(
    rb";\s*thumbnail(?:_(JPG|PNG|QOI))?\s+begin\s+(\d+)x(\d+)\s+\d+\s*\r?\n(.*?);\s*thumbnail(?:_\w+)?\s+end",
    re.S | re.I,
)


def _read_head_tail(path: Path):
    with open(path, "rb") as fh:
        head = fh.read(HEAD_BYTES)
        tail = b""
        try:
            size = path.stat().st_size
            if size > HEAD_BYTES:
                fh.seek(max(HEAD_BYTES, size - TAIL_BYTES))
                tail = fh.read()
        except OSError:
            pass
    return head, tail


def thumbnail_from_gcode(path: Path):
    try:
        head, tail = _read_head_tail(path)
    except OSError:
        return None
    best, best_area = None, -1
    for chunk in (head, tail):
        for m in _THUMB_RE.finditer(chunk):
            fmt = (m.group(1) or b"PNG").upper()
            if fmt == b"QOI":
                continue
            area = int(m.group(2)) * int(m.group(3))
            b64 = re.sub(rb"[;\s]", b"", m.group(4))
            try:
                data = base64.b64decode(b64)
            except (ValueError, base64.binascii.Error):
                continue
            if image_mime(data) and area > best_area:
                best, best_area = data, area
    return best


def _fmt_seconds(sec: float) -> str:
    sec = int(sec)
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if d:
        parts.append("%dd" % d)
    if h:
        parts.append("%dh" % h)
    if m:
        parts.append("%dm" % m)
    if not parts:
        parts.append("%ds" % s)
    return " ".join(parts)


_GCODE_PATTERNS = [
    ("Slicer", rb"^;\s*generated by\s+(.+?)(?:\s+on\s+\d{4}.*)?$"),
    ("Slicer", rb"^;\s*Generated with\s+(.+)$"),
    ("Slicer", rb"^;\s*Producer\s*=\s*(.+)$"),
    ("Slicer", rb"^;\s*((?:BambuStudio|OrcaSlicer)\s+[\d.]+)\s*$"),
    ("Druckzeit", rb"^;\s*estimated printing time \(normal mode\)\s*=\s*(.+)$"),
    ("Druckzeit", rb"^;\s*total estimated time:\s*([^;\r\n]+)"),
    ("Druckzeit", rb"^;\s*model printing time:\s*[^;]*;\s*total estimated time:\s*([^;\r\n]+)"),
    ("Druckzeit_s", rb"^;TIME:(\d+(?:\.\d+)?)\s*$"),
    ("Filament (g)", rb"^;\s*(?:total )?filament used \[g\]\s*=\s*([\d.,\s]+)$"),
    ("Filament (mm)", rb"^;\s*(?:total )?filament used \[mm\]\s*=\s*([\d.,\s]+)$"),
    ("Filament (m)", rb"^;Filament used:\s*([\d.,\s]+)m\s*$"),
    ("Material", rb"^;\s*filament_type\s*=\s*(.+)$"),
    ("Schichthöhe", rb"^;\s*layer_height\s*=\s*([\d.]+)"),
    ("Schichthöhe", rb"^;Layer height:\s*([\d.]+)"),
    ("Düse", rb"^;\s*nozzle_diameter\s*=\s*([\d.,]+)"),
    ("Drucker", rb"^;\s*printer_model\s*=\s*(.+)$"),
    ("Drucker", rb"^;\s*printer_settings_id\s*=\s*(.+)$"),
    ("Infill", rb"^;\s*(?:fill_density|sparse_infill_density)\s*=\s*(.+)$"),
    ("Düsentemperatur", rb"^;\s*(?:temperature|nozzle_temperature)\s*=\s*([\d,]+)"),
    ("Betttemperatur", rb"^;\s*(?:bed_temperature|hot_plate_temp)\s*=\s*([\d,]+)"),
]


def _parse_gcode_text_info(text: bytes) -> dict:
    info = {}
    for label, pattern in _GCODE_PATTERNS:
        if label in info:
            continue
        m = re.search(pattern, text, re.M | re.I)
        if not m:
            continue
        value = m.group(1).decode("utf-8", "replace").strip()
        if not value:
            continue
        if label == "Druckzeit_s":
            if "Druckzeit" not in info:
                info["Druckzeit"] = _fmt_seconds(float(value))
            continue
        info[label] = value[:120]
    if "Schichthöhe" in info:
        info["Schichthöhe"] += " mm"
    for k in ("Düse",):
        if k in info:
            info[k] += " mm"
    for k in ("Düsentemperatur", "Betttemperatur"):
        if k in info:
            info[k] += " °C"
    return info


def info_from_gcode(path: Path) -> dict:
    try:
        head, tail = _read_head_tail(path)
    except OSError:
        return {}
    # Thumbnails entfernen, damit die Suche schneller ist
    return _parse_gcode_text_info(_THUMB_RE.sub(b"", head[: 1024 * 1024]) + b"\n" + tail)


# ------------------------------------------------------------------ Binärer G-Code
BG_THUMBNAIL = 5
BG_FORMATS = {0: "png", 1: "jpg", 2: "qoi"}


def _iter_bgcode_blocks(path: Path):
    with open(path, "rb") as fh:
        header = fh.read(10)
        if len(header) < 10 or header[:4] != b"GCDE":
            return
        checksum_type = struct.unpack_from("<H", header, 8)[0]
        checksum_size = 4 if checksum_type == 1 else 0
        while True:
            bh = fh.read(8)
            if len(bh) < 8:
                return
            btype, comp, usize = struct.unpack("<HHI", bh)
            csize = usize
            if comp != 0:
                raw = fh.read(4)
                if len(raw) < 4:
                    return
                csize = struct.unpack("<I", raw)[0]
            params_size = 6 if btype == BG_THUMBNAIL else 2
            params = fh.read(params_size)
            if btype in (BG_THUMBNAIL, 0, 2, 3, 4):
                data = fh.read(csize)
                yield btype, comp, params, data
            else:
                fh.seek(csize, 1)
            fh.seek(checksum_size, 1)


def thumbnail_from_bgcode(path: Path):
    best, best_area = None, -1
    try:
        for btype, _comp, params, data in _iter_bgcode_blocks(path):
            if btype != BG_THUMBNAIL or len(params) < 6:
                continue
            fmt, w, h = struct.unpack("<HHH", params)
            if BG_FORMATS.get(fmt) in ("png", "jpg") and w * h > best_area and image_mime(data):
                best, best_area = data, w * h
    except (OSError, struct.error):
        return None
    return best


def info_from_bgcode(path: Path) -> dict:
    lines = []
    try:
        for btype, comp, _params, data in _iter_bgcode_blocks(path):
            if btype == BG_THUMBNAIL:
                continue
            if comp == 1:
                try:
                    data = zlib.decompress(data)
                except zlib.error:
                    continue
            elif comp != 0:
                continue  # Heatshrink wird nicht unterstützt
            for line in data.split(b"\n"):
                if b"=" in line:
                    lines.append(b"; " + line.replace(b"=", b" = ", 1))
    except (OSError, struct.error):
        return {}
    return _parse_gcode_text_info(b"\n".join(lines))


# ------------------------------------------------------------------ Öffentliche API
def embedded_thumbnail(path: Path, ext: str):
    ext = ext.lower().lstrip(".")
    if ext == "3mf":
        return thumbnail_from_3mf(path)
    if ext in ("gcode", "gco", "g"):
        return thumbnail_from_gcode(path)
    if ext == "bgcode":
        return thumbnail_from_bgcode(path)
    return None


def file_details(path: Path, ext: str) -> dict:
    ext = ext.lower().lstrip(".")
    if ext == "3mf":
        return info_from_3mf(path)
    if ext in ("gcode", "gco", "g"):
        return info_from_gcode(path)
    if ext == "bgcode":
        return info_from_bgcode(path)
    return {}
