"""Prüft die Überhang-Ampel (M5) im echten Browser mit einer künstlichen Sammlung.

    python3 tools/check_overhang.py [ORDNER FÜR SCREENSHOTS]

Würfel, Kegel auf der Spitze und T-Form als STL und als 3MF (gedreht, gespiegelt, in
Zentimetern), eine Kugel mit 1 Mio. Dreiecken und eine G-Code-Datei. Benötigt Playwright
mit Chromium. Echte Dateien und Einstellungen werden nicht berührt.
"""

import math
import os
import shutil
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="pm-overhang-ui-"))
for var in ("CONFIG", "CACHE", "DATA"):
    os.environ["XDG_%s_HOME" % var] = str(TMP / var.lower())
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from print_manager.config import Config  # noqa: E402
from print_manager.server import AppState, create_server  # noqa: E402
from tests.test_index import NS, mesh_xml, write_3mf, write_binary_stl  # noqa: E402
from tests.test_overhang import box_mesh, cone_on_tip, t_shape  # noqa: E402

# 3MF-Transformationen (Zeilenvektor-Konvention, 12 Werte)
MIRROR_ROT = "0 1 0 1 0 0 0 0 1 80 -20 0"       # an der Diagonalen gespiegelt, verschoben
ROT_Z_90 = "0 1 0 -1 0 0 0 0 1 0 0 0"


def sphere(segments):
    """Kugel (Radius 30 mm) aus 2 × segments² Dreiecken, nach außen gewandt."""
    rings = []
    for i in range(segments + 1):
        th = math.pi * i / segments
        rings.append([(30 * math.sin(th) * math.cos(2 * math.pi * j / segments),
                       30 * math.sin(th) * math.sin(2 * math.pi * j / segments),
                       30 + 30 * math.cos(th)) for j in range(segments)])
    return rings


def write_sphere_stl(path, segments):
    rings = sphere(segments)
    n = segments * segments * 2
    with open(path, "wb") as fh:
        fh.write(b"kugel".ljust(80, b"\0") + struct.pack("<I", n))
        zero = struct.pack("<3f", 0, 0, 0)
        for i in range(segments):
            a, b = rings[i], rings[i + 1]
            for j in range(segments):
                k = (j + 1) % segments
                fh.write(zero + struct.pack("<9f", *a[j], *b[j], *b[k]) + b"\0\0")
                fh.write(zero + struct.pack("<9f", *a[j], *b[k], *a[k]) + b"\0\0")
    return n


def build(root):
    root.mkdir(parents=True)
    write_binary_stl(root / "Würfel.stl", *box_mesh(20, 20, 20))
    write_binary_stl(root / "Kegel auf der Spitze.stl", *cone_on_tip(10 * math.tan(math.radians(60)), 10))
    write_binary_stl(root / "T-Form.stl", *t_shape())
    v, f = t_shape()
    write_3mf(root / "T-Form gedreht.3mf",
              '<model unit="millimeter" %s><resources><object id="1" type="model">%s</object></resources>'
              '<build><item objectid="1" transform="%s"/></build></model>' % (NS, mesh_xml(v, f), ROT_Z_90))
    # gespiegelt, über eine Komponente, in Zentimetern
    vc = [(x / 10, y / 10, z / 10) for x, y, z in v]
    write_3mf(root / "T-Form gespiegelt.3mf",
              '<model unit="centimeter" %s><resources><object id="1" type="model">%s</object>'
              '<object id="2" type="model"><components><component objectid="1" transform="%s"/></components>'
              '</object></resources><build><item objectid="2"/></build></model>'
              % (NS, mesh_xml(vc, f), MIRROR_ROT))
    (root / "Teil.gcode").write_text("G28\nG1 Z0.2 F600\nG1 X10 Y0 E1\nG1 X10 Y10 E2\nG1 Z0.4\nG1 X0 Y10 E3\n")
    return write_sphere_stl(root / "Kugel 1 Mio.stl", 708)


def check(name, ok):
    print("%s %s" % ("ok    " if ok else "FEHLER", name))
    if not ok:
        raise SystemExit(1)


RED_PIXELS = """async (src) => {
  const img = new Image();
  img.src = src;
  await img.decode();
  const c = document.createElement('canvas');
  c.width = img.naturalWidth; c.height = img.naturalHeight;
  const ctx = c.getContext('2d');
  ctx.drawImage(img, 0, 0);
  const d = ctx.getImageData(0, 0, c.width, c.height).data;
  let n = 0;
  for (let i = 0; i < d.length; i += 4) if (d[i + 3] > 0 && d[i] > 120 && d[i] > 2.2 * d[i + 1] && d[i] > 2.2 * d[i + 2]) n++;
  return n;
}"""


def main():
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    root = TMP / "3D-Druck"
    big = build(root)
    state = AppState(Config())
    server = create_server(state, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.open_library(str(root))
    lib = state.library
    while lib.scanning or not lib.last_scan:
        time.sleep(0.05)

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-proxy-server"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        loads = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: loads.append(r.url) if "/api/file?" in r.url else None)

        def shot(name):
            if shots:
                page.wait_for_timeout(800)
                page.screenshot(path=str(shots / (name + ".png")))

        def open_file(name):
            page.keyboard.press("Escape")
            page.evaluate("window.printManager = null")
            page.locator(".card", has=page.locator(".name", has_text=name)).first.click()
            page.wait_for_function("n => window.printManager?.path?.endsWith(n)", arg=name, timeout=120000)

        def set_limit(deg):
            page.evaluate("""d => { const r = document.querySelector('#overhangRange');
                r.value = d; r.dispatchEvent(new Event('input')); r.dispatchEvent(new Event('change')); }""", deg)
            page.wait_for_function("d => window.printManager?.overhang?.limit === d", arg=deg)
            return page.evaluate("window.printManager.overhang")

        url = "http://127.0.0.1:%d/" % server.server_address[1]
        page.goto(url)
        page.wait_for_function("document.querySelectorAll('.card').length >= 7")

        open_file("Würfel.stl")
        check("Umschalter sichtbar, Ampel zunächst aus",
              page.is_visible("#vOverhang") and not page.is_visible("#overhangBox"))
        page.click("#vOverhang")
        check("Regler mit Erklärung erscheint", page.is_visible("#overhangRange")
              and "senkrechte Wand" in page.inner_text("#overhangBox")
              and "Ausrichtung in der Datei" in page.inner_text("#overhangBox"))
        check("Würfel: nichts rot", set_limit(45)["triangles"] == 0 and set_limit(10)["triangles"] == 0)

        open_file("Kegel auf der Spitze.stl")
        check("Ampel bleibt beim Dateiwechsel an", page.is_visible("#overhangBox"))
        r45, r59, r61 = set_limit(45), set_limit(59), set_limit(61)
        check("Kegel (Mantel 60°): rot bis 59°, ab 61° nicht",
              r45["triangles"] == 32 and r59["triangles"] == 32 and r61["triangles"] == 0)

        results = {}
        for name in ("T-Form.stl", "T-Form gedreht.3mf", "T-Form gespiegelt.3mf"):
            open_file(name)
            results[name] = set_limit(45)
        stl = results["T-Form.stl"]
        check("T-Form: Unterseite des Balkens rot (400 mm²), Auflage nicht",
              stl["triangles"] == 2 and abs(stl["area"] - 400) < 0.01)
        for name in ("T-Form gedreht.3mf", "T-Form gespiegelt.3mf"):
            r = results[name]
            check("%s liefert dasselbe wie die STL" % name,
                  r["triangles"] == stl["triangles"] and abs(r["area"] - stl["area"]) < 0.01
                  and abs(r["totalArea"] - stl["totalArea"]) < 0.01)
        check("Anzeige der roten Fläche", page.inner_text("#overhangStat") == "rot: 4 cm² (17 %)")

        # Umschalten ohne Neuladen
        before = len(loads)
        page.click("#vWire")
        page.click("#vOverhang")
        page.click("#vOverhang")
        page.click("#vWire")
        check("Wechsel Ampel / Gitter / normal lädt die Datei nicht neu", len(loads) == before)
        shot("hell")

        # Vorschaubild bleibt ungefärbt
        page.click("#overhangBelow")
        page.wait_for_timeout(600)
        shot("hell-von-unten")
        view = page.locator("#viewer canvas").screenshot()
        import base64
        red_view = page.evaluate(RED_PIXELS, "data:image/png;base64," + base64.b64encode(view).decode())
        page.click("#vThumb")
        page.wait_for_function("document.querySelector('#toast')?.textContent.includes('Vorschaubild gespeichert')")
        red_thumb = page.evaluate(RED_PIXELS, "/api/thumb?path=" + "T-Form%20gespiegelt.3mf" + "&x=" + str(time.time()))
        check("Ansicht zeigt Rot (%d Pixel), gespeichertes Vorschaubild nicht (%d)" % (red_view, red_thumb),
              red_view > 200 and red_thumb == 0)
        check("Ampel nach dem Vorschaubild weiter an", page.evaluate("window.printManager.overhang.triangles") == 2
              and page.is_visible("#overhangBox"))

        open_file("Teil.gcode")
        check("bei G-Code kein Umschalter", not page.is_visible("#vOverhang") and not page.is_visible("#overhangBox"))

        # 1 Mio. Dreiecke
        open_file("Kugel 1 Mio.stl")
        r = set_limit(45)
        check("Kugel: %d Dreiecke geladen" % big, page.evaluate("window.printManager.viewerStats.triangles") == big)
        timing = page.evaluate("""async () => {
          const r = document.querySelector('#overhangRange');
          const frame = () => new Promise((ok) => requestAnimationFrame(() => ok()));
          let worst = 0, sum = 0;
          for (let d = 20; d <= 80; d += 3) {
            const t = performance.now();
            r.value = d; r.dispatchEvent(new Event('input'));
            await frame();
            const ms = performance.now() - t;
            worst = Math.max(worst, ms); sum += ms;
          }
          // ohne Zeichnen: Auswertung beim Einschalten und Flächenzählung je Reglerschritt
          const m = await import('/static/js/overhang.js');
          const n = window.printManager.viewerStats.triangles;
          const pos = new Float32Array(n * 9);
          for (let i = 0; i < pos.length; i++) pos[i] = Math.random() * 100;
          let t = performance.now();
          const res = m.analyzeOverhang([{ position: pos, index: null, matrix: [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1] }]);
          const analyze = performance.now() - t;
          t = performance.now();
          for (let d = 20; d <= 80; d += 3) m.overhangStats(res, d);
          return { worst, mean: sum / 21, analyze, handler: (performance.now() - t) / 21 };
        }""")
        page.wait_for_function("window.printManager?.overhang?.limit === 80")
        print("       %d Dreiecke: Einschalten %.0f ms, Flächenzählung je Reglerschritt %.1f ms, "
              "Bild nach Schritt im Mittel %.0f ms, höchstens %.0f ms (Software-Grafik ohne GPU)"
              % (big, timing["analyze"], timing["handler"], timing["mean"], timing["worst"]))
        # Kugelkappe unterhalb von 45°: Höhe r·(1 − cos 45°), also 14,6 % der Oberfläche
        share = r["area"] / r["totalArea"] * 100
        check("Kugel bei 45°: %.1f %% rot (erwartet 14,6 %%)" % share, abs(share - 14.6) < 0.5)
        check("Regler bleibt bedienbar (Rechnung je Schritt < 50 ms)", timing["handler"] < 50)

        page.evaluate("localStorage.setItem('print-manager.prefs', JSON.stringify({ theme: 'dark', overhang: 50 }))")
        page.reload()
        page.wait_for_function("document.querySelectorAll('.card').length >= 7")
        open_file("T-Form.stl")
        page.click("#vOverhang")
        check("Grenzwinkel wird gemerkt", page.input_value("#overhangRange") == "50"
              and page.inner_text("#overhangVal") == "50°")
        shot("dunkel")
        page.set_viewport_size({"width": 420, "height": 850})
        page.wait_for_timeout(300)
        wide = page.evaluate("document.documentElement.scrollWidth")
        check("schmal: nichts breiter als der Bildschirm (%d px)" % wide, wide <= 420)
        shot("dunkel-schmal")
        page.evaluate("localStorage.setItem('print-manager.prefs', JSON.stringify({ theme: 'light' }))")
        page.reload()
        page.wait_for_function("document.querySelectorAll('.card').length >= 7")
        open_file("T-Form.stl")
        if not page.is_visible("#overhangBox"):
            page.click("#vOverhang")
        shot("hell-schmal")
        check("keine Fehler im Browser %s" % (errors or ""), not errors)
        browser.close()
    server.shutdown()
    lib.close()


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(str(TMP), ignore_errors=True)
