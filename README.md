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
- **Eigene Teile aus print-designer**: zeigt die Teile deines print-designer-Klons mit Vorschaubild, Maßen und
  Material, holt neue Teile per `git pull` und übernimmt sie in die Sammlung. Liegt eine Datei schon
  inhaltsgleich in der Sammlung, wird sie nicht noch einmal kopiert. „Variante erstellen“ kopiert den
  passenden `/teil`-Befehl für Claude Code.
- **Downloads übernehmen**: Der Print Manager beobachtet deinen Download-Ordner. Lädst du im Browser ein Modell
  herunter, z. B. auf MakerWorld, erscheint es nach ein paar Sekunden unter **Downloads**, auf Wunsch auch als
  Desktop-Meldung, mit Vorschaubild, Maßen und einem Hinweis, ob es schon in der Sammlung liegt. Ein Klick
  verschiebt es in einen Ordner deiner Sammlung, samt Tags.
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
Distributionen vorinstalliert (Ubuntu, Debian, Mint, Fedora, Fedora Kinoite/Silverblue, Arch, Manjaro,
openSUSE …). Für Aktualisieren und Testen zusätzlich `git`.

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
Aktualisieren und offene Pull Requests testen geht danach ohne Terminal unter ⚙ → „Programm“
(siehe unten), im Terminal weiter mit `./update.sh` und `./test.sh`. Entfernen mit `./install.sh --uninstall`.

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

### Eigene Teile (print-designer)

**Eigene Teile** in der Werkzeugleiste zeigt die Teile aus deinem lokalen Klon von
[print-designer](https://github.com/belshina/print-designer): Vorschaubild (`renders/ansichten.png`), Titel und
Zweck aus `spec.md`, Maße, Material, Gewicht und Prüfergebnis aus `bericht.md`, den letzten Druck und die
Exportdateien. Eigene Teile stehen oben, Beispiele darunter. Beim ersten Öffnen trägst du den Ordner des Klons ein
(den Ordner, in dem `teile/` liegt), später lässt er sich unter ⚙ ändern.

- **Aktualisieren von GitHub:** Beim Öffnen der Ansicht (höchstens alle 5 Minuten) und mit **⟳ Von GitHub
  aktualisieren** führt der Print Manager im Klon `git pull --ff-only` aus. Unter der Überschrift steht, wann
  zuletzt aktualisiert wurde und von wann der letzte Stand ist; schlägt es fehl, steht dort die Meldung von git.
  Die Anmeldung bei GitHub übernimmt git wie beim Holen im Terminal, im Print Manager liegt kein Passwort und
  kein Token. Den Klon legst du einmalig selbst an (`git clone https://github.com/belshina/print-designer.git ~/print-designer`).
  Ist der eingetragene Ordner kein git-Klon (z. B. als ZIP heruntergeladen), ist der Knopf gesperrt und die Zeile
  nennt Grund und Befehl. Hast du im Klon etwas geändert, das
  sich nicht ohne Zusammenführen holen lässt, bricht git mit Meldung ab und ändert nichts.
- **In Sammlung übernehmen** kopiert die Exportdateien (STL, 3MF, STEP) nach `<Sammlung>/print-designer/<teil>/`,
  mit dem Tag `print-designer` und einer Notiz, woher sie kommen. Vorher wird jede Datei über ihren Inhalt mit der
  Sammlung verglichen:
  - Liegt sie schon da, auch umbenannt oder in einem anderen Ordner, wird sie **nicht** kopiert.
  - Wurde das Teil in print-designer geändert, kommt die neue Fassung mit Datum neben die alte, z. B.
    `halter (2026-12-11).stl`. Nichts wird überschrieben. Die alte Fassung erscheint danach meist in der
    Dubletten-Ansicht unter „Andere Größe“ oder „Gleiche Form“ und lässt sich dort aussortieren.
- Der Zustand je Teil: **Neu**, **Geändert** (mindestens eine Datei ist neu oder anders) oder **In der Sammlung**.
  **Alle neuen übernehmen** erledigt alle neuen und geänderten auf einmal.
- **In Sammlung zeigen** öffnet die übernommenen Dateien in der Detailansicht.
- **Variante erstellen** kopiert einen `/teil`-Befehl mit dem Namen des Teils, der Vorlage und den bisherigen
  Parametern in die Zwischenablage. In Claude Code im print-designer einfügen und hinter „Ändern:“ schreiben,
  was anders werden soll.
- Der Klon wird nur gelesen, und das alles geht nur am Rechner selbst, nicht mit `--host 0.0.0.0` von einem
  anderen Gerät.

### Downloads übernehmen

Du lädst Modelle wie gewohnt selbst herunter, etwa auf MakerWorld. Den Rest erledigt der Print Manager: Er schaut
alle paar Sekunden in den Download-Ordner, solange er läuft (mit Autostart also auch, wenn kein Fenster offen ist).
Einen automatischen Abruf von MakerWorld gibt es nicht, denn die Nutzungsbedingungen dort verbieten automatische
Zugriffe.

- **Downloads** in der Werkzeugleiste zeigt mit einer Zahl, wie viele Druckdateien (3MF, STL, STEP, OBJ, G-Code …)
  im Download-Ordner liegen. Andere Dateien und Unterordner bleiben außen vor.
- Je Datei: Vorschaubild (bei 3MF aus der Datei, STL bekommen ihre Vorschau nach dem Übernehmen), Titel und Designer
  aus der 3MF, Maße, Größe und Datum. Dazu ein Hinweis, wenn es die Datei schon gibt:
  - **Schon in der Sammlung**: gleicher Inhalt, auch wenn sie dort anders heißt.
  - **Gleiche Form wie**: gleiches Modell in anderer Datei, z. B. eine 3MF mit anderen Druckeinstellungen.
    Gespiegelte Teile sehen gleich aus, deshalb ist das nur ein Verdacht.
  - **Zweimal heruntergeladen**: Der Browser hat dieselbe Datei als `name(1).3mf` noch einmal abgelegt.
- Dateien, die der Browser noch schreibt (Firefox `.part`, Chromium `.crdownload`), stehen als „Lädt noch …“ da
  und lassen sich erst danach übernehmen.
- **Übernehmen** verschiebt die Datei aus dem Download-Ordner in den **Zielordner** der Sammlung (Vorschläge aus
  deinen vorhandenen Ordnern, z. B. `MakerWorld/Halter`; leer heißt oberste Ebene) und vergibt die eingetragenen
  **Tags**. Der Zielordner wird für das nächste Mal gemerkt. Eine vorhandene Datei wird nie überschrieben:
  Gibt es den Namen schon mit anderem Inhalt, heißt die neue `name (2).3mf`. **Alle neuen übernehmen**
  nimmt alle Dateien ohne Dublettenhinweis auf einmal.
- Bei „Schon in der Sammlung“ heißt der Knopf **Trotzdem übernehmen** und fragt vorher nach. **In Sammlung zeigen**
  öffnet die vorhandene Datei. **Ausblenden** nimmt eine Datei aus der Liste, sie bleibt aber im Download-Ordner;
  löschen kannst du sie im Dateimanager (**Im Ordner zeigen**). Ausgeblendetes lässt sich unten wieder anzeigen.
- **Desktop-Meldung**: Kommt eine neue Druckdatei dazu, meldet sich der Print Manager. Mit **Übernehmen …** in der
  Meldung öffnet sich gleich die Ansicht. Dateien, die schon beim Start im Ordner lagen, werden nicht gemeldet.
- Unter ⚙ → **Downloads**: Beobachten an oder aus, Desktop-Meldung an oder aus, anderer Ordner. Ohne Eintrag nimmt
  der Print Manager den Download-Ordner des Systems (`XDG_DOWNLOAD_DIR`, sonst `~/Downloads`). Firefox als Flatpak
  speichert ebenfalls dort. Der Ordner darf nicht in der Sammlung liegen.
- Wie das Übernehmen von eigenen Teilen geht das nur am Rechner selbst, nicht mit `--host 0.0.0.0`.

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

### Ohne Terminal: Aktualisieren, Pull Request testen, Autostart

Unter ⚙ steht im Abschnitt „Programm“ alles, wofür früher ein Terminal nötig war. Nur am Rechner selbst
und nur in der installierten Version (nicht beim Start aus dem Quellordner und nicht in einer Testversion).

- **Nach Updates suchen** holt `main` von GitHub in den Quellordner (`~/werkzeuge/print-manager`) und
  listet die neuen Änderungen. Das passiert auch von selbst, höchstens alle 6 Stunden; ein roter Punkt am ⚙
  zeigt eine neue Version an.
- **Jetzt aktualisieren** speichert offene Notizen, beendet den Print Manager, führt `update.sh` aus und
  startet ihn wieder. Die Seite lädt sich danach selbst neu. Scheitert das Update, läuft die bisherige
  Version weiter und das Protokoll steht unter ⚙.
- **Pull Request testen** listet die offenen Pull Requests. „Testen“ startet `test.sh` mit einer Kopie der
  Sammlung in `~/3D-Druck-Test`; die Testversion öffnet sich in einem eigenen Fenster und trägt oben ein
  oranges Abzeichen „Testversion · PR #…“. Ergebnis der automatischen Tests und Protokoll stehen unter ⚙,
  „Testversion beenden“ beendet sie. Passt alles: auf GitHub mergen, dann „Jetzt aktualisieren“.
- **Beim Anmelden im Hintergrund starten** legt einen Eintrag in `~/.config/autostart/` an. Der Print
  Manager läuft dann ohne Fenster; der Menüeintrag öffnet nur noch die Oberfläche.
- Rechtsklick auf „Print Manager“ im Anwendungsmenü: **Print Manager beenden**.
- Meldungen gehen ohne Terminal nach `~/.local/state/print-manager/print-manager.log`. Kann der Print
  Manager nicht starten (z. B. Port belegt), erscheint eine Desktop-Benachrichtigung.

### Startoptionen

```
print-manager [ORDNER] [--port 8765] [--no-browser] [--app] [--host 127.0.0.1]
print-manager --quit                 # laufenden Print Manager beenden
print-manager --autostart ein|aus    # beim Anmelden im Hintergrund starten
```

- `--app` öffnet die Oberfläche in einem eigenen Fenster, wenn Chromium, Chrome, Brave, Edge oder Vivaldi
  installiert ist, als Programm oder als Flatpak (z. B. `org.chromium.Chromium` auf Fedora Kinoite).
  Der Menüeintrag nutzt das automatisch, sonst öffnet sich ein Tab im Standardbrowser.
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
| Einstellungen, Ordner des print-designer-Klons, Download-Ordner und ausgeblendete Downloads | `~/.config/print-manager/config.json` |
| Meldungen, Protokolle von Aktualisieren und Testversion | `~/.local/state/print-manager/` |
| Herkunft der Installation (Quellordner, Stand) | `~/.local/share/print-manager/app/install.json` |
| Autostart (nur wenn eingeschaltet) | `~/.config/autostart/print-manager.desktop` |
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
Dubletten-Ansicht in den Papierkorb legst, und Fotos der Druckhistorie, die du entfernst. Neu hinzu kommen
Dateien nur, wenn du ein Teil aus print-designer übernimmst oder eine Datei aus dem Download-Ordner in die Sammlung
verschiebst.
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
python3 tools/check_designer_ui.py [ORDNER FÜR SCREENSHOTS] # Eigene Teile: übernehmen, git pull (braucht git)
python3 tools/check_system_ui.py [ORDNER FÜR SCREENSHOTS]   # Programm: aktualisieren, PR testen, Autostart (braucht git)
python3 tools/check_downloads_ui.py [ORDNER FÜR SCREENSHOTS] # Downloads: erkennen, Dubletten, übernehmen, ausblenden
```

Abgleich der Server-Maße mit dem Viewer (benötigt Node.js und Playwright mit Chromium):

```sh
python3 tools/compare_viewer_dims.py            # erzeugte Testbibliothek
python3 tools/compare_viewer_dims.py ~/3D-Druck  # eigene Sammlung
```

Aufbau: `print_manager/` enthält einen kleinen HTTP-Server (`server.py`, nur Standardbibliothek),
die Bibliotheks-/Metadatenverwaltung (`library.py`), den SQLite-Index (`index.py`), die
Geometrie-Auswertung in reinem Python (`geometry.py`), Suche und Maßfilter (`finder.py`),
die Dubletten-Erkennung samt Papierkorb (`duplicates.py`), die Druckhistorie mit Fotos (`history.py`), den Start von Bambu Studio (`slicer.py`), die eigenen Teile aus print-designer (`designer.py`), das Übernehmen aus dem Download-Ordner (`downloads.py`), die
Einbindung ins System mit Aktualisieren, Testversion und Autostart (`system.py`) und das
Auslesen eingebetteter Vorschaubilder (`extract.py`). Die Überhang-Ampel rechnet im Browser
(`static/js/overhang.js`).
Die Oberfläche liegt in `print_manager/static/` und nutzt das mitgelieferte
[three.js](https://threejs.org) (MIT-Lizenz, `static/vendor/three/`) – es wird also keine
Internetverbindung benötigt.

## Lizenz

MIT
