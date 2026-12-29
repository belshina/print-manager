// Programm (M8): Aktualisieren, Pull Requests testen, Autostart – alles ohne Terminal.
// Server: print_manager/system.py, Endpunkte /api/system*. Nur am Rechner selbst sichtbar.
const UPDATE_FLAG = 'print-manager.updating';
const plural = (n, one, many) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

export class SystemPanel {
  // ui: Hilfsfunktionen aus app.js ($, el, api, toast, state, shortPath, flushNotes, openSettings)
  constructor(ui) {
    this.ui = ui;
    this.data = null;
    this.prs = null;        // null = noch nicht gesucht
    this.prsError = '';
    this.prsLoading = false;
    this.checking = false;
    this.pollTimer = null;
  }

  get visible() { return !this.ui.$('#settings').classList.contains('hidden'); }

  // Beim Start: Testversion kennzeichnen, Update-Hinweis am ⚙, Ergebnis eines Updates melden
  async init() {
    const { $, state } = this.ui;
    const tv = state.info?.testversion;
    const badge = $('#testBadge');
    badge.classList.toggle('hidden', !tv);
    if (tv) {
      badge.textContent = 'Testversion · ' + tv;
      badge.title = 'Testversion mit einer Kopie der Sammlung (' + tv + '). Echte Dateien und Notizen bleiben unberührt.';
      document.title = 'Testversion – Print Manager';
    }
    if (!state.info?.local) return;
    await this.load();
    this.reportUpdate();
  }

  async load() {
    try {
      const data = await this.ui.api('/api/system');
      // Eine laufende Suche per Knopf nicht mit einem älteren Zwischenstand überschreiben
      if (this.checking && this.data?.update) data.update = this.data.update;
      this.data = data;
    } catch (err) {
      this.data = { installed: false, reason: err.message };
    }
    this.markButton();
    if (this.visible) this.render();
    // Suche läuft im Hintergrund: in ein paar Sekunden erneut nachsehen
    clearTimeout(this.pollTimer);
    const testBusy = this.data.test && (this.data.test.running || this.data.test.live);
    if (this.data.update?.checking || (testBusy && this.visible)) {
      this.pollTimer = setTimeout(() => this.load(), this.data.update?.checking ? 4000 : 2000);
    }
  }

  markButton() {
    const b = this.ui.$('#settingsBtn');
    const avail = !!this.data?.update?.available;
    b.classList.toggle('has-update', avail);
    b.title = avail ? 'Einstellungen – neue Version verfügbar' : 'Einstellungen (Drucker-Bauraum, Programm)';
  }

  reportUpdate() {
    const pending = sessionStorage.getItem(UPDATE_FLAG);
    if (!pending) return;
    sessionStorage.removeItem(UPDATE_FLAG);
    const last = this.data?.last_update;
    if (last?.ok) this.ui.toast('Print Manager wurde aktualisiert.');
    else this.ui.toast('Aktualisieren fehlgeschlagen, die bisherige Version läuft weiter.', true,
      { label: 'Details', action: () => this.ui.openSettings('#sysUpdate') });
  }

  // ---------------------------------------------------------------- Anzeige
  render() {
    const { $, el } = this.ui;
    const d = this.data;
    const box = $('#sysBox');
    box.classList.toggle('hidden', !d || !this.ui.state.info?.local);
    if (!d) return;
    $('#sysLog').textContent = d.log_file ? 'Meldungen des Programms: ' + this.ui.shortPath(d.log_file) : '';
    const up = $('#sysUpdate');
    const test = $('#sysTest');
    const row = $('#sysAutostartRow');
    if (!d.installed) {
      up.replaceChildren(el('p', { class: 'hint' }, d.reason || 'Aktualisieren ist hier nicht möglich.'));
      test.replaceChildren();
      row.classList.add('hidden');
      return;
    }
    up.replaceChildren(...this.updateView());
    row.classList.toggle('hidden', d.autostart === null || d.autostart === undefined);
    $('#sysAutostart').checked = !!d.autostart;
    test.replaceChildren(...this.testView());
  }

  updateView() {
    const { el } = this.ui;
    const d = this.data;
    const u = d.update || {};
    const out = [];
    const stand = d.commit ? 'Stand ' + d.commit.slice(0, 7) : 'Stand unbekannt';
    const when = d.installed_at ? ', installiert ' + fmtWhen(d.installed_at) : '';
    let head;
    if (u.checking || this.checking) head = 'Suche nach einer neuen Version …';
    else if (u.error) head = 'Suche fehlgeschlagen: ' + u.error;
    else if (u.available && u.unknown) head = 'Auf GitHub gibt es einen anderen Stand als den installierten.';
    else if (u.available) head = u.changes?.length ? `Neue Version: ${plural(u.changes.length, 'Änderung', 'Änderungen')}${u.more ? ' und mehr' : ''}` : 'Neue Version verfügbar.';
    else if (u.checked) head = 'Aktuell, keine neue Version.';
    else head = 'Noch nicht gesucht.';
    out.push(el('div', { class: 'sys-head' + (u.available ? ' avail' : '') + (u.error ? ' err' : '') }, head));
    if (u.available && u.changes?.length) {
      out.push(el('ul', { class: 'sys-changes' }, u.changes.map((c) => el('li', { title: c.commit }, c.subject))));
    }
    const checked = u.checked ? ' · gesucht ' + new Date(u.checked * 1000).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }) : '';
    out.push(el('p', { class: 'hint' }, stand + when + checked));
    const last = d.last_update;
    if (last && last.done && !last.ok && last.time > (u.checked || 0) - 24 * 3600) {
      out.push(el('details', { class: 'sys-log' }, el('summary', {}, 'Letztes Aktualisieren ist fehlgeschlagen – Protokoll'),
        el('pre', {}, last.log.join('\n'))));
    }
    const buttons = el('div', { class: 'sys-buttons' });
    buttons.append(el('button', { type: 'button', id: 'sysCheck', disabled: u.checking || this.checking, onclick: () => this.check() }, 'Nach Updates suchen'));
    if (u.available) {
      buttons.append(el('button', { type: 'button', class: 'primary', id: 'sysUpdateBtn', onclick: () => this.update() }, 'Jetzt aktualisieren'));
    }
    out.push(buttons);
    return out;
  }

  testView() {
    const { el } = this.ui;
    const t = this.data.test || {};
    const out = [el('div', { class: 'sys-head' }, 'Pull Request testen')];
    if (t.running || t.live) {
      const label = t.label || (t.number ? 'PR #' + t.number : 'Testversion');
      out.push(el('p', {}, t.live ? `Testversion läuft: ${label}` : `Testversion wird vorbereitet: ${label} …`));
      const b = el('div', { class: 'sys-buttons' });
      if (t.live) {
        b.append(el('a', { class: 'button', href: t.url, target: '_blank', rel: 'noopener' }, 'Testversion öffnen'),
          el('button', { type: 'button', onclick: () => this.stopTest() }, 'Testversion beenden'));
      }
      out.push(b);
    } else {
      out.push(el('p', { class: 'hint' }, 'Startet einen offenen Pull Request mit einer Kopie deiner Sammlung in ~/3D-Druck-Test. Echte Dateien, Notizen und diese Version bleiben unberührt.'));
      if (this.prs === null || this.prsLoading) {
        out.push(el('div', { class: 'sys-buttons' }, el('button', { type: 'button', id: 'sysPrs', disabled: this.prsLoading, onclick: () => this.loadPrs() },
          this.prsLoading ? 'Suche offene Pull Requests …' : 'Offene Pull Requests suchen')));
      } else if (this.prsError) {
        out.push(el('p', { class: 'sys-err' }, this.prsError),
          el('div', { class: 'sys-buttons' }, el('button', { type: 'button', onclick: () => this.loadPrs() }, 'Erneut suchen')));
      } else if (!this.prs.length) {
        out.push(el('p', {}, 'Kein offener Pull Request.'),
          el('div', { class: 'sys-buttons' }, el('button', { type: 'button', onclick: () => this.loadPrs() }, 'Erneut suchen')));
      } else {
        out.push(el('ul', { class: 'sys-prs' }, this.prs.map((p) => el('li', {},
          el('span', {}, el('b', {}, '#' + p.number), ' ' + p.title),
          el('button', { type: 'button', class: 'primary', 'data-pr': p.number, onclick: () => this.startTest(p.number) }, 'Testen')))));
      }
    }
    if (t.log?.length) {
      out.push(el('details', { class: 'sys-log', open: !!(t.running && !t.live) },
        el('summary', {}, t.running || t.live ? 'Protokoll' : 'Protokoll des letzten Tests'), el('pre', {}, t.log.join('\n'))));
    }
    return out;
  }

  // ---------------------------------------------------------------- Aktionen
  async check() {
    this.checking = true;
    this.render();
    try {
      this.data.update = await this.ui.api('/api/system/check', { method: 'POST' });
    } catch (err) { this.ui.toast(err.message, true); }
    this.checking = false;
    this.markButton();
    this.render();
  }

  async update() {
    const { $, api, toast } = this.ui;
    await this.ui.flushNotes();
    let res;
    try {
      res = await api('/api/system/update', { method: 'POST' });
    } catch (err) { toast(err.message, true); return; }
    sessionStorage.setItem(UPDATE_FLAG, '1');
    $('#settings').classList.add('hidden');
    $('#sysRestart').classList.remove('hidden');
    const before = res.started;
    const t0 = Date.now();
    // Warten, bis der neu gestartete Server antwortet (anderer Startzeitpunkt), dann neu laden
    const wait = async () => {
      try {
        const r = await fetch('/api/ping', { cache: 'no-store' });
        const p = await r.json();
        if (p.started && p.started !== before) { location.reload(); return; }
      } catch (err) { /* noch nicht wieder da */ }
      if (Date.now() - t0 > 120000) {
        $('#sysRestartTitle').textContent = 'Print Manager startet nicht neu';
        $('#sysRestartText').textContent = 'Bitte über das Anwendungsmenü starten. Was passiert ist, steht in '
          + this.ui.shortPath((this.data?.log_file || '').replace(/print-manager\.log$/, 'aktualisierung.log')) + '.';
        return;
      }
      setTimeout(wait, 1000);
    };
    setTimeout(wait, 1500);
  }

  async setAutostart(on) {
    try {
      const res = await this.ui.api('/api/system/autostart', { method: 'POST', json: { on } });
      this.data.autostart = res.autostart;
      this.ui.toast(res.autostart ? 'Startet ab jetzt beim Anmelden im Hintergrund' : 'Startet nicht mehr beim Anmelden');
    } catch (err) { this.ui.toast(err.message, true); }
    this.render();
  }

  async loadPrs() {
    this.prsLoading = true;
    this.render();
    try {
      const res = await this.ui.api('/api/system/prs', { method: 'POST' });
      this.prs = res.prs || [];
      this.prsError = res.error && !this.prs.length ? res.error : '';
    } catch (err) { this.prs = []; this.prsError = err.message; }
    this.prsLoading = false;
    this.render();
  }

  async startTest(number) {
    try {
      this.data.test = await this.ui.api('/api/system/test', { method: 'POST', json: { number } });
      this.ui.toast(`PR #${number} wird vorbereitet, die Testversion öffnet sich gleich in einem eigenen Fenster.`);
    } catch (err) { this.ui.toast(err.message, true); }
    this.prs = null;
    this.render();
    this.load();
  }

  async stopTest() {
    try {
      await this.ui.api('/api/system/test/stop', { method: 'POST' });
    } catch (err) { this.ui.toast(err.message, true); }
    setTimeout(() => this.load(), 800);
  }

  bind() {
    this.ui.$('#sysAutostart').onchange = (e) => this.setAutostart(e.target.checked);
  }
}

function fmtWhen(s) {
  // „2026-12-29 13:05:00“ → „29.12.2026, 13:05“
  const m = /^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})/.exec(s);
  return m ? `${m[3]}.${m[2]}.${m[1]}, ${m[4]}:${m[5]}` : s;
}
