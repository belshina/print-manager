"""Klickt die Ansicht „Downloads“ (M9) mit einem künstlichen Download-Ordner im echten Browser durch.

    python3 tools/check_downloads_ui.py [ORDNER FÜR SCREENSHOTS]

Prüft: Zahl am Knopf, Liste mit Vorschaubild aus der 3MF, Titel und Designer, Hinweis auf Dubletten
(identisch, gleiche Form, zweimal geladen), unfertiger Download wartet, „Alle neuen übernehmen“ mit Zielordner
und Tags, eine neue Datei erscheint von selbst, Ausblenden und wieder anzeigen, „Trotzdem übernehmen“,
Sprung über #downloads (Knopf in der Desktop-Meldung), Einstellungen; hell, dunkel und schmal (420 px).
Benötigt Playwright mit Chromium. Echte Dateien und Einstellungen werden nicht berührt.
"""

import os
import shutil
import struct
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
from tests.test_designer import cube_stl  # noqa: E402
from tests.test_index import NS, box_mesh, mesh_xml, write_3mf  # noqa: E402


def png(w, h, color):
    """Einfarbiges PNG mit dunklem Quadrat in der Mitte (Ersatz für das Vorschaubild einer 3MF)."""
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


def check(name, ok):
    print("%s %s" % ("ok    " if ok else "FEHLER", name))
    if not ok:
        raise SystemExit(1)


def old(path, age=120):
    t = time.time() - age
    os.utime(str(path), (t, t))


def makerworld_3mf(path, title, designer, size=(40, 20, 8)):
    v, f = box_mesh(*size)
    model = ('<?xml version="1.0"?><model unit="millimeter" %s><metadata name="Title">%s</metadata>'
             '<metadata name="Designer">%s</metadata><resources><object id="1" type="model">%s</object>'
             '</resources><build><item objectid="1"/></build></model>') % (NS, title, designer, mesh_xml(v, f))
    write_3mf(path, model, {"Metadata/plate_1.png": png(200, 150, (225, 235, 250))})


def main():
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    root = TMP / "3D-Druck"
    (root / "Werkstatt").mkdir(parents=True)
    (root / "Werkstatt" / "Würfel.stl").write_bytes(cube_stl())
    (root / "Werkstatt" / "Würfel 12.stl").write_bytes(cube_stl(12))
    dl = TMP / "Downloads"
    dl.mkdir()
    makerworld_3mf(dl / "Kabelhalter Schreibtisch.3mf", "Kabelhalter für den Schreibtisch, 3 Stück", "Werkbank-Maja")
    (dl / "Würfel.stl").write_bytes(cube_stl())                         # liegt schon in der Sammlung
    (dl / "Würfel 12 remix.stl").write_bytes(cube_stl(12, b"remix"))     # gleiche Form
    (dl / "Haken.stl").write_bytes(cube_stl(25))
    (dl / "Haken(1).stl").write_bytes(cube_stl(25))                      # zweimal geladen
    (dl / "Rechnung.pdf").write_bytes(b"%PDF")                           # keine Druckdatei
    (dl / "Großes Modell.3mf").write_bytes(b"")                          # Firefox lädt noch
    (dl / "Großes Modell.3mf.part").write_bytes(b"halb")
    for i, name in enumerate(sorted(os.listdir(dl))):
        old(dl / name, 600 - i * 10)
    old(dl / "Haken.stl", 900)

    config = Config()
    config.set_downloads(downloads=str(dl), downloads_notify=False)
    state = AppState(config)
    server = create_server(state, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.open_library(str(root))
    lib = state.library
    while lib.scanning or not lib.last_scan:
        time.sleep(0.05)
    state.downloads.start(interval=0.5)
    url = "http://127.0.0.1:%d/" % server.server_address[1]

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-proxy-server"])
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())

        def shot(name):
            if shots:
                page.wait_for_timeout(600)
                page.evaluate("document.querySelector('#main').scrollTop = 0; window.scrollTo(0, 0)")
                page.screenshot(path=str(shots / (name + ".png")))

        def tile(name):
            return page.locator('.downloads-file[data-name="%s"]' % name)

        def toast_has(text):
            try:
                page.wait_for_function("t => !document.querySelector('#toast').classList.contains('hidden')"
                                       " && document.querySelector('#toast').textContent.includes(t)", arg=text,
                                       timeout=8000)
                return True
            except Exception:
                print("  Meldung:", page.locator("#toast").inner_text())
                return False

        def no_overflow():
            return page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")

        page.goto(url)
        page.wait_for_selector(".card")
        page.wait_for_function("document.querySelector('#downloadsCount').textContent === '6'")
        check("Knopf zeigt 6 Downloads (ohne PDF)", page.locator("#downloadsBtn").is_visible())
        page.click("#downloadsBtn")
        page.wait_for_selector(".downloads-file")
        page.wait_for_function("document.querySelectorAll('.downloads-file').length === 6")
        page.wait_for_function("!document.querySelector('#downloads').textContent.includes('Wird geprüft')")
        names = page.locator(".downloads-file").evaluate_all("l => l.map(e => e.dataset.name)")
        check("neueste zuerst, PDF fehlt", "Rechnung.pdf" not in names and names[-1] == "Haken.stl")
        k = tile("Kabelhalter Schreibtisch.3mf")
        check("Titel und Designer aus der 3MF", "Kabelhalter für den Schreibtisch" in k.inner_text()
              and "von Werkbank-Maja" in k.inner_text())
        page.wait_for_function("[...document.querySelectorAll('.downloads-img img')].every(i => i.complete && i.naturalWidth > 0)")
        check("Vorschaubild aus der 3MF", k.locator("img").count() == 1)
        check("Maße stehen da", "40 × 20 × 8 mm" in k.inner_text())
        check("identisch erkannt", "Schon in der Sammlung: Werkstatt/Würfel.stl" in tile("Würfel.stl").inner_text())
        check("gleiche Form erkannt", "Gleiche Form wie: Werkstatt/Würfel 12.stl" in tile("Würfel 12 remix.stl").inner_text())
        check("zweimal geladen erkannt", "Zweimal heruntergeladen, wie Haken.stl" in tile("Haken(1).stl").inner_text())
        check("unfertiger Download wartet", "Lädt noch" in tile("Großes Modell.3mf").inner_text()
              and tile("Großes Modell.3mf").locator("[data-act=import]").count() == 0)
        check("Zielordner vorbelegt", page.input_value("#dlTarget") == "MakerWorld")
        check("Alle-Knopf zählt nur Dateien ohne Dublette", "(2)" in page.locator("#dlImportAll").inner_text())
        check("kein „null“ in der Ansicht", "null" not in page.locator("#downloads").inner_text())
        shot("downloads-hell")

        page.fill("#dlTarget", "MakerWorld/Halter")
        page.fill("#dlTags", "makerworld")
        page.wait_for_timeout(3500)  # Liste lädt neu, Eingaben bleiben
        check("Eingaben bleiben beim Neuladen", page.input_value("#dlTarget") == "MakerWorld/Halter"
              and page.input_value("#dlTags") == "makerworld")
        page.click("#dlImportAll")
        check("Meldung nach Übernehmen", toast_has("2 Dateien nach MakerWorld/Halter/ übernommen"))
        page.wait_for_function("document.querySelectorAll('.downloads-file').length === 4")
        moved = root / "MakerWorld" / "Halter"
        check("Dateien verschoben", (moved / "Kabelhalter Schreibtisch.3mf").is_file() and (moved / "Haken.stl").is_file()
              and not (dl / "Haken.stl").exists())
        check("Tags gesetzt", lib.get_meta("MakerWorld/Halter/Haken.stl")["tags"] == ["makerworld"])
        page.wait_for_function("!document.querySelector('.downloads-file[data-name=\"Haken(1).stl\"]')"
                               " .textContent.includes('Zweimal')")
        check("Haken(1) jetzt als identisch mit der Sammlung",
              "Schon in der Sammlung: MakerWorld/Halter/Haken.stl" in tile("Haken(1).stl").inner_text())

        # Download wird fertig, dann kommt eine ganz neue Datei dazu
        (dl / "Großes Modell.3mf.part").unlink()
        makerworld_3mf(dl / "Großes Modell.3mf", "Großes Modell", "Jemand", (120, 80, 60))
        old(dl / "Großes Modell.3mf", 30)
        page.wait_for_function("document.querySelector('.downloads-file[data-name=\"Großes Modell.3mf\"] [data-act=import]')",
                               timeout=15000)
        check("fertiger Download wird angeboten", True)
        (dl / "Ganz neu.stl").write_bytes(cube_stl(33))
        page.wait_for_selector('.downloads-file[data-name="Ganz neu.stl"] [data-act=import]', timeout=15000)
        check("neue Datei erscheint von selbst", True)

        tile("Würfel.stl").locator("[data-act=hide]").click()
        check("Ausblenden meldet", toast_has("ausgeblendet"))
        page.wait_for_selector(".downloads-hidden")
        check("ausgeblendet: eigener Bereich", tile("Würfel.stl").count() == 0
              and "Ausgeblendet (1)" in page.locator(".downloads-hidden summary").inner_text())
        check("Datei bleibt im Download-Ordner", (dl / "Würfel.stl").is_file())
        page.click(".downloads-hidden summary")
        page.click(".downloads-hidden button")
        page.wait_for_selector('.downloads-file[data-name="Würfel.stl"]')
        check("wieder anzeigen", page.locator(".downloads-hidden").count() == 0)

        tile("Würfel.stl").locator("[data-act=import]").click()  # „Trotzdem übernehmen“, Rückfrage wird bestätigt
        check("Trotzdem übernehmen", toast_has("1 Datei nach MakerWorld/Halter/ übernommen"))
        check("Kopie liegt in der Sammlung", (moved / "Würfel.stl").is_file()
              and (root / "Werkstatt" / "Würfel.stl").is_file())

        tile("Würfel 12 remix.stl").locator("button", has_text="In Sammlung zeigen").click()
        page.wait_for_selector("#detail:not(.hidden)")
        check("Detailansicht zeigt die ähnliche Datei", "Würfel 12" in page.locator("#dName").inner_text())
        page.keyboard.press("Escape")
        page.wait_for_selector("#detail", state="hidden")
        check("Ansicht bleibt offen", page.locator("#downloads").is_visible())

        page.click("#themeBtn")
        page.click("#themeBtn")  # auto -> hell -> dunkel
        shot("downloads-dunkel")
        page.set_viewport_size({"width": 420, "height": 900})
        page.wait_for_timeout(300)
        check("schmal: nichts breiter als der Bildschirm", no_overflow())
        shot("downloads-schmal")
        page.set_viewport_size({"width": 1280, "height": 900})
        page.click("#themeBtn")

        page.keyboard.press("Escape")
        page.wait_for_selector(".card")
        check("Esc schließt die Ansicht", not page.locator("#downloads").is_visible())
        page.goto(url + "#downloads")
        page.wait_for_selector(".downloads-file")
        check("#downloads öffnet die Ansicht (Knopf in der Meldung)", page.locator("#downloads").is_visible())
        page.keyboard.press("Escape")

        page.click("#settingsBtn")
        check("Einstellungen zeigen den Ordner", page.input_value("#dlPath") == str(dl)
              and page.locator("#dlWatch").is_checked() and not page.locator("#dlNotify").is_checked())
        shot("einstellungen")
        page.fill("#dlPath", str(root / "Werkstatt"))
        page.click("#settingsForm button[type=submit]")
        check("Ordner in der Sammlung wird abgelehnt", toast_has("in der Sammlung"))
        page.fill("#dlPath", str(dl))
        page.uncheck("#dlWatch")
        page.click("#settingsForm button[type=submit]")
        page.wait_for_selector("#settings", state="hidden")
        check("ausgeschaltet: Knopf weg", not page.locator("#downloadsBtn").is_visible())
        page.click("#settingsBtn")
        page.check("#dlWatch")
        page.click("#settingsForm button[type=submit]")
        page.wait_for_selector("#downloadsBtn", state="visible")
        check("eingeschaltet: Knopf wieder da", True)

        check("keine Fehler im Browser", not errors)
        if errors:
            print(errors)
        browser.close()
    state.downloads.stop()
    server.shutdown()
    lib.close()
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    main()
