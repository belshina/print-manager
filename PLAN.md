# print-manager – Ausbauplan

Repo: `belshina/print-manager`. Stand: 11.12.2026, M1 bis M6 samt den Lücken aus M4 umgesetzt, dazu „In Bambu Studio öffnen“.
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
  `.print-manager/papierkorb/fotos/`, Zurückholen siehe „Lücken aus M4“.
- Text der Einträge lässt sich wie Notizen auch mit `--host 0.0.0.0` bearbeiten; Fotos hochladen und entfernen
  sowie Einträge löschen nur lokal.
- Filter „Ergebnis“ richtet sich nach dem letzten Druck, „Material“ nach allen Drucken.
- Nebenbei behoben: Bei schmalem Fenster war die Seite breiter als der Bildschirm (Kopfzeile, Detailansicht).
- ~~Offen: Wird ein zusammengeführter Eintrag gelöscht und danach die Dublette zurückgeholt, fehlen dort
  die Fotos.~~ Behoben, siehe „Lücken aus M4“.

#### Lücken aus M4 (umgesetzt)

Nachgebessert am 10.12.2026, Abnahme in `tests/test_history.py` (`RestoreTests`,
`test_restore_via_api_local_only`) und `tools/check_history_ui.py` (echter Browser).

1. **Gelöschte Einträge und entfernte Fotos zurückholen.** Jedes Löschen und Entfernen schreibt vorher
   einen Datensatz nach `.print-manager/papierkorb/druckhistorie.json` (bei schreibgeschütztem Ordner
   `<kennung>-fotos/papierkorb.json`): ganzer Eintrag samt Fotonamen bzw. Foto mit Eintrags-ID, dazu
   Pfad und Inhalts-Hash der Datei. `library.json` ändert sich dafür nicht.
   - Oberfläche: „Rückgängig“ in der Meldung direkt danach, aufklappbar „Papierkorb: …“ unter der
     Historie in der Detailansicht, alle Modelle im Papierkorb der Dubletten-Ansicht. Die Fotos sind dort
     als Vorschau zu sehen (`/api/photo?trash=1`).
   - Ziel finden: Eintrag zur alten Datei, sonst über den Hash (umbenannt). Ein Foto geht zu dem Modell,
     das den Eintrag jetzt hat (z. B. nach Zusammenführen). Ist der Eintrag selbst gelöscht, muss er zuerst
     zurück; die Oberfläche sperrt den Knopf und sagt das.
   - Zurückholen nur lokal, wie Löschen. Zurückgeholte Datensätze fallen weg, die Fotodateien wandern vom
     Papierkorb zurück nach `fotos/`. Eine defekte Protokolldatei wird als `.broken-…` gesichert;
     Pfade und Fotonamen daraus werden geprüft.
2. **Dublette zurückholen bringt ihre Fotos mit.** `restore_trash` holt alle Fotos, auf die die
   zurückgeholten Notizen verweisen, aus dem Foto-Papierkorb zurück (`_revive_photos`). Der gelöschte
   Eintrag bleibt bei der behaltenen Datei gelöscht, lässt sich dort aber ebenfalls zurückholen; beide
   teilen sich dann das Foto.

- Nachtrag 11.12.2026: Das Formular „Druck eintragen“ war im breiten Fenster 36 px zu breit (Material-Feld
  in der Grid-Spalte ohne `min-width: 0`). Beim Öffnen rutschte das Panel deshalb nach links und wirkte
  abgeschnitten. Behoben, `tools/check_history_ui.py` prüft das jetzt.
- **Grenze:** Fotos, die vor diesem Stand entfernt wurden, haben keinen Datensatz. Sie liegen weiter in
  `papierkorb/fotos/`, erscheinen aber nicht in der Oberfläche.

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

### M6 – Warteschlange (umgesetzt)

„Als Nächstes drucken“: Modelle vormerken und nach Material gruppiert abarbeiten. Baut auf M4 auf.

**Daten** (in `library.json`, je Datei ein Feld `queue`, fehlt = nicht vorgemerkt):

| Feld | Inhalt |
|---|---|
| `added` | Zeitpunkt der Aufnahme, bestimmt die Reihenfolge innerhalb eines Materials |
| `material` | Freitext wie in der Druckhistorie, vorbelegt mit dem Material des letzten Drucks |
| `count` | Stückzahl 1–999 |
| `note` | Freitext, z. B. Farbe, für wen |

- Steht bei den Notizen und wandert deshalb mit: umbenannte Datei, Dubletten zusammenführen (die Warteschlange
  der behaltenen Datei gilt, sonst die älteste), Zurückholen.
- **Alle Stellen, die Metadaten kennen**, wie bei M4: `META_FIELDS`, `normalize_meta`, `is_empty_meta`,
  `_meta_view`, `merge_meta`. `/api/meta` darf `queue` nicht setzen, nur `/api/queue`.
- `library.json` bekommt `version: 3`. Vor dem ersten Schreiben wird eine Datei mit Version 2 einmalig als
  `library.vor-warteschlange.json` gesichert (Version 1 weiter als `library.vor-druckhistorie.json`).
  Ältere Programmstände lesen die Datei weiter und lassen das Feld stehen.
- Druck eintragen mit „aus der Warteschlange nehmen“ zählt die Stückzahl herunter, beim letzten Stück fällt
  das Modell heraus. Beides in einem Schreibvorgang.
- Reiner Text wie Notizen, deshalb auch mit `--host 0.0.0.0` änderbar. Es wird keine Datei bewegt.

**Oberfläche:** Knopf „Warteschlange (n)“ in der Werkzeugleiste öffnet eine eigene Ansicht: Gruppen je Material
(alphabetisch, „Material offen“ zuletzt), darin die älteste Vormerkung zuerst, mit Vorschaubild, Stückzahl, Notiz
und den Knöpfen „Ansehen“, „✓ Gedruckt“ (öffnet „Druck eintragen“ vorbelegt) und „Entfernen“ (mit Rückgängig).
In der Detailansicht „+ Als Nächstes drucken“ bzw. Material, Stück und Notiz zum Ändern. Auf der Kachel ein
Hinweis, im Filter „Druckstatus“ der Eintrag „In der Warteschlange“. Die Suche findet Material und Notiz.

**Abnahme:** Vormerken, ändern, entfernen und rückgängig machen. Zwei Stück vorgemerkt, zweimal gedruckt: erst
1 übrig, dann draußen. Umbenannte Datei und zusammengeführte Dublette behalten die Vormerkung, Zurückholen stellt
den alten Stand her. `library.json` aus M4 wird gesichert, nichts geht verloren. Ungültige Stückzahl wird
abgelehnt.

Umgesetzt am 11.12.2026 (`print_manager/print_queue.py`, `static/js/queue.js`), Abnahme in `tests/test_queue.py`
und `tools/check_queue_ui.py` (echter Browser).

### Zwischendurch: In Bambu Studio öffnen (umgesetzt)

Auf Kings Wunsch vom 11.12.2026, außerhalb der Reihenfolge. Knopf „In Bambu Studio“ in der Detailansicht.

- Sucht `bambu-studio`/`BambuStudio` im Suchpfad, sonst das Flatpak `com.bambulab.BambuStudio`
  (`~/.local/share/flatpak` oder `/var/lib/flatpak`). Kein Aufruf von `flatpak info`, nur ein Blick ins
  Verzeichnis, damit `/api/state` schnell bleibt.
- Flatpak-Start: `flatpak run --file-forwarding com.bambulab.BambuStudio @@ <Datei> @@`. Das Flatpak darf
  laut Manifest `home`, `/media` und `/run/media` lesen; alles andere (z. B. `/mnt`) reicht das
  Dokumentenportal durch.
- Nur für lokale Aufrufe, nur für 3MF, STL, OBJ, AMF, STEP; Pfad über `lib.resolve`, Start ohne Shell.
- Prüfung: `tests/test_slicer.py`, `tools/check_slicer_ui.py` (mit Ersatzskript statt Bambu Studio).
  Mit dem echten Flatpak nur bei King prüfbar.
- Offen: Andere Slicer (OrcaSlicer, PrusaSlicer) nach demselben Muster, falls gewünscht.

### Fehlerbehebung: Tags landen beim nächsten Objekt (behoben)

Kings Meldung vom 12.12.2026: Ein Tag landete manchmal zusätzlich bei der nächsten Datei, alte Tags gingen
verloren. Ursachen: Das Tag-Feld speicherte beim Verlassen („change“, in Firefox erst beim Blur), halb
Getipptes blieb beim Wechsel der Datei im Feld stehen, die Rücktaste im leeren Feld löschte den letzten Tag,
und die Oberfläche schickte immer die ganze Tag-Liste (veralteter Stand überschrieb neuere Tags).
Hauptursache: Die Detailansicht merkte sich ihre Datei nur über den Platz in der Liste. Lädt die Liste im
Hintergrund neu (Einlesen/Index läuft, „Neu einlesen“) und kommt eine Datei davor dazu, zeigte der Platz
auf die Nachbardatei – Tags und Bewertung landeten dort.

- Detailansicht merkt sich den Pfad (`state.currentPath`), `currentFile()` sucht die Datei nach dem Neuladen
  wieder; gespeicherte Metadaten werden auch auf das neue Objekt übertragen und sofort angezeigt.
- Solange getippter Text nicht übernommen ist, steht darunter „Noch nicht gespeichert – mit Enter oder Komma
  übernehmen“.
- Tags nur per Enter, Komma oder Auswahl aus der Vorschlagsliste, immer für die Datei, der das Feld gehört
  (`dataset.path`). Beim Wechsel, Schließen und Neuladen wird das Feld geleert. Entfernen nur über das ×.
- `/api/meta` kennt `add_tags` und `remove_tags`; der Server ergänzt bzw. entfernt einzeln auf dem
  aktuellen Stand von `library.json`. `tags` (ganze Liste ersetzen) bleibt für ältere Aufrufe erhalten.
  Mehr als 30 Tags: Fehlermeldung statt stillem Abschneiden.
- Prüfung: `tests/test_print_manager.py`, `tools/check_tags_ui.py` (Chromium, mit `--firefox` auch Firefox).

### Später

Reihenfolge noch offen, jeweils erst nach Rücksprache beginnen:

| Idee | Kern | Vorher klären |
|---|---|---|
| Messwerkzeug | zwei Punkte anklicken, Abstand ablesen | – |
| Schnittebene | ins Innere schauen, Ebene verschieben | – |
| Druckkosten | Gramm × Filamentpreis + Strom, Gewicht aus G-Code | Preise und Strompreis |
| Auto-Tags | lokales Ollama schlägt Tags vor, King bestätigt | Modell und Adresse des Servers |
| `print-designer` | eigene Teile erscheinen automatisch, „Variante erstellen" kopiert den `/teil`-Befehl | Ablageort der Teile |
| Homebox | Filamentbestand anzeigen, QR-Code am Teil | Zugang zur API |
| ZIP-Inhalte | Modelle in ZIP-Dateien anzeigen | niedrige Priorität, ZIPs sind in der Sammlung extrem selten |

## Sicherheit

Fremde Dateien sind nicht vertrauenswürdig: Größenlimits beim Entpacken von 3MF, robuste Fehlerbehandlung beim XML-Lesen. Verschieben von Dateien nur vom lokalen Rechner aus erlauben, wie bei den bestehenden Aktionen „Öffnen" und „Speicherort ändern".

## Startprompt für Claude Code

Alle Meilensteine bis M6 sind umgesetzt. Den nächsten Schritt aus „Später“ wählt King; `<Idee>` ersetzen:

> Lies `CLAUDE.md` und `PLAN.md`. Prüfe, dass `main` M1 bis M6 samt den Lücken aus M4 enthält und alle
> Tests durchlaufen. Setze dann aus „Später“ die Idee `<Idee>` um. Kläre vorher mit mir, was in der Spalte
> „Vorher klären“ steht, und schreibe Vorgaben und Abnahme als neuen Meilenstein in `PLAN.md`.
> Lege einen Pull Request gegen `main` an, merge ihn nicht und halte danach an.
