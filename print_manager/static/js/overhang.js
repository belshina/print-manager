// Überhang-Ampel: Neigung jedes Dreiecks gegen die Senkrechte.
// Reines JavaScript ohne three.js, damit die Rechnung auch ohne Browser prüfbar ist.
//
// Winkel: 0° = senkrechte Wand, 90° = waagerechte Decke (Fläche zeigt nach unten).
// Nach oben zeigende Flächen bekommen einen negativen Winkel und sind nie rot.
// Oben ist +Y (three.js); gerechnet wird mit fertig transformierten Weltkoordinaten.

export const OVERHANG_DEFAULT = 45;
export const OVERHANG_MIN = 10;
export const OVERHANG_MAX = 85;
// Rot erst, wenn der Winkel den Grenzwert um mehr als EPS überschreitet: Eine 45°-Fase
// bleibt bei 45° grau, auch wenn Rundung beim Export sie auf 45,0001° bringt.
export const OVERHANG_EPS = 0.01;
// Auflagefläche: alle drei Punkte höchstens so weit über dem tiefsten Punkt (mm)
export const BED_TOLERANCE = 0.05;
// Kennwert für Dreiecke, die nie rot werden (Auflage, entartet)
const NEVER = -1000;

const RAD2DEG = 180 / Math.PI;

export function isOverhang(angle, limit) {
  return angle > limit + OVERHANG_EPS;
}

function determinant3(m) {
  // m: 4×4-Matrix spaltenweise (wie Matrix4.elements in three.js)
  return m[0] * (m[5] * m[10] - m[9] * m[6])
    - m[4] * (m[1] * m[10] - m[9] * m[2])
    + m[8] * (m[1] * m[6] - m[5] * m[2]);
}

/**
 * parts: [{ position: Float32Array (x,y,z je Punkt), index: Array|null, matrix: 16 Zahlen spaltenweise }]
 * Liefert die Dreiecke in Weltkoordinaten (ohne Index, Umlaufrichtung korrigiert), je Dreieck
 * Winkel und Fläche sowie die Höhe der Auflage.
 */
export function analyzeOverhang(parts, tolerance = BED_TOLERANCE) {
  let total = 0;
  for (const p of parts) total += Math.floor((p.index ? p.index.length : p.position.length / 3) / 3);
  const positions = new Float32Array(total * 9);
  const angles = new Float32Array(total);
  const areas = new Float32Array(total);

  let t = 0;
  for (const p of parts) {
    const m = p.matrix;
    // Gespiegelte Transformation dreht die Umlaufrichtung um: Punkte 2 und 3 tauschen
    const flip = determinant3(m) < 0;
    const src = p.position;
    const idx = p.index;
    const n = Math.floor((idx ? idx.length : src.length / 3) / 3);
    for (let i = 0; i < n; i++, t++) {
      for (let k = 0; k < 3; k++) {
        const kk = flip && k ? 3 - k : k;
        const vi = idx ? idx[i * 3 + kk] : i * 3 + kk;
        const x = src[vi * 3], y = src[vi * 3 + 1], z = src[vi * 3 + 2];
        const o = t * 9 + k * 3;
        positions[o] = m[0] * x + m[4] * y + m[8] * z + m[12];
        positions[o + 1] = m[1] * x + m[5] * y + m[9] * z + m[13];
        positions[o + 2] = m[2] * x + m[6] * y + m[10] * z + m[14];
      }
    }
  }

  let minY = Infinity;
  for (let i = 1; i < positions.length; i += 3) if (positions[i] < minY) minY = positions[i];
  const bed = minY + tolerance;

  for (let i = 0; i < total; i++) {
    const o = i * 9;
    const ax = positions[o], ay = positions[o + 1], az = positions[o + 2];
    const ux = positions[o + 3] - ax, uy = positions[o + 4] - ay, uz = positions[o + 5] - az;
    const vx = positions[o + 6] - ax, vy = positions[o + 7] - ay, vz = positions[o + 8] - az;
    // Normale aus den Dreieckspunkten (Kreuzprodukt), nicht aus Vertex-Normalen
    const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    const len = Math.sqrt(nx * nx + ny * ny + nz * nz);
    areas[i] = len / 2;
    if (!(len > 1e-12)) { angles[i] = NEVER; continue; }
    if (ay <= bed && positions[o + 4] <= bed && positions[o + 7] <= bed) { angles[i] = NEVER; continue; }
    const s = Math.max(-1, Math.min(1, -ny / len));
    angles[i] = Math.asin(s) * RAD2DEG;
  }
  return { positions, angles, areas, minY, triangles: total };
}

// Rote Dreiecke und Fläche für einen Grenzwinkel
export function overhangStats(result, limit) {
  const { angles, areas } = result;
  let triangles = 0, area = 0, totalArea = 0;
  const cut = limit + OVERHANG_EPS;
  for (let i = 0; i < angles.length; i++) {
    totalArea += areas[i];
    if (angles[i] > cut) { triangles++; area += areas[i]; }
  }
  return { triangles, area, totalArea };
}
