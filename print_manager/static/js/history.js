// Druckhistorie mit Foto (M4): mehrere Druckeinträge je Modell mit Datum, Material, Ergebnis, Notiz und Fotos.

export const RESULTS = ['gut', 'geht so', 'misslungen'];
export const resultClass = (r) => 'result r-' + r.replace(/\s+/g, '');
const DEFAULT_MATERIALS = ['PLA', 'PLA+', 'PETG', 'ABS', 'ASA', 'TPU', 'PA', 'PC'];
const MAX_EDGE = 1600; // Fotos vor dem Hochladen verkleinern (PLAN.md)

const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};
export const photoUrl = (name, trash = false) => '/api/photo?name=' + encodeURIComponent(name) + (trash ? '&trash=1' : '');
export const fmtPrintDate = (d) => (d
  ? new Date(d + 'T00:00:00').toLocaleDateString('de-DE', { day: 'numeric', month: 'short', year: 'numeric' })
  : 'ohne Datum');

// Auf höchstens 1600 px verkleinern, nach EXIF drehen, als JPEG speichern.
// Dabei fallen auch die Bild-Metadaten weg, z. B. der Aufnahmeort von Handyfotos.
async function toJpeg(file) {
  const bmp = await createImageBitmap(file, { imageOrientation: 'from-image' });
  const s = Math.min(1, MAX_EDGE / Math.max(bmp.width, bmp.height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(bmp.width * s));
  canvas.height = Math.max(1, Math.round(bmp.height * s));
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#fff'; // durchsichtige PNGs nicht schwarz werden lassen
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(bmp, 0, 0, canvas.width, canvas.height);
  bmp.close?.();
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.85));
  if (!blob) throw new Error('Bild konnte nicht umgewandelt werden');
  return blob;
}

// Gelöschter Druckeintrag oder entferntes Foto in einer Zeile (auch für den Papierkorb der Dubletten-Ansicht)
export function describeRemoved(r, prints = []) {
  if (r.kind === 'print') {
    const e = r.entry;
    return ['Druck vom ' + fmtPrintDate(e.date), e.material, e.result,
      e.photos.length ? (e.photos.length === 1 ? '1 Foto' : `${e.photos.length} Fotos`) : ''].filter(Boolean).join(' · ');
  }
  const entry = prints.find((p) => p.id === r.entry_id);
  return entry ? 'Foto aus dem Druck vom ' + fmtPrintDate(entry.date) : 'Foto';
}
export const fmtRemovedTime = (t) => (t
  ? 'entfernt am ' + new Date(t).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' }) : '');

// Vorschläge für die Material-Felder (Druckhistorie und Warteschlange)
export function fillMaterialList(el, $, materials) {
  const mats = [...new Set([...materials, ...DEFAULT_MATERIALS])];
  $('#materialList').replaceChildren(...mats.map((m) => el('option', { value: m })));
}

const imageFiles = (list) => [...(list || [])].filter((f) => f.type.startsWith('image/') || /\.(jpe?g|png|webp|heic|heif|gif|bmp)$/i.test(f.name));

export class PrintHistory {
  constructor(ui) {
    this.ui = ui; // { $, el, api, toast, currentFile, applyMeta, materials, local }
    this.editing = null; // null = geschlossen, '' = neuer Eintrag, sonst ID
    this.pending = []; // ausgewählte, noch nicht hochgeladene Fotos: { file, url }
    this.dropPhotos = new Set(); // vorhandene Fotos, die beim Speichern wegkommen
    this.busy = false;
    this.gallery = { photos: [], index: 0, caption: '' };
    this.removed = { path: null, items: [] }; // Gelöschtes dieser Datei, zum Zurückholen
    const { $ } = ui;
    $('#hAdd').onclick = () => this.openForm(null);
    $('#hCancel').onclick = () => this.closeForm();
    $('#hForm').onsubmit = (e) => { e.preventDefault(); this.save(); };
    $('#hPhoto').onchange = () => { this.addPending($('#hPhoto').files); $('#hPhoto').value = ''; };
    // Fotos hineinziehen: auf das Formular oder auf einen Eintrag der Liste
    const zone = $('#hForm');
    zone.addEventListener('dragover', (e) => { if (this.canPhoto()) { e.preventDefault(); zone.classList.add('drop'); } });
    zone.addEventListener('dragleave', () => zone.classList.remove('drop'));
    zone.addEventListener('drop', (e) => {
      e.preventDefault();
      zone.classList.remove('drop');
      if (this.canPhoto()) this.addPending(e.dataTransfer.files);
    });
    $('#photoClose').onclick = () => this.closePhoto();
    $('#photoPrev').onclick = () => this.stepPhoto(-1);
    $('#photoNext').onclick = () => this.stepPhoto(1);
    $('#photoView').addEventListener('mousedown', (e) => { if (e.target.id === 'photoView') this.closePhoto(); });
  }

  get photoOpen() { return !this.ui.$('#photoView').classList.contains('hidden'); }
  get formOpen() { return this.editing !== null; }
  canPhoto() { return this.ui.local(); }

  render(f) {
    const { $, el } = this.ui;
    const prints = f.meta.prints || [];
    $('#hCount').textContent = prints.length ? `(${prints.length}×)` : '';
    const local = this.canPhoto();
    const items = prints.map((p) => {
      const li = el('li', { 'data-id': p.id },
        el('div', { class: 'h-main' },
          el('div', {}, el('span', { class: 'when' }, fmtPrintDate(p.date)),
            p.result ? el('span', { class: resultClass(p.result) }, p.result) : null),
          p.material ? el('div', {}, p.material) : null,
          p.note ? el('div', { class: 'h-notes' }, p.note) : null,
          !p.date && !p.material && !p.result && !p.note && !p.photos.length
            ? el('div', { class: 'sub' }, 'früher als „schon gedruckt“ markiert') : null,
          p.photos.length ? el('div', { class: 'h-photos' }, p.photos.map((name, i) =>
            el('button', { class: 'photo', title: 'Foto groß ansehen', onclick: () => this.showPhotos(p, i) },
              el('img', { src: photoUrl(name), alt: 'Foto vom Druck', loading: 'lazy',
                onerror: (e) => e.target.replaceWith('fehlt') })))) : null),
        el('div', { class: 'h-tools' },
          el('button', { title: 'Eintrag bearbeiten', onclick: () => this.openForm(p) }, '✎'),
          local || !p.photos.length
            ? el('button', { title: 'Eintrag löschen', onclick: () => this.remove(p) }, '🗑') : null));
      if (local) {
        // Foto direkt auf einen Eintrag ziehen
        li.addEventListener('dragover', (e) => { e.preventDefault(); li.classList.add('drop'); });
        li.addEventListener('dragleave', () => li.classList.remove('drop'));
        li.addEventListener('drop', (e) => {
          e.preventDefault();
          li.classList.remove('drop');
          const files = imageFiles(e.dataTransfer.files);
          if (files.length) this.upload(this.ui.currentFile(), p.id, files);
        });
      }
      return li;
    });
    $('#hList').replaceChildren(...(items.length ? items
      : [el('li', { class: 'history-empty' }, 'Noch nicht gedruckt.')]));
    this.renderRemoved(f);
  }

  reset(f) {
    this.closeForm();
    this.removed = { path: f.path, items: [] };
    this.ui.$('#hRemoved').open = false;
    this.render(f);
    this.loadRemoved(f);
  }

  async loadRemoved(f) {
    try {
      const res = await this.ui.api('/api/prints/removed?path=' + encodeURIComponent(f.path));
      this.setRemoved(f, res.removed);
    } catch (err) {
      // Nicht wichtig genug für eine Meldung; die Liste bleibt dann leer
    }
  }

  setRemoved(f, items) {
    if (!items) return;
    this.removed = { path: f.path, items };
    if (this.ui.currentFile()?.path === f.path) this.renderRemoved(this.ui.currentFile());
  }

  // Gelöschte Einträge und entfernte Fotos dieser Datei, aufklappbar unter der Historie
  renderRemoved(f) {
    const { $, el } = this.ui;
    const items = this.removed.path === f.path ? this.removed.items : [];
    $('#hRemoved').classList.toggle('hidden', !items.length);
    if (!items.length) return;
    const nPrints = items.filter((r) => r.kind === 'print').length;
    const nPhotos = items.length - nPrints;
    $('#hRemovedSum').textContent = 'Papierkorb: ' + [
      nPrints ? (nPrints === 1 ? '1 gelöschter Eintrag' : `${nPrints} gelöschte Einträge`) : '',
      nPhotos ? (nPhotos === 1 ? '1 entferntes Foto' : `${nPhotos} entfernte Fotos`) : '',
    ].filter(Boolean).join(', ');
    const local = this.canPhoto();
    $('#hRemovedHint').textContent = local ? '' : 'Zurückholen geht nur am Rechner, auf dem der Print Manager läuft.';
    $('#hRemovedList').replaceChildren(...items.map((r) => el('li', { 'data-removed': r.id },
      el('div', { class: 'h-main' },
        el('div', {}, describeRemoved(r, f.meta.prints || [])),
        r.kind === 'print' && r.entry.note ? el('div', { class: 'h-notes' }, r.entry.note) : null,
        el('div', { class: 'sub' }, fmtRemovedTime(r.time)),
        r.blocked ? el('div', { class: 'sub' }, r.blocked) : null,
        r.photos.length ? el('div', { class: 'h-photos' }, r.photos.map((p) => el('span', { class: 'photo' },
          el('img', { src: photoUrl(p.name, true), alt: 'Foto im Papierkorb', loading: 'lazy',
            onerror: (e) => e.target.replaceWith('fehlt') })))) : null),
      local ? el('div', { class: 'h-tools' },
        el('button', { title: 'Wieder in die Druckhistorie übernehmen', disabled: !!r.blocked,
          onclick: () => this.restore(f, [r.id]) }, 'Zurückholen')) : null)));
  }

  async restore(f, ids) {
    if (this.busy) return;
    this.busy = true;
    let done = 0;
    try {
      for (const id of ids) {
        const res = await this.ui.api('/api/prints/restore', { method: 'POST', json: { id } });
        this.ui.applyMeta(f, res.meta, res.materials);
        this.setRemoved(f, res.removed);
        done++;
      }
      this.ui.toast('Zurückgeholt');
    } catch (err) {
      this.ui.toast('Zurückholen fehlgeschlagen: ' + err.message, true);
      if (done) this.loadRemoved(f);
    } finally {
      this.busy = false;
    }
  }

  openForm(entry) {
    const { $, el } = this.ui;
    this.editing = entry ? entry.id : '';
    this.entry = entry;
    this.clearPending();
    this.dropPhotos = new Set();
    // M6: Steht das Modell in der Warteschlange, kommt das Material von dort und der Druck zählt sie herunter
    const queue = entry ? null : this.ui.currentFile()?.meta.queue;
    $('#hDate').value = entry ? entry.date || '' : today();
    $('#hMaterial').value = entry ? entry.material : queue?.material || '';
    $('#hResult').value = entry ? entry.result : '';
    $('#hNotes').value = entry ? entry.note : '';
    $('#hSave').textContent = entry ? 'Speichern' : 'Eintragen';
    $('#hPhotoBox').classList.toggle('hidden', !this.canPhoto());
    $('#hDequeueBox').classList.toggle('hidden', !queue);
    $('#hDequeue').checked = !!queue;
    $('#hDequeueText').textContent = !queue ? ''
      : queue.count > 1 ? `Ein Stück weniger in der Warteschlange (noch ${queue.count - 1})` : 'Aus der Warteschlange nehmen';
    fillMaterialList(el, $, this.ui.materials());
    this.renderFormPhotos();
    $('#hForm').classList.remove('hidden');
    $('#hAdd').classList.add('hidden');
    if (!entry) $('#hMaterial').focus();
  }

  closeForm() {
    const { $ } = this.ui;
    this.editing = null;
    this.entry = null;
    this.clearPending();
    $('#hForm').classList.add('hidden');
    $('#hAdd').classList.remove('hidden');
  }

  addPending(list) {
    const files = imageFiles(list);
    if (!files.length) { this.ui.toast('Keine Bilddatei erkannt', true); return; }
    for (const file of files) this.pending.push({ file, url: URL.createObjectURL(file) });
    this.renderFormPhotos();
  }

  clearPending() {
    this.pending.forEach((p) => URL.revokeObjectURL(p.url));
    this.pending = [];
  }

  renderFormPhotos() {
    const { $, el } = this.ui;
    const old = (this.entry?.photos || []).map((name) => {
      const gone = this.dropPhotos.has(name);
      return el('span', { class: 'thumb-edit' + (gone ? ' gone' : '') },
        el('img', { src: photoUrl(name), alt: '' }),
        el('button', { type: 'button', title: gone ? 'Doch behalten' : 'Foto entfernen (kommt in den Papierkorb)',
          onclick: () => { if (!this.dropPhotos.delete(name)) this.dropPhotos.add(name); this.renderFormPhotos(); } },
        gone ? '↺' : '×'));
    });
    const fresh = this.pending.map((p, i) => el('span', { class: 'thumb-edit new' },
      el('img', { src: p.url, alt: '' }),
      el('button', { type: 'button', title: 'Nicht hochladen',
        onclick: () => { URL.revokeObjectURL(p.url); this.pending.splice(i, 1); this.renderFormPhotos(); } }, '×')));
    $('#hPhotoList').replaceChildren(...old, ...fresh);
    $('#hPhotoInfo').textContent = old.length || fresh.length ? '' : 'oder Bilder hierher ziehen';
  }

  async save() {
    if (this.busy || this.editing === null) return;
    const { $, api, toast } = this.ui;
    const f = this.ui.currentFile();
    const fields = {
      date: $('#hDate').value || null,
      material: $('#hMaterial').value,
      result: $('#hResult').value,
      note: $('#hNotes').value,
    };
    if (this.editing) fields.id = this.editing;
    else if (!$('#hDequeueBox').classList.contains('hidden') && $('#hDequeue').checked) fields.dequeue = true;
    const files = this.pending.map((p) => p.file);
    const drop = [...this.dropPhotos];
    this.busy = true;
    $('#hSave').disabled = true;
    try {
      const res = await api('/api/prints?path=' + encodeURIComponent(f.path), { method: 'POST', json: fields });
      this.ui.applyMeta(f, res.meta, res.materials);
      const id = res.id;
      this.closeForm();
      const dropped = [];
      for (const name of drop) {
        const r = await api(`/api/prints/photo?path=${encodeURIComponent(f.path)}&id=${encodeURIComponent(id)}&remove=${encodeURIComponent(name)}`, { method: 'POST' });
        this.ui.applyMeta(f, r.meta);
        this.setRemoved(f, r.removed);
        const rec = (r.removed || []).find((x) => x.kind === 'photo' && x.photos[0]?.name === name);
        if (rec) dropped.push(rec.id);
      }
      if (files.length) await this.upload(f, id, files);
      else if (dropped.length) {
        toast(dropped.length === 1 ? 'Gespeichert, Foto im Papierkorb' : `Gespeichert, ${dropped.length} Fotos im Papierkorb`,
          false, { label: 'Rückgängig', action: () => this.restore(f, dropped) });
      } else toast('Druck gespeichert');
    } catch (err) {
      toast('Speichern fehlgeschlagen: ' + err.message, true);
    } finally {
      this.busy = false;
      $('#hSave').disabled = false;
    }
  }

  async upload(f, id, files) {
    const { api, toast } = this.ui;
    let done = 0;
    for (const file of files) {
      toast(`Foto ${done + 1} von ${files.length} wird gespeichert …`);
      let blob;
      try {
        blob = await toJpeg(file);
      } catch (err) {
        toast(`${file.name}: kein lesbares Bild (${err.message})`, true);
        continue;
      }
      try {
        const r = await api(`/api/prints/photo?path=${encodeURIComponent(f.path)}&id=${encodeURIComponent(id)}`, {
          method: 'POST', body: blob, headers: { 'Content-Type': 'image/jpeg' } });
        this.ui.applyMeta(f, r.meta);
        done++;
      } catch (err) {
        toast(`${file.name}: ${err.message}`, true);
        return;
      }
    }
    if (done) toast(done === 1 ? 'Foto gespeichert' : `${done} Fotos gespeichert`);
  }

  async remove(entry) {
    const what = fmtPrintDate(entry.date) + (entry.photos.length ? ', Fotos kommen mit in den Papierkorb' : '');
    if (!confirm(`Druckeintrag löschen (${what})?`)) return;
    const f = this.ui.currentFile();
    try {
      const res = await this.ui.api('/api/prints?path=' + encodeURIComponent(f.path),
        { method: 'POST', json: { id: entry.id, delete: true } });
      if (this.editing === entry.id) this.closeForm();
      this.ui.applyMeta(f, res.meta, res.materials);
      this.setRemoved(f, res.removed);
      const rec = (res.removed || []).find((x) => x.kind === 'print' && x.entry.id === entry.id);
      this.ui.toast('Druckeintrag gelöscht', false,
        rec && this.canPhoto() ? { label: 'Rückgängig', action: () => this.restore(f, [rec.id]) } : null);
    } catch (err) {
      this.ui.toast('Löschen fehlgeschlagen: ' + err.message, true);
    }
  }

  showPhotos(p, index) {
    const caption = [fmtPrintDate(p.date), p.material, p.result].filter(Boolean).join(' · ');
    this.gallery = { photos: p.photos, index, caption };
    this.ui.$('#photoView').classList.remove('hidden');
    this.stepPhoto(0);
  }

  stepPhoto(delta) {
    const { $ } = this.ui;
    const g = this.gallery;
    g.index = Math.max(0, Math.min(g.photos.length - 1, g.index + delta));
    $('#photoImg').src = photoUrl(g.photos[g.index]);
    $('#photoCaption').textContent = g.caption + (g.photos.length > 1 ? ` (${g.index + 1}/${g.photos.length})` : '');
    $('#photoPrev').classList.toggle('hidden', g.photos.length < 2);
    $('#photoNext').classList.toggle('hidden', g.photos.length < 2);
    $('#photoPrev').disabled = g.index === 0;
    $('#photoNext').disabled = g.index === g.photos.length - 1;
  }

  closePhoto() {
    this.ui.$('#photoView').classList.add('hidden');
    this.ui.$('#photoImg').removeAttribute('src');
  }
}
