"""Startpunkt: ``python3 -m print_manager`` bzw. ``print-manager``."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
import webbrowser

from . import APP_NAME, APP_TITLE, __version__
from .config import Config


def already_running(port: int) -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/ping" % port, timeout=1.5) as res:
            return json.load(res).get("app") == APP_NAME
    except Exception:  # noqa: BLE001 – jede Störung heißt „nicht unsere Instanz“
        return False


def open_ui(url: str, app_window: bool) -> None:
    if app_window:
        for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable",
                     "brave-browser", "microsoft-edge", "vivaldi"):
            exe = shutil.which(name)
            if exe:
                try:
                    subprocess.Popen([exe, "--app=" + url, "--class=" + APP_TITLE],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
                    return
                except OSError:
                    pass
    webbrowser.open(url)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="%s – Vorschau, Notizen und Bewertungen für 3D-Druckdateien" % APP_TITLE)
    parser.add_argument("library", nargs="?", help="Zentraler Speicherort (Ordner) der 3D-Druckdateien")
    parser.add_argument("-p", "--port", type=int, default=int(os.environ.get("PRINT_MANAGER_PORT", 8765)))
    parser.add_argument("--host", default="127.0.0.1",
                        help="Adresse (Standard 127.0.0.1; 0.0.0.0 macht die Oberfläche im LAN sichtbar)")
    parser.add_argument("--no-browser", action="store_true", help="Browser nicht automatisch öffnen")
    parser.add_argument("--app", action="store_true",
                        help="In eigenem Fenster öffnen (Chromium/Chrome --app), falls installiert")
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    args = parser.parse_args(argv)

    config = Config()
    if args.library:
        path = os.path.abspath(os.path.expanduser(args.library))
        if not os.path.isdir(path):
            parser.error("Ordner existiert nicht: %s" % path)
        config.set_library(path)

    url_host = "127.0.0.1" if args.host in ("0.0.0.0", "::", "") else args.host
    url = "http://%s:%d/" % (url_host, args.port)

    if already_running(args.port):
        if args.library:
            # Laufende Instanz auf den neuen Ordner umstellen
            req = urllib.request.Request(
                "http://127.0.0.1:%d/api/library" % args.port,
                data=json.dumps({"path": config.library}).encode(),
                headers={"Content-Type": "application/json", "X-Print-Manager": "1"})
            try:
                urllib.request.urlopen(req, timeout=3).close()
            except Exception:  # noqa: BLE001
                pass
        print("%s läuft bereits: %s" % (APP_TITLE, url))
        if not args.no_browser:
            open_ui(url, args.app)
        return 0

    from .server import AppState, create_server

    state = AppState(config)
    try:
        server = create_server(state, args.host, args.port)
    except OSError as exc:
        print("Port %d kann nicht geöffnet werden: %s\nAnderen Port mit --port wählen." % (args.port, exc),
              file=sys.stderr)
        return 1

    print("%s %s läuft auf %s" % (APP_TITLE, __version__, url))
    if state.library:
        print("Bibliothek: %s" % state.library.root)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("Achtung: Die Oberfläche ist im Netzwerk erreichbar (ohne Passwort).")
    print("Beenden mit Strg+C.")
    if not args.no_browser:
        threading.Timer(0.4, open_ui, args=(url, args.app)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBeendet.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
