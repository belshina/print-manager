"""Klickt die Dubletten-Ansicht mit einer künstlichen Sammlung im echten Browser durch.

    python3 tools/check_dupes_ui.py [ORDNER FÜR SCREENSHOTS]

Benötigt Playwright mit Chromium. Echte Dateien und Einstellungen werden nicht berührt.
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
from tests.test_duplicates import bracket, rotated, simple_3mf  # noqa: E402
from tests.test_index import box_mesh, write_binary_stl  # noqa: E402


def build(root):
    write_binary_stl(root / "Halter" / "Knauf.stl", *bracket())
    write_binary_stl(root / "Downloads" / "model_final(2).stl", *bracket())
    write_binary_stl(root / "Downloads" / "gedreht.stl", *rotated(bracket()))
    simple_3mf(root / "Projekte" / "Knauf P1S.3mf", bracket(), "Knauf")
    write_binary_stl(root / "Knauf gross.stl", *bracket(1.5))
    write_binary_stl(root / "Deckel.stl", *box_mesh(60, 40, 3))
    write_binary_stl(root / "alt" / "Deckel Kopie.stl", *box_mesh(60, 40, 3))


def check(name, ok):
    print("%s %s" % ("ok    " if ok else "FEHLER", name))
    if not ok:
        raise SystemExit(1)


def main():
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    root = TMP / "3D-Druck"
    build(root)
    state = AppState(Config())
    server = create_server(state, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.open_library(str(root))
    lib = state.library
    while lib.scanning or not lib.last_scan:
        time.sleep(0.05)
    lib.update_meta("Deckel.stl", {"notes": "PLA", "tags": ["Box"]})
    lib.update_meta("alt/Deckel Kopie.stl", {"notes": "PETG", "rating": 4, "printed": True})
    copy = root / "alt" / "Deckel Kopie.stl"

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-proxy-server"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def shot(name):
            if shots:
                page.wait_for_timeout(1500)
                page.screenshot(path=str(shots / (name + ".png")))

        def button(text):
            page.wait_for_function("t => document.querySelector('#dupesBtn').textContent === t", arg=text)

        page.goto("http://127.0.0.1:%d/" % server.server_address[1])
        button("Dubletten (2)")
        page.click("#dupesBtn")
        page.wait_for_function("!document.querySelector('#dupes .spinner')")
        shot("hell")
        check("drei Gruppen: identisch, gleiche Form, andere Größe", page.locator(".dupe-group").count() == 3)

        page.locator(".dupe", has_text="Deckel.stl").get_by_text("Das behalten").click()
        page.get_by_text("1 Datei in den Papierkorb").click()
        button("Dubletten (1)")
        merged = lib.get_meta("Deckel.stl")
        check("aussortiert und Notizen zusammengeführt",
              not copy.exists() and "PETG" in merged["notes"] and merged["rating"] == 4)
        page.click("#toast button")
        button("Dubletten (2)")
        check("Rückgängig stellt alles wieder her", copy.exists() and lib.get_meta("Deckel.stl")["notes"] == "PLA")

        group = page.locator(".dupe-group", has_text="gedreht.stl")
        group.locator(".thumb").nth(0).click()
        first = page.inner_text("#dName")
        page.click("#nextBtn")
        check("3D-Ansicht wechselt innerhalb der Gruppe", page.inner_text("#dName") != first)
        page.keyboard.press("Escape")
        group.get_by_text("Kein Duplikat").click()
        button("Dubletten (1)")
        check("Kein Duplikat blendet aus", page.locator(".chip", has_text="Ausgeblendet (1)").count() == 1)

        page.evaluate("localStorage.setItem('print-manager.prefs', JSON.stringify({ theme: 'dark' }))")
        page.set_viewport_size({"width": 420, "height": 850})
        page.reload()
        page.click("#dupesBtn")
        page.wait_for_selector(".dupe-group")
        shot("dunkel-schmal")
        check("keine Fehler im Browser %s" % (errors or ""), not errors)
        browser.close()
    server.shutdown()
    lib.close()


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(str(TMP), ignore_errors=True)
