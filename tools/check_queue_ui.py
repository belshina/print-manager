"""Klickt die Warteschlange „Als Nächstes drucken“ (M6) mit einer künstlichen Sammlung im echten Browser durch.

    python3 tools/check_queue_ui.py [ORDNER FÜR SCREENSHOTS]

Prüft: Vormerken in der Detailansicht (Material vom letzten Druck), Angaben ändern, Ansicht nach Material
gruppiert, „✓ Gedruckt“ zählt herunter und nimmt das Modell heraus, „Entfernen“ mit Rückgängig, Filter und
Kachel-Hinweis; hell, dunkel und schmal (420 px). Benötigt Playwright mit Chromium.
Echte Dateien und Einstellungen werden nicht berührt.
"""

import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="pm-ui-"))
for var in ("CONFIG", "CACHE", "DATA"):
    os.environ["XDG_%s_HOME" % var] = str(TMP / var.lower())
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from print_manager.config import Config  # noqa: E402
from print_manager.server import AppState, create_server  # noqa: E402
from tests.test_duplicates import bracket  # noqa: E402
from tests.test_index import box_mesh, write_binary_stl  # noqa: E402


def check(name, ok):
    print("%s %s" % ("ok    " if ok else "FEHLER", name))
    if not ok:
        raise SystemExit(1)


def main():
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    root = TMP / "3D-Druck"
    write_binary_stl(root / "Halter.stl", *bracket())
    write_binary_stl(root / "Deckel.stl", *box_mesh(60, 40, 3))
    write_binary_stl(root / "Werkstatt" / "Kabelclip mit sehr langem Dateinamen für die schmale Ansicht.stl",
                     *box_mesh(12, 8, 6))
    write_binary_stl(root / "Untersetzer.stl", *box_mesh(90, 90, 4))
    state = AppState(Config())
    server = create_server(state, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.open_library(str(root))
    lib = state.library
    while lib.scanning or not lib.last_scan:
        time.sleep(0.05)
    clip = "Werkstatt/Kabelclip mit sehr langem Dateinamen für die schmale Ansicht.stl"
    lib.add_print("Deckel.stl", {"date": "2026-11-20", "material": "PETG schwarz", "result": "gut"})
    lib.set_queue(clip, {"material": "PLA", "count": 6, "note": "für die Werkbank, Kabel bis 5 mm"})
    lib.set_queue("Untersetzer.stl", {"material": "PETG schwarz", "count": 1, "added": "2026-12-01T10:00:00"})
    lib.set_queue("Halter.stl", {"count": 1})

    def queue(rel):
        return lib.get_meta(rel)["queue"]

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-proxy-server"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())

        def shot(name):
            if shots:
                page.wait_for_timeout(800)
                page.screenshot(path=str(shots / (name + ".png")))

        def open_detail(name):
            page.locator(".card", has_text=name).first.click()
            page.wait_for_function("n => document.querySelector('#dName').textContent === n", arg=name)

        def wait(cond, what):
            for _ in range(100):
                if cond():
                    check(what, True)
                    return
                time.sleep(0.05)
            check(what, False)

        def fits(width):
            return page.evaluate("document.documentElement.scrollWidth") <= width

        page.goto("http://127.0.0.1:%d/" % server.server_address[1])
        page.wait_for_selector(".card")
        check("Knopf zählt vorgemerkte Modelle", page.inner_text("#queueBtn") == "Warteschlange (3)")
        check("Kachel zeigt Hinweis", "6× · PLA" in page.locator(".card", has_text="Kabelclip").inner_text())
        shot("hell-kacheln")

        # Vormerken in der Detailansicht: Material kommt vom letzten Druck
        open_detail("Deckel.stl")
        page.click("#qAdd")
        wait(lambda: queue("Deckel.stl") and queue("Deckel.stl")["material"] == "PETG schwarz",
             "vorgemerkt mit dem Material des letzten Drucks")
        page.wait_for_selector("#qFields:not(.hidden)")
        page.fill("#qCount", "2")
        page.fill("#qNote", "eins für Oma")
        page.press("#qNote", "Enter")
        wait(lambda: (queue("Deckel.stl")["count"], queue("Deckel.stl")["note"]) == (2, "eins für Oma"),
             "Stückzahl und Notiz gespeichert")
        shot("hell-detail")
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")

        # Ansicht nach Material
        page.click("#queueBtn")
        page.wait_for_selector(".queue-group")
        groups = page.eval_on_selector_all(".queue-group .kind", "els => els.map((e) => e.textContent)")
        check("Gruppen alphabetisch, ohne Material zuletzt %s" % groups,
              groups == ["PETG schwarz", "PLA", "Material offen"])
        petg = page.eval_on_selector_all(".queue-group:first-of-type .queue-item .name", "els => els.map((e) => e.textContent)")
        check("älteste Vormerkung zuerst %s" % petg, petg == ["Untersetzer.stl", "Deckel.stl"])
        check("Zusammenfassung", "4 Modelle, 10 Stück, 3 Materialien" in page.inner_text("#queue .dupes-head"))
        check("Vorschaubilder geladen", page.evaluate(
            "new Promise((r) => setTimeout(() => r([...document.querySelectorAll('.queue-item .thumb')]"
            ".every((t) => t.querySelector('img, .ph'))), 3000))"))
        shot("hell-warteschlange")

        # „✓ Gedruckt“: Formular vorbelegt, zählt herunter
        page.locator(".queue-item", has_text="Deckel.stl").get_by_role("button", name="✓ Gedruckt").click()
        page.wait_for_selector("#hForm:not(.hidden)")
        check("Material vorbelegt", page.input_value("#hMaterial") == "PETG schwarz")
        check("Häkchen „ein Stück weniger“", page.is_checked("#hDequeue")
              and "noch 1" in page.inner_text("#hDequeueText"))
        shot("hell-gedruckt-formular")
        page.select_option("#hResult", "gut")
        page.click("#hSave")
        wait(lambda: queue("Deckel.stl")["count"] == 1 and len(lib.get_meta("Deckel.stl")["prints"]) == 2,
             "Druck eingetragen, noch 1 Stück")
        page.wait_for_selector("#hForm", state="hidden")
        page.click("#hAdd")
        check("beim letzten Stück: herausnehmen", page.inner_text("#hDequeueText") == "Aus der Warteschlange nehmen")
        page.click("#hSave")
        wait(lambda: queue("Deckel.stl") is None, "letztes Stück gedruckt, Modell draußen")
        page.wait_for_selector("#hForm", state="hidden")
        page.keyboard.press("Escape")
        page.wait_for_function("!document.querySelector('.queue-item[data-path=\"Deckel.stl\"]')")
        check("Ansicht aufgefrischt, Knopf zählt mit", page.inner_text("#queueBtn") == "Warteschlange (3)")

        # Entfernen und Rückgängig: alter Platz bleibt
        before = queue("Untersetzer.stl")
        page.locator(".queue-item", has_text="Untersetzer.stl").get_by_role("button", name="Entfernen").click()
        wait(lambda: queue("Untersetzer.stl") is None, "entfernt")
        page.click("#toast button")
        wait(lambda: queue("Untersetzer.stl") == before, "Rückgängig stellt alles wieder her, auch den Zeitpunkt")
        page.wait_for_selector('.queue-item[data-path="Untersetzer.stl"]')

        # Filter in der Kachelansicht
        page.click("#queue .dupes-head button")
        page.select_option("#printedFilter", "queue")
        check("Filter „In der Warteschlange“", page.locator(".card").count() == 3)
        page.select_option("#printedFilter", "")
        check("keine Fehler im Browser %s" % (errors or ""), not errors)

        # Dunkel und schmal
        page.evaluate("localStorage.setItem('print-manager.prefs', JSON.stringify({ theme: 'dark' }))")
        page.reload()
        page.wait_for_selector(".card")
        page.click("#queueBtn")
        page.wait_for_selector(".queue-group")
        shot("dunkel-warteschlange")
        page.set_viewport_size({"width": 420, "height": 850})
        shot("dunkel-schmal-warteschlange")
        check("schmal: Warteschlange passt", fits(420))
        page.locator(".queue-item", has_text="Kabelclip").get_by_role("button", name="Ansehen").click()
        page.wait_for_selector("#qFields:not(.hidden)")
        page.locator(".queue-box").scroll_into_view_if_needed()
        shot("dunkel-schmal-detail")
        check("schmal: Detailansicht passt", page.evaluate(
            "(() => { const s = document.querySelector('#detail .side');"
            " return s.scrollWidth <= s.clientWidth; })()") and fits(420))
        check("keine Fehler im Browser %s" % (errors or ""), not errors)
        browser.close()
    server.shutdown()
    lib.close()


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(str(TMP), ignore_errors=True)
