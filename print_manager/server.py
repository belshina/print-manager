"""Lokaler HTTP-Server (nur Python-Standardbibliothek) für die Weboberfläche."""

import hashlib
import ipaddress
import json
import mimetypes
import os
import shutil
import subprocess
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import APP_NAME, __version__, designer, downloads, slicer, system
from .config import Config, cache_dir
from .extract import embedded_thumbnail, file_details, image_mime
from .finder import filter_files
from .history import MAX_PHOTO, PHOTO_TYPES, HistoryError
from .library import FILE_TYPES, Library, clean_tags, file_hash

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_THUMB_UPLOAD = 4 * 1024 * 1024
MAX_JSON = 1024 * 1024

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".json": "application/json",
}


class AppState:
    def __init__(self, config: Config):
        self.config = config
        self.library = None
        self.lock = threading.Lock()
        self.thumb_dir = cache_dir() / "thumbs"
        self.thumb_dir.mkdir(parents=True, exist_ok=True)
        self._details_cache = {}
        self.error = None
        self.updates = system.Updates()
        self.started = time.time()
        self.tests = system.Tests()
        self.downloads = downloads.Watcher(self.downloads_folder, FILE_TYPES)
        if config.library:
            try:
                self.open_library(config.library, save=False)
            except OSError as exc:
                self.error = "Bibliothek nicht gefunden: %s (%s)" % (config.library, exc)

    def open_library(self, path: str, save: bool = True) -> Library:
        lib = Library(path)
        with self.lock:
            old, self.library = self.library, lib
        if old is not None and old is not lib:
            old.close()
        with self.lock:
            self.error = None
        if save:
            self.config.set_library(str(lib.root))
        threading.Thread(target=lib.scan, daemon=True).start()
        return lib

    # ---------------------------------------------------------- Downloads (M9)
    def downloads_folder(self):
        """Beobachteter Download-Ordner oder None (aus, nicht gefunden, ungültig)."""
        try:
            return self.downloads_state()[0]
        except OSError:
            return None

    def downloads_state(self):
        """``(ordner, fehler)``. Ein eingetragener Ordner wird bei jedem Blick neu geprüft."""
        cfg = self.config
        if not cfg.flag("downloads_watch"):
            return None, None
        lib = self.library
        if cfg.downloads:
            try:
                return downloads.check_folder(cfg.downloads, lib.root if lib else None), None
            except downloads.DownloadError as exc:
                return None, str(exc)
        found = downloads.detect_folder()
        if not found:
            return None, "Kein Download-Ordner gefunden – bitte unter ⚙ eintragen"
        try:
            return downloads.check_folder(found, lib.root if lib else None), None
        except downloads.DownloadError as exc:
            return None, str(exc)

    def start_downloads(self, open_view=None) -> None:
        """Im Hintergrund beobachten; neue Dateien als Desktop-Meldung (nicht in der Testversion)."""
        def on_new(fresh):
            if self.config.flag("downloads_notify") and not system.testversion():
                downloads.notify(fresh, open_view or (lambda: None))
        self.downloads.on_new = on_new
        self.downloads.start()

    def thumb_key(self, full: Path) -> str:
        st = full.stat()
        raw = "%s|%d|%d" % (full, st.st_size, st.st_mtime_ns)
        return hashlib.sha1(raw.encode("utf-8", "surrogateescape")).hexdigest()

    def details(self, full: Path, ext: str) -> dict:
        key = self.thumb_key(full)
        if key not in self._details_cache:
            if len(self._details_cache) > 2000:
                self._details_cache.clear()
            self._details_cache[key] = file_details(full, ext)
        return self._details_cache[key]


def _which(*names):
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def pick_folder_native(start: str = None):
    """Nativen Ordnerdialog öffnen (zenity, kdialog, yad oder qarma)."""
    start = start or str(Path.home())
    tool = _which("zenity", "qarma", "kdialog", "yad")
    if not tool:
        return None, "Kein Dialogprogramm gefunden (zenity oder kdialog installieren) – bitte den eingebauten Ordner-Browser verwenden."
    name = os.path.basename(tool)
    if name == "kdialog":
        cmd = [tool, "--getexistingdirectory", start, "--title", "Speicherort für 3D-Druckdateien wählen"]
    elif name == "yad":
        cmd = [tool, "--file", "--directory", "--filename", start.rstrip("/") + "/", "--title=Speicherort wählen"]
    else:
        cmd = [tool, "--file-selection", "--directory", "--filename", start.rstrip("/") + "/",
               "--title=Speicherort für 3D-Druckdateien wählen"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)
    path = res.stdout.strip()
    if res.returncode != 0 or not path:
        return None, None  # abgebrochen
    return path, None


def open_with_system(path: Path, reveal: bool = False):
    if reveal:
        gdbus = _which("gdbus")
        if gdbus:
            uri = path.as_uri()
            try:
                res = subprocess.run(
                    [gdbus, "call", "--session", "--dest", "org.freedesktop.FileManager1",
                     "--object-path", "/org/freedesktop/FileManager1",
                     "--method", "org.freedesktop.FileManager1.ShowItems", "['%s']" % uri, ""],
                    capture_output=True, timeout=5)
                if res.returncode == 0:
                    return None
            except (OSError, subprocess.SubprocessError):
                pass
        path = path.parent
    opener = _which("xdg-open", "gio", "kde-open", "gnome-open")
    if not opener:
        return "xdg-open wurde nicht gefunden."
    cmd = [opener, "open", str(path)] if os.path.basename(opener) == "gio" else [opener, str(path)]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        return str(exc)
    return None


def make_handler(state: AppState, allowed_hosts: set, lan_mode: bool):
    class Handler(BaseHTTPRequestHandler):
        server_version = "PrintManager/" + __version__
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # leiser Server
            if os.environ.get("PRINT_MANAGER_DEBUG"):
                super().log_message(fmt, *args)

        # ---------------------------------------------------------- Hilfen
        def _host_ok(self) -> bool:
            if lan_mode:
                return True
            return (self.headers.get("Host") or "").lower() in allowed_hosts

        def _client_is_local(self) -> bool:
            try:
                return ipaddress.ip_address(self.client_address[0]).is_loopback
            except ValueError:
                return False

        def _send(self, status, body=b"", ctype="text/plain; charset=utf-8", headers=None):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data, status=HTTPStatus.OK):
            self._send(status, json.dumps(data, ensure_ascii=False), "application/json; charset=utf-8",
                       {"Cache-Control": "no-store"})

        def _error(self, status, message):
            self._json({"error": message}, status)

        def _query(self):
            return urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)

        def _param(self, name, default=None):
            values = self._query().get(name)
            return values[0] if values else default

        def _read_body(self, limit):
            length = int(self.headers.get("Content-Length") or 0)
            if length > limit:
                raise ValueError("Anfrage zu groß")
            return self.rfile.read(length) if length else b""

        def _read_json(self):
            body = self._read_body(MAX_JSON)
            return json.loads(body.decode("utf-8")) if body else {}

        def _library(self):
            lib = state.library
            if lib is None:
                self._error(HTTPStatus.CONFLICT, "Noch kein Speicherort gewählt")
            return lib

        def _resolve_file(self, lib):
            rel = self._param("path", "")
            try:
                full = lib.resolve(rel)
            except (ValueError, PermissionError) as exc:
                self._error(HTTPStatus.FORBIDDEN, str(exc))
                return None, None
            if not full.is_file() or full.suffix.lower() not in FILE_TYPES:
                self._error(HTTPStatus.NOT_FOUND, "Datei nicht gefunden")
                return None, None
            return rel, full

        # ---------------------------------------------------------- Routing
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self._host_ok():
                return self._error(HTTPStatus.FORBIDDEN, "Ungültiger Host")
            route = urllib.parse.urlsplit(self.path).path
            try:
                if route in ("/", "/index.html"):
                    return self._static("index.html")
                if route.startswith("/static/"):
                    return self._static(urllib.parse.unquote(route[len("/static/"):]))
                handler = {
                    "/api/ping": self.api_ping,
                    "/api/state": self.api_state,
                    "/api/files": self.api_files,
                    "/api/file": self.api_file,
                    "/api/thumb": self.api_thumb_get,
                    "/api/details": self.api_details,
                    "/api/browse": self.api_browse,
                    "/api/duplicates": self.api_duplicates,
                    "/api/trash": self.api_trash,
                    "/api/photo": self.api_photo_get,
                    "/api/prints/removed": self.api_prints_removed,
                    "/api/designer": self.api_designer,
                    "/api/designer/render": self.api_designer_render,
                    "/api/system": self.api_system,
                    "/api/system/test": self.api_system_test_status,
                    "/api/downloads": self.api_downloads,
                    "/api/downloads/thumb": self.api_downloads_thumb,
                }.get(route)
                if handler:
                    return handler()
                self._error(HTTPStatus.NOT_FOUND, "Nicht gefunden")
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            if not self._host_ok():
                return self._error(HTTPStatus.FORBIDDEN, "Ungültiger Host")
            # Schutz gegen Cross-Site-Requests: eigener Header erzwingt CORS-Preflight
            if self.headers.get("X-Print-Manager") != "1":
                return self._error(HTTPStatus.FORBIDDEN, "Fehlender Header")
            route = urllib.parse.urlsplit(self.path).path
            handler = {
                "/api/meta": self.api_meta,
                "/api/thumb": self.api_thumb_post,
                "/api/rescan": self.api_rescan,
                "/api/library": self.api_library,
                "/api/pick-folder": self.api_pick_folder,
                "/api/open": self.api_open,
                "/api/open-slicer": self.api_open_slicer,
                "/api/shutdown": self.api_shutdown,
                "/api/settings": self.api_settings,
                "/api/duplicates/ignore": self.api_duplicates_ignore,
                "/api/duplicates/discard": self.api_duplicates_discard,
                "/api/trash/restore": self.api_trash_restore,
                "/api/trash/reveal": self.api_trash_reveal,
                "/api/prints": self.api_prints,
                "/api/prints/photo": self.api_prints_photo,
                "/api/prints/restore": self.api_prints_restore,
                "/api/queue": self.api_queue,
                "/api/designer/import": self.api_designer_import,
                "/api/designer/pull": self.api_designer_pull,
                "/api/system/check": self.api_system_check,
                "/api/system/update": self.api_system_update,
                "/api/system/prs": self.api_system_prs,
                "/api/system/test": self.api_system_test,
                "/api/system/test/stop": self.api_system_test_stop,
                "/api/system/autostart": self.api_system_autostart,
                "/api/downloads/import": self.api_downloads_import,
                "/api/downloads/hide": self.api_downloads_hide,
                "/api/downloads/reveal": self.api_downloads_reveal,
            }.get(route)
            try:
                if handler:
                    return handler()
                self._error(HTTPStatus.NOT_FOUND, "Nicht gefunden")
            except ValueError as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
            except (BrokenPipeError, ConnectionResetError):
                pass

        # ---------------------------------------------------------- Statisch
        def _static(self, rel):
            full = (STATIC_DIR / rel).resolve()
            if STATIC_DIR not in full.parents or not full.is_file():
                return self._error(HTTPStatus.NOT_FOUND, "Nicht gefunden")
            ctype = CONTENT_TYPES.get(full.suffix.lower()) or mimetypes.guess_type(str(full))[0] or "application/octet-stream"
            cache = "public, max-age=86400" if "/vendor/" in full.as_posix() else "no-cache"
            self._send(HTTPStatus.OK, full.read_bytes(), ctype, {"Cache-Control": cache})

        # ---------------------------------------------------------- API
        def api_ping(self):
            self._json({"app": APP_NAME, "version": __version__, "started": state.started,
                        "testversion": system.testversion()})

        def api_state(self):
            lib = state.library
            self._json({
                "version": __version__,
                "library": str(lib.root) if lib else None,
                "meta_file": str(lib.meta_path) if lib else None,
                "scanning": bool(lib and lib.scanning),
                "last_scan": lib.last_scan if lib else None,
                "recent": state.config.data.get("recent", []),
                "error": state.error,
                "local": self._client_is_local(),
                "auto_thumbnail_max_mb": state.config.data.get("auto_thumbnail_max_mb", 80),
                "home": str(Path.home()),
                "progress": lib.progress() if lib else None,
                "last_index": lib.index.last_run if lib else None,
                "index_file": str(lib.index.db_path) if lib else None,
                "printer": state.config.printer,
                "slicer": slicer.info() if self._client_is_local() else None,
                "designer": state.config.designer if self._client_is_local() else None,
                "downloads": self._downloads_settings() if self._client_is_local() else None,
                "testversion": system.testversion(),
            })

        def api_files(self):
            lib = self._library()
            if lib is None:
                return
            files = lib.files()
            q, fit = self._param("q"), self._param("fit")
            if q or fit:
                files = filter_files(files, q, fit)
            self._json({"files": files, "tags": lib.all_tags(), "materials": lib.materials(),
                        "scanning": lib.scanning})

        def api_file(self):
            lib = self._library()
            if lib is None:
                return
            rel, full = self._resolve_file(lib)
            if full is None:
                return
            size = full.stat().st_size
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-cache")
            if self._param("download"):
                quoted = urllib.parse.quote(full.name)
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quoted)
            self.end_headers()
            if self.command == "HEAD":
                return
            with open(full, "rb") as fh:
                shutil.copyfileobj(fh, self.wfile, 1 << 20)

        def api_thumb_get(self):
            lib = self._library()
            if lib is None:
                return
            rel, full = self._resolve_file(lib)
            if full is None:
                return
            key = state.thumb_key(full)
            for ext, ctype in ((".png", "image/png"), (".jpg", "image/jpeg")):
                cached = state.thumb_dir / (key + ext)
                if cached.is_file():
                    return self._send(HTTPStatus.OK, cached.read_bytes(), ctype,
                                      {"Cache-Control": "private, max-age=31536000, immutable"})
            marker = state.thumb_dir / (key + ".none")
            if not marker.exists():
                data = embedded_thumbnail(full, full.suffix)
                if data:
                    mime = image_mime(data)
                    ext = ".png" if mime == "image/png" else ".jpg"
                    (state.thumb_dir / (key + ext)).write_bytes(data)
                    return self._send(HTTPStatus.OK, data, mime,
                                      {"Cache-Control": "private, max-age=31536000, immutable"})
                marker.touch()
            self._send(HTTPStatus.NOT_FOUND, b"", "text/plain", {"Cache-Control": "no-store"})

        def api_thumb_post(self):
            lib = self._library()
            if lib is None:
                return
            rel, full = self._resolve_file(lib)
            if full is None:
                return
            data = self._read_body(MAX_THUMB_UPLOAD)
            if image_mime(data) != "image/png":
                raise ValueError("Nur PNG erlaubt")
            key = state.thumb_key(full)
            (state.thumb_dir / (key + ".png")).write_bytes(data)
            (state.thumb_dir / (key + ".none")).unlink(missing_ok=True)
            self._json({"ok": True})

        def api_details(self):
            lib = self._library()
            if lib is None:
                return
            rel, full = self._resolve_file(lib)
            if full is None:
                return
            st = full.stat()
            self._json({
                "path": rel,
                "abs": str(full),
                "size": st.st_size,
                "mtime": int(st.st_mtime),
                "info": state.details(full, full.suffix),
                "meta": lib.get_meta(rel),
                "index": lib.index_info(rel),
            })

        def api_meta(self):
            lib = self._library()
            if lib is None:
                return
            rel, full = self._resolve_file(lib)
            if full is None:
                return
            data = self._read_json()
            if not isinstance(data, dict):
                raise ValueError("JSON-Objekt erwartet")
            self._json({"meta": lib.update_meta(rel, data), "tags": lib.all_tags()})

        def api_rescan(self):
            lib = self._library()
            if lib is None:
                return
            threading.Thread(target=lib.scan, daemon=True).start()
            self._json({"ok": True})

        def api_library(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            data = self._read_json()
            path = str(data.get("path") or "").strip()
            if not path:
                raise ValueError("Kein Pfad angegeben")
            try:
                lib = state.open_library(os.path.expanduser(path))
            except NotADirectoryError:
                return self._error(HTTPStatus.BAD_REQUEST, "Ordner existiert nicht: %s" % path)
            except OSError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            self._json({"library": str(lib.root)})

        def api_pick_folder(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            lib = state.library
            path, err = pick_folder_native(str(lib.root) if lib else None)
            self._json({"path": path, "error": err})

        def api_browse(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            raw = self._param("path") or str(Path.home())
            try:
                cur = Path(os.path.expanduser(raw)).resolve()
                entries = []
                with os.scandir(cur) as it:
                    for e in it:
                        try:
                            if e.is_dir() and (self._param("hidden") or not e.name.startswith(".")):
                                entries.append(e.name)
                        except OSError:
                            continue
            except OSError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, "Ordner kann nicht gelesen werden: %s" % exc)
            entries.sort(key=str.lower)
            count = 0
            try:
                for e in os.scandir(cur):
                    if e.is_file() and os.path.splitext(e.name)[1].lower() in FILE_TYPES:
                        count += 1
            except OSError:
                pass
            places = [("Persönlicher Ordner", str(Path.home()))]
            for label, p in (("Dokumente", "~/Documents"), ("Dokumente", "~/Dokumente"),
                             ("Downloads", "~/Downloads"), ("Medien", "/media"), ("Medien", "/run/media"),
                             ("Mounts", "/mnt")):
                p = os.path.expanduser(p)
                if os.path.isdir(p):
                    places.append((label, p))
            self._json({
                "path": str(cur),
                "parent": str(cur.parent) if cur.parent != cur else None,
                "dirs": entries,
                "printfiles": count,
                "places": [{"label": l, "path": p} for l, p in places],
            })

        def api_open(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            lib = self._library()
            if lib is None:
                return
            rel, full = self._resolve_file(lib)
            if full is None:
                return
            err = open_with_system(full, reveal=bool(self._param("reveal")))
            if err:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, err)
            self._json({"ok": True})

        def api_open_slicer(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            lib = self._library()
            if lib is None:
                return
            rel, full = self._resolve_file(lib)
            if full is None:
                return
            if full.suffix.lower() not in slicer.TYPES:
                return self._error(HTTPStatus.BAD_REQUEST, "Diesen Dateityp kann %s nicht öffnen." % slicer.NAME)
            err = slicer.open_file(full)
            if err:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, err)
            self._json({"ok": True})

        # ---------------------------------------------------------- Druckhistorie (M4)
        # Text der Einträge wie Notizen; Fotos hochladen oder wegräumen bewegt Dateien und ist
        # deshalb nur am Rechner selbst möglich (Hochladen vom Handy ist zurückgestellt, PLAN.md).
        def api_prints(self):
            lib = self._library()
            if lib is None:
                return
            rel, full = self._resolve_file(lib)
            if full is None:
                return
            data = self._json_object()
            entry_id = str(data.pop("id", "") or "")
            dequeue = bool(data.pop("dequeue", False))
            try:
                if not entry_id:
                    meta, entry_id = lib.add_print(rel, data, dequeue=dequeue)
                elif data.pop("delete", False):
                    if not self._client_is_local():
                        return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
                    meta = lib.delete_print(rel, entry_id)
                else:
                    meta = lib.update_print(rel, entry_id, data)
            except OSError as exc:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "Speichern nicht möglich: %s" % exc)
            self._json({"meta": meta, "id": entry_id, "materials": lib.materials(), "removed": lib.removed(rel)})

        def api_prints_photo(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            lib = self._library()
            if lib is None:
                return
            rel, full = self._resolve_file(lib)
            if full is None:
                return
            entry_id = self._param("id", "")
            try:
                remove = self._param("remove")
                if remove:
                    meta = lib.remove_print_photo(rel, entry_id, remove)
                else:
                    if int(self.headers.get("Content-Length") or 0) > MAX_PHOTO:
                        raise HistoryError("Foto ist zu groß (höchstens %d MB)" % (MAX_PHOTO // (1024 * 1024)))
                    data = self._read_body(MAX_PHOTO)
                    if not data:
                        raise HistoryError("Kein Foto empfangen")
                    meta = lib.add_print_photo(rel, entry_id, data)
            except OSError as exc:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "Foto nicht gespeichert: %s" % exc)
            self._json({"meta": meta, "removed": lib.removed(rel)})

        # Warteschlange (M6): reiner Text wie Notizen, darum auch mit --host 0.0.0.0 änderbar
        def api_queue(self):
            lib = self._library()
            if lib is None:
                return
            rel, full = self._resolve_file(lib)
            if full is None:
                return
            data = self._json_object()
            try:
                meta = lib.set_queue(rel, None if data.pop("remove", False) else data)
            except OSError as exc:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "Speichern nicht möglich: %s" % exc)
            self._json({"meta": meta})

        # Gelöschte Druckeinträge und entfernte Fotos (liegen im Papierkorb). Zurückholen bewegt
        # Fotos und ist deshalb wie das Entfernen nur am Rechner selbst möglich.
        def api_prints_removed(self):
            lib = self._library()
            if lib is None:
                return
            if self._param("path") is None:
                return self._json({"removed": lib.removed()})
            rel, full = self._resolve_file(lib)
            if full is None:
                return
            self._json({"removed": lib.removed(rel)})

        def api_prints_restore(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            lib = self._library()
            if lib is None:
                return
            try:
                rel, meta = lib.restore_removed(str(self._json_object().get("id") or ""))
            except OSError as exc:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "Zurückholen nicht möglich: %s" % exc)
            self._json({"path": rel, "meta": meta, "materials": lib.materials(), "removed": lib.removed(rel)})

        def api_photo_get(self):
            lib = self._library()
            if lib is None:
                return
            try:
                path = lib.photos.path(self._param("name", ""))
                if self._param("trash") and not path.is_file():
                    path = lib.photos.trash / path.name  # Vorschau im Papierkorb
                data = path.read_bytes()
            except (HistoryError, OSError):
                return self._error(HTTPStatus.NOT_FOUND, "Foto nicht gefunden")
            # Fotonamen sind zufällig und werden nie wiederverwendet
            self._send(HTTPStatus.OK, data, PHOTO_TYPES[path.suffix[1:]],
                       {"Cache-Control": "private, max-age=31536000, immutable"})

        # ---------------------------------------------------------- Dubletten (M3)
        def api_duplicates(self):
            lib = self._library()
            if lib is None:
                return
            groups = [{k: g[k] for k in ("kind", "files", "ignored")} for g in lib.duplicates()]
            self._json({"groups": groups, "scanning": lib.scanning})

        def _path_list(self, value):
            if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
                raise ValueError("Liste von Pfaden erwartet")
            return value

        def _json_object(self):
            data = self._read_json()
            if not isinstance(data, dict):
                raise ValueError("JSON-Objekt erwartet")
            return data

        def api_duplicates_ignore(self):
            lib = self._library()
            if lib is None:
                return
            data = self._json_object()
            try:
                lib.ignore_duplicates(self._path_list(data.get("paths")), bool(data.get("ignored", True)))
            except OSError as exc:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "Speichern nicht möglich: %s" % exc)
            self._json({"ok": True})

        def api_duplicates_discard(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            lib = self._library()
            if lib is None:
                return
            data = self._json_object()
            self._json(lib.discard_duplicates(str(data.get("keep") or ""), self._path_list(data.get("remove"))))

        def api_trash(self):
            lib = self._library()
            if lib is None:
                return
            self._json({"entries": lib.trash.entries(), "folder": str(lib.trash.dir), "prints": lib.removed()})

        def api_trash_restore(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            lib = self._library()
            if lib is None:
                return
            restored = lib.restore_trash(str(self._json_object().get("id") or ""))
            lib.scan()  # wertet nur die zurückgeholten Dateien neu aus
            self._json({"restored": [{"path": new, "from": old} for old, new in restored]})

        def api_trash_reveal(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            lib = self._library()
            if lib is None:
                return
            if not lib.trash.dir.is_dir():
                raise ValueError("Der Papierkorb ist leer.")
            err = open_with_system(lib.trash.dir)
            if err:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, err)
            self._json({"ok": True})

        def api_settings(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            data = self._read_json()
            if not isinstance(data, dict):
                raise ValueError("JSON-Objekt erwartet")
            if "printer" in data:
                state.config.set_printer(data["printer"])
            if "designer" in data:
                value = str(data["designer"] or "").strip()
                state.config.set_designer(str(designer.check_repo(value)) if value else None)
            if "downloads" in data:
                self._set_downloads(data["downloads"])
            self._json({"printer": state.config.printer, "designer": state.config.designer,
                        "downloads": self._downloads_settings()})

        def _set_downloads(self, value):
            if not isinstance(value, dict):
                raise ValueError("Downloads: Objekt erwartet")
            changes = {}
            if "folder" in value:
                folder = str(value["folder"] or "").strip()
                lib = state.library
                changes["downloads"] = str(downloads.check_folder(folder, lib.root if lib else None)) if folder else None
            for key in ("watch", "notify"):
                if key in value:
                    changes["downloads_" + key] = bool(value[key])
            if changes:
                state.config.set_downloads(**changes)
                state.downloads.poke()

        def _downloads_settings(self):
            cfg = state.config
            found = downloads.detect_folder()
            return {"folder": cfg.downloads, "detected": str(found) if found else None,
                    "watch": cfg.flag("downloads_watch"), "notify": cfg.flag("downloads_notify")}

        # ---------------------------------------------------------- Eigene Teile (M7)
        # Liest einen Ordner außerhalb der Sammlung und startet git, darum nur am Rechner selbst.
        def _designer_repo(self):
            if not self._client_is_local():
                self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
                return None
            path = state.config.designer
            if not path:
                self._error(HTTPStatus.CONFLICT, "Der Ordner von print-designer ist noch nicht eingetragen (⚙)")
                return None
            try:
                return designer.check_repo(path)
            except designer.DesignerError as exc:
                self._error(HTTPStatus.CONFLICT, str(exc))
                return None

        def _library_hashes(self, lib):
            with lib._lock:
                return lib._hashes()

        def api_designer(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            path = state.config.designer
            out = {"repo": path, "parts": [], "error": None, "suggestions": [], "target": designer.TARGET_DIR,
                   "scanning": bool(state.library and state.library.scanning)}
            if not path:
                out["suggestions"] = designer.suggest()
                return self._json(out)
            try:
                repo = designer.check_repo(path)
                parts = designer.list_parts(repo)
            except designer.DesignerError as exc:
                out["error"] = str(exc)
                return self._json(out)
            lib = state.library
            if lib is not None:
                designer.with_status(parts, repo, self._library_hashes(lib), file_hash)
            for part in parts:
                part["prompt"] = designer.variant_prompt(part)
            out["parts"] = parts
            git_state = designer.git_state(repo)
            out["git"] = git_state["git"]
            out["git_info"] = git_state
            out["head"] = designer.repo_head(repo) if git_state["git"] else None
            self._json(out)

        def api_designer_render(self):
            repo = self._designer_repo()
            if repo is None:
                return
            try:
                data = designer.read_render(repo, self._param("name", ""))
            except (designer.DesignerError, OSError):
                return self._error(HTTPStatus.NOT_FOUND, "Vorschaubild nicht gefunden")
            self._send(HTTPStatus.OK, data, "image/png", {"Cache-Control": "no-cache"})

        def api_designer_import(self):
            repo = self._designer_repo()
            if repo is None:
                return
            lib = self._library()
            if lib is None:
                return
            name = str(self._json_object().get("name") or "")
            try:
                result = designer.import_part(repo, name, lib.root, self._library_hashes(lib), file_hash)
            except OSError as exc:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "Übernehmen nicht möglich: %s" % exc)
            lib.scan()  # wertet nur die neuen Dateien aus
            added = [r["path"] for r in result if r["action"] in ("neu", "version")]
            if added:
                info = designer.part_info(designer.part_dir(repo, name))
                note = "Aus print-designer: teile/%s – %s" % (info["name"], info["title"])
                if info["purpose"]:
                    note += "\n" + info["purpose"]
                for rel in added:
                    meta = lib.get_meta(rel)
                    changes = {"tags": meta["tags"] + [designer.TAG]}
                    if not meta["notes"]:
                        changes["notes"] = note
                    try:
                        lib.update_meta(rel, changes)
                    except OSError:
                        pass  # Datei ist kopiert, nur die Notiz fehlt
            self._json({"result": result})

        def api_designer_pull(self):
            repo = self._designer_repo()
            if repo is None:
                return
            self._json(designer.git_pull(repo))

        # ---------------------------------------------------------- Downloads übernehmen (M9)
        # Liest einen Ordner außerhalb der Sammlung und verschiebt Dateien, darum nur am Rechner selbst.
        def api_downloads(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            folder, error = state.downloads_state()
            watcher = state.downloads
            if self._param("brief"):
                watcher.poke()
                items = watcher.items() if folder else []
                hidden = state.config.downloads_hidden
                count = sum(1 for i in items if not ((i["row"] or {}).get("sha1") in hidden))
                return self._json({"watch": state.config.flag("downloads_watch"), "count": count})
            watcher.work(budget=2.0)  # kurz selbst auswerten, falls der Hintergrund gerade nichts tut
            lib = state.library
            items = watcher.items() if folder else []
            if lib is not None:
                with lib._lock:
                    by_hash = lib._hashes()
                    shapes = downloads.shape_index(lib._current_rows())
                files = lib.files()
            else:
                by_hash, shapes, files = {}, {}, []
            out = {
                "settings": self._downloads_settings(),
                "folder": str(folder) if folder else None,
                "error": error or (watcher.error if folder else None),
                "library": bool(lib),
                "scanning": bool(lib and lib.scanning),
                "target": state.config.downloads_target,
                "targets": downloads.library_dirs(files),
                "files": downloads.view(items, by_hash, shapes, state.config.downloads_hidden),
            }
            self._json(out)

        def _downloads_folder(self):
            if not self._client_is_local():
                self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
                return None
            folder, error = state.downloads_state()
            if folder is None:
                self._error(HTTPStatus.CONFLICT, error or "Der Download-Ordner wird nicht beobachtet (⚙)")
            return folder

        def api_downloads_thumb(self):
            folder = self._downloads_folder()
            if folder is None:
                return
            try:
                name = downloads.check_name(self._param("name", ""))
                path = folder / name
                if path.is_symlink() or not path.is_file() or path.stat().st_size > downloads.MAX_SIZE:
                    raise downloads.DownloadError("Datei nicht gefunden")
                data = embedded_thumbnail(path, path.suffix)
            except (downloads.DownloadError, OSError):
                data = None
            mime = image_mime(data) if data else None
            if not mime:
                return self._send(HTTPStatus.NOT_FOUND, b"", "text/plain", {"Cache-Control": "no-store"})
            self._send(HTTPStatus.OK, data, mime, {"Cache-Control": "no-cache"})

        def api_downloads_import(self):
            folder = self._downloads_folder()
            if folder is None:
                return
            lib = self._library()
            if lib is None:
                return
            data = self._json_object()
            names = data.get("names")
            if not isinstance(names, list) or not names or len(names) > downloads.MAX_FILES \
                    or not all(isinstance(n, str) for n in names):
                raise ValueError("Liste von Dateinamen erwartet")
            target = downloads.clean_target(data.get("target"))
            downloads.target_dir(lib.root, target)  # Ziel vor dem ersten Verschieben prüfen
            tags = clean_tags(data.get("tags") or [])
            force = bool(data.get("force"))
            by_hash = self._library_hashes(lib)
            result = []
            for name in names:
                try:
                    result.append(downloads.import_file(folder, name, lib.root, target, by_hash, file_hash,
                                                        FILE_TYPES, force=force))
                except (downloads.DownloadError, OSError) as exc:
                    result.append({"file": str(name)[:255], "action": "fehler", "error": str(exc)[:300]})
                if result[-1]["action"] == "neu":
                    state.downloads.forget(name)
            if target != state.config.downloads_target:
                state.config.set_downloads(downloads_target=target)
            added = [r["path"] for r in result if r["action"] == "neu"]
            if added:
                lib.scan()  # wertet nur die neuen Dateien aus
                for rel in added:
                    if not tags:
                        break
                    try:
                        meta = lib.get_meta(rel)
                        lib.update_meta(rel, {"tags": meta["tags"] + tags})
                    except (OSError, ValueError):
                        pass  # Datei ist verschoben, nur die Tags fehlen
            state.downloads.poke()
            self._json({"result": result, "target": target})

        def api_downloads_hide(self):
            folder = self._downloads_folder()
            if folder is None:
                return
            data = self._json_object()
            item = state.downloads.get(downloads.check_name(data.get("name")))
            digest = (item or {}).get("row") and item["row"].get("sha1")
            if not digest:
                raise ValueError("Die Datei wird noch geprüft – gleich noch einmal versuchen")
            state.config.set_hidden(digest, bool(data.get("hidden", True)), downloads.MAX_HIDDEN)
            self._json({"ok": True})

        def api_downloads_reveal(self):
            folder = self._downloads_folder()
            if folder is None:
                return
            name = self._json_object().get("name")
            path = folder / downloads.check_name(name) if name else folder
            if name and (path.is_symlink() or not path.is_file()):
                return self._error(HTTPStatus.NOT_FOUND, "Datei nicht mehr im Download-Ordner")
            err = open_with_system(path, reveal=bool(name))
            if err:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, err)
            self._json({"ok": True})

        def api_shutdown(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            self._json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()

        # ---------------------------------------------------------- M8: System (nur lokal)
        def _system_info(self):
            """Installationsangaben, oder Fehlerantwort und ``None``."""
            if not self._client_is_local():
                self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
                return None
            info = system.install_info()
            if "error" in info:
                self._error(HTTPStatus.CONFLICT, info["error"])
                return None
            return info

        def api_system(self):
            if not self._client_is_local():
                return self._error(HTTPStatus.FORBIDDEN, "Nur am lokalen Rechner möglich")
            info = system.install_info()
            ok = "error" not in info
            self._json({
                "installed": ok,
                "reason": info.get("error"),
                "source": info.get("source"),
                "commit": info.get("commit"),
                "installed_at": info.get("installed"),
                "update": state.updates.get(info) if ok else None,
                "last_update": system.last_update() if ok else None,
                "autostart": system.autostart_enabled() if ok and info.get("launcher") else None,
                "test": state.tests.status() if ok else None,
                "testversion": system.testversion(),
                "started": state.started,
                "log_file": str(system.state_dir() / "print-manager.log"),
            })

        def api_system_check(self):
            info = self._system_info()
            if info is not None:
                self._json(state.updates.check(info))

        def api_system_update(self):
            info = self._system_info()
            if info is None:
                return
            if state.tests.running():
                raise ValueError("Zuerst die Testversion beenden, dann aktualisieren.")
            try:
                system.start_update(info, os.getpid(), self.server.server_address[1])
            except OSError as exc:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "update.sh: %s" % exc)
            self._json({"ok": True, "started": state.started})
            # Erst antworten, dann beenden: update.sh wartet darauf und startet danach neu
            threading.Timer(0.3, self.server.shutdown).start()

        def api_system_prs(self):
            info = self._system_info()
            if info is not None:
                self._json(system.list_prs(info))

        def api_system_test(self):
            info = self._system_info()
            if info is None:
                return
            data = self._read_json()
            number = data.get("number") if isinstance(data, dict) else None
            try:
                state.tests.start(info, number)
            except OSError as exc:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "test.sh: %s" % exc)
            self._json(state.tests.status())

        def api_system_test_status(self):
            if self._system_info() is not None:
                self._json(state.tests.status())

        def api_system_test_stop(self):
            if self._system_info() is not None:
                self._json({"ok": state.tests.stop()})

        def api_system_autostart(self):
            info = self._system_info()
            if info is None:
                return
            data = self._read_json()
            if not isinstance(data, dict) or not isinstance(data.get("on"), bool):
                raise ValueError("on: true oder false erwartet")
            try:
                on = system.set_autostart(data["on"], info.get("launcher"))
            except OSError as exc:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
            self._json({"autostart": on})

    return Handler


def create_server(state: AppState, host: str, port: int) -> ThreadingHTTPServer:
    lan_mode = host not in ("127.0.0.1", "localhost", "::1")
    server = ThreadingHTTPServer((host, port), BaseHTTPRequestHandler)
    port = server.server_address[1]  # tatsächlicher Port (bei port=0)
    allowed = set()
    for name in ("127.0.0.1", "localhost", "[::1]"):
        allowed.add("%s:%d" % (name, port))
        if port == 80:
            allowed.add(name)
    server.RequestHandlerClass = make_handler(state, allowed, lan_mode)
    server.daemon_threads = True
    return server
