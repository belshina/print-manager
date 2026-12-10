// Druckhistorie mit Foto (M4): mehrere Drucke je Modell mit Datum, Material, Ergebnis, Notiz und Foto.

const RESULTS = { '': '', gelungen: 'gelungen', maengel: 'mit Mängeln', fehlgeschlagen: 'fehlgeschlagen' };
const DEFAULT_MATERIALS = ['PLA', 'PLA+', 'PETG', 'ABS', 'ASA', 'TPU', 'PA', 'PC'];
const MAX_EDGE = 2048; // Handyfotos vor dem Hochladen verkleinern

const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};
export const photoUrl = (name) => '/api/photo?name=' + encodeURIComponent(name);
export const fmtPrintDate = (d) => (d
  ? new Date(d + 'T00:00:00').toLocaleDateString('de-DE', { day: 'numeric', month: 'short', year: 'numeric' })
  : 'ohne Datum');

// Verkleinert und dreht nach EXIF. Nebenbei fallen dabei die Metadaten (z. B. GPS-Position) weg.
async function shrinkPhoto(file) {
  try {
    const bmp = await createImageBitmap(file, { imageOrientation: 'from-image' });
    const s = Math.min(1, MAX_EDGE / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bmp.width * s));
    canvas.height = Math.max(1, Math.round(bmp.height * s));
    canvas.getContext('2d').drawImage(bmp, 0, 0, canvas.width, canvas.height);
    bmp.close?.();
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.85));
    if (blob) return blob;
  } catch (err) {
    console.warn('Foto konnte nicht verkleinert werden, sende Original:', err);
  }
  return file; // der Server prüft den Inhalt selbst
}

export class PrintHistory {
  constructor(ui) {
    this.ui = ui; // { $, el, api, toast, currentFile, applyMeta, materials }
    this.editing = null; // null = geschlossen, '' = neuer Eintrag, sonst ID
    this.busy = false;
    const { $ } = ui;
    $('#hAdd').onclick = () => this.openForm(null);
    $('#hCancel').onclick = () => this.closeForm();
    $('#hForm').onsubmit = (e) => { e.preventDefault(); this.save(); };
    $('#hPhoto').onchange = () => {
      const file = $('#hPhoto').files[0];
      $('#hPhotoInfo').textContent = file ? file.name : '';
      if (file) $('#hPhotoRemove').checked = false;
    };
    $('#photoClose').onclick = () => this.closePhoto();
    $('#photoView').addEventListener('mousedown', (e) => { if (e.target.id === 'photoView') this.closePhoto(); });
  }

  get photoOpen() { return !this.ui.$('#photoView').classList.contains('hidden'); }
  get formOpen() { return this.editing !== null; }

  render(f) {
    const { $, el } = this.ui;
    const hist = f.meta.history || [];
    $('#hCount').textContent = hist.length ? `(${hist.length}×)` : '';
    const items = hist.map((h) => el('li', { 'data-id': h.id },
      h.photo
        ? el('button', { class: 'photo', title: 'Foto ansehen', onclick: () => this.showPhoto(h) },
          el('img', { src: photoUrl(h.photo), alt: 'Foto vom Druck', loading: 'lazy', onerror: (e) => e.target.replaceWith('Foto fehlt') }))
        : el('button', { class: 'photo', title: 'Foto hinzufügen', onclick: () => this.openForm(h, true) }, '📷'),
      el('div', {},
        el('div', {}, el('span', { class: 'when' }, fmtPrintDate(h.date)),
          h.result ? el('span', { class: 'result ' + h.result }, RESULTS[h.result]) : null),
        h.material ? el('div', {}, h.material) : null,
        h.notes ? el('div', { class: 'h-notes' }, h.notes) : null,
        !h.date && !h.material && !h.result && !h.notes && !h.photo
          ? el('div', { class: 'sub' }, 'früher als „schon gedruckt“ markiert') : null),
      el('div', { class: 'h-tools' },
        el('button', { title: 'Eintrag bearbeiten', onclick: () => this.openForm(h) }, '✎'),
        el('button', { title: 'Eintrag löschen', onclick: () => this.remove(h) }, '🗑'))));
    $('#hList').replaceChildren(...(items.length ? items
      : [el('li', { class: 'history-empty' }, 'Noch nicht gedruckt.')]));
  }

  reset(f) {
    this.closeForm();
    this.render(f);
  }

  openForm(entry, pickPhoto = false) {
    const { $, el } = this.ui;
    this.editing = entry ? entry.id : '';
    $('#hDate').value = entry ? entry.date || '' : today();
    $('#hMaterial').value = entry ? entry.material : '';
    $('#hResult').value = entry ? entry.result : '';
    $('#hNotes').value = entry ? entry.notes : '';
    $('#hPhoto').value = '';
    $('#hPhotoInfo').textContent = entry?.photo ? 'Foto vorhanden' : '';
    $('#hPhotoLabel').firstChild.textContent = entry?.photo ? '📷 Foto ersetzen' : '📷 Foto wählen';
    $('#hPhotoRemove').checked = false;
    $('#hPhotoRemoveBox').classList.toggle('hidden', !entry?.photo);
    $('#hSave').textContent = entry ? 'Speichern' : 'Eintragen';
    const mats = [...new Set([...this.ui.materials(), ...DEFAULT_MATERIALS])];
    $('#materialList').replaceChildren(...mats.map((m) => el('option', { value: m })));
    $('#hForm').classList.remove('hidden');
    $('#hAdd').classList.add('hidden');
    if (pickPhoto) $('#hPhoto').click();
    else if (!entry) $('#hMaterial').focus();
  }

  closeForm() {
    const { $ } = this.ui;
    this.editing = null;
    $('#hForm').classList.add('hidden');
    $('#hAdd').classList.remove('hidden');
  }

  async save() {
    if (this.busy || this.editing === null) return;
    const { $, api, toast } = this.ui;
    const f = this.ui.currentFile();
    const path = encodeURIComponent(f.path);
    const fields = {
      date: $('#hDate').value || null,
      material: $('#hMaterial').value,
      result: $('#hResult').value,
      notes: $('#hNotes').value,
    };
    if (this.editing) fields.id = this.editing;
    const file = $('#hPhoto').files[0];
    const removePhoto = $('#hPhotoRemove').checked;
    this.busy = true;
    $('#hSave').disabled = true;
    try {
      const res = await api('/api/history?path=' + path, { method: 'POST', json: fields });
      this.ui.applyMeta(f, res.meta, res.materials);
      const id = res.id;
      this.closeForm();
      if (file) {
        toast('Foto wird hochgeladen …');
        const blob = await shrinkPhoto(file);
        const up = await api(`/api/history/photo?path=${path}&id=${encodeURIComponent(id)}`, {
          method: 'POST', body: blob, headers: { 'Content-Type': blob.type || 'application/octet-stream' } });
        this.ui.applyMeta(f, up.meta);
        toast('Druck mit Foto gespeichert');
      } else if (removePhoto) {
        const up = await api(`/api/history/photo?path=${path}&id=${encodeURIComponent(id)}&remove=1`, { method: 'POST' });
        this.ui.applyMeta(f, up.meta);
        toast('Foto entfernt');
      } else {
        toast('Druck gespeichert');
      }
    } catch (err) {
      toast('Speichern fehlgeschlagen: ' + err.message, true);
    } finally {
      this.busy = false;
      $('#hSave').disabled = false;
    }
  }

  async remove(entry) {
    const what = fmtPrintDate(entry.date) + (entry.photo ? ' samt Foto' : '');
    if (!confirm(`Druck-Eintrag (${what}) löschen?`)) return;
    const f = this.ui.currentFile();
    try {
      const res = await this.ui.api('/api/history?path=' + encodeURIComponent(f.path),
        { method: 'POST', json: { id: entry.id, delete: true } });
      if (this.editing === entry.id) this.closeForm();
      this.ui.applyMeta(f, res.meta, res.materials);
    } catch (err) {
      this.ui.toast('Löschen fehlgeschlagen: ' + err.message, true);
    }
  }

  showPhoto(h) {
    const { $ } = this.ui;
    $('#photoImg').src = photoUrl(h.photo);
    $('#photoCaption').textContent = [fmtPrintDate(h.date), h.material, RESULTS[h.result]].filter(Boolean).join(' · ');
    $('#photoView').classList.remove('hidden');
  }

  closePhoto() {
    this.ui.$('#photoView').classList.add('hidden');
    this.ui.$('#photoImg').removeAttribute('src');
  }
}
