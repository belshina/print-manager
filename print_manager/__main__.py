"""Startpunkt: ``python3 -m print_manager`` bzw. ``print-manager``."""

import argparse
import json
import os
import subprocess
import sys
import threading
import urllib.request
import webbrowser

from . import APP_NAME, APP_TITLE, __version__, system
from .config import Config, state_dir


def already_running(port: int) -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/ping" % port, timeout=1.5) as res:
            return json.load(res).get("app") == APP_NAME
    except Exception:  # noqa: BLE001 – jede Störung heißt „nicht unsere Instanz“
        return False


def open_ui(url: str, app_window: bool) -> None:
    if app_window:
        # Chromium & Co. als Programm oder Flatpak (Fedora Kinoite); sonst normaler Browser-Tab
        cmd = system.app_window_command(url)
        if cmd:
            try:
                subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                return
            except OSError:
                pass
    webbrowser.open(url)


def quit_running(port: int) -> int:
    """``--quit``: laufenden Print Manager beenden (Menüeintrag „Print Manager beenden“)."""
    if not already_running(port):
        print("%s läuft nicht." % APP_TITLE)
        return 0
    req = urllib.request.Request("http://127.0.0.1:%d/api/shutdown" % port, data=b"{}",
                                 headers={"Content-Type": "application/json", "X-Print-Manager": "1"})
    try:
        urllib.request.urlopen(req, timeout=5).close()
    except Exception as exc:  # noqa: BLE001
        print("Beenden nicht möglich: %s" % exc, file=sys.stderr)
        return 1
    print("%s wurde beendet." % APP_TITLE)
    return 0


def autostart(value: str) -> int:
    """``--autostart ein|aus`` (install.sh schreibt damit den Eintrag neu)."""
    info = system.install_info()
    try:
        on = system.set_autostart(value == "ein", info.get("launcher", ""))
    except (OSError, ValueError) as exc:
        print("Autostart: %s" % exc, file=sys.stderr)
        return 1
    print("Beim Anmelden starten: %s" % ("ein" if on else "aus"))
    return 0


def log_to_file() -> None:
    """Ohne Terminal (Start aus dem Menü, Autostart) gehen Meldungen in eine Datei statt verloren."""
    try:
        if sys.stderr is not None and sys.stderr.isatty():
            return
        fh = system.open_log(state_dir() / "print-manager.log")
    except (OSError, ValueError):
        return
    sys.stdout = sys.stderr = fh
    import time
    print("---- %s" % time.strftime("%Y-%m-%d %H:%M:%S"))


def fail_visibly(message: str) -> None:
    print(message, file=sys.stderr)
    if not (sys.__stderr__ and sys.__stderr__.isatty()):
        system.notify(APP_TITLE, message)


def main(argv=None, log_file=False) -> int:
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
    parser.add_argument("--quit", action="store_true", help="Laufenden Print Manager beenden")
    parser.add_argument("--autostart", choices=("ein", "aus"), help="Beim Anmelden im Hintergrund starten")
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    args = parser.parse_args(argv)
    if args.quit:
        return quit_running(args.port)
    if args.autostart:
        return autostart(args.autostart)
    if log_file:
        log_to_file()

    config = Config()
    if args.library:
        path = os.path.abspath(os.path.expanduser(args.library))
        if not os.path.isdir(path):
            fail_visibly("Ordner existiert nicht: %s" % path)
            return 2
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
        fail_visibly("Port %d kann nicht geöffnet werden: %s\nAnderen Port mit --port wählen." % (args.port, exc))
        return 1

    # M9: Download-Ordner beobachten; Knopf in der Meldung öffnet die Ansicht „Downloads“
    state.start_downloads(lambda: open_ui(url + "#downloads", args.app))
    print("%s %s läuft auf %s" % (APP_TITLE, __version__, url))
    if system.testversion():
        print("Testversion: %s" % system.testversion())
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
