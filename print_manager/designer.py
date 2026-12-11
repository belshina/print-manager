"""Eigene Teile aus print-designer (M7): lesen, in die Sammlung übernehmen, per ``git pull`` aktualisieren.

print-designer ist ein privates Repo. Der Print Manager liest deshalb den lokalen Klon, dessen Ordner unter ⚙
eingetragen wird; ``git pull`` nutzt die Anmeldung, die git am Rechner schon hat. Ein Teil ist ein Ordner
``teile/<name>/`` mit ``spec.md``, ``modell.py``, ``bericht.md``, ``renders/ansichten.png`` und ``export/``.

Der Klon gilt wie jede fremde Datei als nicht vertrauenswürdig: Namen werden geprüft, Verknüpfungen
übersprungen, Text- und Dateigrößen begrenzt. Übernehmen kopiert nur, überschreibt nie und prüft vorher
über den Inhalts-Hash, ob die Datei schon in der Sammlung liegt.
"""

import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

PARTS_DIR = "teile"
TARGET_DIR = "print-designer"  # Unterordner der Sammlung für übernommene Teile
TAG = "print-designer"
EXPORT_TYPES = (".stl", ".3mf", ".step", ".stp")
MAX_PARTS = 1000
MAX_TEXT = 256 * 1024
MAX_RENDER = 10 * 1024 * 1024
MAX_EXPORT = 500 * 1024 * 1024
MAX_PARAMS = 60
GIT_TIMEOUT = 120
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
# Übliche Ablageorte des Klons, als Vorschlag in den Einstellungen
CANDIDATES = ("print-designer", "werkzeuge/print-designer", "projekte/print-designer", "git/print-designer",
              "src/print-designer", "claude/print-designer", "claude/3d-druck/print-designer")


class DesignerError(ValueError):
    pass


def check_repo(path) -> Path:
    """Ordner des Klons prüfen; gibt den aufgelösten Pfad zurück."""
    if not path or "\x00" in str(path):
        raise DesignerError("Kein Ordner angegeben")
    root = Path(str(path)).expanduser()
    if not root.is_absolute():
        raise DesignerError("Bitte einen vollständigen Pfad angeben, z. B. ~/print-designer")
    root = root.resolve()
    if not root.is_dir():
        raise DesignerError("Ordner nicht gefunden: %s" % root)
    if not (root / PARTS_DIR).is_dir():
        raise DesignerError("In %s fehlt der Ordner „%s/“ – ist das der print-designer-Klon?" % (root, PARTS_DIR))
    return root


def suggest(home: Path = None) -> list:
    home = home or Path.home()
    out = []
    for rel in CANDIDATES:
        try:
            out.append(str(check_repo(home / rel)))
        except (DesignerError, OSError):
            continue
    return out


def _read_text(path: Path) -> str:
    try:
        if path.is_symlink() or not path.is_file():
            return ""
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(MAX_TEXT)
    except OSError:
        return ""


def _section(text: str, title: str) -> str:
    m = re.search(r"^## %s[^\n]*\n(.*?)(?=^## |\Z)" % re.escape(title), text, re.M | re.S)
    return m.group(1).strip() if m else ""


def _params(bericht: str) -> list:
    out = []
    for line in _section(bericht, "Parameter").splitlines():
        m = re.match(r"^\|\s*`([^`|]{1,60})`\s*\|\s*([^|]{0,200}?)\s*\|\s*$", line)
        if m:
            out.append({"name": m.group(1), "value": m.group(2)})
        if len(out) >= MAX_PARAMS:
            break
    return out


def _history(spec: str) -> list:
    rows = []
    for line in _section(spec, "Druckhistorie").splitlines():
        if line.startswith("|") and not line.startswith("| Datum") and not line.startswith("|---"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if any(cells):
                rows.append(cells[:4])
    return rows[-20:]


def _match(pattern: str, text: str, default: str = "") -> str:
    m = re.search(pattern, text, re.M)
    return m.group(1).strip()[:200] if m else default


def _inside(root: Path, path: Path) -> bool:
    try:
        return root in path.resolve().parents
    except OSError:
        return False


def part_dir(repo: Path, name: str) -> Path:
    """Ordner eines Teils; der Name kommt aus einer Anfrage und wird deshalb streng geprüft."""
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise DesignerError("Ungültiger Teilename")
    base = repo / PARTS_DIR
    folder = base / name
    if folder.is_symlink() or not folder.is_dir() or not _inside(base.resolve(), folder):
        raise DesignerError("Teil nicht gefunden: %s" % name)
    return folder


def exports(folder: Path) -> list:
    out = []
    export = folder / "export"
    if export.is_symlink() or not export.is_dir():
        return out
    try:
        names = sorted(os.listdir(export))
    except OSError:
        return out
    for name in names:
        path = export / name
        if (name.startswith(".") or not NAME_RE.match(name) or os.path.splitext(name)[1].lower() not in EXPORT_TYPES
                or path.is_symlink() or not path.is_file()):
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        out.append({"name": name, "size": size, "path": path})
    return out


def render_path(repo: Path, name: str) -> Path:
    path = part_dir(repo, name) / "renders" / "ansichten.png"
    if path.is_symlink() or not path.is_file():
        raise DesignerError("Kein Vorschaubild")
    if path.stat().st_size > MAX_RENDER:
        raise DesignerError("Vorschaubild ist zu groß")
    return path


def read_render(repo: Path, name: str) -> bytes:
    data = render_path(repo, name).read_bytes()
    if not data.startswith(PNG_MAGIC):
        raise DesignerError("Vorschaubild ist kein PNG")
    return data


def part_info(folder: Path) -> dict:
    spec = _read_text(folder / "spec.md")
    bericht = _read_text(folder / "bericht.md")
    modell = _read_text(folder / "modell.py")
    title = _match(r"^# (.+)$", spec, folder.name)
    if bericht:
        status = "ok" if "**OK**" in bericht else "fehler"
    else:
        status = "ungebaut"
    purpose = re.sub(r"\s+", " ", _section(spec, "Zweck"))[:400]
    render = folder / "renders" / "ansichten.png"
    return {
        "name": folder.name,
        "title": title,
        "purpose": purpose,
        "example": "Beispielteil" in spec,
        "template": _match(r"bibliothek import (\w+)", modell, "frei"),
        "material": _match(r"^- Material: (.+)$", bericht) or _match(r'^MATERIAL\s*=\s*"([^"]+)"', modell, ""),
        "dims": _match(r"Maße X × Y × Z: ([^\n]+)", bericht),
        "weight": _match(r"Gewicht[^:\n]*: ([^\n]+)", bericht),
        "status": status,
        "params": _params(bericht),
        "history": _history(spec),
        "has_render": render.is_file() and not render.is_symlink(),
        "files": [{"name": e["name"], "size": e["size"]} for e in exports(folder)],
    }


def list_parts(repo: Path) -> list:
    base = repo / PARTS_DIR
    try:
        names = sorted(os.listdir(base))
    except OSError as exc:
        raise DesignerError("Ordner „%s/“ nicht lesbar: %s" % (PARTS_DIR, exc))
    parts = []
    for name in names:
        if len(parts) >= MAX_PARTS:
            break
        folder = base / name
        if name.startswith(".") or not NAME_RE.match(name) or folder.is_symlink() or not folder.is_dir():
            continue
        try:
            parts.append(part_info(folder))
        except (OSError, ValueError):  # ein defektes Teil hält die Liste nicht auf
            continue
    # Eigene Teile zuerst, Beispiele danach
    parts.sort(key=lambda p: (p["example"], p["name"]))
    return parts


# ------------------------------------------------------------------ Hash-Zwischenspeicher
_hash_cache = {}
_hash_lock = threading.Lock()


def cached_hash(path: Path, hasher) -> str:
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    with _hash_lock:
        if key in _hash_cache:
            return _hash_cache[key]
    digest = hasher(path)
    with _hash_lock:
        if len(_hash_cache) > 5000:
            _hash_cache.clear()
        _hash_cache[key] = digest
    return digest


def with_status(parts: list, repo: Path, by_hash: dict, hasher) -> list:
    """Je Exportdatei vermerken, ob sie (inhaltsgleich) schon in der Sammlung liegt."""
    for part in parts:
        folder = repo / PARTS_DIR / part["name"]
        for f in part["files"]:
            try:
                digest = cached_hash(folder / "export" / f["name"], hasher)
            except OSError:
                f["in_library"] = None
                continue
            f["in_library"] = by_hash.get(digest)
        known = [f for f in part["files"] if f.get("in_library")]
        if not part["files"]:
            part["state"] = "keine Dateien"
        elif len(known) == len(part["files"]):
            part["state"] = "übernommen"
        elif known:
            part["state"] = "teilweise"
        else:
            part["state"] = "neu"
    return parts


def _copy_new(src: Path, dst: Path) -> None:
    """Kopieren, ohne je eine vorhandene Datei zu überschreiben (erst Temp-Datei, dann link)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(".%s.%d.tmp" % (dst.name, os.getpid()))
    try:
        with open(src, "rb") as fin, open(tmp, "wb") as fout:
            shutil.copyfileobj(fin, fout, 1 << 20)
            fout.flush()
            os.fsync(fout.fileno())
        shutil.copystat(str(src), str(tmp))
        os.link(str(tmp), str(dst))  # schlägt fehl, wenn dst inzwischen existiert
    finally:
        try:
            os.unlink(str(tmp))
        except OSError:
            pass


def version_name(target: Path, today: str = None) -> Path:
    """Freier Name für eine geänderte Version: ``teil (2026-12-11).stl``, notfalls mit Zähler."""
    today = today or time.strftime("%Y-%m-%d")
    candidate = target.with_name("%s (%s)%s" % (target.stem, today, target.suffix))
    n = 2
    while os.path.lexists(str(candidate)):
        candidate = target.with_name("%s (%s, %d)%s" % (target.stem, today, n, target.suffix))
        n += 1
    return candidate


def import_part(repo: Path, name: str, library_root: Path, by_hash: dict, hasher) -> list:
    """Exporte eines Teils nach ``<Sammlung>/print-designer/<name>/`` kopieren.

    Gibt je Datei zurück, was passiert ist: ``neu`` (kopiert), ``version`` (geänderte Fassung neben der
    alten abgelegt), ``vorhanden`` (inhaltsgleiche Datei liegt schon in der Sammlung, nichts kopiert).
    """
    folder = part_dir(repo, name)
    files = exports(folder)
    if not files:
        raise DesignerError("Das Teil hat keine Exportdateien – erst in print-designer bauen (pd bauen).")
    target_dir = library_root / TARGET_DIR / folder.name
    if not _inside(library_root, target_dir):
        raise DesignerError("Zielordner liegt außerhalb der Sammlung")
    result = []
    for f in files:
        if f["size"] > MAX_EXPORT:
            result.append({"file": f["name"], "action": "zu groß"})
            continue
        digest = cached_hash(f["path"], hasher)
        known = by_hash.get(digest)
        if known:
            result.append({"file": f["name"], "action": "vorhanden", "path": known})
            continue
        target = target_dir / f["name"]
        action = "neu"
        if os.path.lexists(str(target)):
            # Noch nicht im Index (z. B. Scan läuft)? Dann direkt vergleichen
            try:
                same = not target.is_symlink() and target.is_file() and hasher(target) == digest
            except OSError:
                same = False
            if same:
                rel = target.relative_to(library_root).as_posix()
                by_hash[digest] = rel
                result.append({"file": f["name"], "action": "vorhanden", "path": rel})
                continue
            target, action = version_name(target), "version"
        try:
            _copy_new(f["path"], target)
        except FileExistsError:
            target, action = version_name(target_dir / f["name"]), "version"
            _copy_new(f["path"], target)
        rel = target.relative_to(library_root).as_posix()
        by_hash[digest] = rel
        result.append({"file": f["name"], "action": action, "path": rel})
    return result


CLONE_URL = "https://github.com/belshina/print-designer.git"


def _git(repo: Path, *args, timeout=10):
    git = shutil.which("git")
    if not git:
        return None
    try:
        proc = subprocess.run([git, "-C", str(repo)] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=timeout,
                              env=dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.decode("utf-8", "replace").strip() if proc.returncode == 0 else None


def git_state(repo: Path) -> dict:
    """Ist der Ordner ein git-Klon (auch als Unterordner oder Worktree) und woher kommt er?"""
    if not shutil.which("git"):
        return {"git": False, "reason": "git ist nicht installiert."}
    top = _git(repo, "rev-parse", "--show-toplevel")
    if not top:
        return {"git": False, "reason": "Der Ordner ist kein git-Klon (z. B. als ZIP heruntergeladen).",
                "clone": "git clone %s ~/print-designer" % CLONE_URL}
    remote = _git(repo, "remote", "get-url", "origin")
    if not remote:
        return {"git": False, "reason": "Der Klon hat keine Gegenstelle „origin“, von der er holen könnte."}
    # Zugangsdaten in der Adresse nie anzeigen
    remote = re.sub(r"//[^/@]*@", "//", remote)[:300]
    return {"git": True, "remote": remote, "toplevel": top[:500]}


def git_pull(repo: Path) -> dict:
    """``git pull --ff-only`` im Klon. Nie interaktiv: fehlt die Anmeldung, bricht git mit Meldung ab."""
    git = shutil.which("git")
    if not git:
        raise DesignerError("git ist nicht installiert")
    state = git_state(repo)
    if not state["git"]:
        raise DesignerError(state["reason"])
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    try:
        proc = subprocess.run([git, "-C", str(repo), "pull", "--ff-only"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise DesignerError("git pull hat nach %d s nicht geantwortet" % GIT_TIMEOUT)
    output = proc.stdout.decode("utf-8", "replace")[-4000:].strip()
    if proc.returncode != 0:
        raise DesignerError("git pull fehlgeschlagen: %s" % (output or "Exit %d" % proc.returncode))
    return {"output": output, "unchanged": "Already up to date" in output or "Already up-to-date" in output}


def repo_head(repo: Path):
    """Letzter Commit des Klons (Datum ISO, Betreff) oder None, wenn das nicht geht."""
    out = _git(repo, "log", "-1", "--format=%cI%x00%s")
    if not out or "\x00" not in out:
        return None
    date, subject = out.split("\x00", 1)
    return {"date": date[:40], "subject": subject[:200]}


def variant_prompt(part: dict) -> str:
    """Text für Claude Code im print-designer-Repo: neue Variante dieses Teils."""
    params = ", ".join("%s=%s" % (p["name"], p["value"]) for p in part["params"])
    lines = ["/teil Variante von `teile/%s` (%s)" % (part["name"], part["title"])]
    if part["template"] and part["template"] != "frei":
        lines[0] += ", Vorlage `%s`" % part["template"]
    if params:
        lines.append("Bisher: " + params)
    lines.append("Ändern: ")
    return "\n".join(lines)
