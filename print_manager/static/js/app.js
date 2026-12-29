// Print Manager – Oberfläche
import { fetchModel, ThumbnailRenderer, Viewer, disposeObject } from './models.js';
import { Dupes } from './dupes.js';
import { PrintHistory, fmtPrintDate } from './history.js';
import { Queue, queueLabel } from './queue.js';
import { Designer } from './designer.js';
import { Downloads } from './downloads.js';
import { SystemPanel } from './system.js';

const $ = (sel) => document.querySelector(sel);
const PREFS_KEY = 'print-manager.prefs';

const state = {
  info: null,
  files: [],
  view: [],
  tags: [],
  materials: [],
  current: -1,
  thumbVersion: new Map(),
  prefs: Object.assign(
    { kind: '', folder: '', rating: '0', printed: '', result: '', material: '', tag: '', sort: 'name', tile: 210, theme: 'auto', fit: ['', '', ''], overhang: 45 },
    JSON.parse(localStorage.getItem(PREFS_KEY) || '{}'),
  ),
};

// ------------------------------------------------------------------ Hilfen
async function api(path, opts = {}) {
  const init = { ...opts, headers: { ...(opts.headers || {}) } };
  if (init.method && init.method !== 'GET') init.headers['X-Print-Manager'] = '1';
  if (opts.json !== undefined) {
    init.body = JSON.stringify(opts.json);
    init.headers['Content-Type'] = 'application/json';
    delete init.json;
  }
  const res = await fetch(path, init);
  const ct = res.headers.get('Content-Type') || '';
  const data = ct.includes('json') ? await res.json() : null;
  if (!res.ok) throw new Error((data && data.error) || res.statusText);
  return data;
}

const enc = encodeURIComponent;
const fileUrl = (f, extra = '') => '/api/file?path=' + enc(f.path) + extra;
const thumbUrl = (f) => `/api/thumb?path=${enc(f.path)}&v=${f.mtime}-${f.size}-${state.thumbVersion.get(f.path) || 0}`;

function fmtSize(b) {
  if (b < 1024) return b + ' B';
  const u = ['KB', 'MB', 'GB'];
  let i = -1;
  do { b /= 1024; i++; } while (b >= 1024 && i < u.length - 1);
  return b.toLocaleString('de-DE', { maximumFractionDigits: b < 10 ? 1 : 0 }) + ' ' + u[i];
}
const fmtDate = (s) => new Date(s * 1000).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
const fmtMM = (v) => v.toLocaleString('de-DE', { maximumFractionDigits: 1 });

function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c != null) e.append(c);
  return e;
}

let toastTimer;
function toast(msg, error = false, button = null) {
  const t = $('#toast');
  t.replaceChildren(msg);
  if (button) t.append(el('button', { onclick: () => { t.classList.add('hidden'); button.action(); } }, button.label));
  t.className = 'toast' + (error ? ' error' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add('hidden'), button ? 8000 : error ? 5000 : 2500);
}

function savePrefs() { localStorage.setItem(PREFS_KEY, JSON.stringify(state.prefs)); }

function starsEl(rating) {
  const r = el('span', { class: 'rating', title: rating ? rating + ' von 5 Sternen' : 'Unbewertet' });
  for (let i = 1; i <= 5; i++) r.append(el('span', { class: i <= rating ? 'on' : '' }, '★'));
  return r;
}

// ------------------------------------------------------------------ Design (Hell / Dunkel / Automatisch)
const THEMES = {
  auto: { next: 'light', label: 'Automatisch (wie System)',
    icon: '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 0 0 16z" fill="currentColor"/>' },
  light: { next: 'dark', label: 'Hell',
    icon: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>' },
  dark: { next: 'auto', label: 'Dunkel',
    icon: '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>' },
};

function applyTheme() {
  const t = THEMES[state.prefs.theme] ? state.prefs.theme : 'auto';
  if (t === 'auto') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = t;
  $('#themeIco').innerHTML = THEMES[t].icon;
  $('#themeBtn').title = `Design: ${THEMES[t].label} – klicken für ${THEMES[THEMES[t].next].label}`;
}

// ------------------------------------------------------------------ Laden
async function loadState() {
  state.info = await api('/api/state');
  const lib = state.info.library;
  let shown = lib || 'Kein Speicherort gewählt';
  if (lib && state.info.home && (lib === state.info.home || lib.startsWith(state.info.home + '/'))) {
    shown = '~' + lib.slice(state.info.home.length);
  }
  if (shown.length > 48) shown = '…' + shown.slice(-47);
  $('#libraryPath').textContent = shown;
  $('#libraryBtn').title = lib ? lib + '\n(klicken zum Ändern)' : 'Speicherort wählen';
  $('#libraryBtn').disabled = !state.info.local;
  $('#quitBtn').classList.toggle('hidden', !state.info.local);
  $('#settingsBtn').classList.toggle('hidden', !state.info.local);
  updatePrinterLabels();
  designer.updateButton();
  downloads.updateButton();
  const status = $('#status');
  if (state.info.error) {
    status.textContent = state.info.error;
    status.className = 'status error';
  } else {
    status.className = 'status hidden';
  }
  $('#welcome').classList.toggle('hidden', !!lib);
  $('#toolbar').classList.toggle('hidden', !lib);
  return state.info;
}

let pollTimer;
async function loadFiles() {
  if (!state.info?.library) { state.files = []; render(); return; }
  const data = await api('/api/files');
  state.files = data.files;
  state.tags = data.tags;
  state.materials = data.materials || [];
  state.scanning = data.scanning;
  fillFilters();
  render();
  queue.refresh();
  clearTimeout(pollTimer);
  if (data.scanning) { pollProgress(); return; }
  loadDupes();
  if (!state.info.error) $('#status').className = 'status hidden';
}

// M1: Fortschritt des Index-Laufs anzeigen, Liste regelmäßig auffrischen
let lastFilesReload = 0;
async function pollProgress() {
  clearTimeout(pollTimer);
  let info;
  try { info = await api('/api/state'); } catch { pollTimer = setTimeout(pollProgress, 2000); return; }
  state.info = { ...state.info, ...info };
  const status = $('#status');
  const p = info.progress || { phase: 'idle' };
  if (info.scanning) {
    status.className = 'status';
    if (p.phase === 'index' && p.total) {
      const pct = Math.floor((p.done / p.total) * 100);
      status.replaceChildren(
        el('div', {}, `Index wird erstellt: ${p.done} von ${p.total} Dateien (${pct} %)`,
          el('span', { class: 'sub' }, p.current ? ' – ' + p.current : '')),
        el('div', { class: 'progress' }, el('div', { style: `width:${pct}%` })));
    } else {
      status.textContent = `Ordner wird eingelesen … ${p.done ? p.done + ' Dateien gefunden' : ''}`;
    }
    if (Date.now() - lastFilesReload > 4000) {
      lastFilesReload = Date.now();
      api('/api/files').then((d) => { state.files = d.files; state.tags = d.tags; fillFilters(); render(); }).catch(() => {});
    }
    pollTimer = setTimeout(pollProgress, 700);
  } else {
    const r = info.last_index;
    if (r && r.errors) {
      status.className = 'status';
      status.textContent = `Index fertig: ${r.computed} ausgewertet, ${r.errors} Datei(en) fehlerhaft (siehe Detailansicht).`;
    } else if (!info.error) {
      status.className = 'status hidden';
    }
    await loadFilesQuiet();
  }
}

async function loadFilesQuiet() {
  const data = await api('/api/files');
  state.files = data.files;
  state.tags = data.tags;
  state.materials = data.materials || [];
  state.scanning = data.scanning;
  fillFilters();
  render();
  queue.refresh();
  await loadDupes();
}

// M3: Dubletten-Ansicht
const loadDupes = () => dupes.load().catch((err) => console.warn('Dubletten:', err));
const dupes = new Dupes({
  $, el, api, toast, state, fmtDate, fmtSize, starsEl,
  fmtDims: (d) => fmtDims(d),
  loadThumb: (card) => loadThumb(card),
  reload: () => loadFilesQuiet(),
  openFiles: (files, index) => openFiles(files, index),
});

// Detailansicht für eine eigene Liste (Dubletten-Gruppe, Warteschlange); print: gleich „Druck eintragen“ öffnen
async function openFiles(files, index, print = false) {
  state.compare = true;
  state.view = files;
  await openDetail(index);
  if (print && isCurrent(files[index])) printHistory.openForm(null);
}

// M4: Druckhistorie mit Foto
const printHistory = new PrintHistory({
  $, el, api, toast,
  currentFile: () => currentFile(),
  applyMeta: (f, meta, materials) => applyMeta(f, meta, materials),
  materials: () => state.materials,
  local: () => !!state.info?.local,
});

// M6: Warteschlange „Als Nächstes drucken“
const queue = new Queue({
  $, el, api, toast, state, fmtDims: (d) => fmtDims(d),
  currentFile: () => currentFile(),
  applyMeta: (f, meta) => applyMeta(f, meta),
  materials: () => state.materials,
  loadThumb: (card) => loadThumb(card),
  openFiles: (files, index, print) => openFiles(files, index, print),
  closeOtherViews: () => { if (dupes.open) dupes.toggle(false); if (designer.open) designer.toggle(false); if (downloads.open) downloads.toggle(false); },
});

// M7: Eigene Teile aus print-designer
function shortPath(p) {
  const home = state.info?.home;
  return home && (p === home || p.startsWith(home + '/')) ? '~' + p.slice(home.length) : p;
}
async function saveDesigner(path) {
  const res = await api('/api/settings', { method: 'POST', json: { designer: path } });
  state.info.designer = res.designer;
  return res;
}
const designer = new Designer({
  $, el, api, toast, state, fmtSize, shortPath, saveDesigner,
  reload: () => loadFilesQuiet(),
  openFiles: (files, index) => openFiles(files, index),
  openSettings: (focus) => openSettings(focus),
  closeOtherViews: () => { if (dupes.open) dupes.toggle(false); if (queue.open) queue.toggle(false); if (downloads.open) downloads.toggle(false); },
});

// M9: Downloads übernehmen
const downloads = new Downloads({
  $, el, api, toast, state, fmtSize, shortPath, fmtDims: (d) => fmtDims(d),
  reload: () => loadFilesQuiet(),
  openFiles: (files, index) => openFiles(files, index),
  openSettings: (focus) => openSettings(focus),
  closeOtherViews: () => { if (dupes.open) dupes.toggle(false); if (queue.open) queue.toggle(false); if (designer.open) designer.toggle(false); },
});

// M8: Programm (Aktualisieren, Pull Request testen, Autostart)
const sysPanel = new SystemPanel({
  $, el, api, toast, state, shortPath,
  flushNotes: () => flushNotes(),
  openSettings: (focus) => openSettings(focus),
});

function openSettings(focus = '#prName') {
  const pr = state.info.printer;
  $('#prName').value = pr.name; $('#prX').value = pr.x; $('#prY').value = pr.y; $('#prZ').value = pr.z;
  $('#dsPath').value = shortPath(state.info.designer || '');
  const dl = state.info.downloads || {};
  $('#dlWatch').checked = dl.watch !== false;
  $('#dlNotify').checked = dl.notify !== false;
  $('#dlPath').value = shortPath(dl.folder || '');
  $('#dlPath').placeholder = dl.detected ? shortPath(dl.detected) + ' (erkannt)' : '~/Downloads';
  $('#indexHint').textContent = state.info.index_file
    ? 'Index (jederzeit neu erzeugbar): ' + state.info.index_file : '';
  $('#settings').classList.remove('hidden');
  sysPanel.render();
  if (state.info.local) sysPanel.load();
  $(focus).focus();
}

function fillFilters() {
  // Gespeicherte Auswahl, die es in dieser Sammlung nicht (mehr) gibt, verwerfen. Sonst bliebe der Filter
  // unsichtbar aktiv („Alle Ordner“ angezeigt, aber gefiltert) und es erschiene keine Datei.
  if (state.files.length && !state.scanning) dropStaleFilters();
  const folders = [...new Set(state.files.map((f) => f.dir.split('/')[0]).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'de'));
  const fSel = $('#folderFilter');
  fSel.replaceChildren(el('option', { value: '' }, 'Alle Ordner'),
    ...folders.map((d) => el('option', { value: d }, d)));
  fSel.value = folders.includes(state.prefs.folder) ? state.prefs.folder : '';
  const mSel = $('#materialFilter');
  mSel.replaceChildren(el('option', { value: '' }, 'Jedes Material'),
    ...state.materials.map((m) => el('option', { value: m }, m)));
  mSel.value = state.materials.includes(state.prefs.material) ? state.prefs.material : '';
  const tSel = $('#tagFilter');
  tSel.replaceChildren(el('option', { value: '' }, 'Alle Tags'),
    ...state.tags.map((t) => el('option', { value: t }, '# ' + t)));
  tSel.value = state.tags.includes(state.prefs.tag) ? state.prefs.tag : '';
  $('#tagList').replaceChildren(...state.tags.map((t) => el('option', { value: t })));
}

function dropStaleFilters() {
  const p = state.prefs;
  const folders = new Set(state.files.map((f) => f.dir.split('/')[0]).filter(Boolean));
  const lower = (list) => new Set(list.map((v) => v.toLowerCase()));
  let changed = false;
  const drop = (key, ok) => { if (p[key] && !ok) { p[key] = ''; changed = true; } };
  drop('folder', folders.has(p.folder));
  drop('material', lower(state.materials).has((p.material || '').toLowerCase()));
  drop('tag', lower(state.tags).has((p.tag || '').toLowerCase()));
  if (changed) savePrefs();
}

const FILTER_DEFAULTS = { kind: '', folder: '', rating: '0', printed: '', result: '', material: '', tag: '', fit: ['', '', ''] };
function resetFilters() {
  Object.assign(state.prefs, JSON.parse(JSON.stringify(FILTER_DEFAULTS)));
  savePrefs();
  location.reload();
}

// ------------------------------------------------------------------ Filtern & Sortieren
// M2 – gleiche Logik wie print_manager/finder.py
function searchText(f) {
  const m = f.meta, x = f.index || {};
  return [f.path, m.notes, m.tags.join(' '), x.title, x.designer, x.description,
    ...(m.prints || []).flatMap((e) => [e.material, e.note]), m.queue?.material, m.queue?.note]
    .filter(Boolean).join(' ').toLowerCase();
}

function parseBox(vals) {
  const nums = vals.map((v) => parseFloat(String(v).replace(',', '.')));
  return nums.every((n) => n > 0) ? nums : null;
}

// Passt dims in box? Ausrichtung egal (90°-Drehungen): sortierte Kanten vergleichen.
function fitsIn(dims, box) {
  if (!dims || !box || dims.some((d) => d == null)) return false;
  const a = [...dims].sort((x, y) => x - y), b = [...box].sort((x, y) => x - y);
  return a.every((d, i) => d <= b[i] + 1e-6);
}

const printerBox = () => {
  const pr = state.info?.printer;
  return pr ? [pr.x, pr.y, pr.z] : null;
};
const tooBig = (f) => !!(f.index?.dims && printerBox() && !fitsIn(f.index.dims, printerBox()));
const fmtDims = (d) => d.map(fmtMM).join(' × ') + ' mm';

function updatePrinterLabels() {
  const pr = state.info?.printer;
  if (pr) $('#toobigOpt').textContent = 'Zu groß für ' + pr.name;
}

// Sortierschlüssel „zuletzt gedruckt“: Datum, dann gedruckt ohne Datum, dann nie gedruckt
const printedKey = (f) => f.meta.last_printed || (f.meta.printed ? '0' : '');

function applyFilters() {
  const p = state.prefs;
  const fitBox = parseBox(p.fit || []);
  const q = $('#search').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const minRating = +p.rating;
  let list = state.files.filter((f) => {
    const m = f.meta;
    if (p.kind && f.kind !== p.kind) return false;
    if (p.folder && f.dir !== p.folder && !f.dir.startsWith(p.folder + '/')) return false;
    if (minRating === -1 && m.rating) return false;
    if (minRating > 0 && m.rating < minRating) return false;
    if (p.printed === 'yes' && !m.printed) return false;
    if (p.printed === 'no' && m.printed) return false;
    if (p.printed === 'notes' && !m.notes.trim()) return false;
    if (p.printed === 'queue' && !m.queue) return false;
    if (p.printed === 'toobig' && !tooBig(f)) return false;
    if (fitBox && !fitsIn(f.index?.dims, fitBox)) return false;
    if (p.tag && !m.tags.some((t) => t.toLowerCase() === p.tag.toLowerCase())) return false;
    if (p.result && lastResult(m) !== p.result) return false;
    if (p.material && !m.prints.some((e) => e.material.toLowerCase() === p.material.toLowerCase())) return false;
    if (q.length) {
      const hay = searchText(f);
      if (!q.every((w) => hay.includes(w))) return false;
    }
    return true;
  });
  const desc = p.sort.startsWith('-');
  const key = p.sort.replace('-', '');
  const coll = new Intl.Collator('de', { numeric: true, sensitivity: 'base' });
  list.sort((a, b) => {
    let r;
    if (key === 'name') r = coll.compare(a.name, b.name);
    else if (key === 'path') r = coll.compare(a.path, b.path);
    else if (key === 'rating') r = a.meta.rating - b.meta.rating;
    else if (key === 'printed') r = printedKey(a).localeCompare(printedKey(b)); // nie gedruckt ganz hinten
    else r = a[key] - b[key];
    if (desc) r = -r;
    return r || coll.compare(a.name, b.name);
  });
  return list;
}

// ------------------------------------------------------------------ Kacheln
const cards = new Map(); // path -> element
let observer;

function render() {
  const view = applyFilters();
  if (!state.compare) state.view = view; // sonst zeigt die Detailansicht gerade eine Dubletten-Gruppe
  const grid = $('#grid');
  observer?.disconnect();
  thumbQueue.splice(0, Infinity, ...thumbQueue.filter((c) => !c.classList.contains('card')));
  observer = new IntersectionObserver(onIntersect, { root: $('#main'), rootMargin: '300px' });
  const frag = document.createDocumentFragment();
  const keep = new Map();
  view.forEach((f, i) => {
    let card = cards.get(f.path);
    if (!card || card.dataset.sig !== sig(f)) card = makeCard(f);
    card.dataset.index = i;
    keep.set(f.path, card);
    frag.append(card);
    observer.observe(card);
  });
  cards.clear();
  keep.forEach((v, k) => cards.set(k, v));
  grid.replaceChildren(frag);
  const total = state.files.length;
  $('#count').textContent = view.length === total
    ? `${total} Dateien`
    : `${view.length} von ${total} Dateien`;
  if (state.info?.library && !total && !state.scanning) {
    grid.replaceChildren(el('div', { class: 'welcome' },
      el('h1', {}, 'Keine 3D-Druckdateien gefunden'),
      el('p', {}, 'Im gewählten Ordner liegen keine STL-, 3MF-, OBJ-, G-Code- oder CAD-Dateien.')));
  } else if (total && !view.length) {
    grid.replaceChildren(el('div', { class: 'welcome no-match' },
      el('h1', {}, 'Keine Datei passt zu Suche und Filtern'),
      el('p', {}, `In der Sammlung ${total === 1 ? 'liegt 1 Datei' : `liegen ${total} Dateien`}, die gewählten Filter blenden ${total === 1 ? 'sie' : 'alle'} aus.`),
      el('button', { class: 'primary', id: 'resetFilters', onclick: () => { $('#search').value = ''; resetFilters(); } }, 'Filter zurücksetzen')));
  }
}

const sig = (f) => [f.index ? f.index.status + (f.index.dims || []).join() : '-', state.info?.printer ? Object.values(state.info.printer).join() : '', f.mtime, f.size, f.meta.rating, (f.meta.prints || []).map((e) => e.id + e.result + (e.date || '')).join(), f.meta.notes.length, f.meta.tags.join(','), JSON.stringify(f.meta.queue), state.thumbVersion.get(f.path) || 0].join('|');

// M4: Ergebnis des letzten Drucks (Einträge kommen neueste zuerst)
const lastResult = (m) => (m.prints && m.prints[0] ? m.prints[0].result : '');

function printedTitle(m) {
  const failed = m.prints.filter((e) => e.result === 'misslungen').length;
  return [m.prints.length + '× gedruckt', m.last_printed && 'zuletzt am ' + fmtPrintDate(m.last_printed),
    lastResult(m) && 'Ergebnis: ' + lastResult(m), failed && failed + '× misslungen'].filter(Boolean).join(', ');
}

function printedBadge(m) {
  const n = m.prints.length;
  const res = lastResult(m);
  return el('span', { class: 'badge printed' + (res === 'misslungen' ? ' bad' : res === 'geht so' ? ' meh' : ''), title: printedTitle(m) },
    (n > 1 ? `✓ ${n}× gedruckt` : '✓ gedruckt') + (res ? ' · ' + res : ''));
}

function placeholder(f, text) {
  return el('div', { class: 'ph' }, el('b', {}, f.ext.toUpperCase()), text || '');
}

function makeCard(f) {
  const m = f.meta;
  const thumb = el('div', { class: 'thumb' }, el('div', { class: 'spinner' }),
    el('span', { class: 'badge' }, f.ext),
    m.printed ? printedBadge(m) : null,
    tooBig(f) ? el('span', { class: 'badge toobig', title: `Passt in keiner Ausrichtung in den Bauraum des ${state.info.printer.name}` }, 'zu groß für ' + state.info.printer.name) : null,
    f.index?.status === 'error' ? el('span', { class: 'badge broken', title: f.index.error }, '⚠ defekt') : null);
  const card = el('div', { class: 'card', tabindex: '0', title: f.path },
    thumb,
    el('div', { class: 'body' },
      el('div', { class: 'name' }, f.name),
      el('div', { class: 'dir' }, f.dir || 'Hauptordner'),
      f.index?.title || f.index?.designer
        ? el('div', { class: 'dir' }, [f.index.title, f.index.designer && 'von ' + f.index.designer].filter(Boolean).join(' '))
        : null,
      f.index?.dims ? el('div', { class: 'dims' }, fmtDims(f.index.dims)) : null,
      el('div', { class: 'row' }, starsEl(m.rating),
        el('span', { class: 'note-ico' }, (m.notes.trim() ? '📝 ' : '') + fmtSize(f.size))),
      m.tags.length ? el('div', { class: 'tags' }, m.tags.slice(0, 4).map((t) => el('span', { class: 'tag' }, t))) : null,
      m.queue ? el('div', { class: 'queue-tag', title: 'In der Warteschlange' + (m.queue.note ? ': ' + m.queue.note : '') }, queueLabel(m.queue)) : null,
    ));
  card.dataset.sig = sig(f);
  card._file = f;
  card.addEventListener('click', () => openDetail(+card.dataset.index));
  card.addEventListener('keydown', (e) => { if (e.key === 'Enter') openDetail(+card.dataset.index); });
  return card;
}

function onIntersect(entries) {
  for (const entry of entries) {
    const card = entry.target;
    if (!entry.isIntersecting) {
      const i = thumbQueue.indexOf(card);
      if (i >= 0) thumbQueue.splice(i, 1);
      continue;
    }
    observer.unobserve(card);
    loadThumb(card);
  }
}

function setThumbImage(card, src) {
  const box = card.querySelector('.thumb');
  const img = el('img', { alt: '', draggable: 'false' });
  img.src = src;
  box.querySelector('.spinner, .ph, img')?.replaceWith(img);
}

function setThumbPlaceholder(card, text) {
  const box = card.querySelector('.thumb');
  box.querySelector('.spinner, .ph, img')?.replaceWith(placeholder(card._file, text));
}

function loadThumb(card) {
  const f = card._file;
  const img = new Image();
  img.onload = () => setThumbImage(card, img.src);
  img.onerror = () => {
    const limit = (state.info?.auto_thumbnail_max_mb || 80) * 1024 * 1024;
    if (f.previewable && f.size <= limit) {
      thumbQueue.push(card);
      pumpThumbs();
    } else if (f.previewable) {
      setThumbPlaceholder(card, 'groß – Vorschau in Detailansicht');
    } else {
      setThumbPlaceholder(card, 'keine Vorschau');
    }
  };
  img.src = thumbUrl(f);
}

// Vorschaubilder im Browser rendern und auf dem Server zwischenspeichern
const thumbQueue = [];
let thumbBusy = false;
let thumbRenderer = null;

async function pumpThumbs() {
  if (thumbBusy) return;
  thumbBusy = true;
  try {
    while (thumbQueue.length) {
      const card = thumbQueue.shift();
      if (!card.isConnected) continue;
      const f = card._file;
      try {
        thumbRenderer ||= new ThumbnailRenderer(360);
        const { object } = await fetchModel(f.path, f.ext);
        const blob = await thumbRenderer.render(object);
        disposeObject(object);
        await fetch('/api/thumb?path=' + enc(f.path), {
          method: 'POST', body: blob, headers: { 'Content-Type': 'image/png', 'X-Print-Manager': '1' },
        });
        setThumbImage(card, URL.createObjectURL(blob));
      } catch (err) {
        console.warn('Vorschau fehlgeschlagen:', f.path, err);
        setThumbPlaceholder(card, 'Vorschau nicht möglich');
      }
      await new Promise((r) => setTimeout(r, 0));
    }
  } finally {
    thumbBusy = false;
  }
}

// ------------------------------------------------------------------ Detailansicht
let viewer = null;
let loadToken = 0;
let loadAbort = null;
let notesTimer = null;
let pendingNotes = null;

// Die Detailansicht merkt sich ihre Datei über den Pfad. Wird die Liste im Hintergrund neu geladen (Einlesen,
// Index, Neu einlesen), stehen dort neue Objekte, womöglich auf anderen Plätzen – der Platz allein zeigte
// dann auf eine andere Datei, und Tags oder Bewertung landeten dort.
function currentFile() {
  const f = state.view[state.current];
  if (!state.currentPath || f?.path === state.currentPath) return f;
  const i = state.view.findIndex((x) => x.path === state.currentPath);
  if (i >= 0) { state.current = i; return state.view[i]; }
  return state.files.find((x) => x.path === state.currentPath); // aus der Ansicht gefiltert: trotzdem dieselbe
}
const isCurrent = (f) => !!f && currentFile()?.path === f.path;

async function openDetail(index) {
  if (index < 0 || index >= state.view.length) return;
  await flushNotes();
  await queue.flush();
  state.current = index;
  state.currentPath = state.view[index].path;
  const f = currentFile();
  $('#detail').classList.remove('hidden');
  $('#dName').textContent = f.name;
  $('#dDir').textContent = f.dir ? f.dir + '/' : '(Hauptordner)';
  $('#prevBtn').disabled = index === 0;
  $('#nextBtn').disabled = index === state.view.length - 1;
  $('#downloadBtn').href = fileUrl(f, '&download=1');
  $('#openBtn').disabled = $('#revealBtn').disabled = !state.info.local;
  const slicer = state.info.slicer;
  $('#slicerBtn').classList.toggle('hidden', !(slicer && slicer.types.includes(f.ext.toLowerCase())));
  $('#savedHint').textContent = '';
  printHistory.reset(f);
  renderMeta(f);
  state.lastDetails = {};
  renderInfo(f, null, {});
  api('/api/details?path=' + enc(f.path)).then((d) => {
    if (isCurrent(f)) { state.lastDetails = d.info; renderInfo(f, viewerStats, d.info); }
  }).catch(() => {});
  loadViewer(f);
}

function closeDetail() {
  flushNotes();
  queue.flush();
  $('#dTags').value = '';
  updateTagHint();
  $('#detail').classList.add('hidden');
  loadAbort?.abort();
  viewer?.clear();
  state.current = -1;
  state.currentPath = null;
  if (state.compare) {
    state.compare = false;
    state.view = applyFilters();
    if (dupes.open) dupes.render(); // Notizen, Tags … können sich geändert haben
    queue.refresh();
  }
}

let viewerStats = null;

async function loadViewer(f, force = false) {
  const token = ++loadToken;
  loadAbort?.abort();
  viewerStats = null;
  const msg = $('#viewerMsg');
  const img = $('#viewerImg');
  img.classList.add('hidden');
  $('#layerBox').classList.add('hidden');
  $('#vTravel').classList.add('hidden');
  $('#vOverhang').classList.add('hidden');
  $('#overhangBox').classList.add('hidden');
  $('#v3d').classList.add('hidden');
  viewer ||= new Viewer($('#viewer'));
  viewer.clear();
  const showMsg = (text) => { msg.textContent = text; msg.classList.toggle('hidden', !text); };

  const showEmbedded = () => {
    const probe = new Image();
    probe.onload = () => { if (token === loadToken) { img.src = probe.src; img.classList.remove('hidden'); showMsg(''); } };
    probe.src = thumbUrl(f);
  };

  if (!f.previewable) {
    showMsg('Für .' + f.ext + '-Dateien gibt es keine 3D-Vorschau.\nÖffne die Datei mit dem passenden Programm.');
    showEmbedded();
    return;
  }
  const big = f.size > 150 * 1024 * 1024;
  if (big && !force) {
    showMsg('Große Datei (' + fmtSize(f.size) + ').');
    $('#v3d').classList.remove('hidden');
    showEmbedded();
    return;
  }
  showMsg('3D-Ansicht wird geladen …');
  loadAbort = new AbortController();
  try {
    const { object, stats } = await fetchModel(f.path, f.ext, loadAbort.signal);
    if (token !== loadToken) { disposeObject(object); return; }
    viewer.setObject(object);
    viewer.setWireframe($('#vWire').classList.contains('on'));
    updateOverhang();
    showMsg('');
    viewerStats = stats;
    window.printManager = { path: f.path, viewerStats: stats, index: f.index };
    renderInfo(f, stats, state.lastDetails || {});
    if (object.userData.isGcode) {
      $('#vTravel').classList.remove('hidden');
      viewer.setTravel($('#vTravel').classList.contains('on'));
      if (stats.layers > 1) {
        const r = $('#layerRange');
        r.max = stats.layers - 1;
        r.value = stats.layers - 1;
        $('#layerVal').textContent = `${stats.layers} / ${stats.layers}`;
        $('#layerBox').classList.remove('hidden');
        viewer.setLayer(Infinity);
      }
    }
  } catch (err) {
    if (err.name === 'AbortError' || token !== loadToken) return;
    console.error(err);
    showMsg('3D-Vorschau nicht möglich: ' + err.message);
    showEmbedded();
  }
}

// ------------------------------------------------------------------ Überhang-Ampel
function overhangLimit() {
  const v = Math.round(+state.prefs.overhang);
  return v >= 10 && v <= 85 ? v : 45;
}

function showOverhangStat() {
  const st = viewer?.overhangStats();
  if (!st) { $('#overhangStat').textContent = ''; return; }
  const share = st.totalArea > 0 ? st.area / st.totalArea * 100 : 0;
  const pct = share > 0 && share < 1 ? '< 1' : Math.round(share).toLocaleString('de-DE');
  $('#overhangStat').textContent = st.triangles
    ? `rot: ${(st.area / 100).toLocaleString('de-DE', { maximumFractionDigits: 1 })} cm² (${pct} %)`
    : 'nichts rot';
  if (window.printManager) window.printManager.overhang = { limit: overhangLimit(), ...st };
}

function applyOverhangLimit() {
  const limit = overhangLimit();
  viewer?.setOverhangLimit(limit);
  $('#overhangVal').textContent = limit + '°';
  $('#overhangSlicer').textContent = `Gegen die Waagerechte gezählt, wie in manchen Slicern: ${90 - limit}°.`;
}

function updateOverhang() {
  const btn = $('#vOverhang');
  const possible = !!viewer?.canOverhang();
  btn.classList.toggle('hidden', !possible);
  const on = possible && btn.classList.contains('on');
  $('#overhangRange').value = overhangLimit();
  applyOverhangLimit();
  viewer?.setOverhang(on);
  $('#overhangBox').classList.toggle('hidden', !on);
  showOverhangStat();
}

function renderInfo(f, stats, info) {
  const x = f.index || {};
  const rows = [
    ['Format', f.ext.toUpperCase()],
    ['Größe', fmtSize(f.size)],
    ['Geändert', fmtDate(f.mtime)],
  ];
  if (x.status === 'error') rows.push(['⚠ Datei defekt', x.error]);
  const viewerDims = stats?.size ? [stats.size.x, stats.size.y, stats.size.z] : null;
  if (x.dims) {
    rows.push(['Abmessungen', fmtDims(x.dims)]);
    // Abweichung zwischen Index (Server) und Viewer sichtbar machen
    if (viewerDims && viewerDims.some((v, i) => Math.abs(v - x.dims[i]) > 0.05)) {
      rows.push(['Abmessungen (Viewer)', fmtDims(viewerDims)]);
    }
    const pb = printerBox();
    if (pb) rows.push([state.info.printer.name, fitsIn(x.dims, pb) ? 'passt in den Bauraum' : '⚠ zu groß für den Bauraum']);
  } else if (viewerDims) {
    rows.push(['Abmessungen', fmtDims(viewerDims)]);
  }
  if (x.volume != null) rows.push(['Volumen', (x.volume / 1000).toLocaleString('de-DE', { maximumFractionDigits: 2 }) + ' cm³']);
  if (x.area != null) rows.push(['Oberfläche', (x.area / 100).toLocaleString('de-DE', { maximumFractionDigits: 1 }) + ' cm²']);
  if (stats?.layers) rows.push(['Schichten', stats.layers.toLocaleString('de-DE')]);
  const tris = x.triangles ?? stats?.triangles;
  if (tris && !stats?.layers) rows.push(['Dreiecke', tris.toLocaleString('de-DE')]);
  if (x.objects > 1) rows.push(['Objekte', x.objects]);
  if (x.description && !info?.Beschreibung) rows.push(['Beschreibung', x.description]);
  for (const [k, v] of Object.entries(info || {})) rows.push([k, v]);
  if (f.meta.updated) rows.push(['Notiz geändert', new Date(f.meta.updated).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' })]);
  $('#dInfo').replaceChildren(...rows.flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, String(v))]));
}

function renderMeta(f) {
  const m = f.meta;
  const box = $('#dRating');
  box.replaceChildren(...[1, 2, 3, 4, 5].map((i) => el('button', {
    class: i <= m.rating ? 'on' : '', title: i + (i === 1 ? ' Stern' : ' Sterne') + (i === m.rating ? ' (nochmal klicken zum Entfernen)' : ''),
    role: 'radio', 'aria-checked': String(i === m.rating),
    onclick: () => saveMeta(f, { rating: m.rating === i ? 0 : i }),
  }, '★')));
  queue.renderDetail(f);
  printHistory.render(f);
  if (pendingNotes === null) $('#dNotes').value = m.notes;
  renderTags(f);
}

function renderTags(f) {
  const box = $('#dTagsBox');
  const input = $('#dTags');
  // Das Eingabefeld gehört immer genau einer Datei: halb Getipptes wandert nie zur nächsten mit
  if (input.dataset.path !== f.path) { input.value = ''; input.dataset.path = f.path; }
  updateTagHint();
  box.querySelectorAll('.tag').forEach((t) => t.remove());
  for (const t of f.meta.tags) {
    box.insertBefore(el('span', { class: 'tag' }, t,
      el('button', { title: 'Tag entfernen', onclick: () => saveMeta(f, { remove_tags: [t] }) }, '×')), input);
  }
}

// Datei, zu der das Tag-Feld gerade gehört – nur bei offener Detailansicht derselben Datei
function tagTarget() {
  const f = currentFile();
  const input = $('#dTags');
  if (!f || $('#detail').classList.contains('hidden') || input.dataset.path !== f.path) return null;
  return f;
}

// Hinweis, solange getippter Text noch nicht als Tag übernommen ist
function updateTagHint() {
  $('#dTagsHint').classList.toggle('hidden', !$('#dTags').value.trim());
}

// Einen Tag ergänzen; vorhandene Tags bleiben immer erhalten (der Server fügt nur hinzu)
function addTag(value) {
  const input = $('#dTags');
  const v = value.trim().replace(/,+$/, '').trim();
  const f = tagTarget();
  input.value = '';
  updateTagHint();
  if (!f || !v) return;
  if (f.meta.tags.some((t) => t.toLowerCase() === v.toLowerCase())) return;
  saveMeta(f, { add_tags: [v] });
}

async function saveMeta(f, changes) {
  try {
    const res = await api('/api/meta?path=' + enc(f.path), { method: 'POST', json: changes });
    state.tags = res.tags;
    applyMeta(f, res.meta);
    if (isCurrent(f)) $('#savedHint').textContent = 'gespeichert ✓';
    if ('add_tags' in changes || 'remove_tags' in changes) fillFilters();
  } catch (err) {
    toast('Speichern fehlgeschlagen: ' + err.message, true);
  }
}

// Neue Metadaten einer Datei übernehmen: Detailansicht und Kachel auffrischen
function applyMeta(f, meta, materials) {
  f.meta = meta;
  // f kann aus einer älteren Liste stammen: das aktuelle Objekt derselben Datei mitziehen
  const live = state.files.find((x) => x.path === f.path);
  if (live && live !== f) { live.meta = meta; f = live; }
  if (materials) { state.materials = materials; fillFilters(); }
  if (isCurrent(f)) renderMeta(currentFile());
  const card = cards.get(f.path);
  if (card) {
    const fresh = makeCard(f);
    fresh.dataset.index = card.dataset.index;
    const imgEl = card.querySelector('.thumb img');
    if (imgEl) setThumbImage(fresh, imgEl.src); else observer.observe(fresh);
    card.replaceWith(fresh);
    cards.set(f.path, fresh);
  }
  queue.refresh();
}

function scheduleNotes() {
  const f = currentFile();
  if (!f) return;
  pendingNotes = { f, value: $('#dNotes').value };
  $('#savedHint').textContent = '…';
  clearTimeout(notesTimer);
  notesTimer = setTimeout(flushNotes, 700);
}

async function flushNotes() {
  clearTimeout(notesTimer);
  if (!pendingNotes) return;
  const { f, value } = pendingNotes;
  pendingNotes = null;
  if (value !== f.meta.notes) await saveMeta(f, { notes: value });
}

// ------------------------------------------------------------------ Ordnerauswahl
let pickerCurrent = null;

async function browse(path) {
  try {
    const d = await api('/api/browse' + (path ? '?path=' + enc(path) : ''));
    pickerCurrent = d.path;
    $('#pickerPath').value = d.path;
    $('#pickerPlaces').replaceChildren(
      ...d.places.map((p) => el('li', { title: p.path, onclick: () => browse(p.path) }, p.label)),
      ...(state.info.recent || []).slice(0, 5).map((p) => el('li', { title: p, onclick: () => browse(p) }, '🕘 ' + p.split('/').pop())),
    );
    const items = [];
    if (d.parent) items.push(el('li', { class: 'up', onclick: () => browse(d.parent) }, '..'));
    for (const name of d.dirs) {
      items.push(el('li', { onclick: () => browse(d.path.replace(/\/$/, '') + '/' + name) }, name));
    }
    $('#pickerDirs').replaceChildren(...items);
    $('#pickerInfo').textContent = d.printfiles
      ? `${d.printfiles} 3D-Druckdatei(en) direkt in diesem Ordner`
      : `${d.dirs.length} Unterordner`;
  } catch (err) {
    toast(err.message, true);
  }
}

function openPicker() {
  if (!state.info.local) { toast('Der Speicherort kann nur am Rechner selbst geändert werden.', true); return; }
  $('#picker').classList.remove('hidden');
  browse(state.info.library || state.info.home);
}

async function useLibrary(path) {
  try {
    await api('/api/library', { method: 'POST', json: { path } });
    $('#picker').classList.add('hidden');
    cards.clear();
    dupes.reset();
    await loadState();
    await loadFiles();
    toast('Speicherort: ' + state.info.library);
  } catch (err) {
    toast(err.message, true);
  }
}

// ------------------------------------------------------------------ Ereignisse
function bind() {
  $('#libraryBtn').onclick = openPicker;
  $('#welcomePick').onclick = openPicker;
  $('#pickerClose').onclick = () => $('#picker').classList.add('hidden');
  $('#pickerGo').onclick = () => browse($('#pickerPath').value);
  $('#pickerPath').addEventListener('keydown', (e) => { if (e.key === 'Enter') browse(e.target.value); });
  $('#pickerUse').onclick = () => useLibrary(pickerCurrent);
  $('#pickerNative').onclick = async () => {
    try {
      const res = await api('/api/pick-folder', { method: 'POST' });
      if (res.error) toast(res.error, true);
      else if (res.path) useLibrary(res.path);
    } catch (err) { toast(err.message, true); }
  };

  $('#rescanBtn').onclick = async () => {
    try {
      await api('/api/rescan', { method: 'POST' });
      setTimeout(loadFiles, 300);
      toast('Ordner wird neu eingelesen …');
    } catch (err) { toast(err.message, true); }
  };

  applyTheme();
  $('#themeBtn').onclick = () => {
    const t = THEMES[state.prefs.theme] ? state.prefs.theme : 'auto';
    state.prefs.theme = THEMES[t].next;
    savePrefs();
    applyTheme();
    toast('Design: ' + THEMES[state.prefs.theme].label);
  };

  $('#quitBtn').onclick = async () => {
    if (!confirm('Print Manager beenden? Die Oberfläche ist danach nicht mehr erreichbar.')) return;
    await flushNotes();
    try { await api('/api/shutdown', { method: 'POST' }); } catch (err) { toast(err.message, true); return; }
    document.body.innerHTML = '<div class="welcome"><h1>Print Manager wurde beendet</h1><p>Du kannst dieses Fenster schließen.</p></div>';
  };

  // M2: Maßfilter „passt in L × B × H“
  const fitInputs = ['#fitL', '#fitB', '#fitH'].map((id) => $(id));
  const syncFit = () => {
    p.fit = fitInputs.map((i) => i.value);
    $('#fitBox').classList.toggle('active', !!parseBox(p.fit));
    savePrefs(); render();
  };
  fitInputs.forEach((inp, i) => { inp.value = (state.prefs.fit || [])[i] || ''; inp.addEventListener('input', syncFit); });
  $('#fitBox').classList.toggle('active', !!parseBox(state.prefs.fit || []));
  $('#fitClear').onclick = () => { fitInputs.forEach((i) => { i.value = ''; }); syncFit(); };
  $('#fitPrinter').onclick = () => {
    const pb = printerBox();
    if (pb) { fitInputs.forEach((inp, i) => { inp.value = pb[i]; }); syncFit(); }
  };

  // Einstellungen
  sysPanel.bind();
  $('#settingsBtn').onclick = () => openSettings();
  $('#settingsClose').onclick = () => $('#settings').classList.add('hidden');
  $('#settingsForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      const json = { printer: { name: $('#prName').value, x: $('#prX').value, y: $('#prY').value, z: $('#prZ').value } };
      const ds = $('#dsPath').value.trim();
      if (ds !== shortPath(state.info.designer || '')) json.designer = ds;
      const dl = state.info.downloads || {};
      json.downloads = { watch: $('#dlWatch').checked, notify: $('#dlNotify').checked };
      const dlPath = $('#dlPath').value.trim();
      if (dlPath !== shortPath(dl.folder || '')) json.downloads.folder = dlPath;
      const res = await api('/api/settings', { method: 'POST', json });
      state.info.printer = res.printer;
      state.info.designer = res.designer;
      state.info.downloads = res.downloads;
      downloads.updateButton();
      downloads.pollBadge();
      if (downloads.open) downloads.refresh();
      $('#settings').classList.add('hidden');
      updatePrinterLabels();
      render();
      toast('Einstellungen gespeichert');
      if (designer.open) designer.load();
    } catch (err) { toast(err.message, true); }
  };

  $('#dupesBtn').onclick = () => { if (queue.open) queue.toggle(false); if (designer.open) designer.toggle(false); if (downloads.open) downloads.toggle(false); dupes.toggle(); };
  $('#queueBtn').onclick = () => queue.toggle();
  $('#designerBtn').onclick = () => designer.toggle();
  $('#downloadsBtn').onclick = () => downloads.toggle();

  let searchTimer;
  $('#search').addEventListener('input', () => { if (dupes.open) dupes.toggle(false); if (queue.open) queue.toggle(false); if (designer.open) designer.toggle(false); if (downloads.open) downloads.toggle(false); clearTimeout(searchTimer); searchTimer = setTimeout(render, 150); });

  const p = state.prefs;
  document.querySelectorAll('#kindFilter .chip').forEach((b) => {
    b.classList.toggle('active', b.dataset.kind === p.kind);
    b.onclick = () => {
      p.kind = b.dataset.kind;
      document.querySelectorAll('#kindFilter .chip').forEach((x) => x.classList.toggle('active', x === b));
      savePrefs(); render();
    };
  });
  for (const [id, key] of [['#folderFilter', 'folder'], ['#ratingFilter', 'rating'], ['#printedFilter', 'printed'], ['#tagFilter', 'tag'], ['#resultFilter', 'result'], ['#materialFilter', 'material'], ['#sortBy', 'sort']]) {
    const sel = $(id);
    sel.value = p[key];
    sel.onchange = () => { p[key] = sel.value; savePrefs(); render(); };
  }
  const tile = $('#tileSize');
  tile.value = p.tile;
  document.documentElement.style.setProperty('--tile', p.tile + 'px');
  tile.oninput = () => {
    p.tile = +tile.value;
    document.documentElement.style.setProperty('--tile', p.tile + 'px');
    savePrefs();
  };

  // Detail
  $('#closeBtn').onclick = closeDetail;
  $('#detail').addEventListener('mousedown', (e) => { if (e.target.id === 'detail') closeDetail(); });
  $('#prevBtn').onclick = () => openDetail(state.current - 1);
  $('#nextBtn').onclick = () => openDetail(state.current + 1);
  $('#dNotes').addEventListener('input', scheduleNotes);
  $('#dNotes').addEventListener('blur', flushNotes);
  // Tags werden nur auf ausdrücklichen Wunsch gesetzt: Enter, Komma oder ein Klick in der Vorschlagsliste.
  // Kein Speichern beim Verlassen des Felds (Firefox meldet „change“ erst dann, womöglich schon bei der
  // nächsten Datei) und kein Löschen per Rücktaste – entfernt wird nur über das × am Tag.
  $('#dTags').addEventListener('keydown', (e) => {
    if (e.isComposing) return;
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault();
      addTag(e.target.value);
    }
  });
  $('#dTags').addEventListener('input', (e) => {
    updateTagHint();
    // Auswahl aus der Vorschlagsliste: Browser melden sie als ersetzten Text (Firefox ohne keydown)
    if (e.inputType === 'insertReplacementText' || e.inputType === undefined) {
      const v = e.target.value.trim();
      if (state.tags.includes(v)) addTag(v);
    }
  });
  $('#openBtn').onclick = () => api('/api/open?path=' + enc(currentFile().path), { method: 'POST' }).catch((e) => toast(e.message, true));
  $('#slicerBtn').onclick = () => api('/api/open-slicer?path=' + enc(currentFile().path), { method: 'POST' })
    .then(() => toast('Wird in ' + state.info.slicer.name + ' geöffnet …'))
    .catch((e) => toast(e.message, true));
  $('#revealBtn').onclick = () => api('/api/open?reveal=1&path=' + enc(currentFile().path), { method: 'POST' }).catch((e) => toast(e.message, true));

  $('#vReset').onclick = () => viewer?.resetView();
  $('#vWire').onclick = (e) => { e.currentTarget.classList.toggle('on'); viewer?.setWireframe(e.currentTarget.classList.contains('on')); };
  $('#vOverhang').onclick = (e) => { e.currentTarget.classList.toggle('on'); updateOverhang(); };
  let overhangFrame = 0;
  $('#overhangRange').oninput = (e) => {
    state.prefs.overhang = +e.target.value;
    applyOverhangLimit();
    // Fläche höchstens einmal je Bild neu zählen
    if (!overhangFrame) overhangFrame = requestAnimationFrame(() => { overhangFrame = 0; showOverhangStat(); });
  };
  $('#overhangRange').onchange = () => savePrefs();
  $('#overhangBelow').onclick = () => viewer?.resetView(true);
  $('#vTravel').onclick = (e) => { e.currentTarget.classList.toggle('on'); viewer?.setTravel(e.currentTarget.classList.contains('on')); };
  $('#v3d').onclick = () => loadViewer(currentFile(), true);
  $('#layerRange').oninput = (e) => {
    const v = +e.target.value;
    $('#layerVal').textContent = `${v + 1} / ${+e.target.max + 1}`;
    viewer?.setLayer(v);
  };
  $('#vThumb').onclick = async () => {
    const f = currentFile();
    if (!viewer?.object) { toast('Keine 3D-Ansicht geladen', true); return; }
    const blob = await (await fetch(viewer.screenshot())).blob();
    try {
      await fetch('/api/thumb?path=' + enc(f.path), { method: 'POST', body: blob, headers: { 'Content-Type': 'image/png', 'X-Print-Manager': '1' } });
      state.thumbVersion.set(f.path, (state.thumbVersion.get(f.path) || 0) + 1);
      const card = cards.get(f.path);
      if (card) setThumbImage(card, URL.createObjectURL(blob));
      toast('Vorschaubild gespeichert');
    } catch (err) { toast(err.message, true); }
  };

  document.addEventListener('keydown', (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
    if (e.key === 'Escape') {
      if (printHistory.photoOpen) printHistory.closePhoto();
      else if (printHistory.formOpen && !$('#detail').classList.contains('hidden')) printHistory.closeForm();
      else if (!$('#settings').classList.contains('hidden')) $('#settings').classList.add('hidden');
      else if (!$('#picker').classList.contains('hidden')) $('#picker').classList.add('hidden');
      else if (!$('#detail').classList.contains('hidden')) closeDetail();
      else if (dupes.open) dupes.toggle(false);
      else if (queue.open) queue.toggle(false);
      else if (designer.open) designer.toggle(false);
      else if (downloads.open) downloads.toggle(false);
      return;
    }
    if (typing) return;
    if (printHistory.photoOpen) {
      if (e.key === 'ArrowLeft') printHistory.stepPhoto(-1);
      else if (e.key === 'ArrowRight') printHistory.stepPhoto(1);
      return;
    }
    if (!$('#detail').classList.contains('hidden')) {
      if (e.key === 'ArrowLeft') openDetail(state.current - 1);
      else if (e.key === 'ArrowRight') openDetail(state.current + 1);
      else if (/^[0-5]$/.test(e.key)) saveMeta(currentFile(), { rating: +e.key });
    } else if (e.key === '/') {
      e.preventDefault();
      $('#search').focus();
    }
  });
  window.addEventListener('beforeunload', () => { flushNotes(); });
  document.addEventListener('visibilitychange', () => { if (document.hidden) flushNotes(); });
}

async function init() {
  bind();
  try {
    await loadState();
    sysPanel.init();
    await loadFiles();
    downloads.init();
  } catch (err) {
    const s = $('#status');
    s.textContent = 'Fehler: ' + err.message;
    s.className = 'status error';
  }
}

init();
