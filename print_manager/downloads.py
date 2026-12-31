"""Downloads übernehmen (M9): neue Druckdateien im Download-Ordner finden und in die Sammlung verschieben.

King lädt Modelle wie bisher selbst herunter (z. B. auf MakerWorld, im Browser). Der Print Manager schaut
alle paar Sekunden in den Download-Ordner, wertet neue Druckdateien aus wie beim Scan (Hash, Maße, Titel)
und vergleicht sie mit der Sammlung. Ein automatischer Abruf von MakerWorld gehört ausdrücklich nicht dazu.

Der Download-Ordner ist fremd: nur die oberste Ebene, keine Verknüpfungen, keine versteckten Dateien,
Größenlimit. Dateinamen und Zielordner kommen aus Anfragen und werden streng geprüft. Verschieben
überschreibt nie etwas; liegt am Ziel schon eine andere Datei gleichen Namens, bekommt die neue einen Zähler.
"""

import errno
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .duplicates import _has_shape, same_shape
from .index import analyse_file

MAX_FILES = 300                       # neueste Druckdateien, die angezeigt werden
MAX_SIZE = 1024 * 1024 * 1024         # größere Dateien werden nicht angeboten
SETTLE = 3.0                          # so lange (s) muss die letzte Änderung her sein, dann gilt sie als fertig
INTERVAL = 4.0                        # Abstand der Blicke in den Ordner (s)
MAX_TARGET_DEPTH = 6
MAX_HIDDEN = 2000
# Unfertige Downloads: Firefox legt name.part an (und name selbst leer), Chromium name.crdownload
PARTIAL = (".part", ".crdownload", ".download", ".partial")
NOTIFY_ACTION_TIMEOUT = 15 * 60


class DownloadError(ValueError):
    """Aktion nicht möglich; die Meldung ist für die Oberfläche bestimmt."""


# ------------------------------------------------------------------ Ordner
def _user_dirs_download(home: Path):
    """XDG_DOWNLOAD_DIR aus ~/.config/user-dirs.dirs (z. B. ``"$HOME/Downloads"``)."""
    cfg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(cfg) if cfg and os.path.isabs(cfg) else home / ".config"
    try:
        text = (base / "user-dirs.dirs").read_text(encoding="utf-8", errors="replace")[:64 * 1024]
    except OSError:
        return None
    m = re.search(r'^\s*XDG_DOWNLOAD_DIR\s*=\s*"([^"\n]*)"', text, re.M)
    if not m:
        return None
    value = m.group(1)
    if value.startswith("$HOME"):
        value = str(home) + value[len("$HOME"):]
    path = Path(value)
    return path if path.is_absolute() and path != home else None


def detect_folder(home: Path = None):
    """Download-Ordner des Systems, oder None."""
    home = home or Path.home()
    for cand in (_user_dirs_download(home), home / "Downloads", home / "Download", home / "Herunterladen"):
        if cand is not None and cand.is_dir():
            return cand
    return None


def check_folder(path, library_root: Path = None) -> Path:
    """Vom Benutzer eingetragenen Ordner prüfen; gibt den aufgelösten Pfad zurück."""
    if not path or "\x00" in str(path):
        raise DownloadError("Kein Ordner angegeben")
    folder = Path(str(path)).expanduser()
    if not folder.is_absolute():
        raise DownloadError("Bitte einen vollständigen Pfad angeben, z. B. ~/Downloads")
    folder = folder.resolve()
    if not folder.is_dir():
        raise DownloadError("Ordner nicht gefunden: %s" % folder)
    if library_root is not None:
        lib = Path(library_root).resolve()
        if folder == lib or lib in folder.parents:
            raise DownloadError("Der Download-Ordner liegt in der Sammlung – bitte einen Ordner außerhalb wählen")
        if folder in lib.parents:
            raise DownloadError("Die Sammlung liegt im Download-Ordner – bitte den Download-Ordner selbst wählen, "
                                "nicht einen übergeordneten")
    return folder


def check_name(name) -> str:
    """Dateiname aus einer Anfrage: nur ein Name, kein Pfad."""
    if (not isinstance(name, str) or not name or len(name) > 255 or "\x00" in name or "/" in name
            or "\\" in name or name in (".", "..") or name.startswith(".")):
        raise DownloadError("Ungültiger Dateiname")
    return name


def clean_target(value) -> str:
    """Zielordner relativ zur Sammlung, z. B. ``MakerWorld/Halter``; leer = oberste Ebene."""
    if value is None:
        return ""
    if not isinstance(value, str) or "\x00" in value or len(value) > 500:
        raise DownloadError("Ungültiger Zielordner")
    parts = [p.strip() for p in value.replace("\\", "/").split("/")]
    parts = [p for p in parts if p]
    if len(parts) > MAX_TARGET_DEPTH:
        raise DownloadError("Zielordner ist zu tief verschachtelt")
    for p in parts:
        if p in (".", "..") or p.startswith(".") or len(p) > 120 or any(ord(c) < 32 for c in p):
            raise DownloadError("Ungültiger Zielordner: %s" % p)
    return "/".join(parts)


def target_dir(library_root: Path, target: str) -> Path:
    root = Path(library_root).resolve()
    folder = (root / target).resolve() if target else root
    if folder != root and root not in folder.parents:
        raise DownloadError("Zielordner liegt außerhalb der Sammlung")
    if folder != root and any(part.startswith(".") for part in folder.relative_to(root).parts):
        raise DownloadError("Ungültiger Zielordner")
    return folder


# ------------------------------------------------------------------ Ordner lesen
def _partial(names: set, name: str) -> bool:
    return any(name + ext in names for ext in PARTIAL)


def list_folder(folder: Path, types) -> list:
    """Druckdateien der obersten Ebene, neueste zuerst: ``(name, size, mtime_ns, partial)``."""
    try:
        entries = list(os.scandir(str(folder)))
    except OSError as exc:
        raise DownloadError("Download-Ordner nicht lesbar: %s" % exc)
    names = {e.name for e in entries}
    out = []
    for e in entries:
        name = e.name
        if name.startswith(".") or os.path.splitext(name)[1].lower() not in types:
            continue
        try:
            if e.is_symlink() or not e.is_file(follow_symlinks=False):
                continue
            st = e.stat(follow_symlinks=False)
        except OSError:
            continue
        out.append((name, st.st_size, st.st_mtime_ns, _partial(names, name)))
    out.sort(key=lambda t: (-t[2], t[0]))
    return out[:MAX_FILES]


# ------------------------------------------------------------------ Beobachten
class Watcher:
    """Hält den Stand des Download-Ordners und wertet neue Dateien im Hintergrund aus.

    folder_fn liefert den aktuellen Ordner (oder None), types die bekannten Endungen.
    Die Auswertung (``analyse``) läuft nur in ``work()``, also im eigenen Faden oder in Tests direkt.
    """

    def __init__(self, folder_fn, types, analyse=analyse_file, clock=time.time):
        self.folder_fn = folder_fn
        self.types = types
        self.analyse = analyse
        self.clock = clock
        self._lock = threading.Lock()        # schützt _items
        self._work = threading.Lock()        # nur eine Auswertung gleichzeitig
        self._wake = threading.Event()
        self._items = {}                     # Name -> Eintrag
        self._folder = None
        self._baseline = False               # erster Blick: vorhandene Dateien nicht melden
        self.error = None
        self.on_new = None                   # Rückruf für neue, fertig ausgewertete Dateien
        self._thread = None
        self._stop = False

    # -- Ordner ansehen (schnell, ohne Dateien zu lesen)
    def look(self):
        folder = self.folder_fn()
        try:
            listing = list_folder(folder, self.types) if folder else []
            error = None
        except DownloadError as exc:
            listing, error = [], str(exc)
        with self._lock:
            if folder != self._folder:
                self._items, self._folder, self._baseline = {}, folder, False
            self.error = error
            seen = set()
            for name, size, mtime_ns, partial in listing:
                seen.add(name)
                item = self._items.get(name)
                if item is None or item["size"] != size or item["mtime_ns"] != mtime_ns:
                    old = item
                    item = {"name": name, "size": size, "mtime_ns": mtime_ns, "row": None,
                            "notify": self._baseline and not (old and old.get("notified")),
                            "notified": bool(old and old.get("notified"))}
                    self._items[name] = item
                item["partial"] = partial
            for name in list(self._items):
                if name not in seen:
                    del self._items[name]
            self._baseline = True
        return folder

    def _ready(self, item, now) -> bool:
        return (not item["partial"] and 0 < item["size"] <= MAX_SIZE
                and now - item["mtime_ns"] / 1e9 >= SETTLE)

    def work(self, budget: float = None) -> int:
        """Fertige, noch nicht ausgewertete Dateien auswerten; gibt die Zahl zurück."""
        if not self._work.acquire(blocking=budget is None):
            return 0
        try:
            folder = self.look()
            if not folder:
                return 0
            start = time.monotonic()
            done = 0
            while True:
                now = self.clock()
                with self._lock:
                    todo = [dict(i) for i in self._items.values() if i["row"] is None and self._ready(i, now)]
                if not todo:
                    break
                item = todo[0]
                path = folder / item["name"]
                try:
                    st = path.stat()
                    stable = st.st_size == item["size"] and st.st_mtime_ns == item["mtime_ns"]
                except OSError:
                    stable = False
                if not stable:
                    self.look()
                    continue
                row = self.analyse(path, path.suffix.lower()[1:])
                fresh = []
                with self._lock:
                    cur = self._items.get(item["name"])
                    if cur and cur["size"] == item["size"] and cur["mtime_ns"] == item["mtime_ns"]:
                        cur["row"] = row
                        if cur["notify"] and not cur["notified"]:
                            cur["notified"] = True
                            fresh.append(dict(cur))
                done += 1
                if fresh and self.on_new:
                    try:
                        self.on_new(fresh)
                    except Exception:  # noqa: BLE001 – eine Meldung darf die Beobachtung nie stoppen
                        pass
                if budget is not None and time.monotonic() - start > budget:
                    break
            return done
        finally:
            self._work.release()

    def items(self) -> list:
        now = self.clock()
        with self._lock:
            out = []
            for i in self._items.values():
                item = dict(i)
                if item["row"] is not None:
                    item["status"] = "fehler" if item["row"].get("status") == "error" and not item["row"].get("sha1") \
                        else "bereit"
                elif item["size"] > MAX_SIZE:
                    item["status"] = "zu groß"
                elif not self._ready(i, now):
                    item["status"] = "lädt"
                else:
                    item["status"] = "prüfe"
                out.append(item)
        out.sort(key=lambda t: (-t["mtime_ns"], t["name"]))
        return out

    def get(self, name):
        with self._lock:
            item = self._items.get(name)
            return dict(item) if item else None

    def forget(self, name):
        with self._lock:
            self._items.pop(name, None)

    def poke(self):
        self._wake.set()

    # -- Faden
    def start(self, interval: float = INTERVAL):
        if self._thread:
            return
        self._thread = threading.Thread(target=self._run, args=(interval,), daemon=True, name="downloads")
        self._thread.start()

    def _run(self, interval):
        while not self._stop:
            try:
                self.work()
            except Exception:  # noqa: BLE001 – eine defekte Datei bricht die Beobachtung nie ab
                pass
            self._wake.wait(interval)
            self._wake.clear()

    def stop(self):
        self._stop = True
        self._wake.set()


# ------------------------------------------------------------------ Vergleich mit der Sammlung
def shape_index(rows: dict) -> dict:
    """Dreieckszahl -> [(Pfad, Zeile)] für den Formvergleich."""
    out = {}
    for rel, row in rows.items():
        if _has_shape(row):
            out.setdefault(row["triangles"], []).append((rel, row))
    return out


def compare(row: dict, by_hash: dict, shapes: dict):
    """``(art, pfad)`` einer Dublette in der Sammlung, sonst None."""
    if not row:
        return None
    if row.get("sha1") and row["sha1"] in by_hash:
        return {"kind": "identisch", "path": by_hash[row["sha1"]]}
    if _has_shape(row):
        for rel, other in sorted(shapes.get(row["triangles"], ()), key=lambda t: t[0]):
            if same_shape(row, other):
                return {"kind": "gleiche Form", "path": rel}
    return None


def view(items: list, by_hash: dict, shapes: dict, hidden: set) -> list:
    """Einträge für die Oberfläche, mit Dubletten in der Sammlung und im Download-Ordner selbst."""
    first = {}
    for item in sorted(items, key=lambda t: (t["mtime_ns"], t["name"])):  # älteste Datei gilt als Original
        sha = (item["row"] or {}).get("sha1")
        if sha and sha not in first:
            first[sha] = item["name"]
    out = []
    for item in items:
        row = item["row"] or {}
        sha = row.get("sha1")
        dupe = compare(row, by_hash, shapes) if item["row"] else None
        if not dupe and sha and first.get(sha) != item["name"]:
            dupe = {"kind": "doppelt", "name": first[sha]}
        dims = [row.get("dx"), row.get("dy"), row.get("dz")] if row.get("dx") is not None else None
        out.append({
            "name": item["name"],
            "ext": os.path.splitext(item["name"])[1].lower()[1:],
            "size": item["size"],
            "mtime": int(item["mtime_ns"] // 1_000_000_000),
            "status": item["status"],
            "title": row.get("title", "")[:200],
            "designer": row.get("designer", "")[:200],
            "dims": dims,
            "triangles": row.get("triangles"),
            "error": (row.get("error") or "")[:300] if row.get("status") == "error" else "",
            "dupe": dupe,
            "hidden": bool(sha and sha in hidden),
        })
    return out


# ------------------------------------------------------------------ Übernehmen
def free_name(path: Path) -> Path:
    """``teil.3mf`` -> ``teil (2).3mf``, ``teil (3).3mf`` … bis der Name frei ist."""
    candidate, n = path, 2
    while os.path.lexists(str(candidate)):
        candidate = path.with_name("%s (%d)%s" % (path.stem, n, path.suffix))
        n += 1
    return candidate


def _copy_exclusive(src: Path, dst: Path) -> None:
    """Kopieren; ``open(…, "xb")`` schlägt fehl, wenn es dst schon gibt."""
    try:
        with open(src, "rb") as fin, open(dst, "xb") as fout:
            shutil.copyfileobj(fin, fout, 1 << 20)
            fout.flush()
            os.fsync(fout.fileno())
        shutil.copystat(str(src), str(dst))
    except FileExistsError:
        raise
    except BaseException:
        try:
            os.unlink(str(dst))
        except OSError:
            pass
        raise


def move_new(src: Path, dst: Path) -> None:
    """Verschieben, ohne je eine vorhandene Datei zu überschreiben. Wirft FileExistsError."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(str(src), str(dst))  # gleicher Datenträger: harter Link, dann Quelle weg
    except FileExistsError:
        raise
    except OSError as exc:
        if exc.errno not in (errno.EXDEV, errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK,
                             errno.EACCES, errno.ENOSYS):
            raise
        _copy_exclusive(src, dst)  # anderes Laufwerk oder Dateisystem ohne harte Links
    os.unlink(str(src))


def import_file(folder: Path, name: str, library_root: Path, target: str, by_hash: dict, hasher, types,
                force: bool = False) -> dict:
    """Eine Datei aus dem Download-Ordner in die Sammlung verschieben.

    Ergebnis ``action``: ``neu`` (verschoben), ``vorhanden`` (inhaltsgleiche Datei liegt schon in der Sammlung,
    nichts verschoben; mit force trotzdem verschieben).
    """
    name = check_name(name)
    src = folder / name
    if os.path.splitext(name)[1].lower() not in types:
        raise DownloadError("Keine Druckdatei: %s" % name)
    if src.is_symlink() or not src.is_file():
        raise DownloadError("Datei nicht mehr im Download-Ordner: %s" % name)
    if src.stat().st_size > MAX_SIZE:
        raise DownloadError("Datei ist zu groß: %s" % name)
    root = Path(library_root).resolve()
    dest_dir = target_dir(root, clean_target(target))
    digest = hasher(src)
    known = by_hash.get(digest)
    if known and not force:
        return {"file": name, "action": "vorhanden", "path": known}
    dest = dest_dir / name
    if not force and os.path.lexists(str(dest)):
        # Noch nicht im Index (z. B. Scan läuft)? Dann direkt vergleichen
        try:
            same = not dest.is_symlink() and dest.is_file() and hasher(dest) == digest
        except OSError:
            same = False
        if same:
            rel = dest.relative_to(root).as_posix()
            by_hash[digest] = rel
            return {"file": name, "action": "vorhanden", "path": rel}
    while True:
        dest = free_name(dest)
        try:
            move_new(src, dest)
            break
        except FileExistsError:
            continue  # inzwischen belegt: nächsten Namen versuchen
    rel = dest.relative_to(root).as_posix()
    by_hash[digest] = rel
    return {"file": name, "action": "neu", "path": rel}


def library_dirs(files: list, limit: int = 400) -> list:
    """Vorhandene Ordner der Sammlung als Vorschläge für den Zielordner."""
    dirs = set()
    for f in files:
        d = f.get("dir") or ""
        while d:
            dirs.add(d)
            d = os.path.dirname(d)
    return sorted(dirs, key=str.lower)[:limit]


# ------------------------------------------------------------------ Desktop-Meldung
def notify_text(fresh: list):
    names = [f["name"] for f in fresh]
    if len(names) == 1:
        title = "Neue Druckdatei heruntergeladen"
        body = "%s\nIm Print Manager unter „Downloads“ übernehmen." % names[0]
    else:
        title = "%d neue Druckdateien heruntergeladen" % len(names)
        body = "%s\nIm Print Manager unter „Downloads“ übernehmen." % ", ".join(names[:5] + (["…"] if len(names) > 5 else []))
    return title, body


def _supports_actions(exe: str) -> bool:
    try:
        res = subprocess.run([exe, "--help"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return b"--action" in res.stdout and b"--wait" in res.stdout


def notify(fresh: list, open_view, app_title: str = "Print Manager") -> bool:
    """Meldung zeigen. Mit neuerem notify-send (libnotify ≥ 0.8) hat sie einen Knopf „Übernehmen …“,
    der die Ansicht öffnet; sonst eine einfache Meldung (notify-send oder kdialog)."""
    title, body = notify_text(fresh)
    exe = shutil.which("notify-send")
    if exe and _supports_actions(exe):
        cmd = [exe, "--app-name=" + app_title, "--icon=print-manager", "--wait",
               "--action=open=Übernehmen …", title, body]

        def wait():
            try:
                res = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, timeout=NOTIFY_ACTION_TIMEOUT)
            except (OSError, subprocess.SubprocessError):
                return
            if res.stdout.decode("utf-8", "replace").strip() == "open":
                open_view()
        threading.Thread(target=wait, daemon=True).start()
        return True
    from .system import notify as plain
    return plain(title, body)
