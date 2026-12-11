"""Klickt das Zurückholen in der Druckhistorie mit einer künstlichen Sammlung im echten Browser durch.

    python3 tools/check_history_ui.py [ORDNER FÜR SCREENSHOTS]

Prüft: gelöschten Druckeintrag und entferntes Foto zurückholen (Detailansicht, „Rückgängig“,
Papierkorb der Dubletten-Ansicht) und dass eine zurückgeholte Dublette ihre Fotos wieder hat.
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
from tests.test_duplicates import bracket  # noqa: E402
from tests.test_index import box_mesh, write_binary_stl  # noqa: E402


def photo(r, g, b, w=96, h=72):
    """Farbverlauf als PNG, damit man die Fotos in den Screenshots auseinanderhält."""
    rows = b"".join(b"\0" + bytes(c for x in range(w) for c in (r, (g + x) % 256, (b + y * 2) % 256))
                    for y in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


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
    write_binary_stl(root / "Downloads" / "Halter Kopie.stl", *bracket())
    write_binary_stl(root / "Deckel.stl", *box_mesh(60, 40, 3))
    state = AppState(Config())
    server = create_server(state, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.open_library(str(root))
    lib = state.library
    while lib.scanning or not lib.last_scan:
        time.sleep(0.05)
    _, a = lib.add_print("Deckel.stl", {"date": "2026-11-20", "material": "PETG", "result": "gut", "note": "0,2 mm"})
    lib.add_print_photo("Deckel.stl", a, photo(200, 80, 40))
    lib.add_print_photo("Deckel.stl", a, photo(40, 120, 200))
    _, b = lib.add_print("Deckel.stl", {"date": "2026-12-05", "material": "PLA", "result": "misslungen"})
    _, c = lib.add_print("Downloads/Halter Kopie.stl", {"date": "2026-12-01", "material": "PETG"})
    lib.add_print_photo("Downloads/Halter Kopie.stl", c, photo(60, 200, 90))

    def prints(rel):
        return {e["id"]: e for e in lib.get_meta(rel)["prints"]}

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
                    return True
                time.sleep(0.05)
            check(what, False)

        page.goto("http://127.0.0.1:%d/" % server.server_address[1])
        page.wait_for_selector(".card")
        open_detail("Deckel.stl")
        check("ohne Gelöschtes kein Papierkorb", page.locator("#hRemoved").is_hidden())

        def side_fits():
            return page.evaluate("(() => { const s = document.querySelector('#detail .side');"
                                 " return s.scrollLeft === 0 && s.scrollWidth <= s.clientWidth; })()")
        page.click("#hAdd")
        check("Formular passt ins Panel, nichts links abgeschnitten", side_fits())
        page.click("#hCancel")

        # Eintrag löschen und mit „Rückgängig“ zurückholen
        page.locator('#hList li[data-id="%s"]' % b).get_by_title("Eintrag löschen").click()
        page.wait_for_selector("#toast button")
        check("Eintrag gelöscht", b not in prints("Deckel.stl"))
        page.click("#toast button")
        wait(lambda: b in prints("Deckel.stl"), "Rückgängig holt den Eintrag zurück")
        check("Rückgängig holt den Eintrag zurück", True)

        # Ein Foto im Formular entfernen, dann den ganzen Eintrag löschen
        page.locator('#hList li[data-id="%s"]' % a).get_by_title("Eintrag bearbeiten").click()
        page.locator("#hPhotoList .thumb-edit button").first.click()
        page.click("#hSave")
        wait(lambda: len(prints("Deckel.stl")[a]["photos"]) == 1, "Foto entfernt")
        page.wait_for_selector("#hRemoved:not(.hidden)")
        page.locator('#hList li[data-id="%s"]' % a).get_by_title("Eintrag löschen").click()
        wait(lambda: a not in prints("Deckel.stl"), "Eintrag mit Foto gelöscht")
        page.wait_for_function("document.querySelectorAll('#hRemovedList li').length === 2")
        page.click("#hRemovedSum")
        check("Papierkorb-Zeile nennt beides",
              page.inner_text("#hRemovedSum") == "Papierkorb: 1 gelöschter Eintrag, 1 entferntes Foto")
        check("Foto ohne Eintrag ist gesperrt",
              page.locator("#hRemovedList li").nth(1).get_by_role("button", name="Zurückholen").is_disabled())
        check("Vorschau der Fotos im Papierkorb", page.evaluate(
            "[...document.querySelectorAll('#hRemovedList img')].every((i) => i.complete && i.naturalWidth > 0)"
            " && document.querySelectorAll('#hRemovedList img').length === 2"))
        page.locator("#hRemoved").scroll_into_view_if_needed()
        shot("hell-detail")

        page.locator("#hRemovedList li", has_text="Druck vom").get_by_role("button", name="Zurückholen").click()
        wait(lambda: a in prints("Deckel.stl"), "Eintrag zurückgeholt")
        page.wait_for_function("document.querySelectorAll('#hRemovedList li').length === 1")
        page.locator("#hRemovedList li").get_by_role("button", name="Zurückholen").click()
        wait(lambda: len(prints("Deckel.stl").get(a, {}).get("photos", [])) == 2, "Foto zurückgeholt")
        page.wait_for_selector("#hRemoved.hidden", state="attached")
        check("Eintrag samt beiden Fotos wieder da", page.locator('#hList li[data-id="%s"] .photo img' % a).count() == 2)
        page.keyboard.press("Escape")

        # Lücke 2: Dublette zusammenführen, Eintrag löschen, Dublette zurückholen
        res = lib.discard_duplicates("Halter.stl", ["Downloads/Halter Kopie.stl"])
        lib.delete_print("Halter.stl", c)
        page.reload()
        page.click("#dupesBtn")
        page.locator(".chip", has_text="Papierkorb").click()
        page.wait_for_selector(".trash-head")
        shot("hell-papierkorb")
        page.locator(".trash-entry", has_text="behalten: Halter.stl").get_by_role("button", name="Zurückholen").click()
        wait(lambda: (root / "Downloads" / "Halter Kopie.stl").exists(), "Dublette zurückgeholt")
        kopie = prints("Downloads/Halter Kopie.stl")
        check("zurückgeholte Dublette hat ihr Foto wieder",
              c in kopie and len(kopie[c]["photos"]) == 1 and lib.photos.path(kopie[c]["photos"][0]).is_file())
        check("Papierkorb-Vorgang erledigt", not any(e["id"] == res["id"] for e in lib.trash.entries()))
        page.locator(".trash-entry", has_text="Druck vom").get_by_role("button", name="Zurückholen").click()
        wait(lambda: c in prints("Halter.stl"), "Eintrag aus dem Papierkorb der Dubletten-Ansicht")
        check("Eintrag aus dem Papierkorb der Dubletten-Ansicht", True)

        # Dunkel und schmal
        lib.remove_print_photo("Deckel.stl", a, prints("Deckel.stl")[a]["photos"][0])
        lib.delete_print("Deckel.stl", b)
        page.evaluate("localStorage.setItem('print-manager.prefs', JSON.stringify({ theme: 'dark' }))")
        page.reload()
        page.wait_for_selector(".card")
        open_detail("Deckel.stl")
        page.wait_for_selector("#hRemoved:not(.hidden)")
        page.click("#hRemovedSum")
        page.locator("#hRemoved").scroll_into_view_if_needed()
        shot("dunkel-detail")
        page.set_viewport_size({"width": 420, "height": 850})
        page.locator("#hRemoved").scroll_into_view_if_needed()
        shot("dunkel-schmal-detail")
        page.click("#hAdd")
        check("schmal: Formular passt ins Panel", side_fits())
        shot("dunkel-schmal-formular")
        page.click("#hCancel")
        check("schmal: nichts ragt über den Rand",
              page.evaluate("document.documentElement.scrollWidth") <= 420)
        page.keyboard.press("Escape")
        page.click("#dupesBtn")
        page.locator(".chip", has_text="Papierkorb").click()
        page.wait_for_selector(".trash-head")
        shot("dunkel-schmal-papierkorb")
        check("schmal: Papierkorb passt", page.evaluate("document.documentElement.scrollWidth") <= 420)
        check("keine Fehler im Browser %s" % (errors or ""), not errors)
        browser.close()
    server.shutdown()
    lib.close()


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(str(TMP), ignore_errors=True)
