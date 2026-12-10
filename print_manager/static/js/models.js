// Laden und Darstellen von 3D-Druckdateien mit three.js
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import { OBJLoader } from 'three/addons/loaders/OBJLoader.js';
import { PLYLoader } from 'three/addons/loaders/PLYLoader.js';
import { AMFLoader } from 'three/addons/loaders/AMFLoader.js';
import { GCodeLoader } from 'three/addons/loaders/GCodeLoader.js';
import { unzipSync, strFromU8 } from 'three/addons/libs/fflate.module.js';
import { analyzeOverhang, overhangStats, OVERHANG_DEFAULT, OVERHANG_EPS } from './overhang.js';

export const MODEL_COLOR = 0x4f8cff;
const Z_UP = new Set(['stl', '3mf', 'amf', 'ply']);

function meshMaterial(color = MODEL_COLOR) {
  return new THREE.MeshStandardMaterial({
    color, roughness: 0.55, metalness: 0.05, side: THREE.DoubleSide, flatShading: false,
  });
}

// ------------------------------------------------------------------ 3MF
// Eigener Parser, der auch die "Production Extension" (Bambu Studio / OrcaSlicer:
// Objekte in 3D/Objects/*.model) und verschachtelte Komponenten unterstützt.
const UNIT_SCALE = { micron: 0.001, millimeter: 1, centimeter: 10, meter: 1000, inch: 25.4, foot: 304.8 };

function attrLocal(el, name) {
  for (const a of el.attributes) if (a.localName === name) return a.value;
  return null;
}

function parseTransform(str) {
  const m = new THREE.Matrix4();
  if (!str) return m;
  const v = str.trim().split(/\s+/).map(Number);
  if (v.length !== 12 || v.some(Number.isNaN)) return m;
  m.set(v[0], v[3], v[6], v[9], v[1], v[4], v[7], v[10], v[2], v[5], v[8], v[11], 0, 0, 0, 1);
  return m;
}

export function parse3MF(buffer) {
  const files = unzipSync(new Uint8Array(buffer), {
    filter: (f) => /\.(model|rels)$/i.test(f.name),
  });
  const docs = {};
  const parser = new DOMParser();
  for (const [name, data] of Object.entries(files)) {
    docs['/' + name.replace(/^\/+/, '')] = parser.parseFromString(strFromU8(data), 'application/xml');
  }
  let mainPath = '/3D/3dmodel.model';
  const rels = docs['/_rels/.rels'];
  if (rels) {
    for (const r of rels.getElementsByTagNameNS('*', 'Relationship')) {
      if ((r.getAttribute('Type') || '').endsWith('/3dmodel')) {
        mainPath = '/' + r.getAttribute('Target').replace(/^\/+/, '');
      }
    }
  }
  if (!docs[mainPath]) mainPath = Object.keys(docs).find((k) => k.toLowerCase().endsWith('.model'));
  if (!docs[mainPath]) throw new Error('Kein 3D-Modell in der 3MF-Datei gefunden');

  const mainDoc = docs[mainPath];
  const unit = mainDoc.documentElement.getAttribute('unit') || 'millimeter';
  const scale = UNIT_SCALE[unit] || 1;

  const cache = new Map();
  let triangles = 0;

  function findObject(path, id) {
    const doc = docs[path];
    if (!doc) return null;
    for (const o of doc.getElementsByTagNameNS('*', 'object')) {
      if (o.getAttribute('id') === id) return o;
    }
    return null;
  }

  function buildGeometry(meshEl) {
    const vEls = meshEl.getElementsByTagNameNS('*', 'vertex');
    const verts = new Float32Array(vEls.length * 3);
    for (let i = 0; i < vEls.length; i++) {
      const v = vEls[i];
      verts[i * 3] = +v.getAttribute('x');
      verts[i * 3 + 1] = +v.getAttribute('y');
      verts[i * 3 + 2] = +v.getAttribute('z');
    }
    const tEls = meshEl.getElementsByTagNameNS('*', 'triangle');
    const pos = new Float32Array(tEls.length * 9);
    let p = 0;
    for (const t of tEls) {
      for (const key of ['v1', 'v2', 'v3']) {
        const idx = +t.getAttribute(key) * 3;
        pos[p++] = verts[idx]; pos[p++] = verts[idx + 1]; pos[p++] = verts[idx + 2];
      }
    }
    triangles += tEls.length;
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    g.computeVertexNormals();
    return g;
  }

  // Liefert eine Liste von {geometry, matrix}
  function resolveObject(path, id, depth = 0) {
    const key = path + '#' + id;
    if (cache.has(key)) return cache.get(key);
    if (depth > 16) return [];
    const obj = findObject(path, id);
    const parts = [];
    if (obj) {
      const mesh = obj.getElementsByTagNameNS('*', 'mesh')[0];
      if (mesh && mesh.parentNode === obj) {
        parts.push({ geometry: buildGeometry(mesh), matrix: new THREE.Matrix4() });
      }
      const comps = obj.getElementsByTagNameNS('*', 'components')[0];
      if (comps) {
        for (const c of comps.getElementsByTagNameNS('*', 'component')) {
          const cPath = attrLocal(c, 'path') || path;
          const m = parseTransform(c.getAttribute('transform'));
          for (const sub of resolveObject(cPath.startsWith('/') ? cPath : '/' + cPath, c.getAttribute('objectid'), depth + 1)) {
            parts.push({ geometry: sub.geometry, matrix: m.clone().multiply(sub.matrix) });
          }
        }
      }
    }
    cache.set(key, parts);
    return parts;
  }

  const group = new THREE.Group();
  const material = meshMaterial();
  const build = mainDoc.getElementsByTagNameNS('*', 'build')[0];
  const items = build ? Array.from(build.getElementsByTagNameNS('*', 'item')) : [];
  if (!items.length) {
    for (const o of mainDoc.getElementsByTagNameNS('*', 'object')) {
      items.push({ getAttribute: (n) => (n === 'objectid' ? o.getAttribute('id') : null), attributes: [] });
    }
  }
  for (const item of items) {
    const itemPath = attrLocal(item, 'path') || mainPath;
    const m = parseTransform(item.getAttribute('transform'));
    for (const part of resolveObject(itemPath.startsWith('/') ? itemPath : '/' + itemPath, item.getAttribute('objectid'))) {
      const mesh = new THREE.Mesh(part.geometry, material);
      mesh.matrixAutoUpdate = false;
      mesh.matrix.copy(m.clone().multiply(part.matrix));
      group.add(mesh);
    }
  }
  if (!group.children.length) throw new Error('Die 3MF-Datei enthält keine darstellbaren Netze');
  if (scale !== 1) group.scale.setScalar(scale);
  return { object: group, triangles };
}

// ------------------------------------------------------------------ Laden
function countTriangles(object) {
  let n = 0;
  object.traverse((c) => {
    if (c.isMesh && c.geometry) {
      const g = c.geometry;
      n += g.index ? g.index.count / 3 : (g.attributes.position?.count || 0) / 3;
    }
  });
  return Math.round(n);
}

function styleGcode(group) {
  const kids = group.children;
  const total = Math.max(1, kids.filter((c) => c.material?.name === 'extruded').length - 1);
  const c0 = new THREE.Color(0x2563eb), c1 = new THREE.Color(0xf97316);
  const travel = new THREE.LineBasicMaterial({ color: 0xef4444, transparent: true, opacity: 0.35 });
  let layer = -1;
  for (const c of kids) {
    if (c.material?.name === 'extruded') {
      layer++;
      c.userData.layer = layer;
      c.material = new THREE.LineBasicMaterial({ color: c0.clone().lerp(c1, layer / total) });
    } else {
      c.userData.layer = Math.max(layer, 0);
      c.userData.travel = true;
      c.visible = false;
      c.material = travel;
    }
  }
  group.userData.layerCount = layer + 1;
}

// Begrenzungsrahmen nur der sichtbaren Teile (Leerfahrten des G-Codes ignorieren)
export function visibleBox(root) {
  const box = new THREE.Box3();
  root.updateMatrixWorld(true);
  root.traverseVisible((c) => {
    const g = c.geometry;
    if (!g || !g.attributes?.position?.count) return;
    if (!g.boundingBox) g.computeBoundingBox();
    if (!g.boundingBox.isEmpty()) box.union(g.boundingBox.clone().applyMatrix4(c.matrixWorld));
  });
  return box;
}

export async function parseModel(buffer, ext) {
  ext = ext.toLowerCase();
  let object;
  let triangles = 0;
  const stats = {};
  switch (ext) {
    case 'stl': {
      const g = new STLLoader().parse(buffer);
      // Viele Exporter schreiben Null-Normalen – daher immer neu berechnen
      g.computeVertexNormals();
      const hasColors = !!g.attributes.color && g.hasColors;
      const mat = meshMaterial();
      if (hasColors) { mat.vertexColors = true; mat.color.set(0xffffff); }
      object = new THREE.Mesh(g, mat);
      break;
    }
    case 'obj': {
      object = new OBJLoader().parse(new TextDecoder().decode(buffer));
      object.traverse((c) => {
        if (c.isMesh) {
          if (!c.geometry.attributes.normal) c.geometry.computeVertexNormals();
          c.material = meshMaterial();
        }
      });
      break;
    }
    case 'ply': {
      const g = new PLYLoader().parse(buffer);
      if (!g.attributes.normal) g.computeVertexNormals();
      const mat = meshMaterial();
      if (g.attributes.color) { mat.vertexColors = true; mat.color.set(0xffffff); }
      object = g.index || g.attributes.position.count % 3 === 0
        ? new THREE.Mesh(g, mat)
        : new THREE.Points(g, new THREE.PointsMaterial({ size: 0.5, color: MODEL_COLOR }));
      break;
    }
    case 'amf': {
      object = new AMFLoader().parse(buffer);
      object.traverse((c) => { if (c.isMesh) c.material = meshMaterial(); });
      break;
    }
    case '3mf': {
      // Dreiecke werden – wie im Server-Index – je Platzierung gezählt (countTriangles)
      object = parse3MF(buffer).object;
      break;
    }
    case 'gcode': case 'gco': case 'g': {
      const loader = new GCodeLoader();
      loader.splitLayer = true;
      object = loader.parse(new TextDecoder().decode(buffer));
      styleGcode(object);
      stats.layers = object.userData.layerCount;
      break;
    }
    default:
      throw new Error('Für dieses Format gibt es keine 3D-Vorschau');
  }
  const root = new THREE.Group();
  root.add(object);
  if (Z_UP.has(ext)) object.rotation.x = -Math.PI / 2;
  root.updateMatrixWorld(true);

  const box = visibleBox(root);
  if (box.isEmpty()) throw new Error('Die Datei enthält keine Geometrie');
  const size = box.getSize(new THREE.Vector3());
  // Modell auf die Bauplatte stellen und mittig ausrichten
  const center = box.getCenter(new THREE.Vector3());
  object.position.x -= center.x;
  object.position.z -= center.z;
  object.position.y -= box.min.y;
  root.updateMatrixWorld(true);
  stats.triangles = triangles || countTriangles(root);
  // Druckerkoordinaten: X, Y (Tiefe), Z (Höhe)
  stats.size = { x: size.x, y: size.z, z: size.y };
  root.userData.isGcode = ext === 'gcode' || ext === 'gco' || ext === 'g';
  return { object: root, stats };
}

export async function fetchModel(path, ext, signal) {
  const res = await fetch('/api/file?path=' + encodeURIComponent(path), { signal });
  if (!res.ok) throw new Error('Datei konnte nicht geladen werden (' + res.status + ')');
  const buf = await res.arrayBuffer();
  return parseModel(buf, ext);
}

export function disposeObject(obj) {
  obj.traverse((c) => {
    c.geometry?.dispose();
    const mats = Array.isArray(c.material) ? c.material : c.material ? [c.material] : [];
    mats.forEach((m) => m.dispose());
  });
}

function addLights(scene) {
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8899aa, 1.6));
  const key = new THREE.DirectionalLight(0xffffff, 2.2);
  key.position.set(1, 2, 1.5);
  scene.add(key);
  const fill = new THREE.DirectionalLight(0xffffff, 0.8);
  fill.position.set(-1.5, 0.5, -1);
  scene.add(fill);
}

function frameCamera(camera, object, controls, fromBelow = false) {
  const box = visibleBox(object);
  const sphere = box.getBoundingSphere(new THREE.Sphere());
  const r = Math.max(sphere.radius, 0.001);
  const dist = r / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2)) * 1.05;
  const dir = new THREE.Vector3(1, fromBelow ? -0.85 : 0.85, 1.25).normalize();
  camera.position.copy(sphere.center).addScaledVector(dir, dist);
  camera.near = dist / 100;
  camera.far = dist * 100;
  camera.updateProjectionMatrix();
  camera.lookAt(sphere.center);
  if (controls) {
    controls.target.copy(sphere.center);
    controls.update();
  }
  return r;
}

// ------------------------------------------------------------------ Überhang-Ampel
const OVERHANG_RED = 0xdc2626;
const OVERHANG_BASE = 0xb8bec8;

// Alle Dreiecksnetze unterhalb von root, mit Transformation relativ zu root.
// Ergebnis der Rechnung: Y oben, Millimeter, wie auf der Bauplatte im Viewer.
function overhangParts(root) {
  root.updateMatrixWorld(true);
  const inv = root.matrixWorld.clone().invert();
  const parts = [];
  root.traverse((c) => {
    if (!c.isMesh || c.userData.overhang) return;
    const g = c.geometry;
    const pos = g?.attributes?.position;
    if (!pos || !pos.count) return;
    if (!g.index && pos.count % 3) return;
    let position = pos.array;
    if (pos.isInterleavedBufferAttribute || pos.itemSize !== 3) {
      position = new Float32Array(pos.count * 3);
      for (let i = 0; i < pos.count; i++) {
        position[i * 3] = pos.getX(i); position[i * 3 + 1] = pos.getY(i); position[i * 3 + 2] = pos.getZ(i);
      }
    }
    const m = inv.clone().multiply(c.matrixWorld);
    parts.push({ position, index: g.index ? g.index.array : null, matrix: m.elements });
  });
  return parts;
}

function overhangMaterial(limit) {
  const mat = new THREE.MeshStandardMaterial({
    color: OVERHANG_BASE, roughness: 0.7, metalness: 0, side: THREE.DoubleSide, flatShading: true,
  });
  const red = new THREE.Color(OVERHANG_RED);
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.overhangLimit = limit;
    shader.uniforms.overhangColor = { value: red };
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nattribute float overhang;\nvarying float vOverhang;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvOverhang = overhang;');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', '#include <common>\nuniform float overhangLimit;\nuniform vec3 overhangColor;\nvarying float vOverhang;')
      .replace('#include <color_fragment>',
        // Leuchtanteil, damit die Unterseite auch ohne Licht von unten kräftig rot bleibt
        `#include <color_fragment>\nif (vOverhang > overhangLimit + ${OVERHANG_EPS.toFixed(4)}) {\n`
        + '  diffuseColor.rgb = overhangColor;\n  totalEmissiveRadiance += overhangColor * 0.45;\n}');
  };
  mat.customProgramCacheKey = () => 'overhang';
  return mat;
}

function buildOverhangMesh(root, limit) {
  const result = analyzeOverhang(overhangParts(root));
  const n = result.triangles;
  const perVertex = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) perVertex[i * 3] = perVertex[i * 3 + 1] = perVertex[i * 3 + 2] = result.angles[i];
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(result.positions, 3));
  g.setAttribute('overhang', new THREE.BufferAttribute(perVertex, 1));
  const mesh = new THREE.Mesh(g, overhangMaterial(limit));
  mesh.userData.overhang = true;
  mesh.visible = false;
  return { mesh, result };
}

// ------------------------------------------------------------------ Vorschaubilder
export class ThumbnailRenderer {
  constructor(size = 360) {
    this.size = size;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(1);
    this.renderer.setSize(size, size, false);
    this.scene = new THREE.Scene();
    addLights(this.scene);
    this.camera = new THREE.PerspectiveCamera(30, 1, 0.1, 1000);
  }

  async render(object) {
    this.scene.add(object);
    frameCamera(this.camera, object);
    this.renderer.setClearColor(0x000000, 0);
    this.renderer.render(this.scene, this.camera);
    this.scene.remove(object);
    return new Promise((resolve) => this.renderer.domElement.toBlob(resolve, 'image/png'));
  }
}

// ------------------------------------------------------------------ Interaktiver Viewer
export class Viewer {
  constructor(container) {
    this.container = container;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    container.appendChild(this.renderer.domElement);
    this.scene = new THREE.Scene();
    addLights(this.scene);
    this.camera = new THREE.PerspectiveCamera(35, 1, 0.1, 10000);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.12;
    this.object = null;
    this.grid = null;
    this.wireframe = false;
    this.showTravel = false;
    this.overhang = false;
    this._overhang = null;
    this._overhangLimit = { value: OVERHANG_DEFAULT };
    this._ro = new ResizeObserver(() => this.resize());
    this._ro.observe(container);
    this._raf = null;
    this.resize();
    this._loop = () => {
      this._raf = requestAnimationFrame(this._loop);
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
    };
    this._loop();
  }

  resize() {
    const w = this.container.clientWidth || 1;
    const h = this.container.clientHeight || 1;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  clear() {
    this._overhang = null; // Netz hängt am Objekt und wird mit ihm freigegeben
    if (this.object) {
      this.scene.remove(this.object);
      disposeObject(this.object);
      this.object = null;
    }
    if (this.grid) {
      this.scene.remove(this.grid);
      this.grid.geometry.dispose();
      this.grid.material.dispose();
      this.grid = null;
    }
  }

  setObject(object) {
    this.clear();
    this.object = object;
    this.scene.add(object);
    const box = visibleBox(object);
    const size = box.getSize(new THREE.Vector3());
    const extent = Math.max(size.x, size.z, 10);
    // Raster im 10-mm-Abstand, auf die Modellgröße gerundet
    const step = extent > 400 ? 50 : 10;
    const gridSize = Math.ceil((extent * 1.4) / step) * step;
    this.grid = new THREE.GridHelper(gridSize, gridSize / step, 0x888888, 0x444444);
    this.grid.material.transparent = true;
    this.grid.material.opacity = 0.35;
    this.scene.add(this.grid);
    this.applyWireframe();
    this.applyOverhang();
    this.resetView();
  }

  resetView(fromBelow = false) {
    if (this.object) frameCamera(this.camera, this.object, this.controls, fromBelow);
  }

  setWireframe(on) { this.wireframe = on; this.applyWireframe(); }

  applyWireframe() {
    this.object?.traverse((c) => { if (c.isMesh) c.material.wireframe = this.wireframe; });
  }

  // Ampel nur für Dreiecksnetze, nicht für G-Code und Punktwolken
  canOverhang() {
    if (!this.object || this.object.userData.isGcode) return false;
    let mesh = false;
    this.object.traverse((c) => { if (c.isMesh && !c.userData.overhang) mesh = true; });
    return mesh;
  }

  setOverhang(on) { this.overhang = on; this.applyOverhang(); }

  applyOverhang() {
    const on = this.overhang && this.canOverhang();
    if (on && !this._overhang) {
      this._overhang = buildOverhangMesh(this.object, this._overhangLimit);
      this.object.add(this._overhang.mesh);
      this._overhang.mesh.material.wireframe = this.wireframe;
    }
    if (!this._overhang) return;
    this.object.traverse((c) => {
      if (c.isMesh) c.visible = c.userData.overhang ? on : !on;
    });
  }

  setOverhangLimit(deg) { this._overhangLimit.value = deg; }

  // Rote Dreiecke und Flächen (mm²) für den aktuellen Grenzwinkel, null ohne Ampel
  overhangStats() {
    if (!this._overhang || !this.overhang) return null;
    return overhangStats(this._overhang.result, this._overhangLimit.value);
  }

  setTravel(on) {
    this.showTravel = on;
    this.setLayer(this._layer ?? Infinity);
  }

  setLayer(maxLayer) {
    this._layer = maxLayer;
    this.object?.traverse((c) => {
      if (c.userData.layer === undefined) return;
      const inRange = c.userData.layer <= maxLayer;
      c.visible = inRange && (!c.userData.travel || this.showTravel);
    });
  }

  // Das Vorschaubild zeigt immer die normale Ansicht, auch wenn die Ampel an ist
  screenshot() {
    const overhang = this.overhang;
    if (overhang) this.setOverhang(false);
    this.renderer.render(this.scene, this.camera);
    const url = this.renderer.domElement.toDataURL('image/png');
    if (overhang) this.setOverhang(true);
    return url;
  }

  dispose() {
    cancelAnimationFrame(this._raf);
    this._ro.disconnect();
    this.clear();
    this.controls.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}
