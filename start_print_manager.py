"""Startdatei für ``print-manager`` (Repo-Ordner und install.sh).

Bewusst eine Datei statt ``python3 -m print_manager``: Bei ``-m`` sucht Python
zuerst im aktuellen Ordner nach Modulen und würde dort z. B. eine fremde
``json.py`` ausführen. Beim Start über eine Datei zählt nur deren Ordner.
"""

import sys

from print_manager.__main__ import main

if __name__ == "__main__":
    sys.exit(main(log_file=True))
