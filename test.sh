#!/bin/sh
# Offenen Pull Request ausprobieren, bevor er gemergt wird.
#
#   ./test.sh                  offenen PR testen (bei mehreren wird gefragt)
#   ./test.sh 6                PR Nr. 6 testen
#   ./test.sh --neu            Testordner vorher frisch aus der echten Sammlung kopieren
#   ./test.sh --sammlung ORDNER   echte Sammlung angeben (Standard: zuletzt benutzter Ordner)
#   ./test.sh --liste          offene PRs nur auflisten („Nummer<Tab>Titel“ je Zeile)
#
# Getestet wird mit einer Kopie der Sammlung in ~/3D-Druck-Test. Echte Dateien, Notizen,
# Einstellungen und die installierte Version bleiben unberührt und dürfen dabei weiterlaufen.
set -eu

PORT=8766
COPY="$HOME/3D-Druck-Test"
MARK=".print-manager-testordner"   # nur Ordner mit dieser Datei werden je ersetzt
STATE="${XDG_CACHE_HOME:-$HOME/.cache}/print-manager-test"
TMP=""

fail() { echo "$*" >&2; exit 1; }
cleanup() { [ -z "$TMP" ] || rm -rf "$TMP"; }

# Offene PRs aus Branches dieses Repos: "Nummer Commit" je Zeile. PRs von Fremden
# (Forks) tauchen nicht auf, ihr Code soll hier nicht aus Versehen gestartet werden.
open_prs() {
    git ls-remote origin 'refs/heads/*' 'refs/pull/*/head' | python3 -c '
import sys
heads, prs = set(), []
for line in sys.stdin:
    sha, ref = line.split()
    if ref.startswith("refs/heads/") and ref != "refs/heads/main":
        heads.add(sha)
    elif ref.startswith("refs/pull/"):
        prs.append((int(ref.split("/")[2]), sha))
for number, sha in sorted(prs):
    if sha in heads:
        print(number, sha)'
}

copy_collection() {
    src="$1"
    [ -n "$src" ] || fail "Keine Sammlung gefunden. Bitte angeben: ./test.sh --sammlung ~/MeinDruckordner"
    [ -d "$src" ] || fail "Ordner nicht gefunden: $src"
    src="$(cd "$src" && pwd -P)"
    home="$(cd "$HOME" && pwd -P)"
    case "$home/3D-Druck-Test/" in "$src"/*) fail "Die Sammlung ($src) enthält den Testordner. Bitte einen anderen Ordner angeben." ;; esac
    case "$src/" in "$home/3D-Druck-Test"/*) fail "Das ist schon der Testordner. Bitte die echte Sammlung angeben: ./test.sh --sammlung ORDNER" ;; esac
    if [ -e "$COPY" ] && [ ! -f "$COPY/$MARK" ]; then
        fail "$COPY gibt es schon, wurde aber nicht von test.sh angelegt. Bitte umbenennen oder löschen."
    fi
    echo "Kopiere $src nach $COPY …"
    part="$(mktemp -d "$COPY.XXXXXX")"
    if ! cp -a --reflink=auto "$src/." "$part/"; then
        rm -rf "$part"
        fail "Kopieren fehlgeschlagen (genug Speicherplatz frei?)."
    fi
    echo "Testkopie von $src, wird von test.sh --neu ersetzt" > "$part/$MARK"
    if [ -e "$COPY" ]; then rm -rf "$COPY"; fi
    mv "$part" "$COPY"
}

# Nur auflisten, für ⚙ → „Pull Request testen“: „Nummer<Tab>Titel“ je offenem PR
list_open() {
    git fetch -q origin main || fail "GitHub ist nicht erreichbar."
    main_sha="$(git rev-parse FETCH_HEAD)"
    open_prs | while read -r n sha; do
        [ -n "$n" ] || continue
        git fetch -q origin "refs/pull/$n/head" || continue
        git merge-base --is-ancestor "$sha" "$main_sha" && continue
        printf '%s\t%s\n' "$n" "$(git log -1 --format=%s "$sha")"
    done
}

main() {
    fresh=0 number="" collection="" list_only=0
    while [ $# -gt 0 ]; do
        case "$1" in
            --neu) fresh=1 ;;
            --liste) list_only=1 ;;
            --sammlung) [ $# -ge 2 ] || fail "Nach --sammlung fehlt der Ordner."; collection="$2"; fresh=1; shift ;;
            -h|--help) sed -n '2,12s/^# \{0,1\}//p' "$0"; exit 0 ;;
            *[!0-9]*|"") fail "Unbekannte Angabe: $1 (Hilfe: ./test.sh --help)" ;;
            *) number="$1" ;;
        esac
        shift
    done
    start="$PWD"
    cd "$(dirname "$0")"
    [ -e .git ] || fail "Dieser Ordner stammt aus einem ZIP-Download. Bitte einmalig klonen (siehe INSTALL.md)."
    if [ "$list_only" -eq 1 ]; then
        list_open
        exit 0
    fi
    if python3 -c "import socket,sys; sys.exit(socket.socket().connect_ex(('127.0.0.1', $PORT)))"; then
        fail "Auf Port $PORT läuft schon etwas, vermutlich ein früherer Test. Bitte dort zuerst über ⏻ beenden."
    fi

    git fetch -q origin main || fail "GitHub ist nicht erreichbar."
    main_sha="$(git rev-parse FETCH_HEAD)"
    list="$(open_prs)"
    open="" count=0
    while read -r n sha; do
        [ -n "$n" ] || continue
        git fetch -q origin "refs/pull/$n/head"
        git merge-base --is-ancestor "$sha" "$main_sha" && continue   # schon gemergt
        if [ -z "$number" ] || [ "$number" = "$n" ]; then
            count=$((count + 1)) open="$n" commit="$sha"
            echo "PR #$n: $(git log -1 --format=%s "$sha")"
        fi
    done <<LIST
$list
LIST
    if [ "$count" -eq 0 ]; then
        [ -z "$number" ] || fail "PR #$number ist nicht offen oder stammt nicht aus deinem Repo."
        echo "Kein offener Pull Request, es gibt nichts zu testen."
        exit 0
    fi
    [ "$count" -eq 1 ] || fail "Mehrere offene Pull Requests. Bitte die Nummer angeben, z. B. ./test.sh $open"
    git merge-base --is-ancestor "$main_sha" "$commit" ||
        echo "Hinweis: Der PR baut nicht auf dem neuesten Stand von main auf."

    if [ "$fresh" -eq 1 ] || [ ! -f "$COPY/$MARK" ]; then
        if [ -z "$collection" ]; then
            collection="$(python3 - "${XDG_CONFIG_HOME:-$HOME/.config}/print-manager/config.json" <<'PY'
import json, sys
try:
    print(json.load(open(sys.argv[1], encoding="utf-8")).get("library") or "")
except (OSError, ValueError, AttributeError):
    pass
PY
)"
        else
            collection="$(cd "$start" && cd "$collection" 2>/dev/null && pwd)" || fail "Ordner nicht gefunden."
        fi
        copy_collection "$collection"
    else
        echo "Testordner: $COPY (frisch kopieren mit ./test.sh --neu)"
    fi

    TMP="$(mktemp -d)"
    trap cleanup EXIT
    trap 'exit 1' TERM HUP
    git archive "$commit" | tar -x -C "$TMP"
    if (cd "$TMP" && python3 -m unittest discover -s tests >"$TMP/tests.log" 2>&1); then
        echo "Automatische Tests: in Ordnung"
    else
        echo "ACHTUNG: Automatische Tests schlagen fehl:"
        tail -n 15 "$TMP/tests.log"
    fi

    echo
    echo "Die Testversion startet. Beenden über ⏻ oder mit Strg+C."
    trap : INT   # Strg+C beendet nur die Testversion, der Hinweis unten soll noch erscheinen
    PRINT_MANAGER_TESTVERSION="PR #$open: $(git log -1 --format=%s "$commit")" \
    XDG_CONFIG_HOME="$STATE/config" XDG_CACHE_HOME="$STATE/cache" XDG_DATA_HOME="$STATE/data" \
    XDG_STATE_HOME="$STATE/state" "$TMP/print-manager" "$COPY" --port "$PORT" ${PRINT_MANAGER_TEST_OPTS:-} || true
    trap - INT

    url="$(git remote get-url origin)"
    echo
    echo "Test beendet."
    if [ -n "${PRINT_MANAGER_AUS_OBERFLAECHE:-}" ]; then
        echo "  Alles gut?     ${url%.git}/pull/$open mergen, danach im Print Manager ⚙ → „Jetzt aktualisieren“"
    else
        echo "  Alles gut?     ${url%.git}/pull/$open mergen, danach: $PWD/update.sh"
    fi
    echo "  Etwas falsch?  Nicht mergen, sondern Claude beschreiben, was auffällt. Danach erneut ./test.sh"
    exit 0
}
main "$@"
