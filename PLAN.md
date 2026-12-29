# print-manager – Ausbauplan

Repo: `belshina/print-manager`. Stand: 29.12.2026, M1 bis M8 samt den Lücken aus M4 umgesetzt, dazu „In Bambu Studio öffnen“. M9 (Downloads übernehmen) als Pull Request.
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

### M7 – Eigene Teile aus print-designer (umgesetzt)

Die Teile aus `belshina/print-designer` (`teile/<name>/`) im Print Manager sehen und in die Sammlung holen,
ohne dass doppelte Dateien entstehen. Geklärt mit King am 11.12.2026:

- **Zugriff über den lokalen Klon.** print-designer ist ein privates Repo, ohne Anmeldung liefert GitHub nichts.
  King hat den Klon auf demselben Rechner (holt ihn ohnehin per `git pull`). Der Ordner wird unter ⚙ eingetragen
  (`config.json`, Schlüssel `designer`), „Von GitHub aktualisieren“ führt `git pull --ff-only` aus, ebenso das Öffnen der Ansicht (höchstens alle
  5 Minuten; Wunsch von King nach dem ersten Test, der Knopf allein war zu unauffällig). Kein Token im Print
  Manager; `GIT_TERMINAL_PROMPT=0`, damit git nie auf eine Eingabe wartet; Zeitlimit 120 s.
- **Übernehmen kopiert** die Exporte (STL, 3MF, STEP) nach `<Sammlung>/print-designer/<teil>/`, mit Tag
  `print-designer` und Notiz „Aus print-designer: teile/<teil> – <Titel>“ samt Zweck.
- **Dublettenprüfung beim erneuten Holen** über den SHA-1 aus dem Index: Liegt eine inhaltsgleiche Datei schon
  irgendwo in der Sammlung, wird nicht kopiert. Eine geänderte Fassung kommt als `<name> (JJJJ-MM-TT).<endung>`
  neben die alte, nie wird überschrieben (Kopie über Temp-Datei und `os.link`). Gleiche Form mit anderem Inhalt
  erkennt danach die Dubletten-Ansicht (M3).
- Gelesen wird aus `spec.md` (Titel, Zweck, „Beispielteil“, Druckhistorie), `bericht.md` (Prüfergebnis, Maße,
  Gewicht, Material, Parameter), `modell.py` (Vorlage), `renders/ansichten.png` (Vorschau), `export/`.
- **Variante erstellen** kopiert einen `/teil`-Befehl („Variante von teile/<name> (<Titel>), Vorlage <v>“, die
  bisherigen Parameter und „Ändern: “) in die Zwischenablage.
- Der Klon gilt als fremde Datei: Teilenamen nur `[A-Za-z0-9._-]`, keine Verknüpfungen, Textdateien höchstens
  256 KB, Vorschau höchstens 10 MB und nur PNG, Export höchstens 500 MB, höchstens 1000 Teile. Ein defektes Teil
  hält die Liste nicht auf.
- Alles unter `/api/designer*` nur für lokale Aufrufe: liest außerhalb der Sammlung, kopiert und startet git.
- `library.json` ändert ihr Format nicht.

**Oberfläche:** Knopf „Eigene Teile“ (nur am Rechner selbst). Ohne eingetragenen Ordner eine Eingabe mit
Vorschlag (übliche Orte wie `~/print-designer`). Sonst Kacheln mit Vorschaubild, Zustand (Neu, Geändert, In der
Sammlung, Nicht gebaut), Prüffehler, Maße, Material, Gewicht, Zweck, letztem Druck und den Exportdateien mit
Punkt „in der Sammlung“; Knöpfe „In Sammlung übernehmen“, „In Sammlung zeigen“, „Variante erstellen“, oben
„Von GitHub aktualisieren“ und „Alle neuen übernehmen (n)“, darunter eine Zeile mit letztem Abruf und letztem
Commit (oder der Fehlermeldung von git). Eigene Teile oben, Beispiele darunter.

**Abnahme:** Ordner eintragen, falscher Ordner wird abgelehnt. Teil übernehmen, zweites Übernehmen kopiert nichts.
Umbenannte Kopie in der Sammlung zählt als vorhanden. Nach einer Änderung auf GitHub holt das Öffnen der Ansicht bzw. „Von GitHub aktualisieren“ den
neuen Stand, die neue Fassung kommt neben die alte, die alte bleibt unverändert. Fremde Pfade (`../`,
Verknüpfungen) werden abgelehnt.

Umgesetzt am 11.12.2026 (`print_manager/designer.py`, `static/js/designer.js`), Abnahme in
`tests/test_designer.py` und `tools/check_designer_ui.py` (echter Browser, mit lokalem git-Remote statt GitHub).
- Offen: Mit Kings echtem Klon und seiner git-Anmeldung prüfen (SSH-Schlüssel mit Passphrase ohne laufenden
  Agent scheitert mit Meldung, statt nachzufragen).
- Idee: „Variante erstellen“ auch in der Detailansicht einer übernommenen Datei.
- Klon-Erkennung über `git rev-parse` (auch Unterordner eines Repos); kein Klon (ZIP): Knopf gesperrt, Grund und
  `git clone`-Befehl stehen in der Statuszeile. Zugangsdaten in der Remote-Adresse werden nie angezeigt.
- Nebenbei behoben (Kings erster Test): Ein gespeicherter Ordner-, Tag- oder Materialfilter, den es in der
  Sammlung nicht gibt, blendete unsichtbar alle Dateien aus. Wird jetzt verworfen; blenden Suche und Filter alles
  aus, erscheint ein Hinweis mit „Filter zurücksetzen“.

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

### M8 – Ohne Terminal nutzen, Fedora Kinoite (umgesetzt)

Kings Wunsch vom 29.12.2026: eine Einbindung ins System, damit er nicht immer über das Terminal gehen muss.
Zielsystem ist **Fedora Kinoite** (KDE Plasma, atomares System: Basissystem schreibgeschützt, Programme
als Flatpak, Pakete nur per `rpm-ostree`). Bisher brauchte King das Terminal zum Aktualisieren
(`update.sh`), zum Testen von Pull Requests (`test.sh`), für Fehlermeldungen beim Start und zum Beenden,
wenn kein Fenster offen war. Die einmalige Installation (`git clone`, `install.sh`) bleibt im Terminal.

- **Herkunft merken:** `install.sh` schreibt `install.json` neben das installierte Programm: Quellordner,
  installierter Commit, Startbefehl, Zeitpunkt. Ohne diese Datei (Start aus dem Quellordner, Testversion,
  Installation von vor M8) gibt es Aktualisieren und Testen nicht, die Oberfläche nennt den Grund.
  Der Quellordner wird geprüft (`update.sh`, `test.sh`, `install.sh`, `.git` vorhanden, git installiert).
- **Aktualisieren** (⚙ → „Programm“): „Nach Updates suchen“ macht `git fetch origin main` im Quellordner
  und listet die Commits zwischen installiertem Stand und `origin/main` (höchstens 50, ohne Merges). Das
  läuft auch selbsttätig im Hintergrund, höchstens alle 6 Stunden; ein roter Punkt am ⚙ zeigt eine neue
  Version. „Jetzt aktualisieren“ speichert offene Notizen, startet `update.sh --neustart PID PORT` losgelöst
  und beendet den Server. Das Skript wartet, bis der Prozess weg ist (Zombie zählt als beendet), führt das
  bisherige Update aus und startet den Print Manager mit `--no-browser` auf demselben Port neu, auch wenn
  das Update scheiterte (dann läuft die alte Version weiter). Die offene Seite wartet auf einen Server mit
  neuem Startzeitpunkt (`/api/ping` → `started`), lädt neu und meldet das Ergebnis aus `aktualisierung.log`.
- **Pull Request testen:** `test.sh --liste` gibt die offenen PRs aus (gleiche Regeln wie bisher: nur
  Branches des eigenen Repos, nicht schon gemergt). „Testen“ startet `test.sh <Nr>` losgelöst, Ausgabe nach
  `test.log`; die Testversion öffnet sich mit `--app`. test.sh setzt `PRINT_MANAGER_TESTVERSION`, die
  Testversion zeigt ein oranges Abzeichen und bietet selbst kein Aktualisieren an. „Testversion beenden“
  schickt `/api/shutdown` an Port 8766. Eine Testversion zur Zeit; während sie läuft, kein Aktualisieren.
- **Autostart:** Schalter „Beim Anmelden im Hintergrund starten“ schreibt
  `~/.config/autostart/print-manager.desktop` (`--no-browser`), `install.sh` schreibt ihn bei jedem Update
  mit dem aktuellen Startbefehl neu, `--uninstall` entfernt ihn. Auch als `print-manager --autostart ein|aus`.
- **Menü:** Der Menüeintrag hat die Aktion „Print Manager beenden“ (`print-manager --quit`).
- **Meldungen ohne Terminal:** Ohne Terminal gehen Ausgaben nach `~/.local/state/print-manager/print-manager.log`
  (ab 1 MB wird die alte zu `.log.1`). Startfehler (Port belegt, Ordner fehlt) zusätzlich als
  Desktop-Benachrichtigung (`notify-send`, sonst `kdialog --passivepopup`).
- **Eigenes Fenster auf Kinoite:** `--app` findet Chromium, Chrome, Brave, Edge, Vivaldi und ungoogled-chromium
  auch als Flatpak (Blick ins Flatpak-Verzeichnis wie bei Bambu Studio), sonst wie bisher der Standardbrowser.
- Alles unter `/api/system*` nur lokal und mit dem üblichen Header gegen Cross-Site-Anfragen. Start immer ohne
  Shell, PR-Nummer und PID/Port nur als Zahlen, `GIT_TERMINAL_PROMPT=0`. `library.json` ändert sich nicht.

**Abnahme:** Installation merkt sich Quelle und Stand. Neue Commits auf GitHub erscheinen unter ⚙, „Jetzt
aktualisieren“ installiert und startet neu, die Seite lädt sich selbst. Gescheitertes Update lässt die alte
Version laufen. Offener PR erscheint, „Testen“ startet die Testversion mit Abzeichen, gemergte und fremde PRs
erscheinen nicht. Autostart an und aus. `--quit` beendet. Flatpak-Browser wird gefunden.

Umgesetzt am 29.12.2026 (`print_manager/system.py`, `static/js/system.js`, `update.sh --neustart`,
`test.sh --liste`), Abnahme in `tests/test_system.py` (mit lokalem git-Remote, echtem `install.sh`/`update.sh`)
und `tools/check_system_ui.py` (echter Browser, ganze Kette: installieren, aktualisieren, PR testen).
- Erstes Mal: Die laufende Installation hat noch kein `install.json`, deshalb einmal `update.sh` im Terminal.
- Nur in der Cloud geprüft, nicht auf Kinoite selbst: Ob `notify-send` dort vorhanden ist, ob Plasma die
  Aktion „Print Manager beenden“ zeigt und wie sich Chromium als Flatpak mit `--app` verhält, prüft King.
- Idee: Dateien aus Dolphin heraus „Mit Print Manager öffnen“ (MIME-Typen STL/3MF), springt zur Datei in der
  Sammlung. Braucht einen Sprung per Adresse in der Oberfläche.

### M9 – Downloads übernehmen (Pull Request)

Kings Frage vom 29.12.2026: gespeicherte Modelle auf MakerWorld per Befehl direkt auf die Festplatte holen.
**Nicht umgesetzt:** MakerWorld verbietet in den Nutzungsbedingungen (Abschnitt 9) Zugriffe per Robot oder anderen
automatischen Hilfsmitteln, eine öffentliche Schnittstelle gibt es nicht, und nach etwa 10 Downloads kommen
Captchas. King entschied: Er klickt auf MakerWorld weiter selbst auf Herunterladen, der Print Manager erledigt
das Einsortieren. Vor dem Messwerkzeug.

- **Beobachten:** Ein Hintergrundfaden schaut alle 4 s in den Download-Ordner (nur oberste Ebene, alle
  Druckdatei-Endungen aus `FILE_TYPES`, keine versteckten Dateien und Verknüpfungen, höchstens 300 neueste,
  höchstens 1 GB je Datei). Fertig ist eine Datei, wenn kein `name.part`/`.crdownload` daneben liegt, sie nicht leer
  ist und die letzte Änderung mindestens 3 s her ist. Dann wird sie wie beim Scan ausgewertet (`analyse_file`:
  SHA-1, Maße, Titel, Designer). Eine defekte Datei hält nichts auf.
- **Ordner:** unter ⚙ eintragbar; ohne Eintrag `XDG_DOWNLOAD_DIR` aus `~/.config/user-dirs.dirs`, sonst
  `~/Downloads`. Der Ordner darf nicht in der Sammlung liegen und die Sammlung nicht in ihm. Beobachten und
  Desktop-Meldung lassen sich einzeln abschalten (`config.json`: `downloads`, `downloads_watch`, `downloads_notify`).
- **Dubletten:** gleicher SHA-1 wie eine Datei der Sammlung („Schon in der Sammlung“), gleiche Form nach Stufe 2
  aus M3 („Gleiche Form wie“), gleicher SHA-1 wie eine ältere Datei im Download-Ordner („Zweimal heruntergeladen“).
  „Alle neuen übernehmen“ lässt Dateien mit Hinweis aus; einzeln geht „Trotzdem übernehmen“ nach Rückfrage.
- **Übernehmen** verschiebt in einen Zielordner der Sammlung (geprüft: kein `..`, nichts Verstecktes, nach dem
  Auflösen von Verknüpfungen innerhalb der Sammlung) und vergibt Tags. Nie überschreiben: harter Link plus Löschen
  der Quelle, auf einem anderen Laufwerk exklusives Kopieren (`open(…, "xb")`), dann Löschen der Quelle. Belegter Name:
  `name (2).ext`. Inhaltsgleiche Datei am Ziel, die der Index noch nicht kennt: nichts verschieben. Der Zielordner
  wird gemerkt (`downloads_target`, Start: `MakerWorld`).
- **Ausblenden** merkt sich den Inhalts-Hash in `config.json` (`downloads_hidden`), die Datei bleibt liegen.
  Gelöscht wird im Download-Ordner nichts, dafür gibt es „Im Ordner zeigen“.
- **Desktop-Meldung** nur für Dateien, die nach dem Start dazukommen, nicht in der Testversion. Mit libnotify ab 0.8
  (`notify-send --action … --wait`) hat sie den Knopf „Übernehmen …“, der die Oberfläche mit `#downloads` öffnet;
  sonst einfache Meldung wie in M8.
- Alles unter `/api/downloads*` nur lokal. `library.json` ändert sich im Format nicht.

**Abnahme:** Eine heruntergeladene 3MF erscheint ohne Zutun mit Vorschaubild und Titel, eine schon vorhandene Datei
wird als solche erkannt, ein laufender Download wartet. „Übernehmen“ verschiebt in den gewählten Ordner mit Tags,
nichts wird überschrieben. Ausblenden und wieder anzeigen. Meldung bei neuer Datei.

Umgesetzt am 29.12.2026 (`print_manager/downloads.py`, `static/js/downloads.js`), Abnahme in
`tests/test_downloads.py` und `tools/check_downloads_ui.py` (echter Browser, ganze Kette).
- Nur in der Cloud geprüft: ob die Meldung unter Plasma den Knopf „Übernehmen …“ zeigt und ob Firefox (Flatpak) in
  den erkannten Ordner speichert, prüft King.
- Offen: ZIP-Downloads (falls ein Modell mehrere Dateien als ZIP liefert) werden nicht angeboten, siehe „Später“.
  STL-Dateien haben vor dem Übernehmen kein Vorschaubild.

### Später

Reihenfolge noch offen, jeweils erst nach Rücksprache beginnen:

| Idee | Kern | Vorher klären |
|---|---|---|
| Messwerkzeug | zwei Punkte anklicken, Abstand ablesen | – |
| Schnittebene | ins Innere schauen, Ebene verschieben | – |
| Druckkosten | Gramm × Filamentpreis + Strom, Gewicht aus G-Code | Preise und Strompreis |
| Auto-Tags | lokales Ollama schlägt Tags vor, King bestätigt | Modell und Adresse des Servers |
| Homebox | Filamentbestand anzeigen, QR-Code am Teil | Zugang zur API |
| ZIP-Inhalte | Modelle in ZIP-Dateien anzeigen, auch ZIP-Downloads entpacken und übernehmen | niedrige Priorität, ZIPs sind in der Sammlung extrem selten |

## Sicherheit

Fremde Dateien sind nicht vertrauenswürdig: Größenlimits beim Entpacken von 3MF, robuste Fehlerbehandlung beim XML-Lesen. Verschieben von Dateien nur vom lokalen Rechner aus erlauben, wie bei den bestehenden Aktionen „Öffnen" und „Speicherort ändern".

## Startprompt für Claude Code

Alle Meilensteine bis M9 sind umgesetzt. Den nächsten Schritt aus „Später“ wählt King; `<Idee>` ersetzen:

> Lies `CLAUDE.md` und `PLAN.md`. Prüfe, dass `main` M1 bis M9 samt den Lücken aus M4 enthält und alle
> Tests durchlaufen. Setze dann aus „Später“ die Idee `<Idee>` um. Kläre vorher mit mir, was in der Spalte
> „Vorher klären“ steht, und schreibe Vorgaben und Abnahme als neuen Meilenstein in `PLAN.md`.
> Lege einen Pull Request gegen `main` an, merge ihn nicht und halte danach an.
