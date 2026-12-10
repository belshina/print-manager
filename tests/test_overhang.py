"""Überhang-Ampel (M5): Rechnung in static/js/overhang.js, ausgeführt mit Node.js.

Ohne Node.js werden die Tests übersprungen. Der Durchlauf im echten Viewer
(STL gegen 3MF, Achsen, 1 Mio. Dreiecke) steht in tools/check_overhang.py.
"""

import json
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_index import box_mesh as _box_inward

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "print_manager" / "static" / "js" / "overhang.js"
NODE = shutil.which("node")

# Wie models.js: Z-oben-Formate um -90° um X drehen, danach zeigt Y nach oben (spaltenweise 4×4)
Z_UP = [1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1]
IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


# ------------------------------------------------------------------ Testkörper (Z oben, mm)
def box_mesh(sx, sy, sz, ox=0.0, oy=0.0, oz=0.0):
    """Quader mit nach außen zeigenden Dreiecken (box_mesh aus test_index zeigt nach innen)."""
    v, f = _box_inward(sx, sy, sz, ox, oy, oz)
    return v, [(a, c, b) for a, b, c in f]


def cone_on_tip(radius, height, segments=32):
    """Kegel mit der Spitze nach unten auf z = 0, Deckel oben. Dreiecke zeigen nach außen."""
    v = [(0.0, 0.0, 0.0), (0.0, 0.0, float(height))]
    for i in range(segments):
        a = 2 * math.pi * i / segments
        v.append((radius * math.cos(a), radius * math.sin(a), float(height)))
    f = []
    for i in range(segments):
        a, b = 2 + i, 2 + (i + 1) % segments
        f.append((0, b, a))   # Mantel
        f.append((1, a, b))   # Deckel
    return v, f


def t_shape():
    """Steg 10 × 10 × 20 auf der Platte, darauf ein Balken 40 × 10 × 5 (zwei Körper)."""
    v1, f1 = box_mesh(10, 10, 20)
    v2, f2 = box_mesh(40, 10, 5, -15, 0, 20)
    return v1 + v2, f1 + [tuple(i + len(v1) for i in t) for t in f2]


def chamfer_45():
    """Ein einzelnes Dreieck, genau 45° gegen die Senkrechte, nach unten gewandt."""
    return [(0.0, 0.0, 5.0), (0.0, 10.0, 5.0), (10.0, 0.0, 15.0)], [(0, 1, 2)]


def signed_volume(v, f):
    return sum(
        v[a][0] * (v[b][1] * v[c][2] - v[b][2] * v[c][1])
        - v[a][1] * (v[b][0] * v[c][2] - v[b][2] * v[c][0])
        + v[a][2] * (v[b][0] * v[c][1] - v[b][1] * v[c][0])
        for a, b, c in f) / 6


def part(mesh, matrix=Z_UP, indexed=False):
    v, f = mesh
    if indexed:
        return {"position": [c for p in v for c in p], "index": [i for t in f for i in t], "matrix": matrix}
    return {"position": [c for t in f for i in t for c in v[i]], "index": None, "matrix": matrix}


SCRIPT = """
import { analyzeOverhang, overhangStats } from './overhang.mjs';
import { readFileSync } from 'node:fs';
const cases = JSON.parse(readFileSync(0, 'utf8'));
const out = {};
for (const [name, c] of Object.entries(cases)) {
  const r = analyzeOverhang(c.parts.map((p) => ({ ...p, position: Float32Array.from(p.position) })));
  out[name] = { minY: r.minY, triangles: r.triangles };
  for (const limit of c.limits) out[name][limit] = overhangStats(r, limit);
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "Node.js nicht installiert")
class OverhangTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="pm-overhang-"))
        shutil.copy(str(MODULE), str(cls.tmp / "overhang.mjs"))
        (cls.tmp / "run.mjs").write_text(SCRIPT)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(str(cls.tmp), ignore_errors=True)

    def run_cases(self, cases):
        proc = subprocess.run([NODE, str(self.tmp / "run.mjs")], input=json.dumps(cases),
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_bodies_are_closed_and_outward(self):
        for mesh in (box_mesh(20, 20, 20), cone_on_tip(10, 10), t_shape()):
            self.assertGreater(signed_volume(*mesh), 0)

    def test_cube_nothing_red(self):
        r = self.run_cases({"w": {"parts": [part(box_mesh(20, 20, 20))], "limits": [10, 45, 85]}})["w"]
        self.assertEqual(r["triangles"], 12)
        for limit in ("10", "45", "85"):
            self.assertEqual(r[limit]["triangles"], 0)

    def test_cone_on_tip_depends_on_angle(self):
        steep = cone_on_tip(10 * math.tan(math.radians(60)), 10)   # Mantel 60° gegen die Senkrechte
        flat = cone_on_tip(10 * math.tan(math.radians(30)), 10)    # Mantel 30°
        r = self.run_cases({"steil": {"parts": [part(steep)], "limits": [45, 59, 61]},
                            "flach": {"parts": [part(flat)], "limits": [20, 45]}})
        self.assertEqual(r["steil"]["45"]["triangles"], 32)
        self.assertEqual(r["steil"]["59"]["triangles"], 32)
        self.assertEqual(r["steil"]["61"]["triangles"], 0)
        self.assertEqual(r["flach"]["20"]["triangles"], 32)
        self.assertEqual(r["flach"]["45"]["triangles"], 0)

    def test_t_shape_underside_red_bed_not(self):
        r = self.run_cases({
            "t": {"parts": [part(t_shape())], "limits": [45, 85]},
            "indiziert": {"parts": [part(t_shape(), indexed=True)], "limits": [45]},
        })
        t = r["t"]
        self.assertAlmostEqual(t["minY"], 0, places=5)
        # Nur die Unterseite des Balkens (2 Dreiecke, 40 × 10 mm), nicht die Auflage des Stegs
        self.assertEqual(t["45"]["triangles"], 2)
        self.assertAlmostEqual(t["45"]["area"], 400, places=2)
        self.assertEqual(t["85"]["triangles"], 2)
        self.assertEqual(r["indiziert"]["45"], t["45"])

    def test_mirrored_transform_keeps_normals(self):
        # Gespiegelt und danach Z-oben gedreht: die Umlaufrichtung kehrt sich um
        mirrored_z_up = [-1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1]
        r = self.run_cases({"t": {"parts": [part(t_shape())], "limits": [45]},
                            "spiegel": {"parts": [part(t_shape(), mirrored_z_up)], "limits": [45]}})
        self.assertEqual(r["spiegel"]["45"], r["t"]["45"])

    def test_raw_y_up_would_differ(self):
        # Ohne Drehung (Rohdaten, Y als oben gelesen) wäre das Ergebnis ein anderes
        r = self.run_cases({"roh": {"parts": [part(t_shape(), IDENTITY)], "limits": [45]}})
        self.assertNotEqual(r["roh"]["45"]["triangles"], 2)

    def test_exact_45_degree_chamfer_stays_grey_at_45(self):
        r = self.run_cases({"fase": {"parts": [part(chamfer_45())], "limits": [44, 45]}})["fase"]
        self.assertEqual(r["44"]["triangles"], 1)
        self.assertEqual(r["45"]["triangles"], 0)

    def test_bed_tolerance(self):
        # Unterseite 0,04 mm über dem tiefsten Punkt zählt zur Auflage, 0,2 mm nicht
        base = box_mesh(20, 20, 10)
        near = box_mesh(5, 5, 5, 30, 0, 0.04)
        far = box_mesh(5, 5, 5, 30, 0, 0.2)
        r = self.run_cases({"nah": {"parts": [part(base), part(near)], "limits": [45]},
                            "fern": {"parts": [part(base), part(far)], "limits": [45]}})
        self.assertEqual(r["nah"]["45"]["triangles"], 0)
        self.assertEqual(r["fern"]["45"]["triangles"], 2)

    def test_degenerate_triangles_ignored(self):
        v, f = box_mesh(20, 20, 20)
        v = v + [(1.0, 1.0, 10.0)]
        f = f + [(8, 8, 8)]
        r = self.run_cases({"d": {"parts": [part((v, f))], "limits": [10]}})["d"]
        self.assertEqual(r["triangles"], 13)
        self.assertEqual(r["10"]["triangles"], 0)


if __name__ == "__main__":
    unittest.main()
