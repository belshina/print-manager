// Downloads übernehmen (M9): neue Druckdateien im Download-Ordner zeigen, mit der Sammlung vergleichen und in
// einen Ordner der Sammlung verschieben. Server: print_manager/downloads.py. Geladen wird selbst im Browser,
// z. B. auf MakerWorld; einen automatischen Abruf gibt es nicht.
const plural = (n, one, many) => (n === 1 ? `1 ${one}` : `${n} ${many}`);
const POLL_VIEW = 3000;   // Ansicht offen: Liste so oft neu laden
const POLL_BADGE = 10000; // sonst nur die Zahl am Knopf

export class Downloads {
  // ui: Hilfsfunktionen aus app.js
  constructor(ui) {
    this.ui = ui;
    this.open = false;
    this.data = null;
    this.busy = false;
    this.count = 0;
    this.timer = null;
    this.badgeTimer = null;
    this.target = null; // Eingaben bleiben beim Neuladen der Liste stehen
    this.tags = '';
  }

  init() {
    this.updateButton();
    this.pollBadge();
    document.addEventListener('visibilitychange', () => { if (!document.hidden) this.pollBadge(); });
    // Knopf „Übernehmen …“ in der Desktop-Meldung öffnet die Seite mit #downloads
    const fromHash = () => {
      if (location.hash === '#downloads') {
        history.replaceState(null, '', location.pathname + location.search);
        if (this.ui.state.info?.local && !this.open) this.toggle(true);
      }
    };
    window.addEventListener('hashchange', fromHash);
    fromHash();
  }

  updateButton() {
    const { $ } = this.ui;
    const b = $('#downloadsBtn');
    const local = !!this.ui.state.info?.local;
    const watch = this.ui.state.info?.downloads?.watch !== false;
    b.classList.toggle('hidden', !local || !watch);
    b.classList.toggle('active', this.open);
    const badge = $('#downloadsCount');
    badge.textContent = this.count > 99 ? '99+' : String(this.count);
    badge.classList.toggle('hidden', !this.count);
    b.title = this.count
      ? `${plural(this.count, 'neue Druckdatei', 'neue Druckdateien')} im Download-Ordner – ansehen und in die Sammlung übernehmen`
      : 'Neue Druckdateien aus dem Download-Ordner in die Sammlung übernehmen';
  }

  async pollBadge() {
    clearTimeout(this.badgeTimer);
    if (!this.ui.state.info?.local || document.hidden) return;
    try {
      const res = await this.ui.api('/api/downloads?brief=1');
      this.count = res.watch ? res.count : 0;
    } catch { /* Server kurz weg (z. B. Neustart): beim nächsten Mal */ }
    this.updateButton();
    this.badgeTimer = setTimeout(() => this.pollBadge(), POLL_BADGE);
  }

  async toggle(open = !this.open) {
    const { $ } = this.ui;
    if (open) this.ui.closeOtherViews();
    this.open = open;
    $('#downloads').classList.toggle('hidden', !open);
    $('#grid').classList.toggle('hidden', open);
    $('#toolbar').classList.toggle('downloads-open', open);
    $('#main').scrollTop = 0;
    this.updateButton();
    clearTimeout(this.timer);
    if (open) {
      this.data = null;
      this.key = null;
      this.render();
      await this.load();
    }
  }

  async load() {
    clearTimeout(this.timer);
    let data;
    try {
      data = await this.ui.api('/api/downloads');
    } catch (err) {
      data = { error: err.message, files: [], settings: {} };
    }
    if (!this.open) return;
    // Nur neu zeichnen, wenn sich etwas geändert hat (sonst flackern die Vorschaubilder)
    const key = JSON.stringify(data);
    const changed = key !== this.key;
    this.key = key;
    this.data = data;
    if (this.target === null) this.target = data.target || '';
    this.count = (data.files || []).filter((f) => !f.hidden).length;
    this.updateButton();
    if (changed) this.render();
    this.timer = setTimeout(() => this.tick(), POLL_VIEW);
  }

  tick() {
    if (!this.open) return;
    if (this.busy || document.hidden) this.timer = setTimeout(() => this.tick(), POLL_VIEW);
    else this.load();
  }

  // Nach Änderungen an der Sammlung (Scan fertig, Dubletten aussortiert) neu abgleichen
  refresh() {
    this.updateButton();
    if (this.open && !this.busy) { this.key = null; this.load(); }
  }

  ready() {
    return (this.data?.files || []).filter((f) => !f.hidden && f.status === 'bereit' && !f.dupe);
  }

  head() {
    const { el } = this.ui;
    const d = this.data;
    return el('div', { class: 'dupes-head' },
      el('button', { onclick: () => this.toggle(false) }, '← Alle Dateien'),
      el('h2', { class: 'queue-title' }, 'Downloads'),
      d?.folder ? el('span', { class: 'sub designer-repo', title: d.folder }, 'Ordner: ' + this.ui.shortPath(d.folder)) : null,
      el('div', { class: 'designer-tools' },
        d?.folder ? el('button', { title: 'Download-Ordner im Dateimanager öffnen', onclick: () => this.reveal('') }, 'Ordner öffnen') : null,
        el('button', { title: 'Anderen Download-Ordner eintragen oder Meldungen abschalten', onclick: () => this.ui.openSettings('#dlPath') }, 'Einstellungen …')));
  }

  form() {
    const { el } = this.ui;
    const fresh = this.ready();
    const targets = el('datalist', { id: 'dlTargets' }, (this.data.targets || []).map((t) => el('option', { value: t })));
    const target = el('input', { id: 'dlTarget', list: 'dlTargets', spellcheck: 'false', placeholder: 'oberste Ebene der Sammlung', value: this.target ?? '' });
    target.addEventListener('input', () => { this.target = target.value; });
    const tags = el('input', { id: 'dlTags', list: 'tagList', spellcheck: 'false', placeholder: 'z. B. makerworld, halter', value: this.tags });
    tags.addEventListener('input', () => { this.tags = tags.value; });
    return el('div', { class: 'dupe-group downloads-form' },
      el('label', {}, 'Zielordner in der Sammlung', target, targets),
      el('label', {}, 'Tags für übernommene Dateien', tags),
      el('button', { class: 'primary', id: 'dlImportAll', disabled: !fresh.length,
        title: 'Alle Dateien ohne Dublette in den Zielordner verschieben',
        onclick: () => this.importFiles(fresh, false, this.ui.$('#dlImportAll')) },
      fresh.length ? `Alle neuen übernehmen (${fresh.length})` : 'Alle neuen übernehmen'));
  }

  render() {
    const { $, el } = this.ui;
    const d = this.data;
    const box = $('#downloads');
    // Fokus im Formular nicht verlieren, wenn die Liste neu lädt
    const focused = document.activeElement?.id;
    const caret = focused && document.activeElement.selectionStart;
    if (!d) {
      box.replaceChildren(this.head(), el('p', { class: 'dupes-empty' }, 'Schaue in den Download-Ordner …'));
      return;
    }
    if (d.settings && d.settings.watch === false) {
      box.replaceChildren(this.head(), el('div', { class: 'dupe-group designer-setup' },
        el('p', {}, 'Der Download-Ordner wird nicht beobachtet. Einschalten unter ⚙ → „Downloads“.')));
      return;
    }
    if (d.error) {
      box.replaceChildren(this.head(), el('div', { class: 'status error' }, d.error));
      return;
    }
    if (!d.library) {
      box.replaceChildren(this.head(), el('p', { class: 'dupes-empty' }, 'Erst einen Speicherort für die Sammlung wählen.'));
      return;
    }
    const files = d.files.filter((f) => !f.hidden);
    const hidden = d.files.filter((f) => f.hidden);
    const hint = el('p', { class: 'hint designer-hint' },
      'Lade Modelle wie gewohnt im Browser herunter, z. B. auf MakerWorld. Neue 3MF-, STL- und andere Druckdateien erscheinen hier nach ein paar Sekunden. '
      + '„Übernehmen“ verschiebt die Datei aus dem Download-Ordner in den Zielordner der Sammlung; eine vorhandene Datei wird nie überschrieben.');
    const list = files.length
      ? el('div', { class: 'designer-tiles downloads-tiles' }, files.map((f) => this.tile(f)))
      : el('p', { class: 'dupes-empty' }, 'Keine neuen Druckdateien im Download-Ordner.');
    const rest = hidden.length ? el('details', { class: 'dupe-group downloads-hidden' },
      el('summary', {}, `Ausgeblendet (${hidden.length})`),
      el('ul', { class: 'downloads-hidden-list' }, hidden.map((f) => el('li', {},
        el('span', { class: 'name' }, f.name),
        el('button', { class: 'mini', onclick: (e) => this.hide(f, false, e.target) }, 'Wieder anzeigen'))))) : null;
    box.replaceChildren(...[this.head(), hint, this.form(), list, rest].filter(Boolean));
    if (focused) {
      const again = document.getElementById(focused);
      if (again && box.contains(again)) {
        again.focus();
        try { if (caret !== null && caret !== undefined) again.setSelectionRange(caret, caret); } catch { /* kein Textfeld */ }
      }
    }
  }

  dupeInfo(f) {
    const { el } = this.ui;
    if (!f.dupe) return null;
    if (f.dupe.kind === 'identisch') {
      return el('div', { class: 'downloads-dupe identical' }, 'Schon in der Sammlung: ', el('span', { class: 'path' }, f.dupe.path));
    }
    if (f.dupe.kind === 'gleiche Form') {
      return el('div', { class: 'downloads-dupe shape', title: 'Gleiches Volumen, gleiche Oberfläche, gleiche Dreieckszahl. Gespiegelte Teile sehen gleich aus, darum nur ein Verdacht.' },
        'Gleiche Form wie: ', el('span', { class: 'path' }, f.dupe.path));
    }
    return el('div', { class: 'downloads-dupe twice' }, 'Zweimal heruntergeladen, wie ', el('span', { class: 'path' }, f.dupe.name));
  }

  tile(f) {
    const { el } = this.ui;
    const src = '/api/downloads/thumb?name=' + encodeURIComponent(f.name) + '&v=' + f.mtime + '-' + f.size;
    const img = el('div', { class: 'designer-img downloads-img' });
    if (f.ext === '3mf' || f.ext === 'gcode' || f.ext === 'bgcode') {
      const pic = el('img', { src, alt: 'Vorschau von ' + f.name, loading: 'lazy' });
      pic.addEventListener('error', () => { img.classList.add('ph'); img.replaceChildren(f.ext.toUpperCase() + ' – kein Vorschaubild'); });
      img.append(pic);
    } else {
      img.classList.add('ph');
      img.append(f.ext.toUpperCase() + ' – Vorschau nach dem Übernehmen');
    }
    const status = {
      'lädt': ['Lädt noch …', 'Der Browser schreibt die Datei noch'],
      'prüfe': ['Wird geprüft …', 'Maße und Inhalt werden mit der Sammlung verglichen'],
      'zu groß': ['Zu groß', 'Größer als 1 GB, wird nicht übernommen'],
      fehler: ['Nicht lesbar', f.error],
    }[f.status];
    const dims = f.dims ? this.ui.fmtDims(f.dims) : '';
    const date = new Date(f.mtime * 1000);
    const facts = [dims, this.ui.fmtSize(f.size), date.toLocaleDateString('de-DE') + ' ' + date.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })].filter(Boolean).join(' · ');
    const canImport = f.status === 'bereit';
    const identical = f.dupe?.kind === 'identisch';
    const actions = el('div', { class: 'designer-actions' },
      canImport ? el('button', { class: identical ? '' : 'primary', 'data-act': 'import',
        title: identical ? 'Die Datei liegt schon in der Sammlung. Trotzdem als weitere Kopie übernehmen.' : 'In den Zielordner der Sammlung verschieben',
        onclick: (e) => this.importFiles([f], identical, e.target) }, identical ? 'Trotzdem übernehmen' : 'Übernehmen') : null,
      f.dupe?.path ? el('button', { onclick: () => this.show(f.dupe.path) }, 'In Sammlung zeigen') : null,
      f.status === 'bereit' || f.status === 'fehler' ? el('button', { 'data-act': 'hide',
        title: 'Nicht mehr anzeigen. Die Datei bleibt im Download-Ordner, löschen kannst du sie im Dateimanager.',
        onclick: (e) => this.hide(f, true, e.target) }, 'Ausblenden') : null,
      el('button', { onclick: () => this.reveal(f.name) }, 'Im Ordner zeigen'));
    return el('article', { class: 'dupe designer-part downloads-file' + (f.dupe ? ' has-dupe' : ''), 'data-name': f.name },
      img,
      el('div', { class: 'body' },
        el('div', { class: 'name' }, f.title || f.name),
        f.title ? el('div', { class: 'sub' }, f.name) : null,
        f.designer ? el('div', { class: 'sub' }, 'von ' + f.designer) : null,
        status ? el('div', { class: 'designer-badges' }, el('span', { class: 'kind' + (f.status === 'fehler' || f.status === 'zu groß' ? ' warn' : ''), title: status[1] || '' }, status[0])) : null,
        el('div', { class: 'dims' }, facts),
        f.error && f.status === 'bereit' ? el('div', { class: 'sub', title: f.error }, '⚠ Keine Maße: ' + f.error) : null,
        this.dupeInfo(f)),
      actions);
  }

  async run(button, fn) {
    if (this.busy) return;
    this.busy = true;
    const label = button?.textContent;
    if (button) { button.disabled = true; button.textContent = '…'; }
    try {
      await fn();
    } catch (err) {
      this.ui.toast(err.message, true);
    } finally {
      this.busy = false;
      if (button?.isConnected) { button.disabled = false; button.textContent = label; }
    }
  }

  async importFiles(files, force, button) {
    if (!files.length) return;
    if (force && !window.confirm(`„${files[0].name}“ liegt schon in der Sammlung (${files[0].dupe.path}). Trotzdem eine weitere Kopie übernehmen?`)) return;
    await this.run(button, async () => {
      const res = await this.ui.api('/api/downloads/import', { method: 'POST',
        json: { names: files.map((f) => f.name), target: this.target ?? '', tags: this.tags, force } });
      this.target = res.target;
      const moved = res.result.filter((r) => r.action === 'neu');
      const known = res.result.filter((r) => r.action === 'vorhanden');
      const failed = res.result.filter((r) => r.action === 'fehler');
      const where = res.target ? `nach ${res.target}/` : 'in die Sammlung';
      const parts = [moved.length ? `${plural(moved.length, 'Datei', 'Dateien')} ${where} übernommen` : '',
        known.length ? `${known.length} schon vorhanden` : '',
        failed.length ? `${failed.length} nicht möglich: ${failed[0].error}` : ''].filter(Boolean);
      this.ui.toast(parts.join(', ') || 'Nichts übernommen', !moved.length);
      await this.ui.reload();
    });
    this.key = null;
    await this.load();
  }

  async hide(f, hidden, button) {
    await this.run(button, async () => {
      await this.ui.api('/api/downloads/hide', { method: 'POST', json: { name: f.name, hidden } });
      if (hidden) this.ui.toast(`„${f.name}“ ausgeblendet – die Datei bleibt im Download-Ordner`);
    });
    await this.load();
  }

  async reveal(name) {
    try {
      await this.ui.api('/api/downloads/reveal', { method: 'POST', json: { name } });
    } catch (err) { this.ui.toast(err.message, true); }
  }

  show(path) {
    const files = this.ui.state.files.filter((x) => x.path === path);
    if (!files.length) { this.ui.toast('Die Datei ist noch nicht eingelesen – gleich noch einmal versuchen', true); return; }
    this.ui.openFiles(files, 0);
  }
}
