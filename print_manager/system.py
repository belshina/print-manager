"""Einbindung ins System (M8): Aktualisieren, Pull Requests testen, Autostart, Meldungen.

Alles, wofür King bisher ein Terminal brauchte. Die eigentliche Arbeit machen weiter ``update.sh`` und
``test.sh`` aus dem Quellordner (``~/werkzeuge/print-manager``); dieses Modul startet sie nur und liest
ihre Ausgabe. Woher die Installation stammt, schreibt ``install.sh`` nach ``install.json`` neben das
installierte Programm. Fehlt die Datei (Start aus dem Quellordner, Testversion, alte Installation),
gibt es Aktualisieren und Testen nicht.

Gestartet wird nie über eine Shell, der Quellordner wird geprüft, git fragt nie nach Eingaben.
"""

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

from . import APP_NAME, APP_TITLE
from .config import _xdg, atomic_write_text, state_dir

APP_DIR = Path(__file__).resolve().parent.parent
GIT_TIMEOUT = 60
LIST_TIMEOUT = 180
CHECK_EVERY = 6 * 3600          # selbsttätig höchstens alle 6 Stunden nach Updates suchen
TEST_PORT = 8766                # wie in test.sh
MAX_CHANGES = 50
LOG_TAIL = 40

# Chromium-artige Browser für ein eigenes Fenster (--app): als Programm und als Flatpak
NATIVE_BROWSERS = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable",
                   "brave-browser", "microsoft-edge", "vivaldi")
FLATPAK_BROWSERS = ("org.chromium.Chromium", "com.google.Chrome", "com.brave.Browser",
                    "com.microsoft.Edge", "com.vivaldi.Vivaldi",
                    "io.github.ungoogled_software.ungoogled_chromium")


def _env():
    return dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")


def testversion():
    """Bezeichnung der Testversion (von test.sh gesetzt) oder ``None``."""
    label = (os.environ.get("PRINT_MANAGER_TESTVERSION") or "").strip()
    return label[:200] or None


# ------------------------------------------------------------------ Installation
def install_info(app_dir: Path = None):
    """Angaben aus ``install.json``, wenn diese Installation sich selbst aktualisieren kann.

    Rückgabe ``{"source", "commit", "launcher", "installed"}`` oder ``{"error": …}``.
    """
    if testversion():
        return {"error": "Das ist eine Testversion. Aktualisieren und Testen gehen nur in der installierten Version."}
    path = (app_dir or APP_DIR) / "install.json"
    try:
        if path.stat().st_size > 64 * 1024:
            raise ValueError
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError
    except FileNotFoundError:
        return {"error": "Aus dem Quellordner gestartet oder mit einer älteren Version installiert. "
                         "Einmal ./install.sh bzw. ./update.sh ausführen, dann geht es hier."}
    except (OSError, ValueError):
        return {"error": "install.json ist nicht lesbar. Einmal ./install.sh im Quellordner ausführen."}
    source = data.get("source")
    if not isinstance(source, str) or not os.path.isabs(source):
        return {"error": "In install.json fehlt der Quellordner. Einmal ./install.sh ausführen."}
    src = Path(source)
    for name in ("update.sh", "test.sh", "install.sh"):
        if not (src / name).is_file():
            return {"error": "Quellordner %s fehlt oder ist unvollständig (%s nicht gefunden)." % (src, name)}
    if not (src / ".git").exists():
        return {"error": "Der Quellordner %s stammt aus einem ZIP-Download. Einmalig mit git klonen, "
                         "siehe INSTALL.md." % src}
    if not shutil.which("git"):
        return {"error": "git ist nicht installiert."}
    commit = data.get("commit") if isinstance(data.get("commit"), str) else ""
    launcher = data.get("launcher") if isinstance(data.get("launcher"), str) else ""
    return {"source": str(src), "commit": commit if len(commit) == 40 else "",
            "launcher": launcher if os.path.isabs(launcher) else "",
            "installed": str(data.get("installed") or "")[:40]}


def _git(src, *args, timeout=GIT_TIMEOUT):
    res = subprocess.run(["git", "-C", str(src)] + list(args), stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(), timeout=timeout,
                         universal_newlines=True)
    return res.returncode, res.stdout.strip(), res.stderr.strip()


def _short_error(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return " ".join(lines[-3:])[:400] or "unbekannter Fehler"


def check_updates(info: dict) -> dict:
    """Holt ``main`` von GitHub und vergleicht mit dem installierten Stand."""
    result = {"checked": time.time(), "available": False, "changes": [], "error": None, "latest": None}
    src = info["source"]
    try:
        code, _, err = _git(src, "fetch", "-q", "origin", "main")
        if code != 0:
            result["error"] = "GitHub nicht erreichbar: " + _short_error(err)
            return result
        code, latest, err = _git(src, "rev-parse", "origin/main")
        if code != 0:
            result["error"] = _short_error(err)
            return result
        result["latest"] = latest
        installed = info.get("commit")
        if installed == latest:
            return result
        known = installed and _git(src, "cat-file", "-e", installed + "^{commit}")[0] == 0
        if not known:
            # Stand unbekannt (z. B. aus einem Branch installiert): anbieten, aber ohne Liste
            result["available"] = True
            result["unknown"] = True
            return result
        code, out, err = _git(src, "log", "--no-merges", "--format=%h%x09%s",
                              "-n", str(MAX_CHANGES + 1), installed + "..origin/main")
        if code != 0:
            result["error"] = _short_error(err)
            return result
        lines = [ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln]
        result["changes"] = [{"commit": c, "subject": s[:200]} for c, s in lines[:MAX_CHANGES]]
        result["more"] = len(lines) > MAX_CHANGES
        # Nur Merge-Commits neu (z. B. ein Merge ohne eigene Änderung): trotzdem anbieten
        ahead = _git(src, "rev-list", "--count", installed + "..origin/main")[1]
        result["available"] = ahead not in ("", "0")
    except (OSError, subprocess.SubprocessError) as exc:
        result["error"] = "git: %s" % exc
    return result


class Updates:
    """Ergebnis der letzten Suche nach Updates, mit Hintergrundsuche alle paar Stunden."""

    def __init__(self):
        self.lock = threading.Lock()
        self.status = None
        self.running = False

    def get(self, info: dict, auto: bool = True) -> dict:
        with self.lock:
            status, running = self.status, self.running
            due = auto and not running and (status is None or time.time() - status["checked"] > CHECK_EVERY)
            if due:
                self.running = True
        if due:
            threading.Thread(target=self._run, args=(info,), daemon=True).start()
        return dict(status or {}, checking=running or due)

    def check(self, info: dict) -> dict:
        with self.lock:
            self.running = True
        return dict(self._run(info), checking=False)

    def _run(self, info):
        status = check_updates(info)
        with self.lock:
            self.status, self.running = status, False
        return status


# ------------------------------------------------------------------ Protokolle
def _logs() -> Path:
    path = state_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path


def update_log() -> Path:
    return state_dir() / "aktualisierung.log"


def test_log() -> Path:
    return state_dir() / "test.log"


def tail(path: Path, lines: int = LOG_TAIL) -> list:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 32 * 1024))
            text = fh.read().decode("utf-8", "replace")
    except OSError:
        return []
    return [ln[:300] for ln in text.splitlines()[-lines:]]


def last_update() -> dict:
    """Ergebnis des letzten „Jetzt aktualisieren“ aus dem Protokoll von update.sh."""
    path = update_log()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    lines = tail(path, 200)
    result = None
    for ln in lines:
        if ln.startswith("Ergebnis: "):
            result = ln[len("Ergebnis: "):].strip()
    return {"time": mtime, "ok": result == "ok", "done": result is not None, "log": lines[-LOG_TAIL:],
            "file": str(path)}


# ------------------------------------------------------------------ Aktualisieren
def start_update(info: dict, pid: int, port: int, popen=subprocess.Popen):
    """Startet ``update.sh --neustart`` losgelöst; der Server beendet sich danach selbst."""
    src = Path(info["source"])
    _logs()
    with open(update_log(), "w", encoding="utf-8") as log:
        popen([str(src / "update.sh"), "--neustart", str(int(pid)), str(int(port))], cwd=str(src),
              stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=_env(),
              start_new_session=True)


# ------------------------------------------------------------------ Pull Requests testen
def list_prs(info: dict) -> dict:
    src = Path(info["source"])
    try:
        res = subprocess.run([str(src / "test.sh"), "--liste"], cwd=str(src), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(),
                             timeout=LIST_TIMEOUT, universal_newlines=True)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"prs": [], "error": "test.sh: %s" % exc}
    prs = []
    for line in res.stdout.splitlines():
        number, _, title = line.partition("\t")
        if number.isdigit():
            prs.append({"number": int(number), "title": title[:200]})
    error = None if res.returncode == 0 else _short_error(res.stderr or res.stdout)
    return {"prs": prs, "error": error}


def ping(port: int, timeout: float = 1.0):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/ping" % port, timeout=timeout) as res:
            data = json.load(res)
            return data if data.get("app") == APP_NAME else None
    except Exception:  # noqa: BLE001 – jede Störung heißt „läuft nicht“
        return None


class Tests:
    """Eine Testversion (test.sh) zur Zeit, gestartet aus der Oberfläche."""

    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.number = None

    def running(self) -> bool:
        with self.lock:
            return self.proc is not None and self.proc.poll() is None

    def status(self) -> dict:
        running = self.running()
        live = ping(TEST_PORT, 0.5)
        return {"running": running, "number": self.number, "url": "http://127.0.0.1:%d/" % TEST_PORT,
                "live": bool(live), "label": (live or {}).get("testversion"), "log": tail(test_log())}

    def start(self, info: dict, number: int, popen=subprocess.Popen) -> None:
        if not isinstance(number, int) or isinstance(number, bool) or not 0 < number < 10 ** 7:
            raise ValueError("Ungültige Nummer")
        if self.running() or ping(TEST_PORT, 0.5):
            raise ValueError("Es läuft schon eine Testversion. Bitte dort zuerst über ⏻ beenden.")
        src = Path(info["source"])
        env = dict(_env(), PRINT_MANAGER_AUS_OBERFLAECHE="1", PRINT_MANAGER_TEST_OPTS="--app")
        _logs()
        with open(test_log(), "w", encoding="utf-8") as log:
            proc = popen([str(src / "test.sh"), str(number)], cwd=str(src), stdin=subprocess.DEVNULL,
                         stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
        with self.lock:
            self.proc, self.number = proc, number

    def stop(self) -> bool:
        req = urllib.request.Request("http://127.0.0.1:%d/api/shutdown" % TEST_PORT, data=b"{}",
                                     headers={"Content-Type": "application/json", "X-Print-Manager": "1"})
        try:
            urllib.request.urlopen(req, timeout=3).close()
            return True
        except Exception:  # noqa: BLE001
            return False


# ------------------------------------------------------------------ Autostart
def autostart_path() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "autostart" / (APP_NAME + ".desktop")


def desktop_quote(arg: str) -> str:
    """Argument für ``Exec=`` nach der Desktop-Entry-Spezifikation."""
    if arg and not any(c in arg for c in ' \t\n"\'\\><~|&;$*?#()`%'):
        return arg
    escaped = "".join("\\" + c if c in '"`$\\' else c for c in arg)
    return '"%s"' % escaped.replace("%", "%%")


def autostart_entry(launcher: str) -> str:
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Name=%s" % APP_TITLE,
        "Comment=Startet den Print Manager beim Anmelden im Hintergrund",
        "Exec=%s --no-browser" % desktop_quote(launcher),
        "Icon=print-manager",
        "Terminal=false",
        "NoDisplay=true",
        "X-GNOME-Autostart-enabled=true",
        "X-KDE-autostart-phase=2",
        "",
    ])


def autostart_enabled() -> bool:
    return autostart_path().is_file()


def set_autostart(on: bool, launcher: str) -> bool:
    path = autostart_path()
    if on:
        if not launcher or not os.path.isabs(launcher):
            raise ValueError("Startbefehl unbekannt. Einmal ./install.sh ausführen.")
        atomic_write_text(path, autostart_entry(launcher))
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    return autostart_enabled()


# ------------------------------------------------------------------ Meldungen, Fenster
def notify(title: str, message: str) -> bool:
    """Meldung als Desktop-Benachrichtigung, wenn kein Terminal da ist."""
    candidates = []
    if shutil.which("notify-send"):
        candidates.append(["notify-send", "--app-name=" + APP_TITLE, "--icon=print-manager", title, message])
    if shutil.which("kdialog"):
        candidates.append(["kdialog", "--title", title, "--passivepopup", message, "15"])
    for cmd in candidates:
        try:
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            return True
        except OSError:
            continue
    return False


def _flatpak_dirs():
    data = os.environ.get("XDG_DATA_HOME")
    user = Path(data) if data and os.path.isabs(data) else Path.home() / ".local" / "share"
    system = os.environ.get("FLATPAK_SYSTEM_DIR")
    return [user / "flatpak", Path(system) if system and os.path.isabs(system) else Path("/var/lib/flatpak")]


def flatpak_installed(app_id: str, dirs=None) -> bool:
    for base in dirs if dirs is not None else _flatpak_dirs():
        try:
            if (base / "app" / app_id / "current").exists():
                return True
        except OSError:
            continue
    return False


def app_window_command(url: str, dirs=None):
    """Befehl für ein eigenes Fenster ohne Browserleiste, oder ``None`` (dann normaler Browser)."""
    flags = ["--app=" + url, "--class=" + APP_TITLE]
    for name in NATIVE_BROWSERS:
        exe = shutil.which(name)
        if exe:
            return [exe] + flags
    flatpak = shutil.which("flatpak")
    if flatpak:
        for app_id in FLATPAK_BROWSERS:
            if flatpak_installed(app_id, dirs):
                return [flatpak, "run", app_id] + flags
    return None


def open_log(path: Path, limit: int = 1024 * 1024):
    """Protokolldatei zum Anhängen; ab ``limit`` Bytes wird die alte zu ``.1``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.stat().st_size > limit:
            os.replace(path, path.with_name(path.name + ".1"))
    except OSError:
        pass
    return open(path, "a", encoding="utf-8", buffering=1)
