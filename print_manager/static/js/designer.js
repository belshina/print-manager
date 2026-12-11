// Eigene Teile aus print-designer (M7): Teile des lokalen Klons zeigen, in die Sammlung übernehmen,
// per git pull aktualisieren und den /teil-Befehl für eine Variante kopieren. Server: print_manager/designer.py
const STATES = {
  neu: { label: 'Neu', cls: 'new', hint: 'Noch nicht in der Sammlung' },
  teilweise: { label: 'Geändert', cls: 'changed', hint: 'Mindestens eine Datei ist neu oder geändert' },
  'übernommen': { label: 'In der Sammlung', cls: 'ok', hint: 'Alle Dateien liegen inhaltsgleich in der Sammlung' },
  'keine Dateien': { label: 'Nicht gebaut', cls: 'none', hint: 'Keine Exportdateien – in print-designer mit pd bauen erzeugen' },
};
const ACTIONS = { neu: 'neu', version: 'geänderte Version', vorhanden: 'schon vorhanden', 'zu groß': 'zu groß' };
const plural = (n, one, many) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

export class Designer {
  // ui: Hilfsfunktionen aus app.js
  constructor(ui) {
    this.ui = ui;
    this.open = false;
    this.data = null;
    this.busy = false;
    this.pulling = false;
    this.pulledAt = null; // letzter erfolgreicher Abruf in dieser Sitzung
    this.pullError = '';
  }

  // Beim Öffnen den neuesten Stand von GitHub holen, höchstens alle 5 Minuten
  async autoPull() {
    const d = this.data;
    if (!this.open || !d?.git || d.error || this.busy) return;
    if (this.pulledAt && Date.now() - this.pulledAt < 5 * 60 * 1000) return;
    await this.pull(true);
  }

  updateButton() {
    const b = this.ui.$('#designerBtn');
    b.classList.toggle('hidden', !this.ui.state.info?.local);
    b.classList.toggle('active', this.open);
  }

  async toggle(open = !this.open) {
    const { $ } = this.ui;
    if (open) this.ui.closeOtherViews();
    this.open = open;
    $('#designer').classList.toggle('hidden', !open);
    $('#grid').classList.toggle('hidden', open);
    $('#toolbar').classList.toggle('designer-open', open);
    $('#main').scrollTop = 0;
    this.updateButton();
    if (open) {
      this.render();
      await this.load();
      await this.autoPull();
    }
  }

  async load() {
    try {
      this.data = await this.ui.api('/api/designer');
      // Anderer Ordner: Abrufstand des alten gilt nicht mehr
      if (this.data.repo !== this.repo) { this.repo = this.data.repo; this.pulledAt = null; this.pullError = ''; }
    } catch (err) {
      this.data = { error: err.message, parts: [] };
    }
    if (this.open) this.render();
  }

  // Nach jeder Änderung an der Sammlung (Dubletten aussortiert, Scan fertig) neu abgleichen
  refresh() {
    this.updateButton();
    if (this.open && !this.busy) this.load();
  }

  head() {
    const { el } = this.ui;
    const d = this.data;
    const parts = d?.parts || [];
    const fresh = parts.filter((p) => p.state === 'neu' || p.state === 'teilweise');
    return el('div', { class: 'dupes-head' },
      el('button', { onclick: () => this.toggle(false) }, '← Alle Dateien'),
      el('h2', { class: 'queue-title' }, 'Eigene Teile'),
      d?.repo ? el('span', { class: 'sub designer-repo', title: d.repo }, 'print-designer: ' + this.ui.shortPath(d.repo)) : null,
      d?.repo ? el('div', { class: 'designer-tools' },
        el('button', { id: 'designerPull', disabled: !d.git || this.pulling,
          title: d.git ? 'git pull im Klon: holt neue und geänderte Teile von GitHub' : 'Der Ordner ist kein git-Klon',
          onclick: () => this.pull() }, this.pulling ? '⟳ Wird aktualisiert …' : '⟳ Von GitHub aktualisieren'),
        fresh.length ? el('button', { class: 'primary', id: 'designerImportAll', onclick: () => this.importAll(fresh) },
          `Alle neuen übernehmen (${fresh.length})`) : null,
        el('button', { title: 'Anderen Ordner eintragen', onclick: () => this.ui.openSettings('#dsPath') }, 'Ordner …')) : null);
  }

  render() {
    const { $, el } = this.ui;
    const d = this.data;
    const box = $('#designer');
    if (!d) {
      box.replaceChildren(this.head(), el('p', { class: 'dupes-empty' }, 'Lade Teile …'));
      return;
    }
    if (!d.repo) {
      box.replaceChildren(this.head(), this.setup(d.suggestions || []));
      return;
    }
    if (d.error) {
      box.replaceChildren(this.head(), el('div', { class: 'status error' }, d.error));
      return;
    }
    const own = d.parts.filter((p) => !p.example);
    const time = (dt) => dt.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
    const head = d.head ? new Date(d.head.date) : null;
    const status = el('div', { class: 'designer-status' + (this.pullError || !d.git ? ' error' : '') },
      !d.git ? `Aktualisieren von GitHub geht hier nicht: ${d.git_info?.reason || 'kein git-Klon.'}`
        : this.pulling ? 'GitHub: wird aktualisiert …'
          : this.pullError ? '⚠ Aktualisieren fehlgeschlagen: ' + this.pullError
            : this.pulledAt ? 'GitHub: aktualisiert um ' + time(this.pulledAt) : 'GitHub: noch nicht aktualisiert',
      !d.git && d.git_info?.clone ? el('span', { class: 'sub' }, ' Einmal im Terminal klonen und dann den neuen Ordner unter „Ordner …“ eintragen: ',
        el('code', {}, d.git_info.clone)) : null,
      d.git && d.git_info?.remote ? el('span', { class: 'sub', title: d.git_info.remote }, ' · von ' + d.git_info.remote.replace(/^https?:\/\/|^git@|\.git$/g, '').replace(':', '/')) : null,
      head && !isNaN(head) ? el('span', { class: 'sub' }, ` · Stand: ${head.toLocaleDateString('de-DE')} ${time(head)}`
        + (d.head.subject ? ` „${d.head.subject}“` : '')) : null);
    const examples = d.parts.filter((p) => p.example);
    const section = (title, list) => (list.length ? el('section', { class: 'dupe-group' },
      el('div', { class: 'dupe-title' }, el('span', { class: 'kind' }, title), el('span', { class: 'sub' }, plural(list.length, 'Teil', 'Teile'))),
      el('div', { class: 'designer-tiles' }, list.map((p) => this.tile(p)))) : null);
    const hint = el('p', { class: 'hint designer-hint' },
      `„Übernehmen“ kopiert die Exportdateien nach ${d.target}/<teil>/ in deiner Sammlung. Liegt eine Datei schon inhaltsgleich in der Sammlung, `
      + 'wird sie übersprungen; eine geänderte Fassung kommt mit Datum neben die alte. Die Teile im Klon bleiben unverändert.');
    box.replaceChildren(...[this.head(), status, hint,
      d.parts.length ? null : el('p', { class: 'dupes-empty' }, 'Im Ordner teile/ liegen noch keine Teile.'),
      section('Eigene Teile', own), section('Beispiele', examples)].filter(Boolean));
  }

  setup(suggestions) {
    const { el } = this.ui;
    const input = el('input', { id: 'designerPath', spellcheck: 'false', placeholder: '~/print-designer', value: suggestions[0] || '' });
    const save = async () => {
      try {
        await this.ui.saveDesigner(input.value);
        await this.load();
        await this.autoPull();
      } catch (err) { this.ui.toast(err.message, true); }
    };
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') save(); });
    return el('div', { class: 'dupe-group designer-setup' },
      el('p', {}, 'Hier erscheinen die Teile aus deinem print-designer. Trag dazu den Ordner deines lokalen Klons ein '
        + '(der Ordner, in dem teile/ liegt). Beim Öffnen dieser Ansicht und mit „Von GitHub aktualisieren“ holt der Print Manager neue Teile per git pull, die Anmeldung übernimmt git.'),
      suggestions.length ? el('p', { class: 'sub' }, 'Gefunden: ' + suggestions.join(', ')) : null,
      el('div', { class: 'picker-path' }, input, el('button', { class: 'primary', onclick: save }, 'Speichern')));
  }

  tile(p) {
    const { el, api } = this.ui;
    const st = STATES[p.state] || { label: '', hint: '' };
    const img = p.has_render
      ? el('a', { class: 'designer-img', href: '/api/designer/render?name=' + encodeURIComponent(p.name), target: '_blank', title: 'Vorschau groß öffnen' },
        el('img', { src: '/api/designer/render?name=' + encodeURIComponent(p.name), alt: 'Ansichten von ' + p.title, loading: 'lazy' }))
      : el('div', { class: 'designer-img ph' }, 'kein Vorschaubild');
    const facts = [p.dims ? p.dims.replace(/ mm$/, '') + ' mm' : '', p.material, p.weight].filter(Boolean).join(' · ');
    const known = p.files.filter((f) => f.in_library);
    const files = el('ul', { class: 'designer-files' }, p.files.map((f) => el('li', { title: f.in_library ? 'In der Sammlung: ' + f.in_library : 'Noch nicht in der Sammlung' },
      el('span', { class: 'dot' + (f.in_library ? ' on' : '') }), f.name, el('span', { class: 'sub' }, ' ' + this.ui.fmtSize(f.size)))));
    const last = p.history.length ? p.history[p.history.length - 1] : null;
    const actions = el('div', { class: 'designer-actions' },
      p.state === 'neu' || p.state === 'teilweise'
        ? el('button', { class: 'primary', onclick: () => this.importPart(p) }, p.state === 'neu' ? 'In Sammlung übernehmen' : 'Neue Fassung übernehmen')
        : null,
      known.length ? el('button', { onclick: () => this.show(p) }, 'In Sammlung zeigen') : null,
      el('button', { title: 'Kopiert den /teil-Befehl für Claude Code im print-designer', onclick: () => this.copyPrompt(p) }, 'Variante erstellen'));
    return el('article', { class: 'dupe designer-part', 'data-name': p.name },
      img,
      el('div', { class: 'body' },
        el('div', { class: 'name' }, p.title),
        el('div', { class: 'sub' }, [p.name, p.template !== 'frei' ? 'Vorlage ' + p.template : 'eigenes Modell'].join(' · ')),
        el('div', { class: 'designer-badges' },
          st.label ? el('span', { class: 'kind state-' + st.cls, title: st.hint }, st.label) : null,
          p.status === 'fehler' ? el('span', { class: 'kind warn', title: 'bericht.md meldet Prüffehler' }, '⚠ Prüffehler') : null),
        facts ? el('div', { class: 'dims' }, facts) : null,
        p.purpose ? el('div', { class: 'dupe-note' }, p.purpose) : null,
        last ? el('div', { class: 'sub' }, 'Letzter Druck: ' + [last[0], last[2]].filter(Boolean).join(', ')) : null,
        files),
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

  summary(results) {
    const count = (a) => results.filter((r) => r.action === a).length;
    return [count('neu') ? plural(count('neu'), 'Datei neu', 'Dateien neu') : '',
      count('version') ? plural(count('version'), 'geänderte Fassung', 'geänderte Fassungen') : '',
      count('vorhanden') ? plural(count('vorhanden'), 'schon vorhanden', 'schon vorhanden') : '',
      count('zu groß') ? count('zu groß') + ' zu groß' : ''].filter(Boolean).join(', ');
  }

  async importPart(p) {
    const button = this.ui.$(`.designer-part[data-name="${CSS.escape(p.name)}"] .designer-actions .primary`);
    await this.run(button, async () => {
      const res = await this.ui.api('/api/designer/import', { method: 'POST', json: { name: p.name } });
      this.ui.toast(`${p.title}: ${this.summary(res.result)}`);
      await this.ui.reload();
      await this.load();
    });
  }

  async importAll(list) {
    await this.run(this.ui.$('#designerImportAll'), async () => {
      const all = [];
      for (const p of list) {
        const res = await this.ui.api('/api/designer/import', { method: 'POST', json: { name: p.name } });
        all.push(...res.result);
      }
      this.ui.toast(`${plural(list.length, 'Teil', 'Teile')} übernommen: ${this.summary(all)}`);
      await this.ui.reload();
      await this.load();
    });
  }

  // auto: beim Öffnen der Ansicht, ohne Meldung, wenn sich nichts geändert hat
  async pull(auto = false) {
    if (this.busy) return;
    this.busy = true;
    this.pulling = true;
    this.render();
    try {
      const res = await this.ui.api('/api/designer/pull', { method: 'POST' });
      this.pulledAt = new Date();
      this.pullError = '';
      if (!res.unchanged) this.ui.toast('Neuer Stand von GitHub geholt');
      else if (!auto) this.ui.toast('print-designer ist schon auf dem neuesten Stand');
    } catch (err) {
      this.pullError = err.message.replace(/^git pull fehlgeschlagen: /, '');
      if (!auto) this.ui.toast(err.message, true);
    } finally {
      this.pulling = false;
      this.busy = false;
    }
    await this.load();
  }

  show(p) {
    const paths = new Set(p.files.map((f) => f.in_library).filter(Boolean));
    const files = this.ui.state.files.filter((f) => paths.has(f.path));
    if (!files.length) { this.ui.toast('Die Dateien sind noch nicht eingelesen – gleich noch einmal versuchen', true); return; }
    this.ui.openFiles(files, 0);
  }

  async copyPrompt(p) {
    let ok = false;
    try {
      await navigator.clipboard.writeText(p.prompt);
      ok = true;
    } catch {
      const ta = this.ui.el('textarea', { class: 'offscreen' });
      ta.value = p.prompt;
      document.body.append(ta);
      ta.select();
      try { ok = document.execCommand('copy'); } catch { ok = false; }
      ta.remove();
    }
    if (ok) this.ui.toast('/teil-Befehl kopiert: in Claude Code im print-designer einfügen und „Ändern:“ ergänzen');
    else window.prompt('Diesen Befehl kopieren und in Claude Code im print-designer einfügen:', p.prompt.replace(/\n/g, ' '));
  }
}
