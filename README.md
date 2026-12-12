# Print Manager

Eine schlanke Oberfläche, um alle 3D-Druckdateien eines zentralen Ordners in einer
Vorschau zu sehen und Notizen, Tags und Bewertungen dazu abzulegen.

![Kachelansicht und 3D-Vorschau](docs/screenshot.png)

## Funktionen

- **Zentraler Speicherort**: einen Ordner wählen (eingebauter Ordner-Browser oder Systemdialog);
  alle Unterordner werden automatisch eingelesen. Der Ordner kann jederzeit gewechselt werden,
  zuletzt genutzte Ordner werden gemerkt.
- **Vorschau** für STL, 3MF, OBJ, PLY, AMF und G-Code als Kachel und als drehbare 3D-Ansicht
  (Maus: drehen, zoomen, verschieben). Bei G-Code mit Schicht-Regler und optionalen Leerfahrten.
- **Überhang-Ampel**: färbt im 3D-Viewer die Flächen rot, die beim Druck Stützen brauchen,
  mit einstellbarem Grenzwinkel.
- **Eingebettete Vorschaubilder** aus 3MF (PrusaSlicer, Bambu Studio, OrcaSlicer, Cura),
  G-Code und binärem G-Code (`.bgcode`) werden direkt genutzt.
- **Druckinfos** aus G-Code: Slicer, Druckzeit, Filamentmenge, Material, Schichthöhe, Temperaturen …
- **Bewertung** (1–5 Sterne), **Notizen** und **Tags** pro Datei. Ein Tag wird mit Enter, Komma oder
  per Klick in der Vorschlagsliste ergänzt, vorhandene Tags bleiben stehen; entfernt wird nur über das ×.
- **Druckhistorie mit Foto**: beliebig viele Drucke je Modell mit Datum, Material, Ergebnis
  (gut, geht so, misslungen), Notiz und Fotos.
- **Warteschlange „Als Nächstes drucken“**: Modelle mit Material, Stückzahl und Notiz vormerken,
  nach Material gruppiert abarbeiten; ein eingetragener Druck zählt die Stückzahl herunter.
- **Index**: Beim Einlesen wird jede Datei einmal ausgewertet – Maße, Volumen, Oberfläche,
  Dreiecks- und Objektzahl, SHA-1 sowie Titel/Designer/Beschreibung aus 3MF. Danach werden nur
  neue oder geänderte Dateien (Größe oder Änderungszeit) neu berechnet. Fortschritt wird angezeigt;
  defekte Dateien werden mit „⚠ defekt“ und Grund markiert, ohne den Lauf abzubrechen.
- **Suchen & Filtern** nach Name, Ordner, Notiztext, Tags, 3MF-Titel, -Designer und
  -Beschreibung sowie Material und Notizen der Druckhistorie, nach Typ, Bewertung, Druckstatus,
  Ergebnis des letzten Drucks und Material; Sortierung nach Name, Datum, Größe, Bewertung oder „zuletzt gedruckt“.
- **Maßfilter „Passt in L × B × H“**: zeigt nur Modelle, die in den angegebenen Raum passen.
  Die Ausrichtung ist egal (Drehungen um 90° werden berücksichtigt, schräges Hineinlegen nicht).
  „Drucker“ trägt den Bauraum des eigenen Druckers ein.
- **„Zu groß für P1S“**: Modelle, die in keiner Ausrichtung in den Bauraum passen, werden markiert
  und lassen sich filtern. Druckername und Bauraum sind unter ⚙ einstellbar
  (Standard: Bambu Lab P1S, 256 × 256 × 256 mm).
- **Dubletten**: findet identische Dateien und gleiche Modelle, auch gedreht, umbenannt oder als anderes
  Format gespeichert. Überzählige wandern auf Knopfdruck in einen Papierkorb, Notizen, Tags und
  Bewertung werden zusammengeführt, alles lässt sich zurückholen.
- **Helles und dunkles Design**: Knopf oben rechts wechselt zwischen Hell, Dunkel und Automatisch (folgt der Systemeinstellung).
- Dateien mit dem Standardprogramm (z. B. Slicer) öffnen oder im Dateimanager anzeigen.
- **In Bambu Studio öffnen**: Knopf in der Detailansicht für 3MF, STL, OBJ, AMF und STEP, wenn Bambu Studio
  installiert ist (als Programm oder als Flatpak `com.bambulab.BambuStudio`).
- STEP, SCAD, FreeCAD, Blender, Resin-Dateien usw. werden mit aufgelistet (ohne 3D-Vorschau),
  damit auch dazu Notizen möglich sind.

## Voraussetzungen

Nur **Python 3.8+** und ein Webbrowser – keine weiteren Pakete. Python ist auf praktisch allen
Distributionen vorinstalliert (Ubuntu, Debian, Mint, Fedora, Arch, Manjaro, openSUSE …).

Optional: `zenity` oder `kdialog` für den nativen Ordnerdialog (sonst eingebauter Ordner-Browser),
`xdg-utils` zum Öffnen von Dateien.

## Installation

```sh
git clone https://github.com/belshina/print-manager ~/werkzeuge/print-manager
cd ~/werkzeuge/print-manager
./install.sh
```

Danach gibt es „Print Manager“ im Anwendungsmenü sowie den Befehl `print-manager`.
Die Installation erfolgt nur für den aktuellen Benutzer (kein root nötig).
Offene Pull Requests testen mit `./test.sh`, aktualisieren mit `./update.sh`, entfernen mit `./install.sh --uninstall`.

Ausführliche Anleitung mit Aktualisieren, Datensicherung und Fehlerbehebung: [INSTALL.md](INSTALL.md).

**Ohne Installation** direkt aus dem Ordner starten:

```sh
./print-manager                      # öffnet den Browser
./print-manager ~/3D-Druck            # gleich mit einem Speicherort starten
```

Alternativ per pip/pipx: `pipx install .`

## Bedienung

| Aktion | |
|---|---|
| Datei öffnen | Kachel anklicken oder Enter |
| Vorherige/nächste Datei | ← / → |
| Bewertung setzen | Sterne anklicken oder Tasten 1–5, 0 = entfernen |
| Suche fokussieren | `/` |
| Schließen | Esc |

Notizen werden beim Tippen automatisch gespeichert. Mit „📷 Als Vorschau“ wird die aktuelle
3D-Ansicht als Kachelbild übernommen.

### In Bambu Studio öffnen

„In Bambu Studio“ in der Detailansicht öffnet die Datei direkt in Bambu Studio, auch wenn als
Standardprogramm für STL oder 3MF etwas anderes eingestellt ist. Der Knopf erscheint nur, wenn Bambu Studio
gefunden wird, und nur bei Dateitypen, die Bambu Studio laden kann (3MF, STL, OBJ, AMF, STEP).

Gesucht wird zuerst ein Programm `bambu-studio` (oder `BambuStudio`) im Suchpfad, danach das Flatpak
`com.bambulab.BambuStudio` (für den Benutzer oder systemweit installiert). Das Flatpak wird mit
`flatpak run --file-forwarding` gestartet, so kommt es auch an Dateien außerhalb des persönlichen Ordners
(etwa unter `/mnt`). Wie bei „Öffnen“ geht das nur am Rechner selbst, nicht über `--host`.
Ob ein neu installiertes Bambu Studio erkannt wird, zeigt sich nach dem Neuladen der Seite.

### Druckhistorie

In der Detailansicht trägt **+ Druck eintragen** einen Druck ein: Datum (vorbelegt mit heute,
leer lassen für „unbekannt“), Material, Ergebnis, Notiz und beliebig viele Fotos. Fotos kommen über
„📷 Fotos wählen“ oder per Hineinziehen ins Formular bzw. direkt auf einen Eintrag. Sie werden vor dem
Hochladen auf höchstens 1600 Pixel verkleinert und als JPEG gespeichert; dabei fallen auch Bild-Metadaten
wie der Aufnahmeort weg. Ein Klick auf ein Foto zeigt es groß (← / → blättert). ✎ bearbeitet einen
Eintrag, auch Fotos entfernen, 🗑 löscht ihn. Entfernte Fotos und gelöschte Einträge landen im
Papierkorb, nicht im Nichts.

**Zurückholen:** Direkt danach bietet die Meldung unten **Rückgängig** an. Später steht unter der
Historie aufklappbar **Papierkorb: …** mit allem, was bei diesem Modell gelöscht oder entfernt wurde,
jeweils mit **Zurückholen**. Ein gelöschter Eintrag kommt samt seinen Fotos zurück, auch wenn die
Datei inzwischen umbenannt oder verschoben wurde. Ein Foto, dessen Eintrag inzwischen ebenfalls
gelöscht ist, lässt sich erst nach dem Eintrag zurückholen. Dieselbe Liste für alle Modelle steht in
der Dubletten-Ansicht unter **Papierkorb** („Druckeinträge und Fotos“).

Die Kachel zeigt Anzahl und letztes Ergebnis („✓ 3× gedruckt · gut“). Das frühere Häkchen
„schon gedruckt“ erscheint als Eintrag **ohne Datum**; der erste neue Eintrag ersetzt es, solange es
keine Angaben hat. Vor dem ersten Speichern im neuen Format legt der Print Manager einmalig eine
Sicherung an: `.print-manager/library.vor-druckhistorie.json`.

Fotos hochladen und entfernen, Einträge löschen und Zurückholen geht nur am Rechner selbst. Hochladen direkt vom Handy ist
zurückgestellt, bis es einen Zugriffsschutz gibt (siehe `PLAN.md`).

### Warteschlange

In der Detailansicht merkt **+ Als Nächstes drucken** ein Modell vor. Das Material ist mit dem des letzten
Drucks vorbelegt; Material, Stückzahl und Notiz lassen sich direkt dort ändern, **Herausnehmen** nimmt es wieder
heraus. Vorgemerkte Modelle tragen auf der Kachel „⏱ Als Nächstes“, im Filter „Druckstatus“ gibt es
**In der Warteschlange**, und die Suche findet auch Material und Notiz der Vormerkung.

**Warteschlange (n)** in der Werkzeugleiste zeigt alle vorgemerkten Modelle, gruppiert nach Material
(alphabetisch, „Material offen“ zuletzt), innerhalb eines Materials das zuerst vorgemerkte oben. So lässt sich
alles mit derselben Rolle hintereinander drucken.

- **✓ Gedruckt** öffnet „Druck eintragen“ mit dem Material aus der Warteschlange. Mit dem Häkchen
  „Ein Stück weniger in der Warteschlange“ bzw. „Aus der Warteschlange nehmen“ zählt der Eintrag die Stückzahl
  herunter, beim letzten Stück verschwindet das Modell aus der Liste. Das Häkchen erscheint auch, wenn man den
  Druck in der Detailansicht über „+ Druck eintragen“ einträgt.
- **Entfernen** nimmt das Modell heraus, **Rückgängig** in der Meldung stellt es samt Platz in der Reihenfolge
  wieder her.
- Die Vormerkung steht in `library.json` bei den Notizen. Sie bleibt beim Umbenennen und Verschieben erhalten
  und wird beim Zusammenführen von Dubletten übernommen. Wie Notizen lässt sie sich auch von einem anderen Gerät
  im Netz ändern.
- Beim ersten Speichern nach dem Update legt der Print Manager einmalig eine Sicherung an:
  `.print-manager/library.vor-warteschlange.json`.

### Überhang-Ampel

**◭ Überhang** über der 3D-Ansicht färbt das Modell grau und alle Flächen rot, die so steil nach unten
zeigen, dass sie beim Druck Stützen brauchen. Der Regler stellt den Grenzwinkel ein (Standard 45°,
wird gemerkt), daneben steht, wie viel Fläche rot ist. **Von unten** dreht die Ansicht schräg unter
das Modell, dort liegen die Überhänge.

- Der Winkel wird **gegen die Senkrechte** gemessen: 0° ist eine senkrechte Wand, 90° eine waagerechte
  Decke. Manche Slicer zählen von der Waagerechten, dort heißt derselbe Wert 90° minus Reglerwert;
  die Zeile unter dem Regler rechnet das um.
- Rot ist, was den Grenzwinkel überschreitet. Eine 45°-Fase bleibt bei 45° grau.
- Die Auflagefläche (alle drei Eckpunkte höchstens 0,05 mm über dem tiefsten Punkt) ist ausgenommen.
- Es gilt die Ausrichtung in der Datei. Dreht man das Teil im Slicer, sieht es anders aus.
- Brücken werden nicht erkannt und erscheinen ebenfalls rot.
- Ampel, Gitter und normale Ansicht lassen sich ohne Neuladen wechseln. Das gespeicherte
  Vorschaubild („📷 Als Vorschau“) bleibt ungefärbt.
- Nicht bei G-Code und Punktwolken.

### Dubletten aufräumen

Der Knopf **Dubletten** zeigt alle Verdachtsfälle nebeneinander:

| Anzeige | Bedeutung |
|---|---|
| Identisch | Inhalt exakt gleich (SHA-1) |
| Gleiche Form | Dreieckszahl, Volumen und Oberfläche stimmen überein, vermutlich dasselbe Modell |
| Andere Größe | gleiche Proportionen, anders skaliert (zählt am Knopf nicht mit) |

- **Das behalten** wählt die Datei, die bleibt. Die übrigen lassen sich einzeln auf „Bleibt auch“
  umstellen. Erst **… in den Papierkorb** verschiebt etwas.
- Die Druckhistorien aller Dateien einer Gruppe werden samt Fotos zusammengeführt. Holst du eine
  aussortierte Datei zurück, hat sie ihre Einträge und Fotos wieder, auch wenn du einen
  zusammengeführten Eintrag inzwischen gelöscht hast.
- **Kein Duplikat** blendet die Gruppe aus, auch nach Umbenennen. Kommt eine weitere Kopie hinzu,
  erscheint sie wieder.
- Ein Klick auf ein Bild öffnet die 3D-Ansicht, ← / → wechselt innerhalb der Gruppe.

Grenzen: Gespiegelte Teile (links/rechts) haben dieselben Werte und erscheinen als „Gleiche Form“.
Nicht erkannt werden Modelle, die neu vernetzt oder repariert wurden, und einzelne Teile innerhalb
einer 3MF mit mehreren Objekten.

### Startoptionen

```
print-manager [ORDNER] [--port 8765] [--no-browser] [--app] [--host 127.0.0.1]
```

- `--app` öffnet die Oberfläche in einem eigenen Fenster (wenn Chromium/Chrome/Brave installiert ist),
  der Menüeintrag nutzt das automatisch.
- Ein zweiter Start öffnet nur die bereits laufende Instanz.
- `--host 0.0.0.0` macht die Oberfläche im Heimnetz erreichbar (ohne Passwort! Speicherort
  ändern und Dateien öffnen ist dann nur am Rechner selbst möglich).
- Beenden über den ⏻-Knopf oben rechts oder Strg+C im Terminal.

## Wo werden die Daten gespeichert?

| Was | Wo |
|---|---|
| Notizen, Bewertungen, Tags, Druckhistorie | im Speicherort selbst: `<Ordner>/.print-manager/library.json` |
| Fotos der Druckhistorie | `<Ordner>/.print-manager/fotos/`, entfernte in `papierkorb/fotos/` |
| Gelöschte Druckeinträge, entfernte Fotos (zum Zurückholen) | `<Ordner>/.print-manager/papierkorb/druckhistorie.json` |
| Ausgeblendete Dubletten | `<Ordner>/.print-manager/dubletten.json` |
| Papierkorb | `<Ordner>/.print-manager/papierkorb/` |
| Einstellungen | `~/.config/print-manager/config.json` |
| Vorschaubilder (Cache) | `~/.cache/print-manager/thumbs/` |
| Index (Maße, Volumen, Hash …) | `~/.cache/print-manager/index/<kennung>.sqlite` |

Da die Notizen im Speicherort liegen, wandern sie mit, wenn der Ordner z. B. auf einem NAS,
in Nextcloud/Syncthing oder auf einem USB-Stick liegt und von mehreren Rechnern genutzt wird.
Werden Dateien verschoben oder umbenannt, ordnet der Print Manager die Notizen anhand des
Dateiinhalts automatisch wieder zu. Ist der Ordner schreibgeschützt, landen die Notizen unter
`~/.local/share/print-manager/libraries/` (Fotos in `<kennung>-fotos/` daneben).
Fotos gehören zur Datensicherung dazu, denn anders als der Index lassen sie sich nicht neu erzeugen.

Der Index liegt bewusst **nicht** im Speicherort: SQLite auf NAS- oder Sync-Ordnern ist
fehleranfällig, und der Index lässt sich jederzeit neu erzeugen. Wird die Datei gelöscht, baut
der Print Manager sie beim nächsten Start neu auf. Der Inhalt der
Originaldateien wird nie verändert. Verschoben werden Dateien nur, wenn du sie in der
Dubletten-Ansicht in den Papierkorb legst, und Fotos der Druckhistorie, die du entfernst.
Endgültig gelöscht wird nichts.

### Wie die Maße berechnet werden

- Maße sind der achsenparallele Begrenzungsrahmen in Millimetern, in Druckerkoordinaten
  (X × Y × Z, Z = Höhe). STL und 3MF sind Z-oben; OBJ wird wie im Viewer als Y-oben gelesen.
- Bei 3MF werden Transformationen, verschachtelte Komponenten, Einheiten (µm, mm, cm, m, Zoll, Fuß)
  und Objekte in Unterdateien (Bambu Studio/OrcaSlicer) berücksichtigt. Mehrere Objekte auf
  der Platte ergeben einen gemeinsamen Rahmen; Dreiecke und Volumen zählen je Platzierung.
- Das Volumen stimmt nur für geschlossene Netze.
- Für PLY, AMF, G-Code und CAD-Formate werden Hash und Infos gespeichert, aber keine Maße.
- 3MF-Dateien werden mit Größengrenzen entpackt (Schutz vor manipulierten Dateien).

## Entwicklung

```sh
python3 -m unittest discover -s tests
```

Die Tests laufen ab Python 3.8. Sie decken unter anderem STL binär/ASCII, 3MF mit mehreren
Objekten und Transformationen, defekte Dateien, den unveränderten zweiten Scan und den
Maßfilter mit gedrehter Ausrichtung ab.

Die Tests der Überhang-Ampel (`tests/test_overhang.py`) rechnen mit Node.js und werden ohne Node.js
übersprungen. Im echten Browser (benötigt Playwright mit Chromium):

```sh
python3 tools/check_overhang.py [ORDNER FÜR SCREENSHOTS]   # Ampel: STL gegen 3MF, 1 Mio. Dreiecke
python3 tools/check_dupes_ui.py [ORDNER FÜR SCREENSHOTS]   # Dubletten-Ansicht
python3 tools/check_history_ui.py [ORDNER FÜR SCREENSHOTS] # Druckhistorie: Gelöschtes zurückholen
python3 tools/check_slicer_ui.py [ORDNER FÜR SCREENSHOTS]  # Knopf „In Bambu Studio“ (mit Ersatzprogramm)
```

Abgleich der Server-Maße mit dem Viewer (benötigt Node.js und Playwright mit Chromium):

```sh
python3 tools/compare_viewer_dims.py            # erzeugte Testbibliothek
python3 tools/compare_viewer_dims.py ~/3D-Druck  # eigene Sammlung
```

Aufbau: `print_manager/` enthält einen kleinen HTTP-Server (`server.py`, nur Standardbibliothek),
die Bibliotheks-/Metadatenverwaltung (`library.py`), den SQLite-Index (`index.py`), die
Geometrie-Auswertung in reinem Python (`geometry.py`), Suche und Maßfilter (`finder.py`),
die Dubletten-Erkennung samt Papierkorb (`duplicates.py`), die Druckhistorie mit Fotos (`history.py`), den Start von Bambu Studio (`slicer.py`) und das
Auslesen eingebetteter Vorschaubilder (`extract.py`). Die Überhang-Ampel rechnet im Browser
(`static/js/overhang.js`).
Die Oberfläche liegt in `print_manager/static/` und nutzt das mitgelieferte
[three.js](https://threejs.org) (MIT-Lizenz, `static/vendor/three/`) – es wird also keine
Internetverbindung benötigt.

## Lizenz

MIT
