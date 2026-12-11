"""Klickt die Ansicht „Eigene Teile“ (M7) mit einem künstlichen print-designer-Klon im echten Browser durch.

    python3 tools/check_designer_ui.py [ORDNER FÜR SCREENSHOTS]

Prüft: Ordner eintragen, Teile mit Vorschaubild, Übernehmen (einzeln und alle), zweites Übernehmen erkennt
die Dateien, Aktualisieren von GitHub beim Öffnen und per Knopf (git pull aus einem lokalen Testremote) bringt eine geänderte Fassung, die neben
die alte kommt, „In Sammlung zeigen“, „Variante erstellen“ (Zwischenablage), Einstellungen; hell, dunkel und
schmal (420 px). Benötigt Playwright mit Chromium und git. Echte Dateien und Einstellungen werden nicht berührt.
"""

import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="pm-ui-"))
for var in ("CONFIG", "CACHE", "DATA"):
    os.environ["XDG_%s_HOME" % var] = str(TMP / var.lower())
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from print_manager.config import Config  # noqa: E402
from print_manager.server import AppState, create_server  # noqa: E402
from tests.test_designer import cube_stl, make_part  # noqa: E402
from tests.test_index import box_mesh, write_binary_stl  # noqa: E402


def check(name, ok):
    print("%s %s" % ("ok    " if ok else "FEHLER", name))
    if not ok:
        raise SystemExit(1)


def png(w, h, color):
    """Einfarbiges PNG mit dunklem Quadrat in der Mitte (Ersatz für renders/ansichten.png)."""
    rows = b""
    for y in range(h):
        row = b"\0"
        for x in range(w):
            inner = w // 3 < x < 2 * w // 3 and h // 3 < y < 2 * h // 3
            row += bytes((60, 70, 90) if inner else color)
        rows += row

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def git(*args, cwd=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    subprocess.run(["git"] + list(args), cwd=cwd, env=env, check=True, capture_output=True)


def main():
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    # print-designer: Arbeitskopie -> Remote -> Klon (den liest der Print Manager)
    work = TMP / "arbeit"
    (work / "teile").mkdir(parents=True)
    for name, title, size, example, color in (
            ("winkel-40", "Winkel 40 × 60", 10.0, True, (230, 236, 245)),
            ("pfostenhuelse-80x57", "Pfostenhülse 80 × 57 mit langem Titel für die schmale Ansicht", 20.0, False,
             (240, 240, 232)),
            ("kabelclip", "Kabelclip", 6.0, False, (236, 244, 236))):
        folder = make_part(work, name, title, size=size, example=example)
        (folder / "renders" / "ansichten.png").write_bytes(png(160, 170, color))
    git("init", "-q", "-b", "main", cwd=work)
    git("add", ".", cwd=work)
    git("commit", "-qm", "start", cwd=work)
    git("clone", "-q", "--bare", str(work), str(TMP / "remote.git"))
    klon = TMP / "print-designer"
    git("clone", "-q", str(TMP / "remote.git"), str(klon))

    root = TMP / "3D-Druck"
    write_binary_stl(root / "Deckel.stl", *box_mesh(60, 40, 3))
    state = AppState(Config())
    server = create_server(state, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.open_library(str(root))
    lib = state.library
    while lib.scanning or not lib.last_scan:
        time.sleep(0.05)
    url = "http://127.0.0.1:%d/" % server.server_address[1]

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-proxy-server"])
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.grant_permissions(["clipboard-read", "clipboard-write"], origin=url.rstrip("/"))
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def shot(name):
            if shots:
                page.wait_for_timeout(600)
                page.screenshot(path=str(shots / (name + ".png")))

        def tile(name):
            return page.locator('.designer-part[data-name="%s"]' % name)

        def toast_has(text):
            try:
                page.wait_for_function("t => !document.querySelector('#toast').classList.contains('hidden')"
                                       " && document.querySelector('#toast').textContent.includes(t)", arg=text, timeout=8000)
                return True
            except Exception:
                print("  Meldung:", page.locator("#toast").inner_text())
                return False

        def no_overflow():
            return page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")

        # Auswahl aus einem früheren Test (anderer Ordner, Tag, Material) darf nicht alles ausblenden
        page.goto(url)
        page.evaluate("""localStorage.setItem('print-manager.prefs', JSON.stringify(
            {folder: 'print-designer', tag: 'print-designer', material: 'PETG weg'}))""")
        page.reload()
        page.wait_for_selector(".card")
        check("veraltete Filter verworfen: Datei sichtbar", page.locator(".card").count() == 1)
        page.fill("#search", "gibtsnicht")
        page.wait_for_selector("#resetFilters")
        check("Hinweis, wenn Filter alles ausblenden", "liegt 1 Datei" in page.locator(".no-match").inner_text())
        shot("keine-treffer")
        page.click("#resetFilters")
        page.wait_for_selector(".card")
        check("Filter zurücksetzen zeigt wieder alles", page.input_value("#search") == "")
        check("Knopf „Eigene Teile“ sichtbar", page.locator("#designerBtn").is_visible())
        page.click("#designerBtn")
        page.wait_for_selector("#designerPath")
        check("ohne Ordner: Eingabe statt Teile", page.locator(".designer-part").count() == 0)
        shot("designer-einrichten")
        page.fill("#designerPath", str(klon / "teile"))
        page.click(".designer-setup button.primary")
        check("falscher Ordner wird abgelehnt", toast_has("teile/"))
        page.fill("#designerPath", str(klon))
        page.click(".designer-setup button.primary")
        page.wait_for_selector(".designer-part")
        page.wait_for_function("document.querySelector('.designer-status').textContent.includes('aktualisiert um')")
        check("nach dem Eintragen gleich aktualisiert, Stand angezeigt",
              "Stand:" in page.locator(".designer-status").inner_text())
        check("drei Teile, eigene zuerst",
              page.locator(".designer-part").evaluate_all("l => l.map(e => e.dataset.name)")
              == ["kabelclip", "pfostenhuelse-80x57", "winkel-40"])
        page.wait_for_function("[...document.querySelectorAll('.designer-img img')].every(i => i.complete && i.naturalWidth > 0)")
        check("kein „null“ in der Ansicht", "null" not in page.locator("#designer").inner_text())
        check("Vorschaubilder geladen", page.locator(".designer-img img").count() == 3)
        check("Zustand „Neu“", tile("kabelclip").locator(".state-new").count() == 1)
        check("Alle-Knopf zählt 3", "(3)" in page.locator("#designerImportAll").inner_text())
        shot("designer-hell")

        tile("kabelclip").locator("button", has_text="In Sammlung übernehmen").click()
        check("Meldung nach Übernehmen", toast_has("2 Dateien neu"))
        page.wait_for_selector('.designer-part[data-name="kabelclip"] .state-ok')
        check("Datei liegt in der Sammlung", (root / "print-designer" / "kabelclip" / "kabelclip.stl").is_file())
        meta = lib.get_meta("print-designer/kabelclip/kabelclip.stl")
        check("Tag und Notiz gesetzt", meta["tags"] == ["print-designer"] and "teile/kabelclip" in meta["notes"])

        page.click("#designerImportAll")
        check("Alle übernehmen", toast_has("2 Teile übernommen"))
        page.wait_for_function("document.querySelectorAll('.designer-part .state-ok').length === 3")
        check("Alle-Knopf verschwindet", page.locator("#designerImportAll").count() == 0)

        # Geänderte Fassung auf GitHub (hier: lokales Remote)
        (work / "teile" / "kabelclip" / "export" / "kabelclip.stl").write_bytes(cube_stl(6.0, b"v2"))
        git("commit", "-qam", "v2", cwd=work)
        git("push", "-q", str(TMP / "remote.git"), "main", cwd=work)
        # Neue Sitzung: Öffnen der Ansicht holt den neuen Stand von selbst
        page.reload()
        page.wait_for_selector(".card")
        page.click("#designerBtn")
        check("beim Öffnen automatisch aktualisiert", toast_has("Neuer Stand"))
        page.wait_for_function("document.querySelector('.designer-status').textContent.includes('„v2“')")
        check("Stand zeigt den neuen Commit", True)
        page.wait_for_selector('.designer-part[data-name="kabelclip"] .state-changed')
        shot("designer-nach-pull")
        tile("kabelclip").locator("button", has_text="Neue Fassung übernehmen").click()
        check("Fassung neben der alten", toast_has("1 geänderte Fassung, 1 schon vorhanden"))
        names = sorted(os.listdir(root / "print-designer" / "kabelclip"))
        check("alte Datei bleibt", "kabelclip.stl" in names and any(n.startswith("kabelclip (") for n in names))
        page.wait_for_selector('.designer-part[data-name="kabelclip"] .state-ok')
        check("Knopf heißt „Von GitHub aktualisieren“", "Von GitHub aktualisieren" in page.locator("#designerPull").inner_text())
        page.click("#designerPull")
        check("zweites Holen: nichts Neues", toast_has("schon auf dem neuesten Stand"))

        git("remote", "set-url", "origin", str(TMP / "fehlt.git"), cwd=klon)
        page.click("#designerPull")
        page.wait_for_selector(".designer-status.error")
        check("Fehler beim Aktualisieren steht sichtbar da", "fehlgeschlagen" in page.locator(".designer-status").inner_text())
        shot("designer-fehler")
        git("remote", "set-url", "origin", str(TMP / "remote.git"), cwd=klon)

        # Ordner ohne git (z. B. ZIP-Download): Knopf gesperrt, Grund und Befehl zum Klonen sichtbar
        zip_copy = TMP / "print-designer-main"
        shutil.copytree(str(klon), str(zip_copy), ignore=shutil.ignore_patterns(".git"))
        state.config.set_designer(str(zip_copy))
        page.click(".dupes-head button >> text=← Alle Dateien")
        page.click("#designerBtn")
        page.wait_for_selector(".designer-status code")
        check("ohne git: Grund und Befehl zum Klonen", "ZIP" in page.locator(".designer-status").inner_text()
              and "git clone" in page.locator(".designer-status code").inner_text())
        check("ohne git: Knopf gesperrt", page.locator("#designerPull").is_disabled())
        shot("designer-ohne-git")
        state.config.set_designer(str(klon))
        page.click(".dupes-head button >> text=← Alle Dateien")
        page.click("#designerBtn")
        page.wait_for_selector("#designerPull:not([disabled])")
        check("mit Klon: Knopf frei, Herkunft angezeigt", page.locator("#designerPull").is_enabled()
              and "von " in page.locator(".designer-status").inner_text())

        tile("winkel-40").locator("button", has_text="Variante erstellen").click()
        toast_has("kopiert")
        clip = page.evaluate("navigator.clipboard.readText()")
        check("Variante: /teil-Befehl in der Zwischenablage",
              clip.startswith("/teil Variante von `teile/winkel-40`") and "breite=10.0" in clip)

        tile("winkel-40").locator("button", has_text="In Sammlung zeigen").click()
        page.wait_for_selector("#detail:not(.hidden)")
        check("Detailansicht zeigt das Teil", "winkel-40" in page.locator("#dName").inner_text())
        page.keyboard.press("Escape")
        page.wait_for_selector("#detail", state="hidden")
        check("Ansicht bleibt offen", page.locator("#designer").is_visible())

        page.click("#themeBtn")
        page.click("#themeBtn")  # auto -> hell -> dunkel
        page.evaluate("document.querySelector('#main').scrollTop = 0; window.scrollTo(0, 0)")
        shot("designer-dunkel")
        page.set_viewport_size({"width": 420, "height": 900})
        page.wait_for_timeout(300)
        page.evaluate("document.querySelector('#main').scrollTop = 0; window.scrollTo(0, 0)")
        check("schmal: nichts breiter als der Bildschirm", no_overflow())
        shot("designer-schmal")

        page.set_viewport_size({"width": 1280, "height": 900})
        page.click("#themeBtn")
        page.keyboard.press("Escape")
        page.wait_for_selector(".card")
        check("Grid zeigt übernommene Teile", page.locator(".card", has_text="kabelclip").count() >= 2)
        page.click("#settingsBtn")
        check("Einstellungen zeigen den Ordner", page.input_value("#dsPath") == str(klon))
        shot("einstellungen")
        page.click("#settingsClose")
        check("keine Fehler im Browser", not errors)
        if errors:
            print(errors)
        browser.close()
    server.shutdown()
    lib.close()
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    main()
