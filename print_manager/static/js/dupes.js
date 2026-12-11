// Dubletten-Ansicht (M3). Erkennung und Verschieben laufen auf dem Server (duplicates.py).
import { describeRemoved, fmtRemovedTime, photoUrl } from './history.js';

const KINDS = {
  identical: { label: 'Identisch', hint: 'Der Inhalt ist exakt gleich.' },
  shape: { label: 'Gleiche Form', hint: 'Vermutlich dasselbe Modell. Gespiegelte Teile (links/rechts) sehen für die Erkennung gleich aus, deshalb die Bilder vergleichen.' },
  scaled: { label: 'Andere Größe', hint: 'Gleiche Proportionen, aber anders skaliert. Oft ist das Absicht.' },
};

export class Dupes {
  // ui: Hilfsfunktionen aus app.js
  constructor(ui) {
    this.ui = ui;
    this.open = false;
    this.groups = [];
    this.trash = { entries: [], prints: [] };
    this.filter = 'all';
    this.choice = new Map(); // Gruppenschlüssel -> { keep, stay: Set }
    this.busy = false;
  }

  async load() {
    const [d, t] = await Promise.all([this.ui.api('/api/duplicates'), this.ui.api('/api/trash')]);
    this.groups = d.groups;
    this.trash = t;
    this.updateButton();
    if (this.open) this.render();
  }

  reset() {
    this.groups = [];
    this.trash = { entries: [], prints: [] };
    this.choice.clear();
    this.updateButton();
  }

  // Skalierte Modelle sind meist gewollt und zählen deshalb nicht mit
  pending() { return this.groups.filter((g) => !g.ignored && g.kind !== 'scaled').length; }

  updateButton() {
    const b = this.ui.$('#dupesBtn');
    const n = this.pending();
    b.textContent = n ? `Dubletten (${n})` : 'Dubletten';
    b.classList.toggle('active', this.open);
  }

  async toggle(open = !this.open) {
    const { $, toast } = this.ui;
    this.open = open;
    $('#dupes').classList.toggle('hidden', !open);
    $('#grid').classList.toggle('hidden', open);
    $('#toolbar').classList.toggle('dupes-open', open);
    this.updateButton();
    $('#main').scrollTop = 0;
    if (open) {
      this.render();
      try { await this.load(); } catch (err) { toast(err.message, true); }
    }
  }

  visible(filter = this.filter) {
    return this.groups.filter((g) => (filter === 'ignored' ? g.ignored : !g.ignored && (filter === 'all' || g.kind === filter)));
  }

  render() {
    const { $, el } = this.ui;
    const tab = (id, label, n) => el('button', {
      class: 'chip' + (this.filter === id ? ' active' : ''), onclick: () => { this.filter = id; this.render(); },
    }, `${label} (${n})`);
    const tabs = [tab('all', 'Alle', this.visible('all').length)];
    for (const [id, k] of Object.entries(KINDS)) tabs.push(tab(id, k.label, this.visible(id).length));
    tabs.push(tab('ignored', 'Ausgeblendet', this.visible('ignored').length));
    tabs.push(tab('trash', 'Papierkorb', this.trash.entries.length + (this.trash.prints || []).length));

    const head = el('div', { class: 'dupes-head' },
      el('button', { onclick: () => this.toggle(false) }, '← Alle Dateien'),
      el('div', { class: 'chips' }, tabs));
    const body = this.filter === 'trash' ? this.trashList() : this.groupList();
    $('#dupes').replaceChildren(head, ...body);
  }

  groupList() {
    const { el, state } = this.ui;
    const byPath = new Map(state.files.map((f) => [f.path, f]));
    const list = this.visible()
      .map((g) => ({ g, files: g.files.map((x) => ({ x, f: byPath.get(x.path) })) }))
      .filter(({ files }) => files.every(({ f }) => f));
    if (!list.length) {
      const text = state.scanning ? 'Der Ordner wird noch eingelesen …'
        : this.filter === 'ignored' ? 'Nichts ausgeblendet.' : 'Keine Dubletten gefunden.';
      return [el('p', { class: 'dupes-empty' }, text)];
    }
    return list.map(({ g, files }) => this.groupCard(g, files));
  }

  groupCard(g, files) {
    const { el, state } = this.ui;
    const key = g.files.map((f) => f.path).join('\n');
    const choice = this.choice.get(key) || { keep: null, stay: new Set() };
    const local = state.info.local;
    const remove = choice.keep ? files.filter(({ f }) => f.path !== choice.keep && !choice.stay.has(f.path)) : [];
    const contents = new Set(g.files.map((x) => x.content));
    const set = (c) => { this.choice.set(key, c); this.render(); };

    const hints = [KINDS[g.kind].hint];
    if (g.kind !== 'identical' && files.some(({ f }) => f.ext === '3mf')) {
      hints.push('3MF-Dateien können eigene Druckeinstellungen, Farben oder Plattenaufteilungen enthalten.');
    }

    const tiles = files.map(({ x, f }, i) => {
      const isKeep = choice.keep === f.path;
      const goes = remove.some((r) => r.f === f);
      const facts = [];
      if (g.kind === 'shape' && contents.size < files.length && g.files.filter((o) => o.content === x.content).length > 1) {
        facts.push('Inhalt ' + String.fromCharCode(64 + x.content));
      }
      if (x.rotated) facts.push('gedreht');
      if (x.scale) facts.push((x.scale * 100).toLocaleString('de-DE', { maximumFractionDigits: 1 }) + ' %');
      const m = f.meta;
      const thumb = el('button', { class: 'thumb', title: 'In 3D ansehen', onclick: () => this.ui.openFiles(files.map((o) => o.f), i) },
        el('div', { class: 'spinner' }), el('span', { class: 'badge' }, f.ext),
        facts.length ? el('span', { class: 'badge fact' }, facts.join(' · ')) : null);
      const tile = el('div', { class: 'dupe' + (isKeep ? ' keep' : goes ? ' goes' : '') },
        thumb,
        el('div', { class: 'body' },
          el('div', { class: 'name', title: f.name }, f.name),
          el('div', { class: 'sub' }, f.dir ? f.dir + '/' : 'Hauptordner'),
          el('div', { class: 'sub' }, `${this.ui.fmtDate(f.mtime)} · ${this.ui.fmtSize(f.size)}`),
          f.index?.dims ? el('div', { class: 'dims' }, this.ui.fmtDims(f.index.dims)) : null,
          m.rating ? this.ui.starsEl(m.rating) : null,
          m.printed ? el('div', { class: 'sub' }, '✓ gedruckt') : null,
          m.tags.length ? el('div', { class: 'tags' }, m.tags.map((t) => el('span', { class: 'tag' }, t))) : null,
          m.notes.trim() ? el('div', { class: 'dupe-note' }, '📝 ' + m.notes.trim()) : null),
        local && !g.ignored ? el('div', { class: 'dupe-actions' },
          isKeep ? el('button', { class: 'primary', onclick: () => set({ keep: null, stay: new Set() }) }, '✓ Wird behalten')
            : choice.keep ? el('button', {
              onclick: () => {
                const stay = new Set(choice.stay);
                if (!stay.delete(f.path)) stay.add(f.path);
                set({ keep: choice.keep, stay });
              },
            }, goes ? '🗑 Kommt weg' : 'Bleibt auch')
              : el('button', { onclick: () => set({ keep: f.path, stay: new Set() }) }, 'Das behalten')) : null);
      tile._file = f;
      this.ui.loadThumb(tile);
      return tile;
    });

    return el('section', { class: 'dupe-group' },
      el('div', { class: 'dupe-title' }, el('span', { class: 'kind ' + g.kind }, KINDS[g.kind].label),
        el('span', { class: 'sub' }, hints.join(' '))),
      el('div', { class: 'dupe-tiles' }, tiles),
      el('div', { class: 'dupe-foot' },
        choice.keep ? el('button', { class: 'primary', disabled: !remove.length || this.busy, onclick: () => this.discard(key, choice.keep, remove.map((r) => r.f.path)) },
          remove.length === 1 ? '1 Datei in den Papierkorb' : `${remove.length} Dateien in den Papierkorb`) : null,
        el('button', { disabled: this.busy, onclick: () => this.ignore(g, !g.ignored) }, g.ignored ? 'Wieder anzeigen' : 'Kein Duplikat'),
        choice.keep && remove.some(({ f }) => f.meta.notes.trim() || f.meta.tags.length || f.meta.rating || f.meta.printed)
          ? el('span', { class: 'sub' }, 'Notizen, Tags und Bewertung werden übernommen.') : null));
  }

  trashList() {
    const { el, state } = this.ui;
    const out = [el('p', { class: 'hint' }, 'Aussortierte Dateien bleiben hier, bis du sie selbst im Dateimanager löschst. Ordner: ',
      el('code', {}, this.trash.folder || ''), ' ',
      state.info.local && this.trash.entries.length ? el('button', { class: 'mini', onclick: () => this.run(() => this.ui.api('/api/trash/reveal', { method: 'POST' }), false) }, 'Ordner öffnen') : null)];
    const prints = this.trash.prints || [];
    if (!this.trash.entries.length && !prints.length) out.push(el('p', { class: 'dupes-empty' }, 'Der Papierkorb ist leer.'));
    for (const e of this.trash.entries) {
      const size = e.files.reduce((s, f) => s + f.size, 0);
      out.push(el('section', { class: 'dupe-group trash-entry' },
        el('div', {},
          el('div', { class: 'sub' }, `${this.ui.fmtDate(e.time)} · ${this.ui.fmtSize(size)} · behalten: ${e.keep}`),
          el('ul', {}, e.files.map((f) => el('li', {}, f.path)))),
        state.info.local ? el('button', { disabled: this.busy, onclick: () => this.restore(e.id) }, 'Zurückholen') : null));
    }
    // Gelöschte Druckeinträge und entfernte Fotos (M4)
    if (prints.length) out.push(el('h3', { class: 'trash-head' }, 'Druckeinträge und Fotos'));
    const metaOf = (path) => state.files.find((f) => f.path === path)?.meta;
    for (const r of prints) {
      const file = r.target || r.path;
      out.push(el('section', { class: 'dupe-group trash-entry' },
        el('div', {},
          el('div', { class: 'sub' }, `${fmtRemovedTime(r.time)} · ${file}`),
          el('div', {}, r.photos.map((p) => el('img', { src: photoUrl(p.name, true), alt: '', loading: 'lazy',
            onerror: (e) => e.target.remove() })), describeRemoved(r, metaOf(file)?.prints || [])),
          r.blocked ? el('div', { class: 'sub' }, r.blocked) : null),
        state.info.local ? el('button', { disabled: this.busy || !!r.blocked, onclick: () => this.restorePrint(r.id) },
          'Zurückholen') : null));
    }
    return out;
  }

  async restorePrint(id) {
    const res = await this.run(() => this.ui.api('/api/prints/restore', { method: 'POST', json: { id } }));
    if (res) this.ui.toast('Zurückgeholt zu ' + res.path);
  }

  async run(action, reload = true) {
    if (this.busy) return undefined;
    this.busy = true;
    try {
      return await action();
    } catch (err) {
      this.ui.toast(err.message, true);
      return undefined;
    } finally {
      this.busy = false;
      if (reload) {
        try { await this.ui.reload(); } catch (err) { this.ui.toast(err.message, true); }
      }
    }
  }

  async discard(key, keep, remove) {
    const post = (path, json) => this.ui.api(path, { method: 'POST', json });
    const res = await this.run(() => post('/api/duplicates/discard', { keep, remove }));
    if (!res) return;
    this.choice.delete(key);
    this.ui.toast(res.moved.length === 1 ? '1 Datei liegt jetzt im Papierkorb' : `${res.moved.length} Dateien liegen jetzt im Papierkorb`,
      false, { label: 'Rückgängig', action: () => this.restore(res.id) });
  }

  async ignore(g, ignored) {
    const paths = g.files.map((f) => f.path);
    const ok = await this.run(() => this.ui.api('/api/duplicates/ignore', { method: 'POST', json: { paths, ignored } }));
    if (!ok) return;
    this.ui.toast(ignored ? 'Ausgeblendet' : 'Wird wieder angezeigt', false,
      ignored ? { label: 'Rückgängig', action: () => this.ignore(g, false) } : null);
  }

  async restore(id) {
    const res = await this.run(() => this.ui.api('/api/trash/restore', { method: 'POST', json: { id } }));
    if (!res) return;
    const renamed = res.restored.filter((r) => r.path !== r.from);
    this.ui.toast(renamed.length ? 'Zurückgeholt als ' + renamed.map((r) => r.path).join(', ') : 'Zurückgeholt');
  }
}
