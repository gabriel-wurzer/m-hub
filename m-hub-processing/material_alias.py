"""
material_alias.py — m-hub-Begriffe auf die Begriffe von Wolfgangs Katalog.

Eine eigene Datei ohne Abhaengigkeiten, weil beide Seiten sie brauchen und
keine von beiden dabei das Modell laden darf: der Plausibilitaetscheck beim
Bewerten einer Eingabe und der Nachtlauf beim Schreiben der Trainingszeilen.
Lag das vorher im Modell, konnte der Nachtlauf an seiner eigenen Ausgabe
haengenbleiben: eine krumme Trainings-CSV liess das Modell nicht mehr laden,
und damit kam der Lauf nicht einmal so weit, sie zu ersetzen.

Trainiert und geprueft wird mit derselben Uebersetzung. Waere sie
unterschiedlich, lernte das Modell Begriffe, die es beim Pruefen nie zu sehen
bekommt.
"""

# m-hub-Begriff -> die Katalogbegriffe, die dafuer in Frage kommen.
ALIAS = {
    "Linol": ("Linoleum",),
    "Mineralfaser": ("Mineralwolle",),
    "Terrazzo": ("Kunststein",),
    "Keramik": ("Fliesen", "Steinzeug"),
}

# Begriffe, bei denen die Uebersetzung nicht eindeutig ist. Der Check darf alle
# Deutungen durchprobieren, er bewertet ja nur. Das Training darf das nicht: es
# muesste sich fuer eine entscheiden und wuerde damit eine Beobachtung erfinden,
# die so nie gemacht wurde. Solche Zeilen laesst der Nachtlauf liegen.
MEHRDEUTIG = frozenset(m for m, ziele in ALIAS.items() if len(ziele) > 1)


def eindeutig(material):
    """Der Katalogbegriff fuer das Training, oder None wenn mehrdeutig."""
    if material in MEHRDEUTIG:
        return None
    ziele = ALIAS.get(material)
    return ziele[0] if ziele else material
