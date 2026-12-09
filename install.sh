#!/bin/sh
# Installation für den aktuellen Benutzer (ohne root), funktioniert auf allen
# gängigen Distributionen (Debian/Ubuntu/Mint, Fedora, Arch/Manjaro, openSUSE …).
#
#   ./install.sh            installieren bzw. aktualisieren
#   ./install.sh --uninstall  entfernen (Notizen im Bibliotheksordner bleiben erhalten)
set -eu

SRC="$(cd "$(dirname "$0")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
APPDIR="$DATA/print-manager/app"
BIN="$HOME/.local/bin"
DESKTOP="$DATA/applications/print-manager.desktop"
ICON="$DATA/icons/hicolor/scalable/apps/print-manager.svg"

if [ "${1:-}" = "--uninstall" ]; then
    rm -rf "$APPDIR" "$BIN/print-manager" "$DESKTOP" "$ICON"
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DATA/applications" || true
    echo "Print Manager wurde entfernt."
    echo "Konfiguration: ~/.config/print-manager, Cache: ~/.cache/print-manager (bei Bedarf manuell löschen)."
    exit 0
fi

PY="$(command -v python3 || true)"
if [ -z "$PY" ]; then
    echo "Fehler: python3 nicht gefunden. Bitte installieren:" >&2
    echo "  Debian/Ubuntu: sudo apt install python3" >&2
    echo "  Fedora:        sudo dnf install python3" >&2
    echo "  Arch:          sudo pacman -S python" >&2
    echo "  openSUSE:      sudo zypper install python3" >&2
    exit 1
fi
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)'; then
    echo "Fehler: Python 3.8 oder neuer wird benötigt ($("$PY" --version))." >&2
    exit 1
fi

mkdir -p "$APPDIR" "$BIN" "$(dirname "$DESKTOP")" "$(dirname "$ICON")"
rm -rf "$APPDIR/print_manager"
cp -R "$SRC/print_manager" "$APPDIR/"
find "$APPDIR" -name '__pycache__' -type d -prune -exec rm -rf {} +

cat > "$BIN/print-manager" <<SH
#!/bin/sh
PYTHONPATH="$APPDIR\${PYTHONPATH:+:\$PYTHONPATH}" exec "$PY" -m print_manager "\$@"
SH
chmod +x "$BIN/print-manager"

cp "$SRC/print_manager/static/icon.svg" "$ICON"

cat > "$DESKTOP" <<DESK
[Desktop Entry]
Type=Application
Name=Print Manager
GenericName=3D-Druckdateien-Verwaltung
Comment=Vorschau, Notizen und Bewertungen für STL, 3MF, OBJ und G-Code
Exec=$BIN/print-manager --app
Icon=print-manager
Terminal=false
Categories=Graphics;3DGraphics;Utility;
Keywords=3D;Druck;STL;3MF;GCode;Slicer;Printer;
StartupNotify=false
DESK
chmod +x "$DESKTOP"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DATA/applications" || true

echo "Print Manager wurde installiert."
echo "  Starten über das Anwendungsmenü oder im Terminal mit:  print-manager"
case ":$PATH:" in
    *":$BIN:"*) ;;
    *) echo "  Hinweis: $BIN ist nicht im PATH – ggf. neu anmelden oder '$BIN/print-manager' verwenden." ;;
esac
