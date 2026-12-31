"""Konfiguration und Pfade (XDG-konform)."""

import json
import os
import threading
from pathlib import Path

from . import APP_NAME


def _xdg(var: str, default: str) -> Path:
    value = os.environ.get(var)
    if value and os.path.isabs(value):
        return Path(value)
    return Path.home() / default


def config_dir() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / APP_NAME


def data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share") / APP_NAME


def state_dir() -> Path:
    """Protokolle (Programm, Aktualisierung, Testversion)."""
    return _xdg("XDG_STATE_HOME", ".local/state") / APP_NAME


def cache_dir() -> Path:
    return _xdg("XDG_CACHE_HOME", ".cache") / APP_NAME


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".%s.%d.tmp" % (path.name, os.getpid()))
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


class Config:
    """Kleine JSON-Konfiguration: aktuelle Bibliothek und zuletzt genutzte Ordner."""

    DEFAULTS = {
        "library": None,
        "recent": [],
        "auto_thumbnail_max_mb": 80,
        # Bauraum für die Markierung „zu groß“ (Standard: Bambu Lab P1S)
        "printer": {"name": "P1S", "x": 256, "y": 256, "z": 256},
        # Lokaler Klon von print-designer (M7), None = nicht eingerichtet
        "designer": None,
        # Downloads übernehmen (M9): Ordner (None = automatisch erkennen), beobachten, Desktop-Meldung,
        # zuletzt gewählter Zielordner in der Sammlung, ausgeblendete Dateien (Inhalts-Hash)
        "downloads": None,
        "downloads_watch": True,
        "downloads_notify": True,
        "downloads_target": "MakerWorld",
        "downloads_hidden": [],
    }

    def __init__(self, path: Path = None):
        self.path = path or (config_dir() / "config.json")
        self._lock = threading.Lock()
        self.data = dict(self.DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                self.data.update(loaded)
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        with self._lock:
            atomic_write_text(self.path, json.dumps(self.data, indent=2, ensure_ascii=False))

    @property
    def library(self):
        return self.data.get("library")

    def set_library(self, path: str) -> None:
        self.data["library"] = path
        recent = [p for p in self.data.get("recent", []) if p != path]
        recent.insert(0, path)
        self.data["recent"] = recent[:10]
        self.save()

    @property
    def printer(self) -> dict:
        p = self.data.get("printer")
        default = self.DEFAULTS["printer"]
        if not isinstance(p, dict):
            return dict(default)
        out = dict(default)
        out.update({k: p[k] for k in ("name", "x", "y", "z") if k in p})
        return out

    def set_printer(self, printer: dict) -> None:
        if not isinstance(printer, dict):
            raise ValueError("Drucker: Objekt erwartet")
        out = self.printer
        name = str(printer.get("name", out["name"])).strip()[:40]
        out["name"] = name or "Drucker"
        for axis in ("x", "y", "z"):
            if axis in printer:
                try:
                    value = float(printer[axis])
                except (TypeError, ValueError):
                    raise ValueError("Ungültiges Maß für %s" % axis.upper())
                if not 1 <= value <= 10000:
                    raise ValueError("Maß %s muss zwischen 1 und 10000 mm liegen" % axis.upper())
                out[axis] = round(value, 2)
        self.data["printer"] = out
        self.save()

    @property
    def designer(self):
        value = self.data.get("designer")
        return value if isinstance(value, str) and value else None

    def set_designer(self, path) -> None:
        """Ordner des print-designer-Klons setzen (bereits geprüft) oder mit None/"" entfernen."""
        self.data["designer"] = str(path) if path else None
        self.save()

    # ------------------------------------------------------------ Downloads (M9)
    @property
    def downloads(self):
        value = self.data.get("downloads")
        return value if isinstance(value, str) and value else None

    def flag(self, key: str) -> bool:
        value = self.data.get(key)
        return self.DEFAULTS[key] if not isinstance(value, bool) else value

    @property
    def downloads_target(self) -> str:
        value = self.data.get("downloads_target")
        return value if isinstance(value, str) else self.DEFAULTS["downloads_target"]

    @property
    def downloads_hidden(self) -> set:
        value = self.data.get("downloads_hidden")
        return {h for h in value if isinstance(h, str)} if isinstance(value, list) else set()

    def set_downloads(self, **changes) -> None:
        """Nur bereits geprüfte Werte: downloads (Pfad oder None), downloads_watch, downloads_notify,
        downloads_target (Text)."""
        for key, value in changes.items():
            if key not in ("downloads", "downloads_watch", "downloads_notify", "downloads_target"):
                raise KeyError(key)
            self.data[key] = value
        self.save()

    def set_hidden(self, digest: str, hidden: bool, limit: int = 2000) -> None:
        current = [h for h in (self.data.get("downloads_hidden") or []) if isinstance(h, str) and h != digest]
        if hidden:
            current.append(digest)
        self.data["downloads_hidden"] = current[-limit:]
        self.save()
