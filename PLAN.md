# print-manager – Ausbauplan

Repo: `belshina/print-manager`. Stand: 09.12.2026 (Commit `a6e2a91`).
Der Print Manager deckt einen großen Teil von „Teil A – druckarchiv" aus `claude/3d-druck/PLAN.md` ab; dieser Plan beschreibt den weiteren Ausbau.

## Ziel

Dateien schnell finden und Dubletten erkennen. Danach: Druckhistorie mit Foto und Überhang-Ampel.

## Ausgangslage

- Vorhanden: Vorschau, Notizen, Tags, Sterne, „schon gedruckt", Suche in Name/Ordner/Notiz/Tags, Wiederzuordnung verschobener Dateien per SHA-1.
- Maße werden erst im Browser beim Öffnen der Detailansicht berechnet → nicht filterbar.
- 3MF-Titel, Designer und Beschreibung werden ausgelesen, sind aber nicht durchsuchbar.
- Der Datei-Hash wird nur für Dateien mit eigenen Metadaten gespeichert → keine Dublettensuche möglich.
- ZIP-Dateien werden nicht gelistet.

## Meilensteine

### M1 – Index
Beim Scan jede Datei einmal auswerten und das Ergebnis speichern. Nur neue oder geänderte Dateien (Größe + Änderungszeit) neu berechnen.

- Je Datei: SHA-1, Maße, Volumen, Oberfläche, Dreieckszahl, Objektzahl, 3MF-Metadaten
- SQLite (`sqlite3` aus der Standardbibliothek), abgelegt im lokalen Cache (`~/.cache/print-manager/`), **nicht** im Speicherort: SQLite auf NAS-/Sync-Ordnern ist fehleranfällig, und der Index ist jederzeit neu erzeugbar. Notizen bleiben in `library.json`.
- Läuft im Hintergrund mit Fortschrittsanzeige; eine defekte Datei bricht den Lauf nicht ab
- Weiterhin keine externen Python-Pakete

**Abnahme:** Zweiter Scan ohne Änderungen berechnet keine Datei neu.

### M2 – Finden
- Suche zusätzlich in Titel, Designer, Beschreibung
- Maßfilter „passt in L × B × H" (Ausrichtung egal: sortierte Kanten vergleichen)
- Markierung „zu groß für P1S" (256 × 256 × 256 mm, Wert einstellbar)

**Abnahme:** Ein Modell mit nichtssagendem Dateinamen wird über Designer oder Maße gefunden.

### M3 – Dubletten

| Stufe | Merkmal | Anzeige |
|---|---|---|
| 1 | gleicher SHA-1 | „identisch" |
| 2 | gleiches Volumen, gleiche Oberfläche, gleiche Dreieckszahl (kleine Toleranz) | „gleiche Form" |
| 3 | gleiche Proportionen, andere Größe | „andere Größe" (optional) |

Stufe 2 wurde am 09.12.2026 mit synthetischen STL-Dateien getestet:
- Gedrehtes, verschobenes Modell mit anderer Dreiecksreihenfolge: erkannt, obwohl der Datei-Hash abweicht
- 5 % größeres Modell: korrekt unterschieden
- 1 Mio. Dreiecke: rund 0,4 s in reinem Python (Cloud-Rechner, Laptop kann abweichen)
- **Grenze:** Gespiegelte Teile (linker/rechter Halter) liefern dieselben Werte. Stufe 2 ist deshalb immer nur ein Verdacht.
- Noch nicht getestet: echte Sammlung, STL gegen 3MF (Rundung), neu vernetzte oder reparierte Modelle (andere Dreieckszahl)

Oberfläche: Ansicht „Dubletten" mit Gruppen, Vorschaubilder nebeneinander, Pfad, Datum, Notizen.
Aktionen: „Das behalten" führt Notizen, Tags und Bewertung zusammen und verschiebt die übrigen Dateien nach `.print-manager/papierkorb/`; „Kein Duplikat" merkt sich die Entscheidung. Nie automatisch, nie endgültig löschen.

**Abnahme:** Testgruppen für identisch, gedreht und gespiegelt; Verschieben ist rückgängig zu machen.

### M4 – Druckhistorie mit Foto
Mehrere Einträge je Modell: Datum, Material, Ergebnis, Notiz, Foto. Das bisherige Häkchen „schon gedruckt" wird als Eintrag ohne Datum übernommen. Fotos liegen im Speicherort neben `library.json`. Foto-Upload auch vom Handy.

### M5 – Überhang-Ampel
Umschalter im Viewer: Flächen über einem einstellbaren Winkel (Standard 45°) rot einfärben, Auflagefläche ausnehmen. Gilt für die Ausrichtung in der Datei.

### Später
ZIP-Inhalte anzeigen, Auto-Tags über Ollama, Messwerkzeug, Schnittebene, Druckkosten, Warteschlange, Verknüpfung mit `print-designer` und Homebox.

## Sicherheit

Fremde Dateien sind nicht vertrauenswürdig: Größenlimits beim Entpacken von 3MF, robuste Fehlerbehandlung beim XML-Lesen. Verschieben von Dateien nur vom lokalen Rechner aus erlauben, wie bei den bestehenden Aktionen „Öffnen" und „Speicherort ändern".

## Startprompt für Claude Code (M1 + M2)

> Lies `PLAN.md` und die `README.md`. Setze Meilenstein M1 (Index) und danach M2 (Finden) um. Keine externen Python-Pakete, Python 3.8+ beibehalten. Originaldateien werden nie verändert.
> Schreibe Tests für: STL binär und ASCII, 3MF mit mehreren Objekten und Transformationen, defekte Datei, unveränderter zweiter Scan, Maßfilter mit gedrehter Ausrichtung.
> Vergleiche die serverseitig berechneten Maße mit denen, die der Viewer anzeigt.
> Zum Schluss alle Tests ausführen, Ergebnis zeigen, README ergänzen, auf einem eigenen Branch committen. Danach anhalten, M3 folgt in einer neuen Sitzung.
