#!/bin/sh
# Holt die neueste Version von GitHub und installiert sie.
# Notizen, Bewertungen, Tags, Einstellungen und Druckdateien bleiben unberührt.
#
#   ./update.sh                       aktualisieren (Print Manager muss beendet sein)
#   ./update.sh --neustart PID PORT   für den Knopf „Jetzt aktualisieren“: wartet, bis der laufende
#                                     Print Manager (PID) beendet ist, aktualisiert und startet ihn
#                                     auf PORT neu, ohne ein neues Fenster zu öffnen
set -eu

update() {
    if [ ! -e .git ]; then
        echo "Dieser Ordner stammt aus einem ZIP-Download und kann sich nicht selbst aktualisieren." >&2
        echo "Einmalig neu holen (siehe INSTALL.md, Abschnitt „Umstieg vom ZIP-Download“):" >&2
        echo "  git clone https://github.com/belshina/print-manager ~/werkzeuge/print-manager" >&2
        return 1
    fi
    before="$(git rev-parse HEAD)"
    # Installiert wird immer main, also nur, was schon gemergt ist
    if ! { git fetch origin main && git switch -q main && git pull -q --ff-only; }; then
        echo "Update nicht möglich, es wurde nichts installiert. Die Meldung von git steht oben." >&2
        return 1
    fi
    if [ "$before" = "$(git rev-parse HEAD)" ]; then
        echo "Der Ordner war schon auf dem neuesten Stand, installiert wird trotzdem."
    else
        echo "Neu in dieser Version:"
        git log --no-merges --format='  - %s' "$before..HEAD"
    fi
    ./install.sh
}

# Als Funktion, damit das Skript vollständig geladen ist, bevor git pull es ersetzt
main() {
    cd "$(dirname "$0")"
    if [ "${1:-}" = "--neustart" ]; then
        pid="${2:-}" port="${3:-8765}"
        case "$pid$port" in *[!0-9]*|"") echo "Aufruf: ./update.sh --neustart PID PORT" >&2; exit 2 ;; esac
        echo "Aktualisierung gestartet: $(date '+%Y-%m-%d %H:%M:%S')"
        i=0
        # Beendet heißt: Prozess weg oder nur noch als Zombie übrig (Elternprozess hat ihn nicht abgeholt)
        while kill -0 "$pid" 2>/dev/null && [ "$(ps -o stat= -p "$pid" 2>/dev/null | cut -c1)" != Z ]; do
            i=$((i + 1))
            if [ "$i" -gt 60 ]; then
                echo "Der Print Manager hat sich nicht beendet, es wurde nichts installiert." >&2
                echo "Ergebnis: fehler"
                exit 1
            fi
            sleep 0.5
        done
        if update; then result=ok; else result=fehler; fi
        echo "Ergebnis: $result"
        # Neu starten, auch wenn das Update scheiterte: Dann läuft die bisherige Version weiter.
        # Die Oberfläche ist noch offen und lädt sich selbst neu, deshalb kein neues Fenster.
        launcher="$HOME/.local/bin/print-manager"
        [ -x "$launcher" ] || launcher="./print-manager"
        nohup "$launcher" --no-browser --port "$port" </dev/null >/dev/null 2>&1 &
        exit 0
    fi
    if pgrep -u "$(id -u)" -f '(-m |start_)print_manager' >/dev/null 2>&1; then
        echo "Der Print Manager läuft noch. Bitte zuerst über den ⏻-Knopf beenden, dann erneut starten." >&2
        echo "Ohne Terminal geht es über ⚙ → „Jetzt aktualisieren“." >&2
        exit 1
    fi
    update || exit 1
    exit 0
}
main "$@"
