# Print Manager – Regeln für Claude Code

Lokale Web-App (Linux), die eine Sammlung von 3D-Druckdateien durchsuchbar macht. Was als Nächstes
ansteht, steht in `PLAN.md`, die Bedienung in `README.md`, Installation und Updates in `INSTALL.md`.

## Arbeitsweise

- **Ein Meilenstein je Sitzung.** Danach anhalten.
- Eigener Branch, Pull Request gegen `main`. **Nie selbst mergen:** King testet den PR zuerst mit
  `test.sh` an einer Kopie seiner Sammlung und mergt dann selbst. Korrekturen kommen in denselben Branch.
- Die PR-Beschreibung nennt: was neu ist, was geprüft wurde, was offen ist und worauf King beim
  Testen achten soll.
- Oberfläche, Doku, Commits und Antworten auf Deutsch. Zielsystem ist **Fedora Kinoite** (KDE, atomar:
  Pakete nur per `rpm-ostree`, Programme als Flatpak), früher CachyOS. Befehle für King so schreiben, dass
  sie in bash und fish laufen. Was King regelmäßig tut, gehört in die Oberfläche, nicht ins Terminal.
- README und `PLAN.md` gehören zum Meilenstein, nicht in einen späteren PR.

## Feste Regeln

- **Der Inhalt von Druckdateien wird nie verändert.** Nichts wird endgültig gelöscht: Aussortiertes
  kommt nach `.print-manager/papierkorb/` und lässt sich samt Notizen zurückholen.
- **Notizen gehen nie verloren.** `library.json` muss auch nach einem Update lesbar bleiben. Ändert sich
  das Format, vor dem ersten Schreiben eine Sicherung daneben ablegen.
- Keine externen Python-Pakete, Python 3.8+. Im Browser nur das mitgelieferte three.js, kein Build-Schritt,
  nichts aus dem Internet nachladen.
- Fremde Dateien sind nicht vertrauenswürdig: Größenlimits, keine Pfade aus Dateien oder Anfragen
  ungeprüft verwenden, eine defekte Datei bricht nie den ganzen Lauf ab.
- Der Server lauscht nur auf `127.0.0.1`. `--host 0.0.0.0` ist ohne Passwort offen und darf nicht
  Voraussetzung für eine Funktion werden.
- Was Dateien verschiebt oder Programme startet, nur für lokale Aufrufe (`_client_is_local()`).
- Das Repo ist öffentlich: keine echten Druckdateien, Fotos, Notizen oder privaten Pfade committen.

## Aufbau

| Datei | Aufgabe |
|---|---|
| `print_manager/library.py` | Dateiliste, Notizen (`library.json`), Verschieben und Zurückholen |
| `print_manager/index.py`, `geometry.py` | Auswertung je Datei, SQLite-Index im Cache |
| `print_manager/finder.py` | Suche und Maßfilter |
| `print_manager/duplicates.py` | Dubletten, Papierkorb |
| `print_manager/server.py` | HTTP-API |
| `print_manager/slicer.py` | Bambu Studio finden (Programm oder Flatpak) und Datei darin öffnen |
| `print_manager/history.py` | Druckhistorie, Fotos, Protokoll gelöschter Einträge (`Removed`) |
| `print_manager/designer.py` | Eigene Teile aus dem lokalen print-designer-Klon: lesen, übernehmen, `git pull` |
| `print_manager/downloads.py` | Download-Ordner beobachten, Dubletten erkennen, in die Sammlung verschieben, Desktop-Meldung |
| `print_manager/print_queue.py` | Warteschlange „Als Nächstes drucken“ (Feld `queue` in `library.json`) |
| `print_manager/system.py` | Aktualisieren (`update.sh --neustart`), PR testen (`test.sh`), Autostart, App-Fenster, Meldungen |
| `static/js/app.js`, `dupes.js` | Oberfläche, Dubletten-Ansicht |
| `static/js/history.js` | Druckhistorie in der Detailansicht, Zurückholen |
| `static/js/queue.js` | Warteschlange: eigene Ansicht und Feld in der Detailansicht |
| `static/js/designer.js` | Ansicht „Eigene Teile“ |
| `static/js/downloads.js` | Ansicht „Downloads“, Zahl am Knopf |
| `static/js/system.js` | ⚙ → „Programm“: Aktualisieren, Pull Request testen, Autostart; Abzeichen der Testversion |
| `static/js/models.js` | Laden und Anzeigen der 3D-Modelle |
| `static/js/overhang.js` | Überhang-Ampel: Winkel je Dreieck, ohne three.js |

Der Index (`~/.cache/print-manager/`) ist jederzeit neu erzeugbar. Neue Spalten: `INDEX_VERSION` erhöhen.
Alles, was der Benutzer eingibt, gehört in den Ordner `.print-manager` der Sammlung, nie in den Index.

## Prüfen

```sh
python3 -m unittest discover -s tests     # muss immer durchlaufen
python3 tools/check_dupes_ui.py           # Dubletten-Ansicht im Browser, braucht Playwright
python3 tools/check_history_ui.py         # Druckhistorie: Zurückholen im Browser, braucht Playwright
python3 tools/check_queue_ui.py           # Warteschlange im Browser, braucht Playwright
python3 tools/check_tags_ui.py            # Tags vergeben im Browser (--firefox möglich), braucht Playwright
python3 tools/check_overhang.py           # Überhang-Ampel im Browser, braucht Playwright
python3 tools/check_slicer_ui.py          # Knopf „In Bambu Studio“ im Browser, braucht Playwright
python3 tools/check_designer_ui.py        # Eigene Teile im Browser, braucht Playwright und git
python3 tools/check_system_ui.py          # Aktualisieren, PR testen, Autostart im Browser, braucht Playwright und git
python3 tools/check_downloads_ui.py       # Downloads übernehmen im Browser, braucht Playwright
python3 tools/compare_viewer_dims.py      # Maße Server gegen Viewer, braucht Node.js und Playwright
```

Änderungen an der Oberfläche im echten Browser durchklicken und Screenshots ansehen: hell, dunkel und
schmal (420 px). `node --check` allein genügt nicht.
