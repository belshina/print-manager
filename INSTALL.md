# Installation

Anleitung für den Betrieb auf dem eigenen Linux-Rechner, vor allem **Fedora Kinoite** (KDE, atomares
System). Für CachyOS und andere Arch-Systeme stehen die Paketbefehle jeweils dabei, alles andere ist auf
jeder Distribution gleich. Die Befehle laufen in bash (Standard auf Kinoite) und in fish; wo eine Shell
etwas anderes braucht, steht es dabei.

Ein Terminal ist nur noch für die Installation nötig. Aktualisieren, Pull Requests testen und der
Autostart gehen danach über ⚙ → „Programm“ in der Oberfläche, siehe unten.

Der Print Manager wird nur für den aktuellen Benutzer installiert, root-Rechte sind nicht nötig.
Der Inhalt deiner Druckdateien wird nie verändert. Verschoben werden Dateien nur, wenn du sie in der
Dubletten-Ansicht selbst in den Papierkorb legst.

## 1. Voraussetzungen prüfen

```fish
python3 --version    # 3.8 oder neuer
git --version
```

Auf **Fedora Kinoite** sind Python, git, `xdg-utils` und `kdialog` schon im System enthalten. Fehlt doch
etwas, lässt es sich nur per `rpm-ostree` ergänzen (nicht `dnf`), danach einmal neu starten:

```sh
rpm-ostree install git
systemctl reboot
```

Auf **CachyOS/Arch**:

```fish
sudo pacman -S --needed python git xdg-utils
```

Optional:

- `zenity` oder `kdialog`: Ordnerauswahl im gewohnten Systemdialog. Ohne sie gibt es einen eingebauten Ordner-Browser.
- Chromium, Chrome, Brave, Edge oder Vivaldi: Der Print Manager öffnet sich dann in einem eigenen Fenster statt in einem Browser-Tab.
  Auf Kinoite am einfachsten als Flatpak aus Discover (z. B. „Chromium“), der Print Manager findet es selbst.
  Ohne einen davon öffnet sich ein Tab im Standardbrowser, auch Firefox als Flatpak funktioniert.

Der Print Manager selbst wird **nicht** als Flatpak installiert und braucht keine Systempakete: Er liegt
komplett im Benutzerordner (`~/.local`), das passt zum schreibgeschützten System von Kinoite.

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

Dann wie oben klonen und `./install.sh` ausführen. Das gilt auch beim Umzug auf einen neuen Rechner
(z. B. von CachyOS auf Kinoite): Druckordner samt dem versteckten Ordner `.print-manager` mitnehmen,
neu klonen und installieren, beim ersten Start den Druckordner wählen. Notizen und Einstellungen werden weiter gefunden,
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

Soll er immer bereitstehen: ⚙ → „Beim Anmelden im Hintergrund starten“. Dann läuft er nach dem Anmelden
ohne Fenster, und der Menüeintrag öffnet sofort die Oberfläche.

## 4. Beenden

Über den ⏻-Knopf oben rechts, per Rechtsklick auf „Print Manager“ im Anwendungsmenü → „Print Manager
beenden“, oder mit Strg+C im Terminal.

Wer nur das Fenster oder den Tab schließt, lässt das Programm im Hintergrund weiterlaufen. Ein
erneuter Start öffnet dann einfach wieder die Oberfläche.

## Neue Version testen, bevor sie gemergt wird

**Ohne Terminal:** ⚙ → „Offene Pull Requests suchen“ → beim gewünschten PR „Testen“. Die Testversion
öffnet sich nach den automatischen Tests (etwa eine halbe Minute) in einem eigenen Fenster mit oranger
Kennzeichnung „Testversion · PR #…“. Das Ergebnis der Tests steht unter ⚙ im Protokoll, beendet wird
über ⏻ in der Testversion oder „Testversion beenden“ unter ⚙.

**Im Terminal:**

```fish
~/werkzeuge/print-manager/test.sh
```

Beides macht dasselbe: Das Skript holt den offenen Pull Request, führt die automatischen Tests aus und startet ihn mit einer
Kopie der Sammlung in `~/3D-Druck-Test`. Dort darf alles ausprobiert werden: Echte Dateien, Notizen,
Einstellungen und die installierte Version bleiben unberührt. Sie darf dabei auch weiterlaufen.

| Befehl | Wirkung |
|---|---|
| `test.sh` | offenen Pull Request testen |
| `test.sh 6` | Pull Request Nr. 6 testen, falls mehrere offen sind |
| `test.sh --neu` | Testordner vorher frisch aus der echten Sammlung kopieren |
| `test.sh --sammlung ~/3D-Druck` | echte Sammlung selbst angeben |

Alles in Ordnung: Pull Request auf GitHub mergen und aktualisieren, siehe nächster Abschnitt.
Andernfalls nicht mergen, nach der Korrektur einfach erneut testen.

## Aktualisieren

**Ohne Terminal:** ⚙ → „Jetzt aktualisieren“. Der Knopf erscheint, sobald es auf GitHub eine neue Version
gibt (ein roter Punkt am ⚙ zeigt das an; gesucht wird von selbst höchstens alle 6 Stunden, sonst
„Nach Updates suchen“). Der Print Manager beendet sich, aktualisiert und startet neu, die Seite lädt sich
selbst neu. Scheitert etwas, läuft die bisherige Version weiter und das Protokoll steht unter ⚙.

Das erste Mal nach dieser Neuerung muss noch einmal im Terminal aktualisiert werden, denn erst dabei
merkt sich die Installation ihren Quellordner (`install.json`).

**Im Terminal:** Print Manager über ⏻ beenden, dann:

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

Das entfernt auch den Autostart-Eintrag.

Notizen und Druckdateien bleiben erhalten. Einstellungen und Cache bei Bedarf zusätzlich löschen:

```fish
rm -r ~/.config/print-manager ~/.cache/print-manager ~/.local/state/print-manager
```

## Fehlerbehebung

### `print-manager`: Befehl nicht gefunden

`~/.local/bin` liegt nicht im PATH. Der Start über das Anwendungsmenü funktioniert trotzdem. Auf
Fedora Kinoite mit bash ist `~/.local/bin` von Haus aus im PATH; nach der ersten Installation genügt
ein neues Terminal. In fish dauerhaft beheben:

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

### Meldungen ansehen

Beim Start über das Menü oder den Autostart landen Meldungen in einer Datei. Den Pfad zeigt auch ⚙:

```fish
less ~/.local/state/print-manager/print-manager.log
```

Daneben liegen `aktualisierung.log` (letztes „Jetzt aktualisieren“) und `test.log` (letzte Testversion).
Mehr Meldungen, auch zu jeder Anfrage, im Terminal:

```fish
PRINT_MANAGER_DEBUG=1 print-manager
```

### Unter ⚙ fehlen „Jetzt aktualisieren“ und „Pull Request testen“

Dort steht dann der Grund. Meist läuft eine Installation von vor dieser Neuerung: einmal im Terminal
`~/werkzeuge/print-manager/update.sh` ausführen. Beim Start aus dem Quellordner (`./print-manager`) und in
einer Testversion gibt es die Knöpfe absichtlich nicht.
