"""
nightly_retrain.py — die von Nutzer:innen erfassten Bauteile ins Markov-Modell
nachziehen.

Das Modell (material_markov.py) lernte bisher ausschliesslich aus Wolfgangs
Katalog, also aus elf Vermessungen, plus der ab-2000-Referenz. Alles, was im
laufenden Betrieb in m-hub eingetragen wird, blieb aussen vor. Dieser Lauf
aggregiert die Bauteile aus `building_parts` zu Katalogzeilen, schreibt sie nach
`data/nutzer/nutzer_aufbauten.csv` und laesst den Plausibilitaets-Dienst neu laden.

Der Lauf ist idempotent: er schreibt die Datei jedes Mal vollstaendig neu. Faellt
er aus, bleibt der letzte Stand liegen und das Modell rechnet weiter wie bisher.

Aufruf:
    python nightly_retrain.py            einmal laufen und beenden
    python nightly_retrain.py --dry-run  nur rechnen und berichten, nichts schreiben
    python nightly_retrain.py --schedule 03:00   als Dienst, taeglich um 03:00

Umgebung: POSTGRES_HOST/PORT/USER/PASSWORD/DB, PLAUSIBILITY_URL.
"""
import argparse
import contextlib
import csv
import datetime as dt
import json
import math
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request

import material_alias

HIER = os.path.dirname(os.path.abspath(__file__))
ZIEL = os.path.join(HIER, "data", "nutzer", "nutzer_aufbauten.csv")   # geteiltes Volume, nicht das Image-data/
DIENST = os.environ.get("PLAUSIBILITY_URL", "http://m-hub-plausibility:8971")

# Spalten wie im Katalog, damit material_markov die Datei ohne Sonderweg liest.
SPALTEN = ["bauperiode", "ort", "art", "mat", "nettoflaeche",
           "anteil", "pct_po", "stk", "staerke"]

# --- Zuordnung auf die Katalogschluessel -----------------------------------
#
# Ort: die Verortung eines Bauteils ist "Kellergeschoss 2", "Regelgeschoss 1"
# oder "Dach". Alles andere, insbesondere die freie Verortung "Individuell",
# laesst sich nicht sicher zuordnen und faellt raus.
ORT_VON_VERORTUNG = (("kellergeschoss", "KG"), ("regelgeschoss", "RG"), ("dach", "DG"))

# Art: vier Bauteiltypen bilden eindeutig ab. Die drei uebrigen bewusst nicht:
#   Brandwand  -> AW. Das ist die an den Nachbarn grenzende Aussenwand, so
#                 kodiert es auch das Plan-Werkzeug. Ihr Aufbau weicht aber
#                 systematisch ab (aussen kein Putz), deshalb steht sie hier
#                 hinter einem Schalter und ist standardmaessig aus.
#   Kniestock, Attika -> gar nicht. Sonderbauteile am Dachrand. Bei elf
#                 Vermessungen als Grundlage richten ein paar atypische Folgen
#                 mehr Schaden an, als der Zugewinn wert ist.
# Was nicht zugeordnet wird, wird gezaehlt und berichtet, nicht stillschweigend
# verworfen.
ART_VON_BAUTEILTYP = {
    "Außenwand": "AW",
    "Innenwand": "IW",
    "Bodenaufbau": "FB",
    "Dachaufbau": "D",
}
ART_BRANDWAND = {"Brandwand": "AW"}

# Bauperiode: der App-Code 1..5 aus buildings_details.bp_best_guess auf die
# Katalogbezeichnung. 0 heisst "nicht erhoben" und faellt raus.
BP_VON_CODE = {1: "bis 1918", 2: "1919-1944", 3: "1945-1979",
               4: "1980-1999", 5: "ab 2000"}

ABFRAGE = """
SELECT p.part_type,
       p.location,
       p.part_structure,
       ub.structure           AS gebaeudestruktur,
       bd.bp_best_guess       AS bp_code
  FROM building_parts p
  JOIN user_buildings  ub ON ub.id = p.user_building_id
  LEFT JOIN buildings_details bd ON bd.bw_geb_id = p.building_id
"""


def verbindung():
    import psycopg2
    return psycopg2.connect(
        host=os.environ.get("POSTGRES_HOST", "m-hub-db"),
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        user=os.environ.get("POSTGRES_USER", "postgres"),
        password=os.environ.get("POSTGRES_PASSWORD", ""),
        dbname=os.environ.get("POSTGRES_DB", "mhubdb"),
    )


def _ort_einzeln(teil):
    """Ein Verortungsname auf den Katalogort. Streng, nicht per Praefix.

    Ein lockeres startswith machte aus "Dachterrasse" ein Dachgeschoss.
    Erlaubt sind genau die Namen, die das Frontend erzeugt: "Dach" sowie
    "Kellergeschoss N" und "Regelgeschoss N".
    """
    v = " ".join(teil.split()).strip()
    if v.lower() == "dach":
        return "DG"
    m = re.fullmatch(r"(Kellergeschoss|Regelgeschoss)\s+(\d+)", v, re.IGNORECASE)
    if not m:
        return None
    return "KG" if m.group(1).lower() == "kellergeschoss" else "RG"


def ort_von(verortung):
    """Der Ort im Katalog. None, wenn die Verortung nicht eindeutig ist.

    Ein Bauteil kann mehreren Geschossen zugeordnet sein, die Verortung heisst
    dann "Regelgeschoss 1, Kellergeschoss 2". Zeigen alle Teile auf denselben
    Katalogort, ist die Sache klar. Zeigen sie auf verschiedene, raten wir
    nicht, sondern lassen die Zeile liegen und zaehlen sie.
    """
    teile = [t for t in (verortung or "").split(",") if t.strip()]
    orte = {_ort_einzeln(t) for t in teile}
    if len(orte) != 1:
        return None
    return orte.pop()


def art_von(bauteiltyp, mit_brandwand=False):
    if mit_brandwand and bauteiltyp in ART_BRANDWAND:
        return ART_BRANDWAND[bauteiltyp]
    return ART_VON_BAUTEILTYP.get(bauteiltyp)


def geschosshoehe_m(struktur, verortung):
    """Hoehe des Geschossblocks, zu dem diese Verortung gehoert, in Metern.

    Die Bloecke in `user_buildings.structure` tragen ihre Hoehe in Zentimetern.
    Gezaehlt wird je Typ durchgehend, genauso wie die Verortungen im Frontend
    entstehen (buildFloorOptions): ein Name je Block, nicht je Geschoss.
    """
    if not struktur:
        return None
    hoehen = {}
    nummer = {"Kellergeschoss": 0, "Regelgeschoss": 0}
    for block in struktur:
        typ = block.get("type")
        if typ in nummer:
            nummer[typ] += 1
            name = f"{typ} {nummer[typ]}"
        else:
            name = str(typ)
        h = zahl(block.get("height"))
        hoehen[name] = h / 100.0 if h and h > 0 else None

    # Jeden genannten Block aufloesen, nicht nur den ersten. Derselbe Katalogort
    # heisst nicht dieselbe Hoehe: zwei Regelgeschoss-Bloecke mit 250 und 400 cm
    # haetten sonst je nach Schreibreihenfolge der Verortung ein anderes Gewicht
    # ergeben. Uneinheitlich oder unbekannt heisst: nicht raten.
    genannt = [t.strip() for t in (verortung or "").split(",") if t.strip()]
    werte = {hoehen.get(n) for n in genannt}
    if len(werte) != 1:
        return None
    return werte.pop()


def flaeche_m2(struktur, verortung, part_structure):
    """Gewicht einer Zeile, als Flaeche in Quadratmetern.

    Der Katalog gewichtet nach Nettoflaeche. `building_parts` fuehrt keine
    Flaeche, traegt sie aber in der Geometrie mit: eine Decke kennt ihre `area`,
    eine Wand ihre `length`. Aus Laenge mal Geschosshoehe wird die Wandflaeche.
    Das ist brutto, Fenster und Tueren sind nicht abgezogen. Fuer die Gewichtung
    innerhalb einer Zelle reicht das; gegenueber den gemessenen Zeilen verschiebt
    es das Verhaeltnis leicht nach oben.
    """
    ps = part_structure or {}
    if ps.get("type") == "slab":
        a = zahl(ps.get("area"))
        return a if a and a > 0 else None
    if ps.get("type") == "wall":
        laenge = zahl(ps.get("length"))
        if not laenge or laenge <= 0:
            return None
        # Keine Ersatzhoehe mehr. Ein pauschaler Wert sah aus wie eine Messung,
        # ging als gewichtete Evidenz ins Modell und war doch geraten.
        h = geschosshoehe_m(struktur, verortung)
        if not h:
            return None
        return laenge * h
    return None


def katalogname(material):
    """m-hub-Begriff auf den Katalogbegriff, oder None wenn mehrdeutig.

    Aus `material_alias`, derselben Tabelle, die der Check benutzt; sonst
    trainiert der Lauf "Linol", waehrend geprueft wird, ob "Linoleum" passt.
    Nicht aus dem Modell: das laedt die Trainings-CSV, und dann haenge der Lauf
    an seiner eigenen Ausgabe fest, sobald die einmal krumm ist.

    "Keramik" steht im Katalog fuer Fliesen ODER Steinzeug. Der Check darf beide
    durchprobieren, das Training nicht: es muesste sich entscheiden und wuerde
    damit eine Beobachtung erfinden, die niemand gemacht hat.
    """
    return material_alias.eindeutig(material)


# Die Katalogschreibweise trennt Schichten mit ";" und Material von Staerke mit
# ",". Ein Materialname mit diesen Zeichen zerlegt den String beim Zurueckiesen
# falsch. Kein Name im m-hub-Vokabular enthaelt sie heute; sollte einer
# dazukommen, faellt es hier auf statt still im Modell.
VERBOTEN = (",", ";", "(", ")", "+")

# Muss zu UNKNOWN_LAYER_MATERIAL in m-hub-frontend/src/app/models/layer-material.ts
# passen. Das Formular bietet den Wert als Schichtmaterial an.
UNBEKANNT = "Unbekannt"


def zahl(wert):
    """Eine endliche Zahl aus der Datenbank, oder None wenn es keine ist.

    `building_parts` fuehrt Dicken, Laengen und Flaechen als JSON. Was dort
    steht, hat keine Typpruefung hinter sich: ein Text in der Dicke liess
    `float()` werfen und brach damit den ganzen Nachtlauf ab, nicht nur die
    eine Zeile.
    """
    if wert is None or wert == "":
        return None
    try:
        f = float(wert)
    except (TypeError, ValueError, OverflowError):
        # OverflowError kommt von einem JSON-Integer jenseits des float-Bereichs
        # (10**400). Der String "1e400" liefert dagegen brav inf.
        return None
    return f if math.isfinite(f) else None


def mat_string(part_structure):
    """Die Schichtfolge in der Schreibweise des Katalogs, als (text, grund).

    Taugt eine Zeile nicht, kommt (None, Grund) zurueck statt einer Ausnahme.
    Ein einzelnes krummes Bauteil darf nicht den ganzen Nachtlauf abbrechen,
    sonst blockiert es jede weitere Nacht.

    Wolfgangs Spalte sieht so aus: "(Putz, 0.015; Ziegel, 0.25; Putz, 0.015)",
    Staerken in Metern. parse_materials in material_markov liest genau das.
    """
    schichten = sorted((part_structure or {}).get("layers") or [],
                       key=lambda l: l.get("layer_index") or 0)
    teile = []
    for l in schichten:
        roh = (l.get("material") or "").strip()
        if not roh or roh.casefold() == UNBEKANNT.casefold():
            # Eine Luecke macht den ganzen Aufbau unbrauchbar, nicht nur die
            # Schicht. Wer die Schicht ueberspringt, macht aus "Putz / ? / Putz"
            # die Folge "Putz / Putz" und traegt sie als beobachteten Aufbau ein,
            # den so nie jemand gesehen hat. Und "Unbekannt" ist im Formular
            # waehlbar (UNKNOWN_LAYER_MATERIAL): ein ehrliches "weiss ich nicht"
            # darf nicht als Beleg zurueckkommen, der dem naechsten Nutzer sagt,
            # sein Aufbau passe ins uebliche Bild.
            return None, f"Schicht ohne brauchbares Material: {roh or 'leer'}"
        material = katalogname(roh)
        if material is None:
            return None, f"mehrdeutiges Material: {roh}"
        if any(z in material for z in VERBOTEN):
            return None, f"Materialname sprengt die Katalogschreibweise: {material!r}"
        roh_dicke = l.get("thickness")
        # Nicht erfasst ist etwas anderes als kaputt: die Dicke geht ohnehin nicht
        # ins Modell (parse_materials liest nur den Namen), ein Text darin ist aber
        # ein Zeichen fuer verdorbene Daten und disqualifiziert die Zeile.
        mm = 0.0 if roh_dicke is None or roh_dicke == "" else zahl(roh_dicke)
        if mm is None:
            return None, f"Schichtdicke ist keine Zahl: {roh_dicke!r}"
        teile.append(f"{material}, {mm / 1000.0:.3f}")
    if not teile:
        return "", None
    return "(" + "; ".join(teile) + ")", None


def sammeln(zeilen, mit_brandwand=False):
    """Bauteile zu Katalogzeilen. Gibt (zeilen, kennzahlen) zurueck."""
    raus = []
    zahl = {"gesamt": 0, "ohne_bauperiode": 0, "ohne_ort": 0, "ohne_art": 0,
            "ohne_schichten": 0, "ohne_flaeche": 0, "material_unbrauchbar": 0,
            "uebernommen": 0}
    je_zelle = {}
    beanstandet = []

    for part_type, location, part_structure, struktur, bp_code in zeilen:
        zahl["gesamt"] += 1
        bp = BP_VON_CODE.get(int(bp_code) if bp_code is not None else 0)
        if not bp:
            zahl["ohne_bauperiode"] += 1
            continue
        ort = ort_von(location)
        if not ort:
            zahl["ohne_ort"] += 1
            continue
        art = art_von(part_type, mit_brandwand)
        if not art:
            zahl["ohne_art"] += 1
            continue
        mat, grund = mat_string(part_structure)
        if grund:
            # Nicht abbrechen: ein dauerhaft krummes Bauteil wuerde sonst jede
            # weitere Nacht blockieren. Ueberspringen, zaehlen, benennen.
            zahl["material_unbrauchbar"] += 1
            beanstandet.append(f"{part_type} / {location}: {grund}")
            continue
        if not mat:
            zahl["ohne_schichten"] += 1
            continue
        flaeche = flaeche_m2(struktur, location, part_structure)
        if flaeche is None or not math.isfinite(flaeche) or flaeche <= 0:
            zahl["ohne_flaeche"] += 1
            continue
        raus.append({"bauperiode": bp, "ort": ort, "art": art, "mat": mat,
                     "nettoflaeche": round(flaeche, 3), "anteil": "",
                     "pct_po": "", "stk": "", "staerke": ""})
        zahl["uebernommen"] += 1
        je_zelle[(bp, ort, art)] = je_zelle.get((bp, ort, art), 0) + 1

    zahl["beanstandet"] = beanstandet
    return raus, zahl, je_zelle


# Der beiseite gelegte alte Stand und die Sperre liegen neben der Zieldatei,
# also im geteilten Volume. material_markov liest nur nutzer_aufbauten.csv,
# Nachbardateien stoeren es nicht.
VORHER = ZIEL + ".vorher"
SPERRE = ZIEL + ".lock"

# Nachfassen beim Dienst, wenn er beim Aufraeumen noch nicht hoerte. Beide
# Container starten gleichzeitig, der Dienst hat seinen Port also womoeglich noch
# nicht offen. Gezaehlt wird die Zeit, nicht die Versuche: eine abgelehnte
# Verbindung kommt in Millisekunden zurueck, fuenf Versuche deckten damit nur
# etwa 16 Sekunden ab statt der gemeinten Minute. Die Sperre wird dabei gehalten,
# darum eng begrenzt.
NEULADEN_FRIST_S = 90
NEULADEN_WARTEN_S = 4
NEULADEN_TIMEOUT_S = 8

try:
    import fcntl
    _msvcrt = None
except ImportError:                      # Windows, dort laeuft die Testsuite
    fcntl = None
    import msvcrt as _msvcrt


_GEHALTEN = {}          # Sperrpfad -> [Tiefe, offene Datei]


@contextlib.contextmanager
def alleine(pfad=SPERRE):
    """Nur ein Lauf veroeffentlicht gleichzeitig. Wer nicht drankommt, wirft.

    Eine Sperre des Betriebssystems, kein selbst gebautes Sperrfile mit Pid
    darin: der Kernel gibt sie beim Prozessende von selbst frei, auch nach einem
    kill -9. Ein eigenes Sperrfile bliebe nach so einem Abgang liegen und
    blockierte jede weitere Nacht.

    Getrennt werden Laeufe, nicht Aufrufe. Innerhalb eines Prozesses darf sie
    darum geschachtelt werden: sonst sperrt sich ein Aufrufer, der schon unter
    der Sperre steht, beim naechsten veroeffentlichen() selbst aus.
    """
    eintrag = _GEHALTEN.get(pfad)
    if eintrag:
        eintrag[0] += 1
        try:
            yield
        finally:
            eintrag[0] -= 1
        return

    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    f = open(pfad, "a+b")
    try:
        try:
            if fcntl is not None:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                f.seek(0)
                _msvcrt.locking(f.fileno(), _msvcrt.LK_NBLCK, 1)
        except OSError as e:
            raise RuntimeError(
                "ein anderer Nachtlauf veroeffentlicht gerade, dieser bricht ab") from e
        _GEHALTEN[pfad] = [1, f]
        try:
            yield
        finally:
            del _GEHALTEN[pfad]
            if fcntl is not None:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            else:
                f.seek(0)
                _msvcrt.locking(f.fileno(), _msvcrt.LK_UNLCK, 1)
    finally:
        f.close()


def _temp_schreiben(zeilen, ziel=ZIEL):
    """Die Zeilen in eine eigene Datei neben dem Ziel schreiben, Pfad zurueck.

    Eindeutiger Name vom Betriebssystem statt eines selbst gebauten mit der Pid:
    zwei Container am selben Volume laufen beide als Pid 1 und haetten denselben
    Namen gewaehlt. fsync vor dem Umbenennen, sonst kann nach einem Stromausfall
    eine Datei dastehen, die es zwar gibt, deren Inhalt aber fehlt -- genau die
    kaputte Datei, gegen die das hier alles gebaut ist.
    """
    os.makedirs(os.path.dirname(ziel), exist_ok=True)
    fd, vorlaeufig = tempfile.mkstemp(dir=os.path.dirname(ziel), prefix=".neu-")
    try:
        # Erst den Deskriptor uebergeben, dann alles Weitere. Scheiterte das
        # chmod davor (EACCES auf einem fremd gemounteten Volume), gehoerte der
        # Deskriptor noch niemandem: der Fehlerzweig entfernte nur den Namen und
        # liess ihn offen. Im Scheduler sammelten sich die ueber Wochen an.
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            # mkstemp legt mit 0600 an, und os.replace nimmt den Modus mit. Der
            # Dienst laeuft im eigenen Container und muss die Datei lesen koennen,
            # auch wenn er nicht als root laeuft.
            os.chmod(vorlaeufig, 0o644)
            w = csv.DictWriter(f, fieldnames=SPALTEN)
            w.writeheader()
            for z in zeilen:
                w.writerow(z)
            f.flush()
            os.fsync(f.fileno())
        return vorlaeufig
    except BaseException:
        try:
            os.remove(vorlaeufig)        # kein Rest im geteilten Volume
        except OSError:
            pass
        raise


def schreiben(zeilen, ziel=ZIEL):
    """Atomar veroeffentlichen, ohne Beiseite-Datei. Fuer Tests und Erstbefuellung."""
    vorlaeufig = _temp_schreiben(zeilen, ziel)
    try:
        os.replace(vorlaeufig, ziel)     # atomar, der Dienst liest nie eine halbe Datei
    except BaseException:
        try:
            os.remove(vorlaeufig)
        except OSError:
            pass
        raise


def _verzeichnis_sync(ziel=ZIEL, streng=False):
    """Auch die Umbenennungen haltbar machen, nicht nur den Inhalt der Datei.

    Ohne das kann nach einem Stromausfall das Entfernen der Marke verloren gehen,
    waehrend die neue Datei schon steht. Die Erholung haelt sie dann fuer einen
    abgebrochenen Lauf und nimmt eine laengst angenommene Veroeffentlichung
    wieder zurueck. Windows kann kein Verzeichnis zum Syncen oeffnen.

    streng=True fuer den einen Aufruf *vor* dem Tausch: dort ist der Sync keine
    nachtraegliche Zusage, sondern Bedingung. Haelt die Marke den Stromausfall
    nicht aus, der neue Zielname aber schon, findet die Erholung nichts mehr und
    der ungeprueft eingesetzte Stand bleibt liegen. Also lieber gar nicht erst
    tauschen. Nach dem Tausch gilt das Gegenteil, siehe unten.
    """
    if os.name != "posix":
        return
    try:
        fd = os.open(os.path.dirname(ziel), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return
    except Exception as e:
        if streng:
            raise
        # Nur melden, nie werfen, und auch das Melden darf nicht werfen. Dieser
        # Aufruf ist eine Haltbarkeitszusage und kein Teil des Tauschs: flog er
        # nach einem geglueckten os.replace, raeumte der Fehlerzweig die Marke
        # weg und liesse die ungeprueft eingesetzte Datei stehen -- genau
        # verkehrt herum. Ein kaputtes stderr (abgehaengter Leser) reichte dafuer,
        # weil print mit flush dann BrokenPipeError wirft.
        try:
            print(f"[retrain] Verzeichnis-Sync fehlgeschlagen: {e}",
                  file=sys.stderr, flush=True)
        except Exception:
            pass


def aufraeumen_nach_absturz():
    """Liegt die Marke da, ist ein Lauf mitten im Veroeffentlichen gestorben.

    Dann steht am Ziel ein Stand, den der Dienst nie angenommen hat. Zurueck
    damit, bevor irgendjemand ihn liest: beim naechsten Neustart des Dienstes
    liest material_markov ihn beim Import, wirft, und die Plausibilitaetspruefung
    laeuft in eine Neustartschleife -- Stunden nach dem Lauf, der sie verursacht hat.

    Die Marke ist die Datei VORHER. Hat sie Inhalt, ist das der alte Stand und er
    wird zurueckbenannt. Ist sie leer, gab es vorher gar keine Datei und die
    ungeprueft eingesetzte muss weg. Leer kann sie sonst nie sein: schreiben()
    setzt immer eine Kopfzeile.
    """
    # Verwaiste Zwischendateien eines abgebrochenen Laufs. Die stoeren niemanden,
    # aber sie sammeln sich im Volume an.
    ordner = os.path.dirname(ZIEL)
    if os.path.isdir(ordner):
        for name in os.listdir(ordner):
            if name.startswith(".neu-"):
                try:
                    os.remove(os.path.join(ordner, name))
                except OSError:
                    pass

    if not os.path.exists(VORHER):
        return False
    if os.path.exists(ZIEL) and os.path.samefile(ZIEL, VORHER):
        # Der Lauf ist zwischen Marke setzen und Einsetzen gestorben: beide Namen
        # zeigen auf dieselbe Datei, am Ziel steht also noch der alte, geprueffte
        # Stand. Hier gibt es nichts zurueckzunehmen, nur die Marke muss weg.
        # Ein os.replace waere unter POSIX ein No-op und liesse sie liegen, und
        # der naechste Lauf scheiterte dann an os.link mit FileExistsError.
        os.remove(VORHER)
    elif os.path.getsize(VORHER) == 0:
        if os.path.exists(ZIEL):
            os.remove(ZIEL)
        os.remove(VORHER)
    else:
        os.replace(VORHER, ZIEL)
    _verzeichnis_sync()
    print("[retrain] abgebrochener Lauf gefunden, ungeprueften Stand zurueckgenommen",
          file=sys.stderr, flush=True)
    return True


def dienst_neu_laden(timeout=120):
    """Den Dienst neu laden lassen. Darf werfen; veroeffentlichen() faengt das."""
    anfrage = urllib.request.Request(DIENST.rstrip("/") + "/reload", data=b"{}",
                                     method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(anfrage, timeout=timeout) as a:
        return json.loads(a.read() or b"{}")


def einmal(dry_run=False, mit_brandwand=False):
    start = dt.datetime.now()
    with verbindung() as c, c.cursor() as cur:
        # buildings_details entsteht erst beim GeoPackage-Import. Fehlt sie,
        # bricht die Abfrage mit "relation does not exist" ab: ein LEFT JOIN
        # vertraegt fehlende Zeilen, keine fehlende Tabelle. Auf einer frisch
        # aufgesetzten Datenbank waere das jede Nacht ein Fehlschlag.
        cur.execute("SELECT to_regclass('public.buildings_details')")
        if cur.fetchone()[0] is None:
            print("[retrain] buildings_details fehlt (GeoPackage noch nicht importiert), "
                  "nichts zu tun")
            return {"gesamt": 0, "uebernommen": 0, "ohne_bauperiode": 0, "ohne_ort": 0,
                    "ohne_art": 0, "ohne_schichten": 0, "ohne_flaeche": 0}
        cur.execute(ABFRAGE)
        zeilen = cur.fetchall()
    katalogzeilen, zahl, je_zelle = sammeln(zeilen, mit_brandwand)

    print(f"[retrain] {start:%Y-%m-%d %H:%M:%S} {time.strftime('%Z')}  "
          f"Bauteile gelesen: {zahl['gesamt']}")
    print(f"[retrain]   uebernommen       : {zahl['uebernommen']}")
    print(f"[retrain]   ohne Bauperiode   : {zahl['ohne_bauperiode']}")
    print(f"[retrain]   Verortung unklar  : {zahl['ohne_ort']}")
    print(f"[retrain]   Bauteiltyp nicht zugeordnet: {zahl['ohne_art']}")
    print(f"[retrain]   ohne Schichten    : {zahl['ohne_schichten']}")
    print(f"[retrain]   ohne Flaeche      : {zahl['ohne_flaeche']}")
    print(f"[retrain]   Material unbrauchbar: {zahl['material_unbrauchbar']}")
    for z in zahl.get("beanstandet", [])[:10]:
        print(f"[retrain]     - {z}")
    for (bp, ort, art), n in sorted(je_zelle.items()):
        print(f"[retrain]   {bp:<10} {ort}  {art}  {n}")

    if dry_run:
        print("[retrain] --dry-run, nichts geschrieben")
        return zahl

    veroeffentlichen(katalogzeilen)
    return zahl


def veroeffentlichen(katalogzeilen):
    """Schreiben und den Dienst neu laden lassen. Nimmt zurueck, was er ablehnt.

    Veroeffentlicht ist erst, was der Dienst angenommen hat. Eine abgelehnte
    Datei darf nicht liegen bleiben: der laufende Dienst merkt nichts davon, aber
    beim naechsten Neustart liest material_markov sie beim Import, wirft, und die
    Plausibilitaetspruefung laeuft in eine Neustartschleife.

    Der alte Stand wird dafuer auf der Platte festgehalten, nicht im Speicher:
    ein Umbenennen kann nicht an einem vollen Dateisystem scheitern, ein
    Zurueckschreiben schon -- und es waere ausgerechnet die neue Datei, die den
    Platz gefuellt haette. Und was auf der Platte liegt, ueberlebt den Tod des
    Prozesses; Bytes in einer lokalen Variablen nicht.
    """
    with alleine():
        aufraeumen_nach_absturz()

        kandidat = _temp_schreiben(katalogzeilen)
        hatte_stand = os.path.exists(ZIEL)
        try:
            # Ein *Hardlink* auf den alten Stand, kein Wegbenennen. Der Link
            # nimmt die Zieldatei nicht weg, es gibt also keinen Moment, in dem
            # der Dienst sie nicht findet -- und Leser nehmen keine Sperre.
            # Danach zeigt ZIEL auf die neue Datei und VORHER weiter auf die alte.
            # Gab es keinen alten Stand, bleibt eine leere Marke: sie sagt der
            # Erholung, dass die eingesetzte Datei ersatzlos weg muss.
            if hatte_stand:
                try:
                    os.link(ZIEL, VORHER)
                except OSError as e:
                    raise RuntimeError(
                        f"Marke liess sich nicht setzen ({e}). Der Ablageort muss "
                        f"Hardlinks koennen; ohne Marke gaebe es keine Ruecknahme "
                        f"und kein Aufraeumen nach einem Absturz.") from e
            else:
                with open(VORHER, "wb"):
                    pass
            # Die Marke haltbar machen, BEVOR getauscht wird, und hier streng:
            # ueberlebt der neue Zielname einen Stromausfall, die Marke aber
            # nicht, findet die Erholung nichts und kann den alten Stand nicht
            # zurueckholen. Scheitert der Sync, wird gar nicht erst getauscht.
            _verzeichnis_sync(streng=True)
            os.replace(kandidat, ZIEL)
        except BaseException:
            # Erst nachsehen, OB ueberhaupt noch nicht getauscht wurde. Ein
            # KeyboardInterrupt kann eintreffen, nachdem der Rename im Kern
            # schon wirksam ist, aber bevor os.replace zurueckkehrt -- Python
            # prueft Signale zwischen den Bytecodes. Dann raeumte dieser Zweig
            # die Marke weg und liess die ungeprueft eingesetzte Datei ohne
            # alten Stand stehen, also genau den Zustand, gegen den die Marke
            # gebaut ist. Woran man es erkennt: der Kandidat ist weg, wenn der
            # Tausch durch ist, und liegt noch da, wenn nicht.
            if os.path.exists(kandidat):
                for rest in (kandidat, VORHER):
                    try:
                        os.remove(rest)
                    except OSError:
                        pass
            # War der Tausch schon durch, bleiben Marke und neue Datei liegen.
            # Das ist der normale Absturzzustand, und die Erholung nimmt ihn
            # beim naechsten Lauf richtig zurueck.
            raise

        # Ab hier ist getauscht, und ab hier darf nichts mehr die Marke
        # wegraeumen. Der Sync steht deshalb AUSSERHALB des Fehlerzweigs: ein
        # KeyboardInterrupt mitten darin hinterliess sonst die ungepruefte neue
        # Datei ohne alten Stand. Draussen hinterlaesst er Marke plus neue Datei,
        # und genau das raeumt die Erholung beim naechsten Lauf richtig auf.
        _verzeichnis_sync()
        # Auch diese Meldung darf den Ablauf nicht kippen. Ein abgehaengter
        # Leser auf stdout (BrokenPipeError) liess sonst die ungeprueft
        # eingesetzte Datei am Ziel stehen: weder Neuladen noch Ruecknahme
        # liefen, und die Erholung griff erst beim naechsten Lauf.
        try:
            print(f"[retrain] geschrieben: {ZIEL} ({len(katalogzeilen)} Zeilen)")
        except Exception:
            pass

        # Hier und nur hier wird entschieden, ob die neue Datei liegen bleiben
        # darf. Darum faengt diese Stelle alles: Zeitueberschreitung beim Lesen,
        # kaputtes JSON, abgerissene Antwort. Frueher fing dienst_neu_laden nur
        # URLError, alles andere flog an der Ruecknahme vorbei. "null" ist
        # ausserdem gueltiges JSON und hat kein .get(), daher die Typpruefung.
        try:
            antwort = dienst_neu_laden()
        except Exception as e:
            antwort = {"error": f"{type(e).__name__}: {e}"}

        if not isinstance(antwort, dict) or antwort.get("status") != "ok":
            if hatte_stand:
                os.replace(VORHER, ZIEL)
            else:
                os.remove(ZIEL)
                os.remove(VORHER)
            _verzeichnis_sync()
            # Auch hier darf die Meldung nichts kippen. Ein abgehaengter Leser
            # auf stderr (BrokenPipeError) liess sonst das Nachfassen unten
            # ausfallen: Dienst und Platte blieben auseinander, die Marke war
            # schon weg, und die Erholung konnte nichts mehr ausrichten.
            try:
                print("[retrain] Dienst hat abgelehnt, alter Stand wiederhergestellt",
                      file=sys.stderr, flush=True)
            except Exception:
                pass
            # Der Dienst laeuft noch mit dem Stand von vorhin, die Platte traegt
            # ihn jetzt auch wieder. Nur falls er die neue Datei doch angenommen
            # hatte und bloss die Antwort verloren ging, stuenden beide
            # auseinander -- darum einmal nachfassen, mehr nicht.
            try:
                dienst_neu_laden()
            except Exception:
                pass
            raise RuntimeError(f"Dienst hat nicht neu geladen: {antwort}")

        os.remove(VORHER)        # als Letztes: jetzt ist es wirklich veroeffentlicht
        _verzeichnis_sync()
        # Dieselbe Vorsicht wie bei den anderen Meldungen: hier ist alles
        # erledigt, ein Wurf aus dem print heraus liesse den Aufrufer dennoch
        # einen Fehlschlag sehen und den ganzen Lauf wiederholen.
        try:
            print(f"[retrain] Dienst neu geladen: {antwort}")
        except Exception:
            pass
        return antwort


def warte_bis(ziel, schritt=60.0):
    """Schlafen bis ziel, in Haeppchen und jedes Mal neu auf die Uhr gesehen.

    Eine einzige lange Schlafdauer ist gegen Zeitumstellung blind: vom 03:00 des
    Vortags aus gerechnet wacht sie am 29.03. um 04:00 auf und am 25.10. um 02:00.
    Dasselbe gilt fuer eine Uhr, die jemand von Hand stellt. Wer zwischendurch
    nachsieht, verschiebt sich hoechstens um ein Haeppchen.
    """
    while True:
        rest = (ziel - dt.datetime.now()).total_seconds()
        if rest <= 0:
            return
        time.sleep(min(schritt, rest))


def versoehnen_mit_dienst():
    """Den Dienst dazu bringen, dasselbe zu lesen wie die Platte.

    Gemessen wird auf der monotonen Uhr, nicht auf der Wanduhr. Eine Frist aus
    datetime.now() haelt bei einer Zeitumstellung zurueck die wiederholte Stunde
    lang durch: gemessen wurde eine knappe Minute, gewartet wurde ueber eine
    Stunde, und die Sperre bleibt die ganze Zeit gehalten.
    """
    frist = time.monotonic() + NEULADEN_FRIST_S
    while True:
        try:
            antwort = dienst_neu_laden(timeout=NEULADEN_TIMEOUT_S)
            # Nicht jede Antwort ist ein Erfolg. veroeffentlichen() prueft den
            # Status, hier fehlte das: ein {"error": ...} ohne HTTP-Ausnahme galt
            # als versoehnt, und Dienst und Platte blieben nach einer Erholung
            # stillschweigend auseinander. Dieselbe Pruefung wie dort.
            if not isinstance(antwort, dict) or antwort.get("status") != "ok":
                raise RuntimeError(f"Dienst hat nicht neu geladen: {antwort}")
            return antwort
        except Exception as e:
            if time.monotonic() >= frist:
                print(f"[retrain] Dienst auch nach {NEULADEN_FRIST_S}s nicht erreichbar. "
                      f"Platte traegt den geprueften Stand, der laufende Dienst "
                      f"moeglicherweise noch den alten: {e}",
                      file=sys.stderr, flush=True)
                return None
            time.sleep(NEULADEN_WARTEN_S)


def naechster_bezug(jetzt, termin):
    """Der Bezugspunkt fuer den naechsten Termin, nach einem abgearbeiteten Lauf.

    Normalerweise die Uhr: sonst holt ein Lauf, der sich um Tage verzoegert hat,
    jeden verpassten Termin einzeln nach und baut dasselbe Modell mehrfach -- der
    Nachtlauf liest ohnehin immer den aktuellen Datenstand, es gibt nichts
    nachzuholen. Nie aber vor den eben abgearbeiteten Termin zurueck: eine Uhr,
    die waehrend des Laufs zurueckgestellt wird (Zeitumstellung oder von Hand),
    machte denselben Termin sonst gleich noch einmal faellig.
    """
    return max(jetzt, termin + dt.timedelta(seconds=1))


def naechster_lauf(bezug, stunde, minute):
    """Der naechste Zeitpunkt stunde:minute ab (einschliesslich) bezug."""
    ziel = bezug.replace(hour=stunde, minute=minute, second=0, microsecond=0)
    if ziel < bezug:
        ziel += dt.timedelta(days=1)
    return ziel


def main():
    startzeit = dt.datetime.now()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dry-run", action="store_true", help="nur rechnen, nichts schreiben")
    p.add_argument("--schedule", metavar="HH:MM",
                   help="als Dienst laufen und taeglich zu dieser Uhrzeit ausfuehren")
    p.add_argument("--mit-brandwand", action="store_true",
                   help="Brandwaende als Aussenwand mitnehmen (Standard: aus)")
    a = p.parse_args()

    # Beim Start aufraeumen, nicht erst beim naechsten Veroeffentlichen. Ein
    # abgebrochener Lauf hinterlaesst einen ungeprueften Stand; bis zur naechsten
    # Nacht koennte der Dienst zwischendurch neu starten und ihn lesen.
    try:
        with alleine():
            if aufraeumen_nach_absturz():
                # Der Dienst haelt moeglicherweise noch den Stand im Speicher, der
                # gerade von der Platte verschwunden ist. Also nachfassen, damit
                # Platte und Dienst dasselbe sagen.
                #
                # Mehrere Versuche, weil beide Container gleichzeitig starten:
                # die Abhaengigkeit ist absichtlich nur service_started (sonst
                # Deadlock, siehe docker-compose), der Dienst hat seinen Port
                # also womoeglich noch nicht offen. Ein einziger Versuch liefe
                # ins Leere und die Abweichung bliebe bis zur naechsten Nacht.
                versoehnen_mit_dienst()
    except RuntimeError as e:
        print(f"[retrain] {e}", file=sys.stderr, flush=True)

    if not a.schedule:
        try:
            einmal(a.dry_run, a.mit_brandwand)
        except Exception as e:
            print(f"[retrain] FEHLER: {e}", file=sys.stderr, flush=True)
            sys.exit(1)
        return

    stunde, minute = (int(x) for x in a.schedule.split(":"))
    print(f"[retrain] Dienst laeuft, naechster Lauf taeglich {stunde:02d}:{minute:02d}")
    # Bezugspunkt ist der Prozessstart, nicht die Zeit nach dem Aufraeumen. Startet
    # der Container um 02:59:30 mit einer Marke und das Nachfassen dauert eine
    # Minute, waere es sonst 03:00:24 und der Lauf des Tages fiele ersatzlos aus.
    bezug = startzeit
    while True:
        naechster = naechster_lauf(bezug, stunde, minute)
        if naechster <= dt.datetime.now():
            print(f"[retrain] {naechster:%Y-%m-%d %H:%M} ist faellig, laeuft sofort",
                  flush=True)
        else:
            print(f"[retrain] schlafe bis {naechster:%Y-%m-%d %H:%M}", flush=True)
            warte_bis(naechster)
        try:
            einmal(False, a.mit_brandwand)
        except Exception as e:                      # ein Fehlschlag darf den Dienst nicht beenden
            print(f"[retrain] FEHLER: {e}", file=sys.stderr, flush=True)
        bezug = naechster_bezug(dt.datetime.now(), naechster)


if __name__ == "__main__":
    main()
