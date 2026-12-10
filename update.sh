#!/bin/sh
# Holt die neueste Version von GitHub und installiert sie.
# Notizen, Bewertungen, Tags, Einstellungen und Druckdateien bleiben unberührt.
set -eu

# Als Funktion, damit das Skript vollständig geladen ist, bevor git pull es ersetzt
main() {
    cd "$(dirname "$0")"
    if [ ! -e .git ]; then
        echo "Dieser Ordner stammt aus einem ZIP-Download und kann sich nicht selbst aktualisieren." >&2
        echo "Einmalig neu holen (siehe INSTALL.md, Abschnitt „Umstieg vom ZIP-Download“):" >&2
        echo "  git clone https://github.com/belshina/print-manager ~/werkzeuge/print-manager" >&2
        exit 1
    fi
    if pgrep -u "$(id -u)" -f '(-m |start_)print_manager' >/dev/null 2>&1; then
        echo "Der Print Manager läuft noch. Bitte zuerst über den ⏻-Knopf beenden, dann erneut starten." >&2
        exit 1
    fi
    before="$(git rev-parse HEAD)"
    # Installiert wird immer main, also nur, was schon gemergt ist
    if ! { git fetch origin main && git switch -q main && git pull -q --ff-only; }; then
        echo "Update nicht möglich, es wurde nichts installiert. Die Meldung von git steht oben." >&2
        exit 1
    fi
    if [ "$before" = "$(git rev-parse HEAD)" ]; then
        echo "Der Ordner war schon auf dem neuesten Stand, installiert wird trotzdem."
    else
        echo "Neu in dieser Version:"
        git log --no-merges --format='  - %s' "$before..HEAD"
    fi
    ./install.sh
    exit 0
}
main "$@"
