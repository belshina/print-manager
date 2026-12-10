# print-manager – Ausbauplan

Repo: `belshina/print-manager`. Stand: 10.12.2026, M1 bis M4 umgesetzt, M5 als Pull Request.
Regeln und Arbeitsweise stehen in `CLAUDE.md`.
Der Print Manager deckt einen großen Teil von „Teil A – druckarchiv" aus `claude/3d-druck/PLAN.md` ab; dieser Plan beschreibt den weiteren Ausbau.

## Ziel

Dateien schnell finden, Dubletten erkennen (erledigt). Jetzt: festhalten, wie etwas gedruckt wurde (M4),
und vor dem Druck beurteilen, ob ein Modell Stützen braucht (M5, umgesetzt).

## Meilensteine

### M1 – Index (umgesetzt)
Beim Scan jede Datei einmal auswerten und das Ergebnis speichern. Nur neue oder geänderte Dateien (Größe + Änderungszeit) neu berechnen.

- Je Datei: SHA-1, Maße, Volumen, Oberfläche, Dreieckszahl, Objektzahl, 3MF-Metadaten
- SQLite (`sqlite3` aus der Standardbibliothek), abgelegt im lokalen Cache (`~/.cache/print-manager/`), **nicht** im Speicherort: SQLite auf NAS-/Sync-Ordnern ist fehleranfällig, und der Index ist jederzeit neu erzeugbar. Notizen bleiben in `library.json`.
- Läuft im Hintergrund mit Fortschrittsanzeige; eine defekte Datei bricht den Lauf nicht ab
- Weiterhin keine externen Python-Pakete

**Abnahme:** Zweiter Scan ohne Änderungen berechnet keine Datei neu.

### M2 – Finden (umgesetzt)
- Suche zusätzlich in Titel, Designer, Beschreibung
- Maßfilter „passt in L × B × H" (Ausrichtung egal: sortierte Kanten vergleichen)
- Markierung „zu groß für P1S" (256 × 256 × 256 mm, Wert einstellbar)

**Abnahme:** Ein Modell mit nichtssagendem Dateinamen wird über Designer oder Maße gefunden.

### M3 – Dubletten (umgesetzt)

| Stufe | Merkmal | Anzeige |
|---|---|---|
| 1 | gleicher SHA-1 | „identisch" |
| 2 | gleiches Volumen, gleiche Oberfläche, gleiche Dreieckszahl (kleine Toleranz) | „gleiche Form" |
| 3 | gleiche Proportionen, andere Größe | „andere Größe" (optional) |

Umgesetzt am 10.12.2026 (`print_manager/duplicates.py`). Toleranz für Stufe 2: 0,001 % bei Volumen
und Oberfläche. Gemessen an Testkörpern: Rundung beim Export macht bis etwa 0,0003 % aus, eine um
0,05 mm geänderte Stelle an einem 50-mm-Teil gut 0,003 %.
- Erkannt: gedreht, verschoben, ASCII- statt Binär-STL, STL gegen 3MF
- **Grenze:** Gespiegelte Teile liefern dieselben Werte, deshalb ist Stufe 2 immer nur ein Verdacht
- Nicht erkannt: neu vernetzte oder reparierte Modelle, Einzelteile in einer 3MF mit mehreren Objekten
- Test mit der echten Sammlung am 10.12.2026: zwei Dubletten gefunden, dazu ein um 1 % skaliertes Modell
  unter „Andere Größe". Die Toleranz bleibt so.

Oberfläche: Ansicht „Dubletten" mit Gruppen, Vorschaubilder nebeneinander, Pfad, Datum, Notizen.
Aktionen: „Das behalten" führt Notizen, Tags und Bewertung zusammen und verschiebt die übrigen Dateien nach `.print-manager/papierkorb/`; „Kein Duplikat" merkt sich die Entscheidung. Nie automatisch, nie endgültig löschen.

**Abnahme:** Testgruppen für identisch, gedreht und gespiegelt; Verschieben ist rückgängig zu machen.

### M4 – Druckhistorie mit Foto (umgesetzt)

Mehrere Druckeinträge je Modell statt nur „schon gedruckt".

**Daten** (in `library.json`, je Datei eine Liste `prints`):

| Feld | Inhalt |
|---|---|
| `id` | zufällig, vom Server vergeben |
| `date` | `JJJJ-MM-TT` oder leer (unbekannt) |
| `material` | Freitext mit Vorschlägen aus früheren Einträgen |
| `result` | `gut`, `geht so`, `misslungen` |
| `note` | Freitext, z. B. Schichthöhe, Temperatur |
| `photos` | Dateinamen aus `.print-manager/fotos/` |

- `printed` bleibt für Filter und Karten erhalten und ergibt sich aus den Einträgen. Ein altes Häkchen ohne
  Eintrag wird als Eintrag ohne Datum übernommen.
- `library.json` vor dem ersten Schreiben im neuen Format einmalig sichern.
- **Alle Stellen anpassen, die Metadaten kennen**, sonst gehen Einträge verloren: `META_FIELDS`,
  `normalize_meta`, `is_empty_meta`, `_meta_view` (`library.py`) und `merge_meta` (`duplicates.py`).
  Beim Zusammenführen von Dubletten kommen alle Druckeinträge zusammen, das Zurückholen nimmt das zurück.

**Fotos**
- Auswahl per Dateidialog oder Hineinziehen. Im Browser vor dem Hochladen auf höchstens 1600 px
  verkleinern und als JPEG speichern. Das entfernt auch Standortdaten aus Handyfotos.
- Server: Größenlimit, Bildtyp am Inhalt prüfen (`image_mime`), Dateiname selbst vergeben.
- Entfernte Fotos und Fotos gelöschter Einträge in den Papierkorb, nicht löschen.
- **Hochladen direkt vom Handy ist zurückgestellt:** Dafür müsste der Server ohne Passwort im ganzen Netz
  erreichbar sein. Erst nach einer Entscheidung zum Zugriffsschutz.

**Oberfläche:** In der Detailansicht „Druck eintragen" und die Historie, neueste zuerst, Foto groß anklickbar.
Auf der Karte Anzahl und letztes Ergebnis. Filter nach Ergebnis und Material, Sortierung „zuletzt gedruckt".
Die Suche findet auch Material und Notizen der Einträge.

**Abnahme:** Alte `library.json` mit Häkchen wird ohne Verlust übernommen. Eintrag mit Foto anlegen, ändern,
löschen. Dublette mit Historie aussortieren und zurückholen: Alles ist wie vorher. Umbenannte Datei behält
ihre Historie. Ungültige oder zu große Bilder werden abgelehnt.

Umgesetzt am 10.12.2026 (`print_manager/history.py`, `static/js/history.js`), Abnahme in `tests/test_history.py`.
- `library.json` hat jetzt `version: 2`. Die Sicherung heißt `library.vor-druckhistorie.json`; scheitert sie,
  wird nicht geschrieben. Lesen allein schreibt nichts, das alte Häkchen erscheint ohne Umschreiben als Eintrag
  `alt` ohne Datum.
- Mehrere Fotos je Eintrag, höchstens 20, je Foto höchstens 10 MB. Entfernte Fotos liegen in
  `.print-manager/papierkorb/fotos/` (ohne Zurückholen in der Oberfläche).
- Text der Einträge lässt sich wie Notizen auch mit `--host 0.0.0.0` bearbeiten; Fotos hochladen und entfernen
  sowie Einträge löschen nur lokal.
- Filter „Ergebnis“ richtet sich nach dem letzten Druck, „Material“ nach allen Drucken.
- Nebenbei behoben: Bei schmalem Fenster war die Seite breiter als der Bildschirm (Kopfzeile, Detailansicht).
- **Offen:** Wird ein zusammengeführter Eintrag gelöscht und danach die Dublette zurückgeholt, fehlen dort
  die Fotos (sie liegen im Foto-Papierkorb).

### M5 – Überhang-Ampel (umgesetzt)

Umschalter im Viewer, der stützbedürftige Flächen rot färbt.

- **Winkel:** gemessen gegen die Senkrechte. 0° ist eine senkrechte Wand, 90° eine waagerechte Decke.
  Rot ab einem einstellbaren Wert (Standard 45°). Die Bedeutung am Regler erklären, Slicer zählen teils
  andersherum.
- **Auflagefläche ausnehmen:** Dreiecke, deren drei Punkte auf der tiefsten Höhe liegen (Toleranz 0,05 mm).
- Gilt für die Ausrichtung in der Datei, das in der Oberfläche dazuschreiben. Brücken werden nicht erkannt
  und erscheinen ebenfalls rot.
- **Achsen:** `models.js` dreht Z-oben-Formate (`Z_UP`) für three.js, dort zeigt Y nach oben. Deshalb mit den
  fertig transformierten Weltkoordinaten rechnen, nicht mit den Rohdaten.
- Normale aus den Dreieckspunkten berechnen statt aus geglätteten Vertex-Normalen. Gespiegelte
  Transformationen in 3MF drehen die Umlaufrichtung um.
- Wechsel zwischen Ampel, Drahtgitter und normaler Ansicht ohne Neuladen. Nicht bei G-Code und Punktwolken.
  Das gespeicherte Vorschaubild bleibt ungefärbt.

**Abnahme:** Tests mit einfachen Körpern: Würfel (nichts rot), Kegel auf der Spitze je nach Winkel, T-Form
(Unterseite rot, Auflage nicht). STL und 3MF desselben Modells liefern dasselbe. Bei 1 Mio. Dreiecken bleibt
der Regler bedienbar.

Umgesetzt am 10.12.2026 (`static/js/overhang.js`, Anbindung in `models.js`), Abnahme in
`tests/test_overhang.py` (Rechnung, mit Node.js) und `tools/check_overhang.py` (echter Viewer).
- Ein eigenes Netz in Weltkoordinaten ohne Index; der Grenzwinkel ist ein Shader-Parameter. Der Regler
  ändert also nur eine Zahl, die rote Fläche wird höchstens einmal je Bild neu gezählt.
  Gemessen bei 1 Mio. Dreiecken: Einschalten gut 0,1–0,5 s, Zählung je Reglerschritt 3 ms.
- Rot erst **über** dem Grenzwinkel (0,01° Spielraum), damit 45°-Fasen bei 45° grau bleiben.
- Gespiegelte Transformationen: Determinante < 0, dann Umlaufrichtung tauschen. Netze, die insgesamt
  nach innen zeigen (falsch exportiert), erscheinen falsch: Oberseiten rot. Nicht abgefangen.
- Zusätzlich: Anzeige der roten Fläche in cm² und Prozent, Knopf „Von unten“, Grenzwinkel wird gemerkt.
- Nebenbei bemerkt: `box_mesh` in `tests/test_index.py` erzeugt nach innen zeigende Dreiecke (für Maße
  und Dubletten egal), `test_overhang.py` dreht sie deshalb um.

### Später

Reihenfolge noch offen, jeweils erst nach Rücksprache beginnen:

| Idee | Kern | Vorher klären |
|---|---|---|
| Messwerkzeug | zwei Punkte anklicken, Abstand ablesen | – |
| Schnittebene | ins Innere schauen, Ebene verschieben | – |
| Druckkosten | Gramm × Filamentpreis + Strom, Gewicht aus G-Code | Preise und Strompreis |
| Warteschlange | „Als Nächstes drucken", nach Material sortiert | baut auf M4 auf |
| Auto-Tags | lokales Ollama schlägt Tags vor, King bestätigt | Modell und Adresse des Servers |
| `print-designer` | eigene Teile erscheinen automatisch, „Variante erstellen" kopiert den `/teil`-Befehl | Ablageort der Teile |
| Homebox | Filamentbestand anzeigen, QR-Code am Teil | Zugang zur API |
| ZIP-Inhalte | Modelle in ZIP-Dateien anzeigen | niedrige Priorität, ZIPs sind in der Sammlung extrem selten |

## Sicherheit

Fremde Dateien sind nicht vertrauenswürdig: Größenlimits beim Entpacken von 3MF, robuste Fehlerbehandlung beim XML-Lesen. Verschieben von Dateien nur vom lokalen Rechner aus erlauben, wie bei den bestehenden Aktionen „Öffnen" und „Speicherort ändern".

## Startprompt für Claude Code

> Lies `CLAUDE.md` und `PLAN.md`. Prüfe, dass `main` M1 bis M3 enthält und alle Tests durchlaufen.
> Setze dann Meilenstein M4 (Druckhistorie mit Foto) um, nach den Vorgaben und der Abnahme im Plan.
> Lege einen Pull Request gegen `main` an, merge ihn nicht und halte danach an.

Für den nächsten Schritt aus „Später“ erst mit King klären, was als Nächstes kommt.
