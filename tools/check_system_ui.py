"""Klickt „Programm“ unter ⚙ (M8) mit einer echten Installation im echten Browser durch.

    python3 tools/check_system_ui.py [ORDNER FÜR SCREENSHOTS]

Baut ein künstliches Zuhause: lokaler git-Remote statt GitHub, Quellordner ~/werkzeuge/print-manager,
install.sh, installierter Print Manager. Prüft: Suche nach Updates zeigt die neuen Commits, roter Punkt am ⚙,
„Jetzt aktualisieren“ installiert, startet neu und lädt die Seite (die neue Version läuft), Autostart ein und aus,
„Offene Pull Requests suchen“, „Testen“ startet test.sh, die Testversion trägt das Abzeichen und lässt sich
beenden; hell, dunkel und schmal (420 px). Benötigt Playwright mit Chromium und git. Echte Dateien und
Einstellungen werden nicht berührt. Port 8766 (Testversion) muss frei sein.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="pm-sys-ui-"))
for var in ("CONFIG", "CACHE", "DATA", "STATE"):
    os.environ["XDG_%s_HOME" % var] = str(TMP / var.lower())
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from print_manager import system  # noqa: E402
from tests.test_index import box_mesh, write_binary_stl  # noqa: E402
from tests.test_system import GIT_ENV, commit_change, free_port, git, make_remote  # noqa: E402


def check(name, ok):
    print("%s %s" % ("ok    " if ok else "FEHLER", name))
    if not ok:
        raise SystemExit(1)


def wait_for(fn, timeout=30.0, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        value = fn()
        if value:
            return value
        time.sleep(step)
    return fn()


def main():
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    if system.ping(system.TEST_PORT):
        raise SystemExit("Auf Port %d läuft schon ein Print Manager." % system.TEST_PORT)

    work, remote = make_remote(TMP)
    home = TMP / "home"
    src = home / "werkzeuge" / "print-manager"
    src.parent.mkdir(parents=True)
    git("clone", "-q", str(remote), str(src), cwd=TMP)
    lib = home / "3D-Druck"
    lib.mkdir()
    write_binary_stl(lib / "wuerfel.stl", *box_mesh(20, 20, 20))
    # Ersatz für den Browser: zeichnet nur auf, womit er gestartet wurde
    fakebin = TMP / "bin"
    fakebin.mkdir()
    calls = TMP / "browser-aufrufe.txt"
    (fakebin / "google-chrome").write_text('#!/bin/sh\necho "$@" >> "%s"\n' % calls)
    (fakebin / "google-chrome").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_") and k != "PYTHONPATH"}
    env.update(GIT_ENV, HOME=str(home), PATH="%s:%s" % (fakebin, os.environ["PATH"]))

    res = subprocess.run([str(src / "install.sh")], cwd=str(src), env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, universal_newlines=True)
    check("install.sh", res.returncode == 0)
    launcher = home / ".local" / "bin" / "print-manager"
    app_json = home / ".local" / "share" / "print-manager" / "app" / "install.json"
    port = free_port()
    subprocess.Popen([str(launcher), str(lib), "--no-browser", "--port", str(port)], env=env,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    check("installierter Print Manager startet", wait_for(lambda: system.ping(port), 20))

    # Zwei Neuerungen auf „GitHub“, dazu ein offener Pull Request
    commit_change(work, "Neue Funktion für die Probe")
    new_main = commit_change(work, "Zweite Änderung mit etwas längerem Titel, damit die Zeile umbricht", "NEU2.txt")
    git("push", "-q", "origin", "main", cwd=work)
    git("switch", "-q", "-c", "claude/vorschlag", cwd=work)
    pr_sha = commit_change(work, "Vorschlag aus dem Pull Request", "PR.txt")
    git("push", "-q", "origin", "claude/vorschlag", cwd=work)
    git("update-ref", "refs/pull/5/head", pr_sha, cwd=remote)

    url = "http://127.0.0.1:%d/" % port
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 860})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_selector(".card")
            page.wait_for_function("!document.querySelector('#settingsBtn').classList.contains('hidden')")
            page.click("#settingsBtn")
            page.wait_for_selector("#sysBox:not(.hidden)")
            page.wait_for_selector("#sysUpdate .sys-head:not(:has-text('Suche nach'))", timeout=30000)
            page.click("#sysCheck")
            page.wait_for_selector("#sysUpdateBtn", timeout=30000)
            page.wait_for_selector("#sysUpdate .sys-head:not(:has-text('Suche nach'))", timeout=30000)
            text = page.inner_text("#sysUpdate")
            check("Neuerungen werden angezeigt", "Neue Version: 2 Änderungen" in text
                  and "Neue Funktion für die Probe" in text)
            check("roter Punkt am ⚙", page.eval_on_selector("#settingsBtn", "b => b.classList.contains('has-update')"))
            check("Autostart-Schalter sichtbar", page.is_visible("#sysAutostart"))
            if shots:
                page.screenshot(path=str(shots / "programm-hell.png"))
                page.emulate_media(color_scheme="dark")
                page.screenshot(path=str(shots / "programm-dunkel.png"))
                page.emulate_media(color_scheme="light")

            # Autostart
            autostart = home / ".config" / "autostart" / "print-manager.desktop"
            page.check("#sysAutostart")
            check("Autostart-Eintrag angelegt", wait_for(autostart.is_file, 5)
                  and "Exec=%s --no-browser" % launcher in autostart.read_text())
            page.uncheck("#sysAutostart")
            check("Autostart-Eintrag entfernt", wait_for(lambda: not autostart.exists(), 5))

            # Pull Request testen
            page.click("#sysPrs")
            page.wait_for_selector("#sysTest button[data-pr='5']", timeout=60000)
            check("offener PR erscheint", "Vorschlag aus dem Pull Request" in page.inner_text("#sysTest"))
            if shots:
                page.screenshot(path=str(shots / "programm-pr-liste.png"))
            page.click("#sysTest button[data-pr='5']")
            check("Testversion startet", wait_for(lambda: system.ping(system.TEST_PORT), 240, 1))
            page.wait_for_selector("#sysTest a:has-text('Testversion öffnen')", timeout=30000)
            check("Testversion meldet sich in der Oberfläche", "Testversion läuft: PR #5" in page.inner_text("#sysTest"))
            check("Testversion im eigenen Fenster geöffnet", wait_for(
                lambda: calls.exists() and "--app=http://127.0.0.1:%d/" % system.TEST_PORT in calls.read_text(), 10))
            if shots:
                page.screenshot(path=str(shots / "programm-test-laeuft.png"))
            tpage = browser.new_page(viewport={"width": 1280, "height": 860})
            tpage.goto("http://127.0.0.1:%d/" % system.TEST_PORT)
            tpage.wait_for_selector("#testBadge:not(.hidden)")
            check("Abzeichen in der Testversion", "PR #5: Vorschlag aus dem Pull Request" in tpage.inner_text("#testBadge"))
            tpage.click("#settingsBtn")
            tpage.wait_for_selector("#sysBox:not(.hidden)")
            check("Testversion bietet kein Aktualisieren an", "Testversion" in tpage.inner_text("#sysUpdate")
                  and not tpage.is_visible("#sysCheck"))
            if shots:
                tpage.keyboard.press("Escape")
                tpage.screenshot(path=str(shots / "testversion.png"))
            tpage.close()
            page.click("#sysTest button:has-text('Testversion beenden')")
            check("Testversion beendet", wait_for(lambda: not system.ping(system.TEST_PORT), 15))
            page.wait_for_selector("#sysTest #sysPrs", timeout=15000)
            text = page.inner_text("#sysTest")
            check("Protokoll des Tests", "Protokoll des letzten Tests" in text)
            page.click("#sysTest summary")
            check("Automatische Tests im Protokoll", "Automatische Tests" in page.inner_text("#sysTest pre"))

            # Schmal
            page.set_viewport_size({"width": 420, "height": 860})
            if shots:
                page.screenshot(path=str(shots / "programm-schmal.png"), full_page=True)
            check("schmal: nichts breiter als der Bildschirm",
                  page.evaluate("document.documentElement.scrollWidth") <= 420)
            page.set_viewport_size({"width": 1280, "height": 860})

            # Aktualisieren mit Neustart
            before = system.ping(port)["started"]
            page.click("#sysUpdateBtn")
            page.wait_for_selector("#sysRestart:not(.hidden)")
            if shots:
                page.screenshot(path=str(shots / "aktualisieren.png"))
            page.wait_for_selector("#toast:has-text('wurde aktualisiert')", timeout=90000)
            after = system.ping(port)
            check("neu gestartet", after and after["started"] != before)
            check("neue Version installiert", json.loads(app_json.read_text())["commit"] == new_main)
            page.click("#settingsBtn")
            page.wait_for_selector("#sysUpdate .sys-head:has-text('Aktuell')", timeout=30000)
            check("danach aktuell, kein Punkt", not page.eval_on_selector(
                "#settingsBtn", "b => b.classList.contains('has-update')"))
            if shots:
                page.screenshot(path=str(shots / "programm-aktuell.png"))
            check("keine JavaScript-Fehler", not errors)
            browser.close()
    finally:
        subprocess.run([str(launcher), "--quit", "--port", str(port)], env=env, stdout=subprocess.DEVNULL)
        subprocess.run([str(launcher), "--quit", "--port", str(system.TEST_PORT)], env=env, stdout=subprocess.DEVNULL)
    print("Alles in Ordnung.")


if __name__ == "__main__":
    main()
