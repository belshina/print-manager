# Installation

Anleitung für den Betrieb auf dem eigenen Linux-Rechner. Die Paketbefehle gelten für CachyOS und
andere Arch-Systeme, alles andere ist auf jeder Distribution gleich. Alle Befehle laufen in der
fish-Shell; wo bash oder zsh etwas anderes brauchen, steht es dabei.

Der Print Manager wird nur für den aktuellen Benutzer installiert, root-Rechte sind nicht nötig.
Der Inhalt deiner Druckdateien wird nie verändert. Verschoben werden Dateien nur, wenn du sie in der
Dubletten-Ansicht selbst in den Papierkorb legst.

## 1. Voraussetzungen prüfen

```fish
python3 --version    # 3.8 oder neuer
git --version
```

Fehlt etwas:

```fish
sudo pacman -S --needed python git xdg-utils
```

Optional:

- `zenity` oder `kdialog`: Ordnerauswahl im gewohnten Systemdialog. Ohne sie gibt es einen eingebauten Ordner-Browser.
- Chromium, Chrome, Brave, Edge oder Vivaldi: Der Print Manager öffnet sich dann in einem eigenen Fenster statt in einem Browser-Tab.

## 2. Installieren

```fish
mkdir -p ~/werkzeuge
git clone https://github.com/belshina/print-manager ~/werkzeuge/print-manager
cd ~/werkzeuge/print-manager
./install.sh
```

Dabei entstehen zwei Orte mit verschiedenen Aufgaben:

| Ort | Aufgabe |
|---|---|
| `~/werkzeuge/print-manager` | Quellordner von GitHub, nur für Installation und Updates. Bitte behalten. |
| `~/.local/share/print-manager/app` | das installierte Programm, startet über Menü oder `print-manager`. Nichts von Hand ändern. |

Druckdateien gehören in keinen der beiden Ordner, sondern in einen eigenen, etwa `~/3D-Druck`.

### Umstieg vom ZIP-Download

Wer das Repo bisher als ZIP heruntergeladen hat, holt es einmalig neu. Zuerst den Print Manager über
⏻ beenden. Heißt der alte Ordner genau `print-manager`, ihn vorher umbenennen:

```fish
mv ~/werkzeuge/print-manager ~/werkzeuge/print-manager-alt
```

Dann wie oben klonen und `./install.sh` ausführen. Notizen und Einstellungen werden weiter gefunden,
sie liegen nicht im Programmordner. Den alten Ordner erst löschen, wenn alles läuft und sicher keine
eigenen Druckdateien darin liegen.

## 3. Erster Start

Über das Anwendungsmenü („Print Manager“) oder im Terminal, gleich mit dem Ordner der Druckdateien:

```fish
print-manager ~/3D-Druck
```

Der Ordner wird gemerkt, später genügt `print-manager`. Wechseln lässt er sich jederzeit über den
Ordner-Knopf oben in der Leiste.

Beim ersten Start wird jede Datei einmal ausgewertet. Bei einer großen Sammlung dauert das etwas,
danach werden nur neue und geänderte Dateien berechnet.

## 4. Beenden

Über den ⏻-Knopf oben rechts oder mit Strg+C im Terminal.

Wer nur das Fenster oder den Tab schließt, lässt das Programm im Hintergrund weiterlaufen. Ein
erneuter Start öffnet dann einfach wieder die Oberfläche.

## Neue Version testen, bevor sie gemergt wird

```fish
~/werkzeuge/print-manager/test.sh
```

Das Skript holt den offenen Pull Request, führt die automatischen Tests aus und startet ihn mit einer
Kopie der Sammlung in `~/3D-Druck-Test`. Dort darf alles ausprobiert werden: Echte Dateien, Notizen,
Einstellungen und die installierte Version bleiben unberührt. Sie darf dabei auch weiterlaufen.

| Befehl | Wirkung |
|---|---|
| `test.sh` | offenen Pull Request testen |
| `test.sh 6` | Pull Request Nr. 6 testen, falls mehrere offen sind |
| `test.sh --neu` | Testordner vorher frisch aus der echten Sammlung kopieren |
| `test.sh --sammlung ~/3D-Druck` | echte Sammlung selbst angeben |

Alles in Ordnung: Pull Request auf GitHub mergen und aktualisieren, siehe nächster Abschnitt.
Andernfalls nicht mergen, nach der Korrektur `test.sh` einfach erneut starten.

## Aktualisieren

Print Manager über ⏻ beenden, dann:

```fish
~/werkzeuge/print-manager/update.sh
```

Das Skript holt die neue Version von GitHub (immer `main`, also nur Gemergtes), zeigt die Neuerungen und installiert sie. Läuft der
Print Manager noch, bricht es mit einem Hinweis ab.

Notizen, Bewertungen, Tags und Einstellungen bleiben erhalten.

## Daten sichern

Wichtig ist vor allem diese Datei im Ordner der Druckdateien:

```
<Druckordner>/.print-manager/library.json
```

Sie enthält Notizen, Bewertungen, Tags und die Druckhistorie. Die Fotos der Druckhistorie liegen
daneben im Ordner `fotos` und gehören ebenfalls in die Sicherung. Der Ordner `.print-manager` ist
versteckt: Beim Sichern oder Synchronisieren darauf achten, dass versteckte Dateien mitgenommen werden.

Daneben liegen `dubletten.json` (als „Kein Duplikat“ markierte Gruppen) und der Ordner `papierkorb`
mit aussortierten Dateien, entfernten Fotos (`papierkorb/fotos`) und der Liste gelöschter Druckeinträge
(`papierkorb/druckhistorie.json`), aus der sie sich zurückholen lassen. Beim ersten Speichern mit
Druckhistorie entsteht einmalig `library.vor-druckhistorie.json`, die Notizen im alten Format. Er wird nie automatisch geleert: Was du nicht mehr brauchst, löschst du
dort selbst.

Ist der Druckordner schreibgeschützt, liegt die Datei stattdessen unter
`~/.local/share/print-manager/libraries/` (Fotos im Ordner `<kennung>-fotos` daneben).

Vorschaubilder und Index unter `~/.cache/print-manager/` brauchen keine Sicherung, sie werden bei
Bedarf neu erzeugt. Selbst aufgenommene Vorschaubilder („📷 Als Vorschau“) liegen ebenfalls dort
und gehen beim Löschen verloren.

## Deinstallieren

Zuerst über ⏻ beenden, dann:

```fish
~/werkzeuge/print-manager/install.sh --uninstall
```

Notizen und Druckdateien bleiben erhalten. Einstellungen und Cache bei Bedarf zusätzlich löschen:

```fish
rm -r ~/.config/print-manager ~/.cache/print-manager
```

## Fehlerbehebung

### `print-manager`: Befehl nicht gefunden

`~/.local/bin` liegt nicht im PATH. Der Start über das Anwendungsmenü funktioniert trotzdem.
Dauerhaft beheben:

```fish
fish_add_path ~/.local/bin
```

Das wirkt sofort und bleibt auch in neuen Terminals erhalten.

Mit bash oder zsh stattdessen diese Zeile in `~/.bashrc` bzw. `~/.zshrc` eintragen und ein neues
Terminal öffnen:

```sh
export PATH="$HOME/.local/bin:$PATH"
```

### „Port 8765 kann nicht geöffnet werden“

Ein anderes Programm belegt den Port. Einen anderen wählen:

```fish
print-manager --port 8766
```

### Nach dem Update ist alles beim Alten

Die alte Version läuft noch im Hintergrund. Beenden und neu starten:

```fish
pkill -f '(-m |start_)print_manager'
print-manager
```

### Maße fehlen oder wirken falsch

Den Print Manager beenden, den Index löschen und neu starten. Er wird automatisch neu aufgebaut,
Notizen sind davon nicht betroffen:

```fish
rm -r ~/.cache/print-manager/index
```

### 3D-Ansicht bleibt leer

Die Ansicht braucht WebGL. Im Browser prüfen, ob die Hardwarebeschleunigung eingeschaltet ist, oder
testweise einen anderen Browser verwenden. Für STEP, SCAD, FreeCAD und Blender gibt es keine
3D-Ansicht, diese Dateien werden nur aufgelistet.

### Meldungen im Terminal ansehen

```fish
PRINT_MANAGER_DEBUG=1 print-manager
```
