"""Geometrische Kennwerte von 3D-Modellen in reinem Python.

Berechnet je Datei: Begrenzungsrahmen (Maße), Volumen, Oberfläche,
Dreieckszahl und Objektzahl. Unterstützt STL (binär/ASCII), 3MF
(inkl. Komponenten, Transformationen, Einheiten und der „Production
Extension“ von Bambu Studio/OrcaSlicer) sowie OBJ.

Alle Maße werden in Millimetern und in Druckerkoordinaten (X, Y, Z = Höhe)
geliefert – genauso, wie der Viewer sie anzeigt:
* STL und 3MF sind Z-oben (Dateikoordinaten = Druckerkoordinaten).
* OBJ wird – wie im Viewer – als Y-oben behandelt, d. h. Höhe = Datei-Y.

Dateien werden ausschließlich gelesen, nie verändert.
"""

import math
import re
import struct
import zipfile
import xml.etree.ElementTree as ET
from array import array

# Schutz gegen manipulierte Dateien
MAX_MODEL_BYTES = 1024 * 1024 * 1024  # max. entpackte Größe je 3MF-Modelldatei
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024  # max. entpackte Größe aller Modelldateien
MAX_RATIO = 400  # max. Kompressionsverhältnis (Zip-Bombe)
MAX_COMPONENT_DEPTH = 16

UNIT_SCALE = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0,
              "meter": 1000.0, "inch": 25.4, "foot": 304.8}


class GeometryError(Exception):
    """Datei ist defekt oder kann nicht ausgewertet werden."""


class Stats:
    """Sammelt Kennwerte über beliebig viele Dreiecke."""

    __slots__ = ("min", "max", "vol6", "area2", "triangles", "objects")

    def __init__(self):
        self.min = [math.inf] * 3
        self.max = [-math.inf] * 3
        self.vol6 = 0.0
        self.area2 = 0.0
        self.triangles = 0
        self.objects = 0

    def add_flat(self, coords):
        """coords: Folge von Floats, je 9 Werte = 1 Dreieck."""
        mnx, mny, mnz = self.min
        mxx, mxy, mxz = self.max
        vol6 = self.vol6
        area2 = self.area2
        n = 0
        sqrt = math.sqrt
        it = iter(coords)
        for ax, ay, az, bx, by, bz, cx, cy, cz in zip(it, it, it, it, it, it, it, it, it):
            n += 1
            # Begrenzungsrahmen
            if ax < mnx: mnx = ax  # noqa: E701
            if bx < mnx: mnx = bx  # noqa: E701
            if cx < mnx: mnx = cx  # noqa: E701
            if ax > mxx: mxx = ax  # noqa: E701
            if bx > mxx: mxx = bx  # noqa: E701
            if cx > mxx: mxx = cx  # noqa: E701
            if ay < mny: mny = ay  # noqa: E701
            if by < mny: mny = by  # noqa: E701
            if cy < mny: mny = cy  # noqa: E701
            if ay > mxy: mxy = ay  # noqa: E701
            if by > mxy: mxy = by  # noqa: E701
            if cy > mxy: mxy = cy  # noqa: E701
            if az < mnz: mnz = az  # noqa: E701
            if bz < mnz: mnz = bz  # noqa: E701
            if cz < mnz: mnz = cz  # noqa: E701
            if az > mxz: mxz = az  # noqa: E701
            if bz > mxz: mxz = bz  # noqa: E701
            if cz > mxz: mxz = cz  # noqa: E701
            # Volumen (Divergenzsatz) und Fläche (Kreuzprodukt)
            vol6 += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
            ux, uy, uz = bx - ax, by - ay, bz - az
            vx, vy, vz = cx - ax, cy - ay, cz - az
            px, py, pz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            area2 += sqrt(px * px + py * py + pz * pz)
        self.min = [mnx, mny, mnz]
        self.max = [mxx, mxy, mxz]
        self.vol6 = vol6
        self.area2 = area2
        self.triangles += n

    def result(self, y_up=False):
        if not self.triangles or self.min[0] == math.inf:
            raise GeometryError("Die Datei enthält keine Dreiecke")
        dx, dy, dz = (self.max[i] - self.min[i] for i in range(3))
        if y_up:
            dy, dz = dz, dy
        values = (dx, dy, dz, self.vol6, self.area2)
        if not all(math.isfinite(v) for v in values):
            raise GeometryError("Ungültige Koordinaten (NaN/unendlich)")
        return {
            "size": [round(dx, 4), round(dy, 4), round(dz, 4)],
            "volume": round(abs(self.vol6) / 6.0, 4),
            "area": round(self.area2 / 2.0, 4),
            "triangles": self.triangles,
            "objects": max(self.objects, 1),
        }


# ------------------------------------------------------------------ STL
_STL_RECORD = struct.Struct("<12fH")
_VERTEX_RE = re.compile(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)")


def _is_binary_stl(path, size):
    if size < 84:
        return False
    with open(path, "rb") as fh:
        header = fh.read(84)
    count = struct.unpack_from("<I", header, 80)[0]
    if size == 84 + 50 * count:
        return True
    # ASCII-Dateien beginnen mit "solid" und enthalten "facet"
    if header.lstrip().lower().startswith(b"solid"):
        with open(path, "rb") as fh:
            sample = fh.read(4096).lower()
        if b"facet" in sample or b"endsolid" in sample:
            return False
    return True


def stl_stats(path):
    import os
    size = os.path.getsize(path)
    st = Stats()
    st.objects = 1
    if _is_binary_stl(path, size):
        with open(path, "rb") as fh:
            fh.seek(80)
            count = struct.unpack("<I", fh.read(4))[0]
            if size < 84 + 50 * count:
                raise GeometryError("Binäre STL ist abgeschnitten (%d von %d Dreiecken)"
                                    % ((size - 84) // 50, count))
            remaining = count
            chunk_tris = 20000
            while remaining:
                n = min(chunk_tris, remaining)
                data = fh.read(50 * n)
                if len(data) < 50 * n:
                    raise GeometryError("Binäre STL ist abgeschnitten")
                flat = []
                ext = flat.extend
                for rec in _STL_RECORD.iter_unpack(data):
                    ext(rec[3:12])
                st.add_flat(flat)
                remaining -= n
    else:
        flat = []
        solids = 0
        with open(path, "rb") as fh:
            for line in fh:
                s = line.strip()
                if s.startswith(b"vertex"):
                    m = _VERTEX_RE.match(s)
                    if not m:
                        raise GeometryError("Ungültige vertex-Zeile in ASCII-STL")
                    try:
                        flat.extend((float(m.group(1)), float(m.group(2)), float(m.group(3))))
                    except ValueError:
                        raise GeometryError("Ungültige Zahl in ASCII-STL")
                    if len(flat) >= 90000:
                        usable = len(flat) - len(flat) % 9
                        st.add_flat(flat[:usable])
                        del flat[:usable]
                elif s.startswith(b"solid"):
                    solids += 1
        if len(flat) % 9:
            raise GeometryError("ASCII-STL ist unvollständig (Dreieck ohne 3 Punkte)")
        st.add_flat(flat)
        st.objects = max(solids, 1)
    return st.result()


# ------------------------------------------------------------------ OBJ
def obj_stats(path):
    verts = array("d")
    st = Stats()
    st.objects = 0
    flat = []
    with open(path, "rb") as fh:
        for line in fh:
            if line.startswith(b"v "):
                parts = line.split()
                try:
                    verts.extend((float(parts[1]), float(parts[2]), float(parts[3])))
                except (ValueError, IndexError):
                    raise GeometryError("Ungültiger Punkt in OBJ")
            elif line.startswith(b"f "):
                idx = []
                nverts = len(verts) // 3
                for tok in line.split()[1:]:
                    try:
                        i = int(tok.split(b"/")[0])
                    except ValueError:
                        raise GeometryError("Ungültige Fläche in OBJ")
                    i = i - 1 if i > 0 else nverts + i
                    if not 0 <= i < nverts:
                        raise GeometryError("Flächenindex außerhalb der Punktliste")
                    idx.append(i * 3)
                for k in range(1, len(idx) - 1):  # Fächer-Triangulierung
                    for j in (idx[0], idx[k], idx[k + 1]):
                        flat.extend((verts[j], verts[j + 1], verts[j + 2]))
                if len(flat) >= 90000:
                    st.add_flat(flat)
                    flat = []
            elif line.startswith((b"o ", b"g ")):
                st.objects += 1
    st.add_flat(flat)
    return st.result(y_up=True)


# ------------------------------------------------------------------ 3MF
def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _attr(el, name):
    for k, v in el.attrib.items():
        if _local(k) == name:
            return v
    return None


def _parse_transform(text):
    if not text:
        return None
    try:
        v = [float(x) for x in text.split()]
    except ValueError:
        raise GeometryError("Ungültige Transformation in 3MF")
    if len(v) != 12 or not all(math.isfinite(x) for x in v):
        raise GeometryError("Ungültige Transformation in 3MF")
    return tuple(v)


def _combine(outer, inner):
    """Verkettet zwei 3MF-Transformationen: erst inner, dann outer."""
    if outer is None:
        return inner
    if inner is None:
        return outer
    a, b = inner, outer
    # 3MF: p' = p * M (Zeilenvektor), M = [[m0 m1 m2],[m3 m4 m5],[m6 m7 m8],[m9 m10 m11]]
    out = []
    for r in range(3):
        for c in range(3):
            out.append(a[r * 3] * b[c] + a[r * 3 + 1] * b[3 + c] + a[r * 3 + 2] * b[6 + c])
    for c in range(3):
        out.append(a[9] * b[c] + a[10] * b[3 + c] + a[11] * b[6 + c] + b[9 + c])
    return tuple(out)


class _LimitedReader:
    """Datei-Wrapper, der beim Entpacken eine Größengrenze erzwingt."""

    def __init__(self, fh, budget):
        self.fh = fh
        self.budget = budget
        self.used = 0

    def read(self, n=-1):
        data = self.fh.read(n if n and n > 0 else 1 << 20)
        self.used += len(data)
        if self.used > self.budget:
            raise GeometryError("3MF-Inhalt ist unplausibel groß (möglicherweise manipuliert)")
        return data


class _ThreeMF:
    def __init__(self, path):
        try:
            self.zf = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise GeometryError("3MF ist kein gültiges ZIP-Archiv (%s)" % exc)
        self.names = {"/" + n.lstrip("/"): n for n in self.zf.namelist()}
        self.docs = {}
        self.unpacked = 0
        self.meta = {}

    def close(self):
        self.zf.close()

    def main_model(self):
        rels = self.names.get("/_rels/.rels")
        if rels:
            try:
                root = ET.fromstring(self._read_small(rels))
                for rel in root:
                    if rel.get("Type", "").endswith("/3dmodel"):
                        target = "/" + rel.get("Target", "").lstrip("/")
                        if target in self.names:
                            return target
            except ET.ParseError:
                pass
        if "/3D/3dmodel.model" in self.names:
            return "/3D/3dmodel.model"
        for key in self.names:
            if key.lower().endswith(".model"):
                return key
        raise GeometryError("Kein 3D-Modell in der 3MF-Datei gefunden")

    def _check(self, name):
        info = self.zf.getinfo(name)
        if info.file_size > MAX_MODEL_BYTES:
            raise GeometryError("Modelldatei in 3MF zu groß (%d MB)" % (info.file_size >> 20))
        if info.file_size > 10 * 1024 * 1024 and info.file_size > MAX_RATIO * max(info.compress_size, 1):
            raise GeometryError("Verdächtiges Kompressionsverhältnis in 3MF")
        if self.unpacked + info.file_size > MAX_TOTAL_BYTES:
            raise GeometryError("3MF-Inhalt insgesamt zu groß")
        return info

    def _read_small(self, name):
        info = self._check(name)
        if info.file_size > 16 * 1024 * 1024:
            raise GeometryError("Beziehungsdatei in 3MF zu groß")
        return self.zf.read(name)

    def doc(self, path):
        """Liest eine Modelldatei: {object_id: {"mesh": (verts, tris) | None, "components": [...]}}"""
        if path in self.docs:
            return self.docs[path]
        name = self.names.get(path)
        if name is None:
            raise GeometryError("3MF verweist auf fehlende Datei %s" % path)
        info = self._check(name)
        objects, build, unit = {}, [], "millimeter"
        cur_id = None
        verts = tris = None
        comps = None
        stack_depth = 0
        meta = {}
        try:
            with self.zf.open(name) as raw:
                reader = _LimitedReader(raw, info.file_size + 1024)
                for event, el in ET.iterparse(reader, events=("start", "end")):
                    tag = _local(el.tag)
                    if event == "start":
                        stack_depth += 1
                        if tag == "model":
                            unit = el.get("unit") or "millimeter"
                        elif tag == "object":
                            cur_id = el.get("id")
                            verts, tris, comps = array("d"), array("l"), []
                        continue
                    stack_depth -= 1
                    if tag == "vertex" and verts is not None:
                        try:
                            verts.extend((float(el.get("x")), float(el.get("y")), float(el.get("z"))))
                        except (TypeError, ValueError):
                            raise GeometryError("Ungültiger Punkt in 3MF")
                    elif tag == "triangle" and tris is not None:
                        try:
                            tris.extend((int(el.get("v1")), int(el.get("v2")), int(el.get("v3"))))
                        except (TypeError, ValueError):
                            raise GeometryError("Ungültiges Dreieck in 3MF")
                    elif tag == "component" and comps is not None:
                        comps.append((_attr(el, "path"), el.get("objectid"), _parse_transform(el.get("transform"))))
                    elif tag == "object":
                        objects[cur_id] = {"mesh": (verts, tris) if len(tris) else None, "components": comps}
                        cur_id, verts, tris, comps = None, None, None, None
                    elif tag == "item":
                        build.append((_attr(el, "path"), el.get("objectid"), _parse_transform(el.get("transform"))))
                    elif tag == "metadata" and stack_depth == 1:
                        key = (el.get("name") or "").split(":")[-1].lower()
                        if el.text and el.text.strip():
                            meta[key] = el.text.strip()[:2000]
                    if tag in ("vertex", "triangle", "component", "item", "metadata"):
                        el.clear()
                    elif tag == "object":
                        el.clear()
                self.unpacked += reader.used
        except ET.ParseError as exc:
            raise GeometryError("XML-Fehler in 3MF (%s)" % exc)
        result = {"objects": objects, "build": build, "unit": unit, "meta": meta}
        self.docs[path] = result
        return result


def threemf_stats(path):
    tm = _ThreeMF(path)
    try:
        main = tm.main_model()
        doc = tm.doc(main)
        scale = UNIT_SCALE.get(doc["unit"], 1.0)
        st = Stats()

        def emit(obj_path, obj_id, transform, depth):
            if depth > MAX_COMPONENT_DEPTH:
                raise GeometryError("Zu tief verschachtelte Komponenten in 3MF")
            d = tm.doc(obj_path)
            obj = d["objects"].get(obj_id)
            if obj is None:
                raise GeometryError("3MF verweist auf fehlendes Objekt %s" % obj_id)
            if obj["mesh"]:
                _emit_mesh(st, obj["mesh"], transform, scale)
            for c_path, c_id, c_tr in obj["components"] or []:
                target = "/" + c_path.lstrip("/") if c_path else obj_path
                emit(target, c_id, _combine(transform, c_tr), depth + 1)

        items = doc["build"] or [(None, oid, None) for oid in doc["objects"]]
        for i_path, i_id, i_tr in items:
            target = "/" + i_path.lstrip("/") if i_path else main
            emit(target, i_id, i_tr, 0)
        st.objects = len(items)
        res = st.result()
        meta = doc["meta"]
        res["title"] = meta.get("title", "")
        res["designer"] = meta.get("designer", "")
        res["description"] = meta.get("description", "")
        return res
    finally:
        tm.close()


def _emit_mesh(st, mesh, m, scale):
    verts, tris = mesh
    nverts = len(verts) // 3
    if m is not None or scale != 1.0:
        m = m or (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
        m0, m1, m2, m3, m4, m5, m6, m7, m8, m9, m10, m11 = (v * scale for v in m)
        out = array("d", bytes(8 * len(verts)))
        for i in range(0, len(verts), 3):
            x, y, z = verts[i], verts[i + 1], verts[i + 2]
            out[i] = x * m0 + y * m3 + z * m6 + m9
            out[i + 1] = x * m1 + y * m4 + z * m7 + m10
            out[i + 2] = x * m2 + y * m5 + z * m8 + m11
        verts = out
    flat = []
    ext = flat.extend
    for k in range(0, len(tris), 3):
        a, b, c = tris[k], tris[k + 1], tris[k + 2]
        if not (0 <= a < nverts and 0 <= b < nverts and 0 <= c < nverts):
            raise GeometryError("Dreiecksindex außerhalb der Punktliste in 3MF")
        a *= 3
        b *= 3
        c *= 3
        ext((verts[a], verts[a + 1], verts[a + 2], verts[b], verts[b + 1], verts[b + 2],
             verts[c], verts[c + 1], verts[c + 2]))
        if len(flat) >= 90000:
            st.add_flat(flat)
            flat = []
            ext = flat.extend
    st.add_flat(flat)


# ------------------------------------------------------------------ Öffentliche API
GEOMETRY_FORMATS = {"stl": stl_stats, "3mf": threemf_stats, "obj": obj_stats}


def model_stats(path, ext):
    """Kennwerte einer Datei oder None, wenn das Format keine Geometrie-Auswertung hat.

    Wirft GeometryError bei defekten Dateien.
    """
    fn = GEOMETRY_FORMATS.get(ext.lower().lstrip("."))
    if fn is None:
        return None
    try:
        return fn(path)
    except GeometryError:
        raise
    except (OSError, struct.error, ValueError, IndexError, MemoryError, zipfile.BadZipFile, KeyError) as exc:
        raise GeometryError("%s: %s" % (type(exc).__name__, exc))
