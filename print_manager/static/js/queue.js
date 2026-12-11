// Warteschlange „Als Nächstes drucken“ (M6): Modelle vormerken, nach Material gruppiert abarbeiten.
// Gespeichert wird beim Modell in library.json (Feld queue, siehe print_manager/print_queue.py).
import { fillMaterialList } from './history.js';

const NO_MATERIAL = 'Material offen';
const coll = new Intl.Collator('de', { numeric: true, sensitivity: 'base' });
const fmtAdded = (s) => (s ? new Date(s).toLocaleDateString('de-DE', { day: 'numeric', month: 'short', year: 'numeric' }) : '');
const plural = (n, one, many) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

// Kurzer Hinweis für Kachel und Liste: „⏱ Als Nächstes · 2× · PETG“
export function queueLabel(q) {
  return ['⏱ Als Nächstes', q.count > 1 ? q.count + '×' : '', q.material].filter(Boolean).join(' · ');
}

export class Queue {
  // ui: Hilfsfunktionen aus app.js
  constructor(ui) {
    this.ui = ui;
    this.open = false;
    this.busy = false;
    const { $ } = ui;
    $('#qAdd').onclick = () => this.add(ui.currentFile());
    $('#qRemove').onclick = () => this.remove(ui.currentFile());
    for (const id of ['#qMaterial', '#qCount', '#qNote']) {
      $(id).addEventListener('change', () => this.flush());
      $(id).addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); this.flush(); } });
    }
  }

  items() {
    return this.ui.state.files.filter((f) => f.meta.queue);
  }

  // Gruppen je Material (Groß-/Kleinschreibung egal), alphabetisch, „Material offen“ zuletzt;
  // darin die älteste Vormerkung zuerst
  groups() {
    const map = new Map();
    for (const f of this.items()) {
      const mat = f.meta.queue.material.trim();
      const key = mat.toLowerCase();
      if (!map.has(key)) map.set(key, { material: mat, files: [] });
      map.get(key).files.push(f);
    }
    const groups = [...map.values()];
    groups.sort((a, b) => (!a.material - !b.material) || coll.compare(a.material, b.material));
    for (const g of groups) {
      g.files.sort((a, b) => (a.meta.queue.added || '').localeCompare(b.meta.queue.added || '') || coll.compare(a.name, b.name));
    }
    return groups;
  }

  updateButton() {
    const b = this.ui.$('#queueBtn');
    const n = this.items().length;
    b.textContent = n ? `Warteschlange (${n})` : 'Warteschlange';
    b.classList.toggle('active', this.open);
  }

  toggle(open = !this.open) {
    const { $ } = this.ui;
    if (open) this.ui.closeOtherViews();
    this.open = open;
    $('#queue').classList.toggle('hidden', !open);
    $('#grid').classList.toggle('hidden', open);
    $('#toolbar').classList.toggle('queue-open', open);
    $('#main').scrollTop = 0;
    this.updateButton();
    if (open) this.render();
  }

  // Ansicht neu zeichnen, sofern sie offen ist (nach jeder Änderung an Metadaten)
  refresh() {
    this.updateButton();
    if (this.open) this.render();
  }

  render() {
    const { $, el } = this.ui;
    const groups = this.groups();
    const models = groups.reduce((s, g) => s + g.files.length, 0);
    const pieces = groups.reduce((s, g) => s + g.files.reduce((t, f) => t + f.meta.queue.count, 0), 0);
    const head = el('div', { class: 'dupes-head' },
      el('button', { onclick: () => this.toggle(false) }, '← Alle Dateien'),
      el('h2', { class: 'queue-title' }, 'Als Nächstes drucken'),
      models ? el('span', { class: 'sub' }, `${plural(models, 'Modell', 'Modelle')}, ${pieces} Stück, ${plural(groups.length, 'Material', 'Materialien')}`) : null);
    if (!models) {
      $('#queue').replaceChildren(head, el('p', { class: 'dupes-empty' },
        'Die Warteschlange ist leer. In der Detailansicht eines Modells merkt „+ Als Nächstes drucken“ es hier vor.'));
      return;
    }
    const order = groups.flatMap((g) => g.files); // Reihenfolge für ← / → in der Detailansicht
    $('#queue').replaceChildren(head, ...groups.map((g) => {
      const n = g.files.reduce((t, f) => t + f.meta.queue.count, 0);
      return el('section', { class: 'dupe-group queue-group' },
        el('div', { class: 'dupe-title' },
          el('span', { class: 'kind' + (g.material ? '' : ' none') }, g.material || NO_MATERIAL),
          el('span', { class: 'sub' }, `${plural(g.files.length, 'Modell', 'Modelle')}, ${n} Stück`)),
        el('ul', { class: 'queue-list' }, g.files.map((f) => this.row(f, order))));
    }));
  }

  row(f, order) {
    const { el, fmtDims } = this.ui;
    const q = f.meta.queue;
    const look = () => this.ui.openFiles(order, order.indexOf(f));
    const thumb = el('button', { class: 'thumb', title: 'Ansehen', onclick: look },
      el('div', { class: 'spinner' }), el('span', { class: 'badge' }, f.ext));
    const li = el('li', { class: 'queue-item', 'data-path': f.path },
      thumb,
      el('div', { class: 'body' },
        el('div', { class: 'name', title: f.path }, f.name),
        el('div', { class: 'sub' }, [f.dir || 'Hauptordner', f.index?.dims ? fmtDims(f.index.dims) : ''].filter(Boolean).join(' · ')),
        q.note ? el('div', { class: 'queue-note' }, q.note) : null,
        el('div', { class: 'sub' }, [q.added ? 'vorgemerkt am ' + fmtAdded(q.added) : '',
          f.meta.prints.length ? `schon ${f.meta.prints.length}× gedruckt` : ''].filter(Boolean).join(' · '))),
      el('div', { class: 'queue-count', title: 'Stückzahl' }, q.count + '×'),
      el('div', { class: 'queue-actions' },
        el('button', { class: 'primary', title: 'Druck eintragen und aus der Warteschlange nehmen',
          onclick: () => this.ui.openFiles(order, order.indexOf(f), true) }, '✓ Gedruckt'),
        el('button', { onclick: look }, 'Ansehen'),
        el('button', { title: 'Aus der Warteschlange nehmen', onclick: () => this.remove(f) }, 'Entfernen')));
    li._file = f;
    this.ui.loadThumb(li);
    return li;
  }

  // ---------------------------------------------------------------- Detailansicht
  renderDetail(f) {
    const { $ } = this.ui;
    const q = f.meta.queue;
    $('#qAdd').classList.toggle('hidden', !!q);
    $('#qRemove').classList.toggle('hidden', !q);
    $('#qFields').classList.toggle('hidden', !q);
    $('#qSince').textContent = q?.added ? 'seit ' + fmtAdded(q.added) : '';
    if (!q) return;
    fillMaterialList(this.ui.el, $, this.ui.materials());
    // Gerade getippte Werte nicht überschreiben
    const set = (id, v) => { if (document.activeElement !== $(id)) $(id).value = v; };
    set('#qMaterial', q.material);
    set('#qCount', q.count);
    set('#qNote', q.note);
  }

  async post(f, json) {
    const res = await this.ui.api('/api/queue?path=' + encodeURIComponent(f.path), { method: 'POST', json });
    this.ui.applyMeta(f, res.meta);
    return res.meta;
  }

  async add(f) {
    if (!f || this.busy) return;
    this.busy = true;
    try {
      // Vorbelegt mit dem Material des letzten Drucks
      await this.post(f, { material: f.meta.prints[0]?.material || '', count: 1 });
      this.ui.toast('Vorgemerkt: ' + f.name);
      this.ui.$('#qMaterial').focus();
    } catch (err) {
      this.ui.toast('Vormerken fehlgeschlagen: ' + err.message, true);
    } finally {
      this.busy = false;
    }
  }

  async remove(f) {
    if (!f?.meta.queue || this.busy) return;
    const old = f.meta.queue;
    this.busy = true;
    try {
      await this.post(f, { remove: true });
      this.ui.toast('Aus der Warteschlange genommen', false,
        { label: 'Rückgängig', action: () => this.post(f, old).catch((err) => this.ui.toast(err.message, true)) });
    } catch (err) {
      this.ui.toast('Entfernen fehlgeschlagen: ' + err.message, true);
    } finally {
      this.busy = false;
    }
  }

  // Geänderte Angaben aus der Detailansicht speichern
  async flush() {
    const { $ } = this.ui;
    const f = this.ui.currentFile();
    const q = f?.meta.queue;
    if (!q || $('#qFields').classList.contains('hidden')) return;
    const fields = { material: $('#qMaterial').value.trim(), count: +$('#qCount').value || q.count, note: $('#qNote').value };
    if (fields.material === q.material && fields.count === q.count && fields.note === q.note) return;
    try {
      await this.post(f, fields);
    } catch (err) {
      this.ui.toast('Speichern fehlgeschlagen: ' + err.message, true);
      this.renderDetail(f);
    }
  }
}
