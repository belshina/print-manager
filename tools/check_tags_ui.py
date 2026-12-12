"""Prüft das Vergeben von Tags in der Detailansicht mit einer künstlichen Sammlung im echten Browser.

    python3 tools/check_tags_ui.py [--firefox] [ORDNER FÜR SCREENSHOTS]

Regressionstest für „Tag landet beim nächsten Objekt“: Tags werden nur per Enter, Komma oder Auswahl aus
der Vorschlagsliste gesetzt, immer nur bei der gerade offenen Datei, und vorhandene Tags bleiben erhalten
(auch solche, die inzwischen woanders dazugekommen sind). Halb Getipptes wandert nie zur nächsten Datei,
Verlassen des Felds speichert nichts, die Rücktaste löscht keine Tags. Hell, dunkel und schmal (420 px).
Benötigt Playwright mit Chromium (oder Firefox mit --firefox). Echte Dateien werden nicht berührt.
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
from tests.test_index import box_mesh, write_binary_stl  # noqa: E402


def check(name, ok):
    print("%s %s" % ("ok    " if ok else "FEHLER", name))
    if not ok:
        raise SystemExit(1)


def main():
    args = sys.argv[1:]
    firefox = "--firefox" in args
    args = [a for a in args if a != "--firefox"]
    shots = Path(args[0]) if args else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    root = TMP / "3D-Druck"
    names = ["A Halter.stl", "B Deckel.stl", "C Clip.stl", "D Untersetzer.stl"]
    for i, n in enumerate(names):
        write_binary_stl(root / n, *box_mesh(20 + i * 10, 20, 5))
    state = AppState(Config())
    server = create_server(state, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.open_library(str(root))
    lib = state.library
    while lib.scanning or not lib.last_scan:
        time.sleep(0.05)
    lib.update_meta("A Halter.stl", {"tags": ["PLA"]})
    lib.update_meta("D Untersetzer.stl", {"tags": ["Deko"]})

    def tags(rel):
        return lib.get_meta(rel)["tags"]

    with sync_playwright() as p:
        if firefox:
            browser = p.firefox.launch()
        else:
            browser = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader",
                                              "--no-proxy-server"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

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

        def settle():
            page.wait_for_timeout(400)

        def shown_tags():
            return page.eval_on_selector_all("#dTagsBox .tag", "els => els.map((e) => e.firstChild.textContent)")

        page.goto("http://127.0.0.1:%d/" % server.server_address[1])
        page.wait_for_selector(".card")

        # Enter ergänzt, alter Tag bleibt
        open_detail("A Halter.stl")
        page.fill("#dTags", "Werkstatt")
        page.press("#dTags", "Enter")
        wait(lambda: tags("A Halter.stl") == ["PLA", "Werkstatt"], "Enter ergänzt den Tag, „PLA“ bleibt")
        check("Feld danach leer", page.input_value("#dTags") == "")

        # Gleich zur nächsten Datei: dort kommt nichts an
        page.click("#nextBtn")
        page.wait_for_function("document.querySelector('#dName').textContent === 'B Deckel.stl'")
        settle()
        check("nächste Datei ohne Tags", tags("B Deckel.stl") == [] and shown_tags() == [])

        # Halb Getipptes (ein vorhandener Tag, ohne Enter) und dann „weiter“
        page.fill("#dTags", "Deko")
        page.click("#nextBtn")
        page.wait_for_function("document.querySelector('#dName').textContent === 'C Clip.stl'")
        check("Feld bei der nächsten Datei leer", page.input_value("#dTags") == "")
        page.click("#dTags")
        page.click("#dNotes")  # Feld verlassen
        settle()
        check("Verlassen des Felds speichert nichts", tags("B Deckel.stl") == [] and tags("C Clip.stl") == [])

        # Nachgestelltes Firefox-Verhalten: „change“ kommt erst bei der nächsten Datei an
        page.fill("#dTags", "Deko")
        page.evaluate("""() => {
            const i = document.querySelector('#dTags');
            i.dataset.path = 'B Deckel.stl';  // Feld gehört noch der vorigen Datei
            i.dispatchEvent(new Event('change', { bubbles: true }));
            i.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        }""")
        settle()
        check("Eingabe einer anderen Datei landet nirgends", tags("B Deckel.stl") == [] and tags("C Clip.stl") == [])
        page.click("#closeBtn")

        # Escape mit halb Getipptem, dann eine andere Datei öffnen
        open_detail("C Clip.stl")
        page.fill("#dTags", "Werkstatt")
        page.keyboard.press("Escape")
        page.wait_for_selector("#detail", state="hidden")
        open_detail("B Deckel.stl")
        check("nach Escape: Feld leer", page.input_value("#dTags") == "")
        page.press("#dTags", "Enter")
        settle()
        check("leeres Enter setzt nichts", tags("B Deckel.stl") == [] and tags("C Clip.stl") == [])

        # Auswahl aus der Vorschlagsliste (so melden Firefox und Chromium sie)
        page.evaluate("""() => {
            const i = document.querySelector('#dTags');
            i.value = 'Deko';
            i.dispatchEvent(new InputEvent('input', { inputType: 'insertReplacementText', bubbles: true }));
        }""")
        wait(lambda: tags("B Deckel.stl") == ["Deko"], "Vorschlag übernommen, nur bei dieser Datei")
        check("andere Dateien unverändert", tags("C Clip.stl") == [] and tags("A Halter.stl") == ["PLA", "Werkstatt"])
        page.fill("#dTags", "Dek")
        settle()
        check("Tippen allein speichert nichts", tags("B Deckel.stl") == ["Deko"])
        check("Hinweis „noch nicht gespeichert“ sichtbar", page.is_visible("#dTagsHint"))
        page.fill("#dTags", "")
        check("Hinweis weg bei leerem Feld", not page.is_visible("#dTagsHint"))

        # Rücktaste im leeren Feld löscht nichts
        page.click("#dTags")
        page.keyboard.press("Backspace")
        page.keyboard.press("Backspace")
        settle()
        check("Rücktaste löscht keine Tags", tags("B Deckel.stl") == ["Deko"])

        # Tag kam inzwischen woanders dazu (anderer Tab/Rechner): Ergänzen überschreibt ihn nicht
        lib.update_meta("B Deckel.stl", {"add_tags": ["Extern"]})
        page.fill("#dTags", "Grau, ")
        page.press("#dTags", ",")
        wait(lambda: tags("B Deckel.stl") == ["Deko", "Extern", "Grau"], "Komma ergänzt, fremder Tag bleibt")
        page.wait_for_function("document.querySelectorAll('#dTagsBox .tag').length === 3")
        check("Anzeige zeigt alle drei", shown_tags() == ["Deko", "Extern", "Grau"])
        page.fill("#dTags", "deko")
        page.press("#dTags", "Enter")
        settle()
        check("vorhandener Tag (andere Schreibweise) nicht doppelt", tags("B Deckel.stl") == ["Deko", "Extern", "Grau"])

        # Liste wird im Hintergrund neu geladen (Einlesen läuft, neue Datei davor): die Detailansicht bleibt
        # bei ihrer Datei, Tags landen dort und werden sofort angezeigt – nicht bei der Datei auf dem alten Platz
        write_binary_stl(root / "0 Neu.stl", *box_mesh(10, 10, 10))
        page.evaluate("document.querySelector('#rescanBtn').click()")
        wait(lambda: any(f["path"] == "0 Neu.stl" for f in lib.files()), "neue Datei eingelesen")
        page.wait_for_selector(".card:has-text('0 Neu.stl')")
        settle()
        page.fill("#dTags", "Nachher")
        page.press("#dTags", "Enter")
        wait(lambda: "Nachher" in tags("B Deckel.stl"), "Tag nach dem Neuladen bei derselben Datei")
        check("Datei auf dem alten Platz unverändert", tags("A Halter.stl") == ["PLA", "Werkstatt"])
        page.wait_for_function("[...document.querySelectorAll('#dTagsBox .tag')].some((t) => t.textContent.includes('Nachher'))")
        check("Tag sofort angezeigt", "Nachher" in shown_tags())
        page.locator("#dTagsBox .tag", has_text="Nachher").get_by_role("button").click()
        wait(lambda: "Nachher" not in tags("B Deckel.stl"), "× nach dem Neuladen")
        page.click("#nextBtn")
        page.wait_for_function("document.querySelector('#dName').textContent === 'C Clip.stl'")
        check("„weiter“ führt zur Nachbardatei", True)
        page.click("#prevBtn")
        page.wait_for_function("document.querySelector('#dName').textContent === 'B Deckel.stl'")

        # × entfernt genau diesen Tag
        page.locator("#dTagsBox .tag", has_text="Extern").get_by_role("button").click()
        wait(lambda: tags("B Deckel.stl") == ["Deko", "Grau"], "× entfernt nur diesen Tag")
        page.fill("#dTags", "halb getippt")
        shot("hell-tags")
        check("keine Fehler im Browser %s" % (errors or ""), not errors)

        # Dunkel und schmal
        page.evaluate("localStorage.setItem('print-manager.prefs', JSON.stringify({ theme: 'dark' }))")
        page.reload()
        page.wait_for_selector(".card")
        open_detail("B Deckel.stl")
        check("nach dem Neuladen: Feld leer", page.input_value("#dTags") == "")
        page.locator("#dTagsBox").scroll_into_view_if_needed()
        shot("dunkel-tags")
        page.set_viewport_size({"width": 420, "height": 850})
        page.locator("#dTagsBox").scroll_into_view_if_needed()
        shot("dunkel-schmal-tags")
        check("schmal: Detailansicht passt", page.evaluate(
            "(() => { const s = document.querySelector('#detail .side');"
            " return s.scrollWidth <= s.clientWidth; })()"))
        check("keine Fehler im Browser %s" % (errors or ""), not errors)
        browser.close()
    server.shutdown()
    lib.close()


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(str(TMP), ignore_errors=True)
