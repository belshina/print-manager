"""Bambu Studio finden und eine Datei darin öffnen.

Gesucht wird ein normal installiertes Programm (``bambu-studio`` o. ä. im PATH) und das Flatpak
``com.bambulab.BambuStudio`` (Benutzer- oder Systeminstallation). Gestartet wird ohne Shell, der
Pfad ist immer ein eigenes Argument.
"""

import os
import shutil
import subprocess
from pathlib import Path

NAME = "Bambu Studio"
FLATPAK_ID = "com.bambulab.BambuStudio"
NATIVE_NAMES = ("bambu-studio", "BambuStudio", "bambustudio")
# Dateitypen, die Bambu Studio laden kann
TYPES = (".3mf", ".stl", ".obj", ".amf", ".step", ".stp")


def _flatpak_dirs():
    data = os.environ.get("XDG_DATA_HOME")
    user = Path(data) if data and os.path.isabs(data) else Path.home() / ".local" / "share"
    dirs = [user / "flatpak"]
    system = os.environ.get("FLATPAK_SYSTEM_DIR")
    dirs.append(Path(system) if system and os.path.isabs(system) else Path("/var/lib/flatpak"))
    return dirs


def flatpak_installed(dirs=None) -> bool:
    for base in dirs if dirs is not None else _flatpak_dirs():
        try:
            if (base / "app" / FLATPAK_ID / "current").exists():
                return True
        except OSError:
            continue
    return False


def find(dirs=None):
    """Startbefehl (ohne Datei) und Art der Installation, oder ``None``."""
    for name in NATIVE_NAMES:
        found = shutil.which(name)
        if found:
            return {"cmd": [found], "via": "programm"}
    flatpak = shutil.which("flatpak")
    if flatpak and flatpak_installed(dirs):
        # --file-forwarding reicht Dateien außerhalb der Flatpak-Freigaben über das Dokumentenportal durch
        return {"cmd": [flatpak, "run", "--file-forwarding", FLATPAK_ID], "via": "flatpak"}
    return None


def info():
    """Was die Oberfläche wissen muss: Name, Installationsart, Dateitypen."""
    found = find()
    if not found:
        return None
    return {"name": NAME, "via": found["via"], "types": [t[1:] for t in TYPES]}


def command(path: Path, found: dict) -> list:
    path = str(Path(path).resolve())
    if found["via"] == "flatpak":
        return found["cmd"] + ["@@", path, "@@"]
    return found["cmd"] + [path]


def open_file(path: Path):
    """Datei in Bambu Studio öffnen. Gibt eine Fehlermeldung zurück oder ``None``."""
    if Path(path).suffix.lower() not in TYPES:
        return "Diesen Dateityp kann %s nicht öffnen." % NAME
    found = find()
    if not found:
        return "%s wurde nicht gefunden (weder als Programm noch als Flatpak %s)." % (NAME, FLATPAK_ID)
    try:
        subprocess.Popen(command(path, found), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        return str(exc)
    return None
