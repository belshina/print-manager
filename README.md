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
- **Eingebettete Vorschaubilder** aus 3MF (PrusaSlicer, Bambu Studio, OrcaSlicer, Cura),
  G-Code und binärem G-Code (`.bgcode`) werden direkt genutzt.
- **Druckinfos** aus G-Code: Slicer, Druckzeit, Filamentmenge, Material, Schichthöhe, Temperaturen …
- **Bewertung** (1–5 Sterne), **Notizen**, **Tags** und **„schon gedruckt“** pro Datei.
- **Suchen & Filtern** nach Name, Ordner, Notiztext, Tags, Typ, Bewertung, Druckstatus;
  Sortierung nach Name, Datum, Größe oder Bewertung.
- **Helles und dunkles Design**: Knopf oben rechts wechselt zwischen Hell, Dunkel und Automatisch (folgt der Systemeinstellung).
- Dateien mit dem Standardprogramm (z. B. Slicer) öffnen oder im Dateimanager anzeigen.
- STEP, SCAD, FreeCAD, Blender, Resin-Dateien usw. werden mit aufgelistet (ohne 3D-Vorschau),
  damit auch dazu Notizen möglich sind.

## Voraussetzungen

Nur **Python 3.8+** und ein Webbrowser – keine weiteren Pakete. Python ist auf praktisch allen
Distributionen vorinstalliert (Ubuntu, Debian, Mint, Fedora, Arch, Manjaro, openSUSE …).

Optional: `zenity` oder `kdialog` für den nativen Ordnerdialog (sonst eingebauter Ordner-Browser),
`xdg-utils` zum Öffnen von Dateien.

## Installation

```sh
git clone <repo-url> print-manager
cd print-manager
./install.sh
```

Danach gibt es „Print Manager“ im Anwendungsmenü sowie den Befehl `print-manager`.
Die Installation erfolgt nur für den aktuellen Benutzer (kein root nötig).
Entfernen mit `./install.sh --uninstall`.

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
| Notizen, Bewertungen, Tags | im Speicherort selbst: `<Ordner>/.print-manager/library.json` |
| Einstellungen | `~/.config/print-manager/config.json` |
| Vorschaubilder (Cache) | `~/.cache/print-manager/thumbs/` |

Da die Notizen im Speicherort liegen, wandern sie mit, wenn der Ordner z. B. auf einem NAS,
in Nextcloud/Syncthing oder auf einem USB-Stick liegt und von mehreren Rechnern genutzt wird.
Werden Dateien verschoben oder umbenannt, ordnet der Print Manager die Notizen anhand des
Dateiinhalts automatisch wieder zu. Ist der Ordner schreibgeschützt, landen die Notizen unter
`~/.local/share/print-manager/libraries/`.

## Entwicklung

```sh
python3 -m unittest discover -s tests
```

Aufbau: `print_manager/` enthält einen kleinen HTTP-Server (nur Standardbibliothek), die
Bibliotheks-/Metadatenverwaltung und das Auslesen eingebetteter Vorschaubilder.
Die Oberfläche liegt in `print_manager/static/` und nutzt das mitgelieferte
[three.js](https://threejs.org) (MIT-Lizenz, `static/vendor/three/`) – es wird also keine
Internetverbindung benötigt.

## Lizenz

MIT
