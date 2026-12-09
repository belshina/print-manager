"""Vergleicht die serverseitig berechneten Maße (Index) mit denen des Viewers.

Erzeugt eine Testbibliothek (STL binär/ASCII, 3MF mit mehreren Objekten,
Drehung, Einheiten und Production Extension, OBJ), startet den Server auf
einem freien Port und liest per Playwright/Chromium die Viewer-Maße aus.

    python3 tools/compare_viewer_dims.py [ORDNER]

Ohne ORDNER wird die Testbibliothek verwendet. Benötigt Node.js und Playwright.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="pm-compare-")
for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data")):
    os.environ[var] = os.path.join(TMP, sub)
sys.path.insert(0, str(ROOT))

from print_manager.config import Config  # noqa: E402
from print_manager.server import AppState, create_server  # noqa: E402
from tests.test_index import (NS, ROT_Z_90, box_mesh, mesh_xml, multi_object_3mf,  # noqa: E402
                              write_3mf, write_ascii_stl, write_binary_stl)


def make_library(root: Path):
    write_binary_stl(root / "binaer_verschoben.stl", *box_mesh(12.5, 33, 7.25, -40, 13, 5))
    write_ascii_stl(root / "ascii.stl", *box_mesh(10, 20, 30))
    multi_object_3mf(root / "mehrere_objekte_gedreht.3mf", designer="Test")
    v, f = box_mesh(1, 2, 3)
    write_3mf(root / "zentimeter_verschachtelt.3mf",
              '<model unit="centimeter" %s><resources><object id="1" type="model">%s</object>'
              '<object id="2" type="model"><components><component objectid="1" transform="2 0 0 0 2 0 0 0 2 0 0 0"/>'
              '</components></object></resources><build><item objectid="2" transform="%s"/></build></model>'
              % (NS, mesh_xml(v, f), ROT_Z_90))
    v, f = box_mesh(30, 20, 10)
    (root / "y_oben.obj").write_text("".join("v %r %r %r\n" % x for x in v)
                                     + "".join("f %d %d %d\n" % tuple(i + 1 for i in t) for t in f))


def main():
    if len(sys.argv) > 1:
        lib_root = Path(sys.argv[1]).resolve()
    else:
        lib_root = Path(TMP) / "bibliothek"
        lib_root.mkdir()
        make_library(lib_root)
    state = AppState(Config(Path(TMP) / "config.json"))
    server = create_server(state, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.open_library(str(lib_root), save=False)
    while not state.library.last_scan:
        time.sleep(0.05)
    url = "http://127.0.0.1:%d/" % server.server_address[1]
    proc = subprocess.run(["node", str(ROOT / "tools" / "viewer_dims.mjs"), url],
                          capture_output=True, text=True, timeout=600)
    server.shutdown()
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        return 2
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    worst = 0.0
    bad = 0
    print("%-36s %-26s %-26s %8s %s" % ("Datei", "Server (Index) mm", "Viewer mm", "max. Δ", "Dreiecke S/V"))
    for r in data["results"]:
        if "error" in r or not r.get("server"):
            print("%-36s FEHLER: %s" % (r["path"], r.get("error", "keine Server-Maße")))
            bad += 1
            continue
        delta = max(abs(a - b) for a, b in zip(r["server"], r["viewer"]))
        worst = max(worst, delta)
        fmt = lambda d: " × ".join("%.2f" % x for x in d)  # noqa: E731
        tri_ok = "" if r["serverTriangles"] == r["viewerTriangles"] else "  ≠"
        print("%-36s %-26s %-26s %8.4f %s/%s%s" % (r["path"][:36], fmt(r["server"]), fmt(r["viewer"]), delta,
                                                 r["serverTriangles"], r["viewerTriangles"], tri_ok))
        if delta > 0.01 or tri_ok:
            bad += 1
    if data["errors"]:
        print("Browser-Fehler:", data["errors"])
        bad += 1
    print("\nGrößte Abweichung: %.4f mm – %s" % (worst, "OK" if not bad else "%d Abweichung(en)" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
