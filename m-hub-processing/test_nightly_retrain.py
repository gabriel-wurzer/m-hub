"""
Tests fuer den Nachtlauf und die Quellentrennung. Ohne Datenbank: die
Aggregation bekommt Zeilen so gereicht, wie die Abfrage sie liefert.

Die Suite fasst `data/nutzer/nutzer_aufbauten.csv` an. Gesichert wird beim
ersten Zugriff, zurueckgelegt per atexit -- also unabhaengig davon, wer die
Datei laufen laesst. Vorher stand die Sicherung nur im __main__-Block: wer eine
einzelne Funktion ueber pytest aufrief, loeschte damit echte Trainingsdaten.

Die Gruppen heissen `probe_` und nicht `test_`, weil sie keine pytest-Tests
sind: sie bauen aufeinander auf, melden ueber `pruefe()` statt ueber assert und
geben ihr Ergebnis zurueck. Unter pytest waeren sie ohne Zusicherung immer
gruen -- schlimmer als gar kein Test. Gefahren wird die Suite als Ganzes.

Lauf:  python probe_nightly_retrain.py
"""
import atexit
import importlib
import os
import shutil
import subprocess
import sys
import tempfile

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)

import nightly_retrain as nr


STRUKTUR = [
    {"type": "Dach", "roofType": "Flachdach"},
    {"type": "Regelgeschoss", "count": 3, "height": 300, "area": 520},
    {"type": "Kellergeschoss", "count": 1, "height": 270, "area": 500},
]


def wand(laenge, *schichten):
    return {"type": "wall", "length": laenge,
            "layers": [{"layer_index": i + 1, "material": m, "thickness": d}
                       for i, (m, d) in enumerate(schichten)]}


DURCHGEFALLEN = []
LAUFENDE_GRUPPE = [None]


def _ergebnis(wert, name):
    """Das Ergebnis einer Gruppe. Falsy ohne gedrucktes FAIL wird hier vermerkt."""
    if not wert and not any(e.startswith(name + ":") for e in DURCHGEFALLEN):
        DURCHGEFALLEN.append(f"{name}: Gruppe meldet {wert!r}, ohne dass eine "
                             f"einzelne Pruefung fehlschlug")
    return wert


def pruefe(name, bedingung, detail=""):
    print(("PASS " if bedingung else "FAIL ") + name + (("  -> " + detail) if detail else ""))
    if not bedingung:
        DURCHGEFALLEN.append(f"{LAUFENDE_GRUPPE[0]}: {name}"
                             + (f" ({detail})" if detail else ""))
    return bool(bedingung)


def markov_frisch():
    import material_markov
    return importlib.reload(material_markov)


_SICHERUNG = None


def nutzerdatei_schuetzen():
    """Beim ersten Zugriff eine Kopie weglegen und das Zuruecklegen anmelden."""
    global _SICHERUNG
    if _SICHERUNG is not None:
        return
    if os.path.exists(nr.ZIEL):
        _SICHERUNG = os.path.join(tempfile.mkdtemp(), "nutzer_aufbauten.csv")
        shutil.copy(nr.ZIEL, _SICHERUNG)
        print(f"(Nutzerdatei gesichert nach {_SICHERUNG})")
    else:
        _SICHERUNG = ""          # es gab keine Datei, am Ende soll wieder keine da sein
    atexit.register(_zuruecklegen_unter_sperre)


def _zuruecklegen_unter_sperre():
    """Das atexit-Netz, aber mit Sperre.

    Scheiterte das Zuruecklegen im finally des Hauptblocks, wurde danach die
    aeussere Sperre freigegeben und dieses Netz lief ohne sie. Ein inzwischen
    gestarteter echter Nachtlauf konnte seine Marke schon gesetzt haben: die
    loeschte das Netz und schrieb ihm seinen Stand mit dem Testausgang zu. Also
    dieselbe Sperre nehmen wie ein Nachtlauf, bevor hier irgendetwas angefasst
    wird. Der Aufruf im finally haelt sie ohnehin schon und ruft direkt.
    """
    if _SICHERUNG is None or _ZURUECKGELEGT:
        return                       # nichts zu tun, Sperre gar nicht erst holen
    with nr.alleine():
        nutzerdatei_zuruecklegen()


_ZURUECKGELEGT = False


def nutzerdatei_zuruecklegen():
    """Den Ausgangszustand wiederherstellen. Darf mehrfach aufgerufen werden.

    Wird am Ende des Laufs noch *unter der Sperre* gerufen und zusaetzlich per
    atexit als Netz. Vorher lief nur das atexit, also nach dem Loslassen der
    Sperre: in dieser Luecke konnte ein echter Nachtlauf veroeffentlichen, und
    die Suite hat seine Datei danach mit ihrem Ausgangsstand ueberschrieben.

    Zurueckgelegt wird ueber eine Zwischendatei und os.replace, nicht per copy:
    der Dienst liest ohne Sperre mit und soll keine halbe Datei sehen.
    """
    global _SICHERUNG, _ZURUECKGELEGT
    if _SICHERUNG is None or _ZURUECKGELEGT:
        return
    # Zuerst die Marke weg, und zwar BEVOR der Ausgangszustand zurueckkommt.
    # Bricht eine Gruppe ab, waehrend eine Testmarke liegt, legte diese Funktion
    # die Produktionsdatei zwar richtig zurueck, liess die Marke aber stehen.
    # Der naechste echte Nachtlauf haelt sie dann fuer einen abgestuerzten Lauf
    # und schreibt alte Testdaten ueber die Produktionsdatei -- bei einer leeren
    # Marke loescht er sie sogar. Die Marke gehoert zum Testlauf und stirbt mit
    # ihm; der richtige Zustand kommt gleich danach aus der Sicherung.
    #
    # Hier wird NUR eine tatsaechlich fehlende Marke hingenommen. Vorher fing
    # dieser Zweig jedes OSError, also auch ein PermissionError -- auf dieser
    # Maschine keine graue Theorie, WinError 5 auf Dateien in diesem Ordner ist
    # hier schon mehrfach aufgetreten. Die Funktion meldete dann Erfolg, gab die
    # Sicherung frei und schaltete das atexit-Netz ab, waehrend die Marke liegen
    # blieb: der naechste Nachtlauf schrieb damit Testdaten ueber die
    # Produktionsdatei. Lieber laut scheitern und das Netz arbeiten lassen.
    try:
        os.remove(nr.VORHER)
    except FileNotFoundError:
        pass
    if _SICHERUNG:
        with open(_SICHERUNG, "rb") as f:
            inhalt = f.read()
        fd, vorlaeufig = tempfile.mkstemp(dir=os.path.dirname(nr.ZIEL), prefix=".rueck-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(inhalt)
            os.chmod(vorlaeufig, 0o644)
            os.replace(vorlaeufig, nr.ZIEL)
        except BaseException:
            try:
                os.remove(vorlaeufig)
            except OSError:
                pass
            raise
        print("(Nutzerdatei zurueckgelegt)")
    elif os.path.exists(nr.ZIEL):
        os.remove(nr.ZIEL)
    # Erst JETZT als erledigt vermerken. Stand die Marke vor der Arbeit, schaltete
    # ein gescheitertes Zuruecklegen (volle Platte, Windows-Sperrkonflikt) das
    # atexit-Netz gleich mit ab und die Testdaten blieben liegen.
    _ZURUECKGELEGT = True
    # Und sofort wieder auf Anfang, damit ein zweiter Lauf im selben Prozess
    # erneut sichert. Das muss VOR markov_frisch passieren: warf das Neuladen,
    # blieb der Schutz sonst im Zustand "erledigt, aber Sicherung noch belegt"
    # stehen, und jeder weitere Versuch kehrte sofort um -- auch die atexit-Netze.
    _SICHERUNG = None
    _ZURUECKGELEGT = False
    markov_frisch()


def nutzerdatei_leeren():
    nutzerdatei_schuetzen()
    if os.path.exists(nr.ZIEL):
        os.remove(nr.ZIEL)


def sauber_anfangen():
    """Reste eines abgebrochenen Laufs wegraeumen, wie es der Nachtlauf auch tut.

    Ohne das kaskadiert ein einzelner Fehlschlag: bleibt eine Zwischendatei liegen
    und fehlt die Zieldatei, faellt danach jeder weitere Lauf durch, und zwar mit
    Meldungen, die mit der eigentlichen Ursache nichts zu tun haben.

    Erholung VOR der Sicherung. Andersherum sicherte die Suite bei einer
    liegengebliebenen Marke genau den ungeprueften Stand, den die Erholung
    gleich danach zurueckgenommen hat -- und legte ihn am Ende als
    vermeintlichen Ausgangszustand wieder hin, diesmal ohne Marke.
    """
    nr.aufraeumen_nach_absturz()
    nutzerdatei_schuetzen()
    ordner = os.path.dirname(nr.ZIEL)
    if os.path.isdir(ordner):
        for name in os.listdir(ordner):
            if name.startswith(".rueck-"):
                try:
                    os.remove(os.path.join(ordner, name))
                except OSError:
                    pass


def schreib_nutzerdatei(zeilen):
    nutzerdatei_schuetzen()
    nr.schreiben(zeilen)


# --------------------------------------------------------------------------


def probe_zuordnung():
    """Ort, Art, Bauperiode und Flaeche kommen richtig an."""
    zeilen = [
        ("Außenwand", "Regelgeschoss 1", wand(10.0, ("Putz", 15), ("Ziegel", 250), ("Putz", 15)),
         STRUKTUR, 1),
        ("Bodenaufbau", "Kellergeschoss 1", {"type": "slab", "area": 40.0,
         "layers": [{"layer_index": 1, "material": "Beton", "thickness": 200}]}, STRUKTUR, 1),
    ]
    raus, zahl, _ = nr.sammeln(zeilen)
    ok = pruefe("zwei Bauteile uebernommen", zahl["uebernommen"] == 2, str(zahl))
    aw = [r for r in raus if r["art"] == "AW"][0]
    ok &= pruefe("Wandflaeche aus Laenge x Geschosshoehe", abs(aw["nettoflaeche"] - 30.0) < 0.01,
                 str(aw["nettoflaeche"]))
    ok &= pruefe("Bauperiode aus bp_best_guess", aw["bauperiode"] == "bis 1918", aw["bauperiode"])
    ok &= pruefe("Schichtfolge in Katalogschreibweise",
                 aw["mat"] == "(Putz, 0.015; Ziegel, 0.250; Putz, 0.015)", aw["mat"])
    fb = [r for r in raus if r["art"] == "FB"][0]
    ok &= pruefe("Deckenflaeche direkt uebernommen", abs(fb["nettoflaeche"] - 40.0) < 0.01,
                 str(fb["nettoflaeche"]))
    return ok


def probe_aussortiert():
    """Was nicht eindeutig ist, wird gezaehlt statt stillschweigend verworfen."""
    zeilen = [
        ("Außenwand", "Regelgeschoss 1", wand(5.0, ("Putz", 15)), STRUKTUR, 0),
        ("Außenwand", "Individuell", wand(5.0, ("Putz", 15)), STRUKTUR, 1),
        ("Außenwand", "Regelgeschoss 1, Kellergeschoss 1", wand(5.0, ("Putz", 15)), STRUKTUR, 1),
        ("Attika", "Dach", wand(5.0, ("Beton", 200)), STRUKTUR, 1),
        ("Brandwand", "Regelgeschoss 1", wand(5.0, ("Ziegel", 250)), STRUKTUR, 1),
    ]
    raus, zahl, _ = nr.sammeln(zeilen)
    ok = pruefe("nichts uebernommen", zahl["uebernommen"] == 0 and raus == [], str(zahl))
    ok &= pruefe("ohne Bauperiode gezaehlt", zahl["ohne_bauperiode"] == 1, str(zahl))
    ok &= pruefe("freie und gemischte Verortung gezaehlt", zahl["ohne_ort"] == 2, str(zahl))
    ok &= pruefe("Attika und Brandwand gezaehlt", zahl["ohne_art"] == 2, str(zahl))

    raus2, zahl2, _ = nr.sammeln(zeilen, mit_brandwand=True)
    ok &= pruefe("mit Schalter kommt die Brandwand als AW mit",
                 zahl2["uebernommen"] == 1 and raus2[0]["art"] == "AW", str(zahl2))

    # Zwei Bloecke desselben Typs mit GLEICHER Hoehe: eindeutig, zaehlt.
    gleich = [{"type": "Regelgeschoss", "count": 1, "height": 300, "area": 100},
              {"type": "Regelgeschoss", "count": 1, "height": 300, "area": 100}]
    _, zahl3, _ = nr.sammeln([("Innenwand", "Regelgeschoss 1, Regelgeschoss 2",
                               wand(5.0, ("Putz", 15)), gleich, 1)])
    ok &= pruefe("gleicher Ort und gleiche Hoehe wird uebernommen", zahl3["uebernommen"] == 1,
                 str(zahl3))

    # Dieselben Bloecke mit verschiedenen Hoehen: nicht raten, aussortieren.
    uneben = [{"type": "Regelgeschoss", "count": 1, "height": 250, "area": 100},
              {"type": "Regelgeschoss", "count": 1, "height": 400, "area": 100}]
    _, zahl4, _ = nr.sammeln([("Innenwand", "Regelgeschoss 1, Regelgeschoss 2",
                               wand(10.0, ("Putz", 15)), uneben, 1)])
    ok &= pruefe("uneinheitliche Geschosshoehen werden aussortiert",
                 zahl4["uebernommen"] == 0 and zahl4["ohne_flaeche"] == 1, str(zahl4))
    ok &= pruefe("und die Reihenfolge aendert daran nichts",
                 nr.geschosshoehe_m(uneben, "Regelgeschoss 2, Regelgeschoss 1") is None)

    # Ein Praefix-Treffer darf nicht reichen.
    ok &= pruefe("'Dachterrasse' ist kein Dachgeschoss", nr.ort_von("Dachterrasse") is None,
                 str(nr.ort_von("Dachterrasse")))
    ok &= pruefe("'Dach' schon", nr.ort_von("Dach") == "DG")

    # Ohne Geschosshoehe am Gebaeude wird nichts mehr pauschal angenommen.
    ohne_hoehe = [{"type": "Regelgeschoss", "count": 1, "area": 100}]
    _, zahl5, _ = nr.sammeln([("Innenwand", "Regelgeschoss 1",
                               wand(10.0, ("Putz", 15)), ohne_hoehe, 1)])
    ok &= pruefe("fehlende Geschosshoehe wird nicht ersetzt",
                 zahl5["uebernommen"] == 0 and zahl5["ohne_flaeche"] == 1, str(zahl5))
    return ok


def probe_materialnamen():
    """Der Katalogname wird benutzt, und Syntaxzeichen fallen auf."""
    raus, _, _ = nr.sammeln([("Innenwand", "Regelgeschoss 1",
                              wand(5.0, ("Linol", 5), ("Beton", 200)), STRUKTUR, 1)])
    ok = pruefe("Alias wie beim Check angewandt (Linol -> Linoleum)",
                "Linoleum" in raus[0]["mat"] and "Linol," not in raus[0]["mat"], raus[0]["mat"])
    text, grund = nr.mat_string({"layers": [
        {"layer_index": 1, "material": "Putz, fein", "thickness": 15}]})
    ok &= pruefe("Materialname mit Komma wird gemeldet statt geworfen",
                 text is None and grund is not None, str(grund))

    # Ein krummes Bauteil darf die gueltigen der Nacht nicht mitreissen.
    gemischt = [
        ("Innenwand", "Regelgeschoss 1", wand(5.0, ("Putz, fein", 15)), STRUKTUR, 1),
        ("Innenwand", "Regelgeschoss 1", wand(5.0, ("Putz", 15), ("Ziegel", 250)), STRUKTUR, 1),
    ]
    _, zahl2, _ = nr.sammeln(gemischt)
    ok &= pruefe("krummes Bauteil uebersprungen, gueltiges uebernommen",
                 zahl2["uebernommen"] == 1 and zahl2["material_unbrauchbar"] == 1, str(zahl2))

    # Mehrdeutiges wird nicht erfunden: Keramik ist Fliesen ODER Steinzeug.
    _, zahl3, _ = nr.sammeln([("Bodenaufbau", "Regelgeschoss 1",
                               {"type": "slab", "area": 10.0, "layers": [
                                   {"layer_index": 1, "material": "Keramik",
                                    "thickness": 20}]}, STRUKTUR, 1)])
    ok &= pruefe("mehrdeutiges Material (Keramik) wird nicht geraten",
                 zahl3["uebernommen"] == 0 and zahl3["material_unbrauchbar"] == 1, str(zahl3))
    return ok


def probe_ohne_nutzerdaten_unveraendert():
    """Ohne Nutzerdatei rechnet das Modell wie bisher, und das Vokabular bleibt."""
    nutzerdatei_leeren()
    mk = markov_frisch()
    ok = pruefe("keine Nutzerzeilen geladen", "nutzer" not in set(mk.df["quelle"]),
                str(mk.df.groupby("quelle").size().to_dict()))
    ok &= pruefe("Katalogvokabular unveraendert bei 32 Begriffen", len(mk.VOCAB) == 32,
                 str(len(mk.VOCAB)))
    wert = mk.geomean(mk._step_probs(["Putz", "Ziegel", "Putz"], "bis 1918", "RG", "AW"))
    ok &= pruefe("Referenzaufbau bis 1918 / RG / AW unveraendert", abs(wert - 0.9898) < 0.0005,
                 f"{wert:.4f}")
    return ok, wert


def probe_nutzerdaten_veraendern_die_verteilung():
    """Zwei kuenstliche Nutzerbauteile verschieben genau ihre Zelle."""
    nutzerdatei_leeren()
    mk0 = markov_frisch()
    vorher = mk0.geomean(mk0._step_probs(["Putz", "Ziegel", "Putz"], "bis 1918", "RG", "AW"))
    zeilen = [
        ("Innenwand", "Regelgeschoss 1",
         wand(12.0, ("Gipskarton", 25), ("Mineralwolle", 100), ("Gipskarton", 25)), STRUKTUR, 1),
        ("Innenwand", "Regelgeschoss 1",
         wand(9.0, ("Gipskarton", 25), ("Mineralwolle", 100), ("Gipskarton", 25)), STRUKTUR, 1),
    ]
    raus, _, _ = nr.sammeln(zeilen)
    schreib_nutzerdatei(raus)
    mk = markov_frisch()

    ok = pruefe("Nutzerzeilen geladen und als solche markiert",
                int((mk.df["quelle"] == "nutzer").sum()) == 2,
                str(mk.df.groupby("quelle").size().to_dict()))
    folgen = [tuple(s) for s in mk.df[(mk.df.bauperiode == "bis 1918")
                                      & (mk.df.ort == "RG")
                                      & (mk.df.art == "IW")]["seq"]]
    ok &= pruefe("neue Folge steckt in der Zelle bis 1918 / RG / IW",
                 ("Gipskarton", "Mineralwolle", "Gipskarton") in folgen)
    neu = mk.geomean(mk._step_probs(["Gipskarton", "Mineralwolle", "Gipskarton"],
                                    "bis 1918", "RG", "IW"))
    ok &= pruefe("das Modell haelt sie jetzt fuer moeglich", neu > 0.0, f"{neu:.4f}")
    unberuehrt = mk.geomean(mk._step_probs(["Putz", "Ziegel", "Putz"], "bis 1918", "RG", "AW"))
    ok &= pruefe("fremde Zelle unveraendert", abs(unberuehrt - vorher) < 0.0005,
                 f"{unberuehrt:.4f} gegen {vorher:.4f}")
    return ok


def probe_flaeche_gewichtet_wirklich():
    """Die Flaeche muss zaehlen, nicht nur die Zeilenzahl.

    Zwei verschiedene Folgen in derselben Zelle, eine auf 100 m2, eine auf 1 m2.
    Haenge die Gewichtung, lagen beide gleichauf.
    """
    zeilen = [
        ("Dachaufbau", "Dach", {"type": "slab", "area": 100.0, "layers": [
            {"layer_index": 1, "material": "Beton", "thickness": 200}]}, STRUKTUR, 5),
        ("Dachaufbau", "Dach", {"type": "slab", "area": 1.0, "layers": [
            {"layer_index": 1, "material": "Holz", "thickness": 200}]}, STRUKTUR, 5),
    ]
    raus, _, _ = nr.sammeln(zeilen)
    schreib_nutzerdatei(raus)
    mk = markov_frisch()
    # Nicht die Aggregation im Katalog pruefen, sondern die Uebergangsgewichte.
    # Daran haengt das Modell, und genau das merkte die alte Fassung nicht:
    # setzte man die Nutzergewichte auf konstant 1.0, blieb sie gruen.
    lvl = ("ab 2000", "DG", "D")
    beton = mk.t2[lvl].get((mk.S, mk.S, "Beton"), 0.0)
    holz = mk.t2[lvl].get((mk.S, mk.S, "Holz"), 0.0)
    ok = pruefe("beide Nutzerfolgen im Modell angekommen", beton > 0 and holz > 0,
                f"Beton {beton:.3f}, Holz {holz:.3f}")
    ok &= pruefe("100 m2 wiegen im Uebergang schwerer als 1 m2", beton > holz * 10,
                 f"Beton {beton:.3f} gegen Holz {holz:.3f}")
    verteilung = mk.next_dist(mk.S, mk.S, *lvl)
    ok &= pruefe("die grosse Flaeche fuehrt die Verteilung an",
                 verteilung.get("Beton", 0) > verteilung.get("Holz", 0) * 10,
                 f"Beton {verteilung.get('Beton', 0):.3f} gegen "
                 f"Holz {verteilung.get('Holz', 0):.3f}")
    return ok


def probe_reload_laesst_modell_heil():
    """Ein Fehler beim Laden darf das Modell nicht halb zerstoeren.

    Vorher blieb nach einem gescheiterten reload ein DataFrame ohne Spalte
    'seq' zurueck: /health meldete weiter ok, jeder Check scheiterte.
    """
    nutzerdatei_leeren()
    mk = markov_frisch()
    vorher = mk.geomean(mk._step_probs(["Putz", "Ziegel", "Putz"], "bis 1918", "RG", "AW"))

    os.makedirs(os.path.dirname(nr.ZIEL), exist_ok=True)
    with open(nr.ZIEL, "w", encoding="utf-8") as f:
        f.write("a,b,c\n1,2\n1,2,3,4,5,6\n")      # pandas bricht beim Einlesen ab
    try:
        markov_frisch()
        ok = pruefe("kaputte Datei wird bemerkt", False, "reload lief ohne Fehler durch")
    except Exception:
        ok = pruefe("kaputte Datei wird bemerkt", True)

    import material_markov as mk2
    ok &= pruefe("Modell ist weiter benutzbar", "seq" in mk2.df.columns,
                 str(list(mk2.df.columns)))
    nachher = mk2.geomean(mk2._step_probs(["Putz", "Ziegel", "Putz"], "bis 1918", "RG", "AW"))
    ok &= pruefe("und rechnet unveraendert weiter", abs(nachher - vorher) < 1e-9,
                 f"{nachher:.4f} gegen {vorher:.4f}")
    ok &= pruefe("check laeuft weiter durch",
                 mk2.check(["Putz", "Ziegel", "Putz"], "bis 1918", "RG", "AW")["tier"] == 3)
    return ok


def probe_unbekanntes_material():
    """Eine Luecke in der Schichtfolge macht den ganzen Aufbau unbrauchbar.

    Das Formular bietet "Unbekannt" als Schichtmaterial an. Wer diese Schicht
    nur ueberspringt, macht aus "Putz / Unbekannt / Ziegel" die Folge
    "Putz / Ziegel" und traegt sie als beobachteten Aufbau ein. Der naechste
    Nutzer bekaeme dann fuer genau diese nie gesehene Folge zu hoeren, sie passe
    ins uebliche Bild -- belegt durch das Nichtwissen eines anderen.
    """
    zeilen = [
        ("Außenwand", "Regelgeschoss 1",
         wand(10.0, ("Putz", 15), ("Unbekannt", 100), ("Ziegel", 250)), STRUKTUR, 1),
        ("Außenwand", "Regelgeschoss 1",
         wand(10.0, ("Putz", 15), ("", 100), ("Ziegel", 250)), STRUKTUR, 1),
        ("Außenwand", "Regelgeschoss 1",
         wand(10.0, ("Putz", 15), ("Ziegel", 250), ("Putz", 15)), STRUKTUR, 1),
    ]
    raus, zahl, _ = nr.sammeln(zeilen)
    ok = pruefe("Unbekannt und leere Schicht fliegen raus, der gute Aufbau bleibt",
                len(raus) == 1, f"{len(raus)} von 3, Gruende: {zahl.get('beanstandet')}")
    folgen = [z["mat"] for z in raus]
    ok &= pruefe("keine zusammengeflickte Folge Putz/Ziegel ohne Mittelschicht",
                 not any("(Putz, 0.015; Ziegel, 0.250)" == f for f in folgen), str(folgen))
    ok &= pruefe("beide als Material unbrauchbar gezaehlt",
                 zahl["material_unbrauchbar"] == 2, str(zahl["material_unbrauchbar"]))
    return ok


def probe_krumme_zahlen():
    """Text in Dicke, Laenge oder Geschosshoehe bricht den Lauf nicht ab."""
    struktur_krumm = [{"type": "Regelgeschoss", "count": 1, "height": "keine-zahl"}]
    zeilen = [
        ("Außenwand", "Regelgeschoss 1",
         wand(10.0, ("Putz", 15), ("Ziegel", "dick"), ("Putz", 15)), STRUKTUR, 1),
        ("Außenwand", "Regelgeschoss 1",
         wand("lang", ("Putz", 15), ("Ziegel", 250), ("Putz", 15)), STRUKTUR, 1),
        ("Außenwand", "Regelgeschoss 1",
         wand(10.0, ("Putz", 15), ("Ziegel", 250), ("Putz", 15)), struktur_krumm, 1),
        ("Bodenaufbau", "Kellergeschoss 1",
         {"type": "slab", "area": "viel", "layers": [
             {"layer_index": 1, "material": "Beton", "thickness": 200}]}, STRUKTUR, 1),
        ("Außenwand", "Regelgeschoss 1",
         wand(10.0, ("Putz", 15), ("Ziegel", 250), ("Putz", 15)), STRUKTUR, 1),
    ]
    try:
        raus, zahl, _ = nr.sammeln(zeilen)
        ok = pruefe("krumme Zahlen werfen nicht", True)
    except Exception as e:
        return pruefe("krumme Zahlen werfen nicht", False, f"{type(e).__name__}: {e}")
    ok &= pruefe("nur die heile Zeile kommt durch", len(raus) == 1,
                 f"{len(raus)} von 5, Gruende: {zahl.get('beanstandet')}")
    ok &= pruefe("die heile Zeile ist vollstaendig",
                 raus and raus[0]["mat"] == "(Putz, 0.015; Ziegel, 0.250; Putz, 0.015)",
                 raus[0]["mat"] if raus else "-")
    return ok


def probe_abgelehnte_datei_wird_zurueckgenommen():
    """Was der Dienst ablehnt, bleibt nicht liegen.

    Sonst liest material_markov die kaputte Datei beim naechsten Neustart des
    Containers, wirft schon beim Import, und die Plausibilitaetspruefung laeuft
    in eine Neustartschleife -- Stunden nach dem Nachtlauf, der sie verursacht hat.
    """
    nutzerdatei_schuetzen()
    guter_stand = [{"bauperiode": "bis 1918", "ort": "RG", "art": "AW",
                    "mat": "(Putz, 0.020; Ziegel, 0.250; Putz, 0.020)",
                    "nettoflaeche": 30.0, "anteil": "", "pct_po": "", "stk": "", "staerke": ""}]
    nr.schreiben(guter_stand)
    with open(nr.ZIEL, "rb") as f:
        vorher = f.read()

    echt = nr.dienst_neu_laden
    nr.dienst_neu_laden = lambda: {"error": "1 Zeile(n) mit nicht endlichem Gewicht"}
    try:
        nr.veroeffentlichen([dict(guter_stand[0], nettoflaeche=float("inf"))])
        ok = pruefe("Ablehnung wird gemeldet", False, "veroeffentlichen lief durch")
    except RuntimeError:
        ok = pruefe("Ablehnung wird gemeldet", True)
    finally:
        nr.dienst_neu_laden = echt

    with open(nr.ZIEL, "rb") as f:
        nachher = f.read()
    ok &= pruefe("alter Stand liegt wieder da", nachher == vorher,
                 f"{len(nachher)} gegen {len(vorher)} Bytes")
    ok &= pruefe("und er laedt auch wirklich", "seq" in markov_frisch().df.columns)

    # Zweiter Fall: es gab vorher gar keine Datei, dann darf auch keine bleiben.
    nutzerdatei_leeren()
    nr.dienst_neu_laden = lambda: {"error": "abgelehnt"}
    try:
        nr.veroeffentlichen([dict(guter_stand[0], nettoflaeche=float("inf"))])
    except RuntimeError:
        pass
    finally:
        nr.dienst_neu_laden = echt
    ok &= pruefe("ohne vorherigen Stand bleibt keine Datei zurueck",
                 not os.path.exists(nr.ZIEL))

    reste = [f for f in os.listdir(os.path.dirname(nr.ZIEL)) if ".neu" in f or ".zurueck" in f]
    ok &= pruefe("keine Zwischendateien im geteilten Volume", not reste, str(reste))
    return ok


def probe_antwort_ohne_wortlaut():
    """Jede Stoerung bei der Antwort gilt als Ablehnung, nie als Erfolg.

    Vorher fing dienst_neu_laden nur URLError. Eine Zeitueberschreitung beim
    Lesen, kaputtes JSON oder eine abgerissene Antwort flogen an der Ruecknahme
    vorbei und liessen die ungeprueft veroeffentlichte Datei liegen -- genau die
    Datei, die den Dienst beim naechsten Neustart in die Schleife schickt.
    """
    nutzerdatei_schuetzen()
    gut = [{"bauperiode": "bis 1918", "ort": "RG", "art": "AW",
            "mat": "(Putz, 0.020; Ziegel, 0.250; Putz, 0.020)",
            "nettoflaeche": 30.0, "anteil": "", "pct_po": "", "stk": "", "staerke": ""}]
    kaputt = [dict(gut[0], nettoflaeche=float("inf"))]
    echt = nr.dienst_neu_laden
    ok = True

    def wirft():
        raise TimeoutError("the read operation timed out")

    for name, ersatz in (("Ausnahme beim Lesen", wirft),
                         ("JSON null", lambda: None),
                         ("JSON Liste", lambda: [])):
        nr.schreiben(gut)
        with open(nr.ZIEL, "rb") as f:
            vorher = f.read()
        nr.dienst_neu_laden = ersatz
        try:
            nr.veroeffentlichen(kaputt)
            gemeldet = False
        except RuntimeError:
            gemeldet = True
        except Exception as e:
            gemeldet = False
            print(f"   ({name}: {type(e).__name__} statt RuntimeError)")
        finally:
            nr.dienst_neu_laden = echt
        ok &= pruefe(f"{name} wird als Ablehnung gemeldet", gemeldet)
        with open(nr.ZIEL, "rb") as f:
            ok &= pruefe(f"{name}: alter Stand liegt wieder da", f.read() == vorher)
    return ok


def probe_zahl_grenzen():
    """Auch ein JSON-Integer jenseits des float-Bereichs darf nichts abbrechen."""
    ok = pruefe("10**400 ergibt None statt OverflowError", nr.zahl(10 ** 400) is None)
    ok &= pruefe("'1e400' ergibt None", nr.zahl("1e400") is None)
    ok &= pruefe("'nan' ergibt None", nr.zahl("nan") is None)
    ok &= pruefe("leer und None ergeben None",
                 nr.zahl("") is None and nr.zahl(None) is None)
    ok &= pruefe("eine normale Zahl kommt durch", nr.zahl("0.25") == 0.25)
    zeilen = [("Außenwand", "Regelgeschoss 1",
               wand(10.0, ("Putz", 15), ("Ziegel", 10 ** 400), ("Putz", 15)), STRUKTUR, 1),
              ("Außenwand", "Regelgeschoss 1",
               wand(10.0, ("Putz", 15), ("Ziegel", 250), ("Putz", 15)), STRUKTUR, 1)]
    try:
        raus, zahl, _ = nr.sammeln(zeilen)
        ok &= pruefe("riesige Dicke bricht den Lauf nicht ab", True)
        ok &= pruefe("nur die heile Zeile kommt durch", len(raus) == 1,
                     f"{len(raus)} von 2, Gruende: {zahl.get('beanstandet')}")
    except Exception as e:
        ok &= pruefe("riesige Dicke bricht den Lauf nicht ab", False,
                     f"{type(e).__name__}: {e}")
    return ok


GUTE_ZEILE = {"bauperiode": "bis 1918", "ort": "RG", "art": "AW",
              "mat": "(Putz, 0.020; Ziegel, 0.250; Putz, 0.020)",
              "nettoflaeche": 30.0, "anteil": "", "pct_po": "", "stk": "", "staerke": ""}


def reste():
    """Was ausser der Zieldatei und der Sperre im Ordner liegt."""
    ordner = os.path.dirname(nr.ZIEL)
    erlaubt = {os.path.basename(nr.ZIEL), os.path.basename(nr.SPERRE)}
    return sorted(f for f in os.listdir(ordner) if f not in erlaubt)


def probe_sperre():
    """Zwei Laeufe veroeffentlichen nicht gleichzeitig.

    Ohne Sperre konnte der eine Lauf die Veroeffentlichung des anderen wieder
    ueberschreiben: A legt den alten Stand beiseite, B veroeffentlicht und der
    Dienst nimmt B an, dann nimmt A zurueck -- auf der Platte steht wieder der
    Stand von vorgestern, im Dienst laeuft B.
    """
    nutzerdatei_schuetzen()
    # Eigene Sperrdatei, damit die Suite nebenher die echte halten kann.
    eigene = os.path.join(tempfile.mkdtemp(), "probe.lock")

    # Gefragt ist die Trennung zweier LAEUFE, also wird ein zweiter Prozess
    # gestartet. Im eigenen Prozess ist die Sperre absichtlich schachtelbar:
    # sonst sperrt sich ein Aufrufer, der schon unter ihr steht, beim naechsten
    # veroeffentlichen() selbst aus.
    code = ("import sys; sys.path.insert(0, %r); import nightly_retrain as nr\n"
            "try:\n"
            "    with nr.alleine(%r):\n"
            "        print('DRAN')\n"
            "except RuntimeError:\n"
            "    print('ABGEWIESEN')\n") % (HIER, eigene)

    def zweiter_prozess():
        fertig = subprocess.run([sys.executable, "-I", "-c", code],
                                capture_output=True, text=True, timeout=60)
        return (fertig.stdout or "").strip().splitlines()[-1:] or [fertig.stderr[-200:]]

    with nr.alleine(eigene):
        ok = pruefe("zweiter Prozess kommt nicht gleichzeitig dran",
                    zweiter_prozess() == ["ABGEWIESEN"], str(zweiter_prozess()))
        with nr.alleine(eigene):
            ok &= pruefe("im eigenen Prozess ist sie schachtelbar", True)
    ok &= pruefe("nach dem Verlassen ist sie wieder frei",
                 zweiter_prozess() == ["DRAN"], str(zweiter_prozess()))
    return ok


def probe_ruecknahme_ohne_schreiben():
    """Die Ruecknahme benennt um, statt Bytes aus dem Speicher zurueckzuschreiben."""
    nutzerdatei_schuetzen()
    nr.schreiben([GUTE_ZEILE])
    with open(nr.ZIEL, "rb") as f:
        vorher = f.read()

    echt = nr.dienst_neu_laden
    nr.dienst_neu_laden = lambda: {"error": "abgelehnt"}
    try:
        nr.veroeffentlichen([dict(GUTE_ZEILE, nettoflaeche=float("inf"))])
        ok = pruefe("Ablehnung wird gemeldet", False, "lief durch")
    except RuntimeError:
        ok = pruefe("Ablehnung wird gemeldet", True)
    finally:
        nr.dienst_neu_laden = echt

    with open(nr.ZIEL, "rb") as f:
        ok &= pruefe("alter Stand liegt wieder da", f.read() == vorher)
    ok &= pruefe("keine Beiseite-Datei und keine Zwischendatei zurueck", not reste(),
                 str(reste()))

    # Und der Erfolgsfall raeumt genauso auf.
    nr.dienst_neu_laden = lambda: {"status": "ok"}
    try:
        nr.veroeffentlichen([GUTE_ZEILE])
    finally:
        nr.dienst_neu_laden = echt
    ok &= pruefe("nach erfolgreicher Veroeffentlichung auch nichts zurueck",
                 not reste(), str(reste()))

    # mkstemp legt mit 0600 an und os.replace nimmt den Modus mit. Der Dienst
    # liest die Datei aus einem anderen Container, nicht zwingend als root.
    if os.name == "posix":
        modus = os.stat(nr.ZIEL).st_mode & 0o777
        ok &= pruefe("die Datei ist auch fuer andere lesbar", modus & 0o044 == 0o044,
                     oct(modus))
    else:
        print("      (Dateirechte: entfaellt unter Windows, im Container geprueft)")
    return ok


def probe_aufraeumen_nach_absturz():
    """Ein mitten im Veroeffentlichen gestorbener Lauf wird beim Start bemerkt.

    Er hinterlaesst die Beiseite-Datei und am Ziel einen Stand, den der Dienst
    nie angenommen hat. Bleibt der liegen, liest material_markov ihn beim
    naechsten Neustart und die Plausibilitaetspruefung laeuft in eine Schleife.
    """
    nutzerdatei_schuetzen()
    nr.schreiben([GUTE_ZEILE])
    with open(nr.ZIEL, "rb") as f:
        guter_stand = f.read()

    # genau der Zustand nach einem kill zwischen Beiseitelegen und Pruefen
    os.replace(nr.ZIEL, nr.VORHER)
    with open(nr.ZIEL, "w", encoding="utf-8") as f:
        f.write("bauperiode,ort,art,mat,nettoflaeche,anteil,pct_po,stk,staerke\n"
                "bis 1918,RG,AW,\"(Putz, 0.02)\",inf,,,,\n")

    ok = pruefe("Absturz wird erkannt", nr.aufraeumen_nach_absturz())
    with open(nr.ZIEL, "rb") as f:
        ok &= pruefe("geprueffter Stand ist zurueck", f.read() == guter_stand)
    ok &= pruefe("Beiseite-Datei ist weg", not os.path.exists(nr.VORHER))
    ok &= pruefe("und das Modell laedt wieder", "seq" in markov_frisch().df.columns)
    ok &= pruefe("ohne Beiseite-Datei gibt es nichts aufzuraeumen",
                 nr.aufraeumen_nach_absturz() is False)
    return ok


def alles():
    """Alle Gruppen der Reihe nach. Das Ergebnis jeder Gruppe wird mitgeschrieben,
    damit die Zahl am Ende und die gedruckten Zeilen nicht auseinanderlaufen koennen.
    """
    DURCHGEFALLEN.clear()     # sonst meldet ein zweiter Lauf die Fehler des ersten
    sauber_anfangen()
    alle = []
    LAUFENDE_GRUPPE[0] = "probe_zuordnung"
    alle.append(_ergebnis(probe_zuordnung(), "probe_zuordnung"))
    LAUFENDE_GRUPPE[0] = "probe_aussortiert"
    alle.append(_ergebnis(probe_aussortiert(), "probe_aussortiert"))
    LAUFENDE_GRUPPE[0] = "probe_materialnamen"
    alle.append(_ergebnis(probe_materialnamen(), "probe_materialnamen"))
    LAUFENDE_GRUPPE[0] = "probe_unbekanntes_material"
    alle.append(_ergebnis(probe_unbekanntes_material(), "probe_unbekanntes_material"))
    LAUFENDE_GRUPPE[0] = "probe_krumme_zahlen"
    alle.append(_ergebnis(probe_krumme_zahlen(), "probe_krumme_zahlen"))
    LAUFENDE_GRUPPE[0] = "probe_ohne_nutzerdaten_unveraendert"
    alle.append(_ergebnis(probe_ohne_nutzerdaten_unveraendert()[0], "probe_ohne_nutzerdaten_unveraendert"))
    LAUFENDE_GRUPPE[0] = "probe_nutzerdaten_veraendern_die_verteilung"
    alle.append(_ergebnis(probe_nutzerdaten_veraendern_die_verteilung(), "probe_nutzerdaten_veraendern_die_verteilung"))
    LAUFENDE_GRUPPE[0] = "probe_flaeche_gewichtet_wirklich"
    alle.append(_ergebnis(probe_flaeche_gewichtet_wirklich(), "probe_flaeche_gewichtet_wirklich"))
    LAUFENDE_GRUPPE[0] = "probe_reload_laesst_modell_heil"
    alle.append(_ergebnis(probe_reload_laesst_modell_heil(), "probe_reload_laesst_modell_heil"))
    LAUFENDE_GRUPPE[0] = "probe_abgelehnte_datei_wird_zurueckgenommen"
    alle.append(_ergebnis(probe_abgelehnte_datei_wird_zurueckgenommen(), "probe_abgelehnte_datei_wird_zurueckgenommen"))
    LAUFENDE_GRUPPE[0] = "probe_antwort_ohne_wortlaut"
    alle.append(_ergebnis(probe_antwort_ohne_wortlaut(), "probe_antwort_ohne_wortlaut"))
    LAUFENDE_GRUPPE[0] = "probe_zahl_grenzen"
    alle.append(_ergebnis(probe_zahl_grenzen(), "probe_zahl_grenzen"))
    LAUFENDE_GRUPPE[0] = "probe_sperre"
    alle.append(_ergebnis(probe_sperre(), "probe_sperre"))
    LAUFENDE_GRUPPE[0] = "probe_ruecknahme_ohne_schreiben"
    alle.append(_ergebnis(probe_ruecknahme_ohne_schreiben(), "probe_ruecknahme_ohne_schreiben"))
    LAUFENDE_GRUPPE[0] = "probe_aufraeumen_nach_absturz"
    alle.append(_ergebnis(probe_aufraeumen_nach_absturz(), "probe_aufraeumen_nach_absturz"))
    LAUFENDE_GRUPPE[0] = "probe_kein_fenster_ohne_datei"
    alle.append(_ergebnis(probe_kein_fenster_ohne_datei(), "probe_kein_fenster_ohne_datei"))
    LAUFENDE_GRUPPE[0] = "probe_erstlauf_stirbt"
    alle.append(_ergebnis(probe_erstlauf_stirbt(), "probe_erstlauf_stirbt"))
    LAUFENDE_GRUPPE[0] = "probe_verwaiste_zwischendateien"
    alle.append(_ergebnis(probe_verwaiste_zwischendateien(), "probe_verwaiste_zwischendateien"))
    LAUFENDE_GRUPPE[0] = "probe_tod_zwischen_marke_und_einsetzen"
    alle.append(_ergebnis(probe_tod_zwischen_marke_und_einsetzen(), "probe_tod_zwischen_marke_und_einsetzen"))
    LAUFENDE_GRUPPE[0] = "probe_sync_wirft_nicht"
    alle.append(_ergebnis(probe_sync_wirft_nicht(), "probe_sync_wirft_nicht"))
    LAUFENDE_GRUPPE[0] = "probe_schutz_ist_danach_wieder_scharf"
    alle.append(_ergebnis(probe_schutz_ist_danach_wieder_scharf(), "probe_schutz_ist_danach_wieder_scharf"))
    LAUFENDE_GRUPPE[0] = "probe_schutz_bleibt_scharf_wenn_modell_wirft"
    alle.append(_ergebnis(probe_schutz_bleibt_scharf_wenn_modell_wirft(), "probe_schutz_bleibt_scharf_wenn_modell_wirft"))
    LAUFENDE_GRUPPE[0] = "probe_zeitplan_ueberspringt_keinen_tag"
    alle.append(_ergebnis(probe_zeitplan_ueberspringt_keinen_tag(), "probe_zeitplan_ueberspringt_keinen_tag"))
    LAUFENDE_GRUPPE[0] = "probe_warten_sieht_immer_wieder_auf_die_uhr"
    alle.append(_ergebnis(probe_warten_sieht_immer_wieder_auf_die_uhr(), "probe_warten_sieht_immer_wieder_auf_die_uhr"))
    LAUFENDE_GRUPPE[0] = "probe_kein_nachholen_verpasster_termine"
    alle.append(_ergebnis(probe_kein_nachholen_verpasster_termine(), "probe_kein_nachholen_verpasster_termine"))
    LAUFENDE_GRUPPE[0] = "probe_frist_auf_monotoner_uhr"
    alle.append(_ergebnis(probe_frist_auf_monotoner_uhr(), "probe_frist_auf_monotoner_uhr"))
    LAUFENDE_GRUPPE[0] = "probe_versoehnen_prueft_die_antwort"
    alle.append(_ergebnis(probe_versoehnen_prueft_die_antwort(), "probe_versoehnen_prueft_die_antwort"))
    LAUFENDE_GRUPPE[0] = "probe_sicherung_erst_nach_der_erholung"
    alle.append(_ergebnis(probe_sicherung_erst_nach_der_erholung(), "probe_sicherung_erst_nach_der_erholung"))
    LAUFENDE_GRUPPE[0] = "probe_interrupt_im_tausch_laesst_die_marke"
    alle.append(_ergebnis(probe_interrupt_im_tausch_laesst_die_marke(), "probe_interrupt_im_tausch_laesst_die_marke"))
    LAUFENDE_GRUPPE[0] = "probe_kaputtes_stderr_verhindert_das_nachfassen_nicht"
    alle.append(_ergebnis(probe_kaputtes_stderr_verhindert_das_nachfassen_nicht(), "probe_kaputtes_stderr_verhindert_das_nachfassen_nicht"))
    LAUFENDE_GRUPPE[0] = "probe_zuruecklegen_raeumt_die_testmarke"
    alle.append(_ergebnis(probe_zuruecklegen_raeumt_die_testmarke(), "probe_zuruecklegen_raeumt_die_testmarke"))
    LAUFENDE_GRUPPE[0] = "probe_marke_bleibt_liegen_wird_gemeldet"
    alle.append(_ergebnis(probe_marke_bleibt_liegen_wird_gemeldet(), "probe_marke_bleibt_liegen_wird_gemeldet"))
    LAUFENDE_GRUPPE[0] = "probe_strenger_sync_verhindert_den_tausch"
    alle.append(_ergebnis(probe_strenger_sync_verhindert_den_tausch(), "probe_strenger_sync_verhindert_den_tausch"))
    LAUFENDE_GRUPPE[0] = "probe_chmod_fehler_laesst_keinen_deskriptor_offen"
    alle.append(_ergebnis(probe_chmod_fehler_laesst_keinen_deskriptor_offen(), "probe_chmod_fehler_laesst_keinen_deskriptor_offen"))
    return alle


def probe_kein_fenster_ohne_datei():
    """Waehrend des Veroeffentlichens fehlt die Zieldatei zu keinem Zeitpunkt.

    Der Dienst liest ohne Sperre mit. Wuerde der alte Stand weggebeneannt und
    erst danach der neue eingesetzt, faende ein Import dazwischen keine Datei und
    baute ein Modell ohne Nutzerdaten -- oder scheiterte, wenn er zwischen
    Existenzpruefung und Oeffnen hineingeraet. Darum ein Hardlink: der haelt den
    alten Stand fest, ohne die Zieldatei wegzunehmen.
    """
    nutzerdatei_schuetzen()
    nr.schreiben([GUTE_ZEILE])
    alte_inode = os.stat(nr.ZIEL).st_ino
    gesehen = {}

    echt = nr.dienst_neu_laden
    echt_replace = nr.os.replace

    def replace_spaeht(quelle, ziel):
        # DAS ist das eigentliche Fenster: die Marke steht schon, getauscht ist
        # noch nicht. Wer hier nachsieht, merkt es, wenn der alte Stand
        # weggebannt statt verlinkt wurde -- dann fehlt die Zieldatei genau
        # jetzt. Die Pruefung erst beim Neuladen kommt zu spaet, da sind beide
        # Dateioperationen durch und es sieht wieder heil aus.
        if os.path.abspath(ziel) == os.path.abspath(nr.ZIEL):
            gesehen.setdefault("ziel_da_im_fenster", os.path.exists(nr.ZIEL))
        return echt_replace(quelle, ziel)

    def beim_pruefen():
        # Genau hier ist der Tausch vollzogen und der Dienst wird gefragt.
        gesehen["ziel_da"] = os.path.exists(nr.ZIEL)
        gesehen["marke_da"] = os.path.exists(nr.VORHER)
        gesehen["marke_ist_alter_stand"] = (
            os.path.exists(nr.VORHER) and os.stat(nr.VORHER).st_ino == alte_inode)
        gesehen["ziel_ist_neu"] = os.stat(nr.ZIEL).st_ino != alte_inode
        return {"status": "ok"}

    nr.dienst_neu_laden = beim_pruefen
    nr.os.replace = replace_spaeht
    try:
        nr.veroeffentlichen([dict(GUTE_ZEILE, nettoflaeche=99.0)])
    finally:
        nr.dienst_neu_laden = echt
        nr.os.replace = echt_replace

    ok = pruefe("die Zieldatei fehlt zu keinem Zeitpunkt, auch nicht kurz vor dem Tausch",
                gesehen.get("ziel_da_im_fenster"), str(gesehen))
    ok &= pruefe("Zieldatei ist auch mitten im Veroeffentlichen da",
                 gesehen.get("ziel_da"), str(gesehen))
    ok &= pruefe("die Marke haelt denselben alten Inhalt fest",
                 gesehen.get("marke_ist_alter_stand"))
    ok &= pruefe("und am Ziel steht da schon der neue Stand",
                 gesehen.get("ziel_ist_neu"))
    ok &= pruefe("nach dem Erfolg ist die Marke weg", not os.path.exists(nr.VORHER))
    return ok


def probe_erstlauf_stirbt():
    """Auch ohne vorherigen Stand hinterlaesst ein Absturz eine Marke.

    Vorher gab es in diesem Fall nichts zum Beiseitelegen, also auch nichts,
    woran die Erholung einen abgebrochenen Lauf erkannt haette: die ungeprueft
    eingesetzte Datei waere liegen geblieben. Jetzt bleibt eine leere Marke, und
    leer kann sie sonst nie sein -- schreiben() setzt immer eine Kopfzeile.
    """
    nutzerdatei_leeren()
    if os.path.exists(nr.VORHER):
        os.remove(nr.VORHER)

    echt = nr.dienst_neu_laden
    nr.dienst_neu_laden = lambda: {"error": "abgelehnt"}
    try:
        nr.veroeffentlichen([dict(GUTE_ZEILE, nettoflaeche=float("inf"))])
        ok = pruefe("Ablehnung beim Erstlauf wird gemeldet", False, "lief durch")
    except RuntimeError:
        ok = pruefe("Ablehnung beim Erstlauf wird gemeldet", True)
    finally:
        nr.dienst_neu_laden = echt
    ok &= pruefe("ohne vorherigen Stand bleibt nichts zurueck",
                 not os.path.exists(nr.ZIEL) and not reste(), str(reste()))

    # Und jetzt der Absturz: Marke und ungeprueft eingesetzte Datei bleiben da.
    nr.dienst_neu_laden = lambda: {"status": "ok"}
    try:
        nr.veroeffentlichen([GUTE_ZEILE])
    finally:
        nr.dienst_neu_laden = echt
    os.remove(nr.ZIEL)
    with open(nr.VORHER, "wb"):
        pass                                   # leere Marke wie nach einem kill
    with open(nr.ZIEL, "w", encoding="utf-8") as f:
        f.write("kaputt\n")
    ok &= pruefe("Erholung erkennt den abgebrochenen Erstlauf",
                 nr.aufraeumen_nach_absturz())
    ok &= pruefe("die ungeprueft eingesetzte Datei ist ersatzlos weg",
                 not os.path.exists(nr.ZIEL))
    ok &= pruefe("und die Marke auch", not os.path.exists(nr.VORHER))
    return ok


def probe_verwaiste_zwischendateien():
    """Was ein abgebrochener Lauf an Zwischendateien laesst, raeumt die Erholung weg."""
    nutzerdatei_schuetzen()
    ordner = os.path.dirname(nr.ZIEL)
    for name in (".neu-verwaist1", ".neu-verwaist2"):
        with open(os.path.join(ordner, name), "w", encoding="utf-8") as f:
            f.write("rest")
    nr.aufraeumen_nach_absturz()
    ok = pruefe("verwaiste Zwischendateien sind weg", not reste(), str(reste()))
    return ok


def probe_tod_zwischen_marke_und_einsetzen():
    """Stirbt der Lauf zwischen Marke setzen und Einsetzen, zeigen beide Namen
    auf dieselbe Datei. Dann ist am Ziel noch der geprueffte Stand und es gibt
    nichts zurueckzunehmen -- nur die Marke muss weg. Ein os.replace waere unter
    POSIX ein No-op und liesse sie liegen; der naechste Lauf scheiterte dann an
    os.link mit FileExistsError und die Nacht waere verloren.
    """
    nutzerdatei_schuetzen()
    nr.schreiben([GUTE_ZEILE])
    with open(nr.ZIEL, "rb") as f:
        guter_stand = f.read()
    if os.path.exists(nr.VORHER):
        os.remove(nr.VORHER)
    os.link(nr.ZIEL, nr.VORHER)              # genau der Zustand nach dem kill

    ok = pruefe("der Zustand wird als abgebrochener Lauf erkannt",
                nr.aufraeumen_nach_absturz())
    ok &= pruefe("die Marke ist weg", not os.path.exists(nr.VORHER))
    with open(nr.ZIEL, "rb") as f:
        ok &= pruefe("der geprueffte Stand steht unveraendert am Ziel",
                     f.read() == guter_stand)

    # und der naechste Lauf kommt wieder durch
    echt = nr.dienst_neu_laden
    nr.dienst_neu_laden = lambda: {"status": "ok"}
    try:
        nr.veroeffentlichen([dict(GUTE_ZEILE, nettoflaeche=77.0)])
        ok &= pruefe("der naechste Lauf veroeffentlicht wieder", True)
    except Exception as e:
        ok &= pruefe("der naechste Lauf veroeffentlicht wieder", False,
                     f"{type(e).__name__}: {e}")
    finally:
        nr.dienst_neu_laden = echt
    ok &= pruefe("und hinterlaesst nichts", not reste(), str(reste()))
    return ok


def probe_schutz_ist_danach_wieder_scharf():
    """Nach dem Zuruecklegen ist der Schutz wieder scharf, nicht verbraucht.

    Vorher blieben _SICHERUNG und die Erledigt-Marke stehen: ein zweiter
    Durchlauf im selben Prozess sicherte nichts mehr und legte am Ende auch
    nichts zurueck. Ausserdem stand die Marke frueher VOR der Arbeit, ein
    gescheitertes Zuruecklegen schaltete also das atexit-Netz gleich mit ab.

    Geprueft wird am Modulzustand. Die echte Datei wird dabei sehr wohl
    angefasst, nur bleibt das folgenlos: zurueckgelegt wird eine Kopie ihres
    aktuellen Inhalts. Der Suite-Schutz wird um die Gruppe herum gemerkt und
    wieder eingesetzt, damit diese Gruppe ihn nicht verbraucht.
    """
    global _SICHERUNG, _ZURUECKGELEGT
    nutzerdatei_schuetzen()
    nr.schreiben([GUTE_ZEILE])

    gemerkt = (_SICHERUNG, _ZURUECKGELEGT)
    kopie = os.path.join(tempfile.mkdtemp(), "nutzer_aufbauten.csv")
    shutil.copy(nr.ZIEL, kopie)               # derselbe Inhalt, das Zuruecklegen bleibt folgenlos
    try:
        _SICHERUNG, _ZURUECKGELEGT = kopie, False
        nutzerdatei_zuruecklegen()
        ok = pruefe("nach dem Zuruecklegen ist die Sicherung freigegeben",
                    _SICHERUNG is None, repr(_SICHERUNG))
        ok &= pruefe("und die Erledigt-Marke wieder offen",
                     _ZURUECKGELEGT is False, repr(_ZURUECKGELEGT))
        _SICHERUNG, _ZURUECKGELEGT = kopie, False
        nutzerdatei_zuruecklegen()
        ok &= pruefe("ein zweiter Durchlauf legt wieder zurueck", _SICHERUNG is None)
    finally:
        _SICHERUNG, _ZURUECKGELEGT = gemerkt
    ok &= pruefe("die Datei steht unveraendert da", os.path.exists(nr.ZIEL))
    return ok


def probe_zeitplan_ueberspringt_keinen_tag():
    """Der faellige Lauf faellt nicht aus, nur weil der Start laenger gedauert hat.

    Startet der Container um 02:59:30 mit einer Marke und das Nachfassen beim
    Dienst dauert eine Minute, war es danach 03:00:24. Wurde der naechste Termin
    erst dann berechnet, lag 03:00 in der Vergangenheit und der Lauf des Tages
    fiel ersatzlos aus -- bemerkt haette das niemand.
    """
    import datetime as dt
    start = dt.datetime(2026, 12, 20, 2, 59, 30)
    ok = pruefe("knapp vor dem Termin: heute, nicht morgen",
                nr.naechster_lauf(start, 3, 0) == dt.datetime(2026, 12, 20, 3, 0),
                str(nr.naechster_lauf(start, 3, 0)))
    ok &= pruefe("genau auf dem Termin: jetzt",
                 nr.naechster_lauf(dt.datetime(2026, 12, 20, 3, 0), 3, 0)
                 == dt.datetime(2026, 12, 20, 3, 0))
    ok &= pruefe("eine Sekunde danach: morgen",
                 nr.naechster_lauf(dt.datetime(2026, 12, 20, 3, 0, 1), 3, 0)
                 == dt.datetime(2026, 12, 21, 3, 0),
                 str(nr.naechster_lauf(dt.datetime(2026, 12, 20, 3, 0, 1), 3, 0)))
    ok &= pruefe("mitten am Tag: morgen",
                 nr.naechster_lauf(dt.datetime(2026, 12, 20, 10, 0), 3, 0)
                 == dt.datetime(2026, 12, 21, 3, 0))
    return ok


def probe_sync_wirft_nicht():
    """Der Verzeichnis-Sync meldet nur, er wirft nie -- auch nicht beim Melden.

    Er ist eine Haltbarkeitszusage und kein Teil des Tauschs. Flog er nach einem
    geglueckten os.replace, raeumte der Fehlerzweig die Marke weg und liess die
    ungeprueft eingesetzte Datei stehen, genau verkehrt herum. Ein abgehaengter
    stderr-Leser reichte dafuer: print mit flush wirft dann BrokenPipeError.
    """
    weg = os.path.join(tempfile.mkdtemp(), "gibts-nicht", "datei.csv")
    try:
        nr._verzeichnis_sync(weg)
        ok = pruefe("Sync auf ein fehlendes Verzeichnis wirft nicht", True)
    except Exception as e:
        ok = pruefe("Sync auf ein fehlendes Verzeichnis wirft nicht", False,
                    f"{type(e).__name__}: {e}")

    class KaputterStrom:
        def write(self, *a):
            raise BrokenPipeError("stderr ist weg")

        def flush(self):
            raise BrokenPipeError("stderr ist weg")

    echt = sys.stderr
    sys.stderr = KaputterStrom()
    try:
        nr._verzeichnis_sync(weg)
        geschafft = True
    except Exception as e:
        geschafft = False
        fehler = f"{type(e).__name__}: {e}"
    finally:
        sys.stderr = echt
    ok &= pruefe("und auch nicht, wenn die Fehlermeldung selbst scheitert",
                 geschafft, "" if geschafft else fehler)
    return ok


def probe_schutz_bleibt_scharf_wenn_modell_wirft():
    """Wirft das Neuladen des Modells, bleibt der Schutz trotzdem scharf.

    Vorher stand das Freigeben hinter markov_frisch(): warf das, blieb der Schutz
    als 'erledigt, Sicherung noch belegt' stehen und jeder weitere Versuch kehrte
    sofort um -- auch die atexit-Netze. Testdaten waeren an der Stelle der echten
    Nutzerdatei liegen geblieben.
    """
    global _SICHERUNG, _ZURUECKGELEGT, markov_frisch
    nutzerdatei_schuetzen()
    nr.schreiben([GUTE_ZEILE])
    gemerkt = (_SICHERUNG, _ZURUECKGELEGT)
    echt = markov_frisch
    kopie = os.path.join(tempfile.mkdtemp(), "nutzer_aufbauten.csv")
    shutil.copy(nr.ZIEL, kopie)

    def wirft():
        raise RuntimeError("Modell laesst sich nicht laden")

    try:
        markov_frisch = wirft
        _SICHERUNG, _ZURUECKGELEGT = kopie, False
        try:
            nutzerdatei_zuruecklegen()
            geflogen = False
        except RuntimeError:
            geflogen = True
        ok = pruefe("der Fehler beim Neuladen wird nicht verschluckt", geflogen)
        ok &= pruefe("die Sicherung ist trotzdem freigegeben", _SICHERUNG is None,
                     repr(_SICHERUNG))
        ok &= pruefe("und die Erledigt-Marke wieder offen", _ZURUECKGELEGT is False)
    finally:
        markov_frisch = echt
        _SICHERUNG, _ZURUECKGELEGT = gemerkt
    ok &= pruefe("die Datei liegt unveraendert da", os.path.exists(nr.ZIEL))
    return ok


def probe_warten_sieht_immer_wieder_auf_die_uhr():
    """Gewartet wird in Haeppchen, jedes Mal neu auf die Uhr gesehen.

    Eine einzige lange Schlafdauer ist gegen Zeitumstellung blind: vom 03:00 des
    Vortags aus gerechnet wacht sie am 29.03. erst um 04:00 auf, der Lauf kaeme
    also eine Stunde zu spaet. Springt die Uhr zurueck, waere sie eine Stunde zu
    frueh fertig. Beides wird hier mit einer gestellten Uhr nachgespielt.
    """
    import datetime as dt
    ok = True

    def lauf(sprung_h, start, ziel, schritt=60.0):
        """Wartet mit gestellter Uhr; gibt (Endzeit, Haeppchen) zurueck."""
        echte_zeit, echter_schlaf = nr.dt.datetime, nr.time.sleep
        haeppchen = []

        class Uhr(dt.datetime):
            jetzt = start

            @classmethod
            def now(cls, tz=None):
                return cls.jetzt

        def schlaf(sek):
            haeppchen.append(sek)
            Uhr.jetzt = Uhr.jetzt + dt.timedelta(seconds=sek)
            if len(haeppchen) == 1 and sprung_h:
                Uhr.jetzt = Uhr.jetzt + dt.timedelta(hours=sprung_h)
            if len(haeppchen) > 500:
                raise AssertionError("warte_bis kommt nicht zum Ende")

        try:
            nr.dt.datetime, nr.time.sleep = Uhr, schlaf
            nr.warte_bis(ziel, schritt=schritt)
        finally:
            nr.dt.datetime, nr.time.sleep = echte_zeit, echter_schlaf
        return Uhr.jetzt, haeppchen

    # 29.03.2026: die Uhr springt waehrend des Wartens eine Stunde vor.
    ziel = dt.datetime(2026, 3, 29, 3, 0)
    ende, haeppchen = lauf(1, dt.datetime(2026, 3, 29, 1, 59), ziel)
    ok &= pruefe("Vorwaertssprung: wach ab dem Termin", ende >= ziel, str(ende))
    ok &= pruefe("Vorwaertssprung: und nicht eine Stunde zu spaet",
                 ende < ziel + dt.timedelta(minutes=2), str(ende))
    ok &= pruefe("in Haeppchen gewartet, nie am Stueck",
                 haeppchen and max(haeppchen) <= 60.0, f"groesstes {max(haeppchen):.0f}s")

    # 25.10.2026: die Uhr springt zurueck. Das Warten muss trotzdem enden.
    ziel2 = dt.datetime(2026, 10, 25, 3, 0)
    ende2, haeppchen2 = lauf(-1, dt.datetime(2026, 10, 25, 2, 59), ziel2)
    ok &= pruefe("Rueckwaertssprung: das Warten endet trotzdem", ende2 >= ziel2,
                 str(ende2))
    ok &= pruefe("Rueckwaertssprung: nicht eine Stunde zu frueh gelaufen",
                 ende2 >= ziel2, f"{len(haeppchen2)} Haeppchen")

    # Ohne Sprung: ganz normal bis zum Termin.
    ziel3 = dt.datetime(2026, 12, 20, 3, 0)
    ende3, haeppchen3 = lauf(0, dt.datetime(2026, 12, 20, 2, 55), ziel3)
    ok &= pruefe("ohne Sprung genau bis zum Termin", ende3 == ziel3, str(ende3))
    ok &= pruefe("und das in fuenf Minuten-Haeppchen", len(haeppchen3) == 5,
                 str(len(haeppchen3)))
    return ok


def probe_kein_nachholen_verpasster_termine():
    """Der Bezugspunkt nach einem Lauf: die Uhr, aber nie hinter den Termin zurueck.

    Zaehlte er vom eben abgearbeiteten Termin aus, lief ein ueber Tage verzoegerter
    Lauf danach fuer jeden verpassten Tag sofort noch einmal und baute dasselbe
    Modell mehrfach. Zaehlte er nur von der Uhr, machte eine waehrend des Laufs
    zurueckgestellte Uhr denselben Termin gleich noch einmal faellig.

    Geprueft wird naechster_bezug selbst. Die fruehere Fassung dieser Gruppe sah
    nur naechster_lauf an und waere auch gruen geblieben, wenn der Bezugspunkt im
    Zeitplan falsch gesetzt gewesen waere.
    """
    import datetime as dt
    termin = dt.datetime(2026, 12, 20, 3, 0)

    # Normalfall: der Lauf ist nach einer halben Stunde fertig.
    fertig = dt.datetime(2026, 12, 20, 3, 30)
    ok = pruefe("normal: die Uhr zaehlt", nr.naechster_bezug(fertig, termin) == fertig,
                str(nr.naechster_bezug(fertig, termin)))
    ok &= pruefe("und der naechste Termin ist morgen",
                 nr.naechster_lauf(nr.naechster_bezug(fertig, termin), 3, 0)
                 == dt.datetime(2026, 12, 21, 3, 0))

    # Drei Tage spaeter fertig: kein Nachholen von drei Terminen.
    spaet = dt.datetime(2026, 12, 23, 4, 0)
    ok &= pruefe("stark verzoegert: trotzdem nur ein naechster Termin",
                 nr.naechster_lauf(nr.naechster_bezug(spaet, termin), 3, 0)
                 == dt.datetime(2026, 12, 24, 3, 0),
                 str(nr.naechster_lauf(nr.naechster_bezug(spaet, termin), 3, 0)))

    # Uhr waehrend des Laufs zurueckgestellt: derselbe Termin darf nicht nochmal kommen.
    zurueck = dt.datetime(2026, 12, 20, 2, 10)        # liegt VOR dem Termin
    bezug = nr.naechster_bezug(zurueck, termin)
    ok &= pruefe("Uhr zurueckgestellt: Bezug faellt nicht hinter den Termin",
                 bezug > termin, f"{bezug} gegen {termin}")
    ok &= pruefe("und derselbe Termin wird nicht nochmal faellig",
                 nr.naechster_lauf(bezug, 3, 0) == dt.datetime(2026, 12, 21, 3, 0),
                 str(nr.naechster_lauf(bezug, 3, 0)))
    return ok


def probe_frist_auf_monotoner_uhr():
    """Die Wartefrist beim Versoehnen haengt an der monotonen Uhr, nicht an der Wanduhr.

    Eine Frist aus datetime.now() haelt bei einer Zeitumstellung zurueck die
    wiederholte Stunde lang durch: gemessen war eine knappe Minute, gewartet wurde
    ueber eine Stunde -- und die Veroeffentlichungssperre bleibt so lange gehalten.
    """
    import datetime as dt
    echt_mono, echt_schlaf, echt_laden = nr.time.monotonic, nr.time.sleep, nr.dienst_neu_laden
    uhr = {"mono": 1000.0}
    versuche = []
    # grosszuegig ueber dem erwarteten Bedarf (Frist/Wartezeit), aber endlich
    grenze = int(nr.NEULADEN_FRIST_S / max(nr.NEULADEN_WARTEN_S, 0.001)) + 50

    class Endlos(BaseException):
        """Absichtlich BaseException: kein except Exception soll das schlucken."""

    def mono():
        return uhr["mono"]

    def schlaf(sek):
        uhr["mono"] += sek                 # monotone Uhr laeuft weiter
        if len(versuche) > grenze:
            raise Endlos(f"{len(versuche)} Versuche ohne Abbruch")

    class Wanduhr(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            # Wanduhr springt eine Stunde zurueck und bleibt dort stehen.
            return dt.datetime(2026, 10, 25, 2, 0)

    def laden_scheitert(timeout=None):
        versuche.append(timeout)
        raise ConnectionRefusedError("Dienst hoert noch nicht")

    echt_wand = nr.dt.datetime
    try:
        nr.time.monotonic, nr.time.sleep = mono, schlaf
        nr.dienst_neu_laden, nr.dt.datetime = laden_scheitert, Wanduhr
        gehangen = False
        try:
            ergebnis = nr.versoehnen_mit_dienst()
        except Endlos:
            ergebnis, gehangen = None, True
    finally:
        nr.time.monotonic, nr.time.sleep = echt_mono, echt_schlaf
        nr.dienst_neu_laden, nr.dt.datetime = echt_laden, echt_wand

    gewartet = uhr["mono"] - 1000.0
    if gehangen:
        return pruefe("das Versoehnen bricht ab, statt an der stehenden Wanduhr zu haengen",
                      False, f"nach {len(versuche)} Versuchen abgewuergt, "
                             f"misst die Frist offenbar wieder an datetime.now()")
    ok = pruefe("das Versoehnen gibt auf statt ewig zu warten", ergebnis is None)
    ok &= pruefe("und zwar nach der gemeinten Frist, nicht nach einer Stunde",
                 gewartet <= nr.NEULADEN_FRIST_S + nr.NEULADEN_WARTEN_S,
                 f"{gewartet:.0f}s in {len(versuche)} Versuchen")
    # Untergrenze, sonst besteht auch eine Fassung, die beim ersten
    # Verbindungsfehler sofort aufgibt: die haelt jede Obergrenze muehelos ein,
    # wartet aber die Frist nie ab. Genau das soll der Dienst duerfen, wenn er
    # nur ein paar Sekunden spaeter hochkommt.
    ok &= pruefe("die Frist wird auch wirklich abgewartet, nicht beim ersten "
                 "Fehlschlag aufgegeben",
                 gewartet >= nr.NEULADEN_FRIST_S,
                 f"nur {gewartet:.0f}s von {nr.NEULADEN_FRIST_S}s gewartet")
    ok &= pruefe("und dabei mehr als einmal angeklopft",
                 len(versuche) >= 2, f"{len(versuche)} Versuch(e)")
    ok &= pruefe("jeder Versuch mit kurzem Zeitrahmen, nicht mit dem langen",
                 versuche and set(versuche) == {nr.NEULADEN_TIMEOUT_S},
                 str(set(versuche)))
    return ok


def probe_interrupt_im_tausch_laesst_die_marke():
    """Ein Interrupt, der den Tausch ueberlebt, darf die Marke nicht mitnehmen.

    os.replace kann im Kern schon wirksam sein, wenn das Signal eintrifft:
    Python prueft Signale zwischen den Bytecodes, also auch noch auf dem Weg aus
    dem Systemaufruf heraus. Der Fehlerzweig raeumte dann die Marke weg und
    liess die ungeprueft eingesetzte Datei ohne alten Stand stehen -- genau der
    Zustand, gegen den die Marke ueberhaupt gebaut ist.
    """
    nutzerdatei_schuetzen()
    nr.schreiben([GUTE_ZEILE])
    alter_inhalt = open(nr.ZIEL, encoding="utf-8").read()
    echt_replace = nr.os.replace

    def tauscht_dann_wirft(quelle, ziel):
        ergebnis = echt_replace(quelle, ziel)
        if os.path.abspath(ziel) == os.path.abspath(nr.ZIEL):
            raise KeyboardInterrupt("Signal genau nach dem wirksamen Rename")
        return ergebnis

    nr.os.replace = tauscht_dann_wirft
    try:
        nr.veroeffentlichen([dict(GUTE_ZEILE, nettoflaeche=77.0)])
        geflogen = False
    except KeyboardInterrupt:
        geflogen = True
    finally:
        nr.os.replace = echt_replace

    marke_da = os.path.exists(nr.VORHER)
    ok = pruefe("der Interrupt kommt durch und wird nicht geschluckt", geflogen)
    ok &= pruefe("die Marke liegt noch da, der alte Stand ist also rettbar", marke_da)
    # Und die Erholung muss ihn auch wirklich zurueckholen koennen.
    nr.aufraeumen_nach_absturz()
    jetzt = open(nr.ZIEL, encoding="utf-8").read() if os.path.exists(nr.ZIEL) else None
    ok &= pruefe("und die Erholung stellt den alten Stand wieder her",
                 jetzt == alter_inhalt,
                 "" if jetzt == alter_inhalt else
                 ("Ziel fehlt" if jetzt is None else "Ziel traegt den ungeprueften Stand"))
    return ok


def probe_kaputtes_stderr_verhindert_das_nachfassen_nicht():
    """Ein abgehaengter Leser auf stderr darf das Nachfassen nicht ausfallen lassen.

    Nach einer Ruecknahme wird einmal nachgefasst, fuer den Fall, dass der Dienst
    die Datei doch angenommen hatte und bloss die Antwort verloren ging. Die
    ungeschuetzte Meldung davor warf bei kaputtem stderr BrokenPipeError, und das
    Nachfassen entfiel -- Dienst und Platte blieben auseinander, die Marke war
    schon weg.
    """
    nutzerdatei_schuetzen()
    nr.schreiben([GUTE_ZEILE])
    echt_laden, echt_stderr = nr.dienst_neu_laden, nr.sys.stderr
    rufe = []

    def lehnt_ab(timeout=None):
        rufe.append(timeout)
        return {"status": "error", "detail": "abgelehnt"}

    class KaputtesStderr:
        def write(self, *a, **k):
            raise BrokenPipeError("Leser ist weg")

        def flush(self, *a, **k):
            raise BrokenPipeError("Leser ist weg")

    nr.dienst_neu_laden = lehnt_ab
    nr.sys.stderr = KaputtesStderr()
    try:
        try:
            nr.veroeffentlichen([dict(GUTE_ZEILE, nettoflaeche=55.0)])
        except Exception:
            pass
    finally:
        nr.dienst_neu_laden, nr.sys.stderr = echt_laden, echt_stderr

    return pruefe("auch bei kaputtem stderr wird nach der Ruecknahme nachgefasst",
                  len(rufe) >= 2, f"{len(rufe)} Reload-Aufruf(e)")


def probe_zuruecklegen_raeumt_die_testmarke():
    """Eine Testmarke darf den Testlauf nicht ueberleben.

    Brach eine Gruppe ab, waehrend eine Marke lag, legte die Suite die
    Produktionsdatei zwar richtig zurueck, liess die Marke aber stehen. Der
    naechste echte Nachtlauf hielt sie fuer einen abgestuerzten Lauf und schrieb
    alte Testdaten ueber die Produktionsdatei; bei einer leeren Marke loeschte
    er sie sogar.

    Laeuft gegen ein umgelenktes Verzeichnis, die echte Nutzerdatei bleibt heil.
    """
    global _SICHERUNG, _ZURUECKGELEGT
    alt_ziel, alt_vorher = nr.ZIEL, nr.VORHER
    alt_sicherung, alt_zurueck = _SICHERUNG, _ZURUECKGELEGT
    ordner = tempfile.mkdtemp(prefix="testmarke-")
    try:
        nr.ZIEL = os.path.join(ordner, "nutzer_aufbauten.csv")
        nr.VORHER = nr.ZIEL + ".vorher"
        _SICHERUNG, _ZURUECKGELEGT = None, False

        with open(nr.ZIEL, "w", encoding="utf-8") as f:
            f.write("AUSGANGSSTAND\n")
        nutzerdatei_schuetzen()          # sichert den Ausgangsstand

        # Zustand nach einer abgebrochenen Gruppe: Testdaten am Ziel, Marke liegt.
        with open(nr.ZIEL, "w", encoding="utf-8") as f:
            f.write("TESTDATEN\n")
        with open(nr.VORHER, "w", encoding="utf-8") as f:
            f.write("TESTDATEN_ALT\n")

        nutzerdatei_zuruecklegen()

        marke_weg = not os.path.exists(nr.VORHER)
        am_ziel = open(nr.ZIEL, encoding="utf-8").read().strip() if os.path.exists(nr.ZIEL) else None
    finally:
        # Auch das Sicherungsverzeichnis wegraeumen. nutzerdatei_schuetzen legt
        # es per mkdtemp an; wer nur `ordner` loescht, laesst es stehen.
        if _SICHERUNG:
            shutil.rmtree(os.path.dirname(_SICHERUNG), ignore_errors=True)
        nr.ZIEL, nr.VORHER = alt_ziel, alt_vorher
        _SICHERUNG, _ZURUECKGELEGT = alt_sicherung, alt_zurueck
        shutil.rmtree(ordner, ignore_errors=True)

    ok = pruefe("der Ausgangszustand kommt zurueck", am_ziel == "AUSGANGSSTAND", repr(am_ziel))
    ok &= pruefe("und die Testmarke bleibt nicht fuer den naechsten Nachtlauf liegen",
                 marke_weg)
    return ok


def probe_marke_bleibt_liegen_wird_gemeldet():
    """Kann die Testmarke nicht weg, darf das nicht als Erfolg durchgehen.

    Der Zweig fing frueher jedes OSError, also auch PermissionError. Dann meldete
    die Funktion Erfolg, gab die Sicherung frei und schaltete das atexit-Netz ab,
    waehrend die Marke liegen blieb -- und der naechste Nachtlauf schrieb damit
    Testdaten ueber die Produktionsdatei.
    """
    global _SICHERUNG, _ZURUECKGELEGT
    alt_ziel, alt_vorher = nr.ZIEL, nr.VORHER
    alt_sicherung, alt_zurueck = _SICHERUNG, _ZURUECKGELEGT
    echt_remove = os.remove
    ordner = tempfile.mkdtemp(prefix="klemmt-")
    try:
        nr.ZIEL = os.path.join(ordner, "nutzer_aufbauten.csv")
        nr.VORHER = nr.ZIEL + ".vorher"
        _SICHERUNG, _ZURUECKGELEGT = None, False
        with open(nr.ZIEL, "w", encoding="utf-8") as f:
            f.write("AUSGANGSSTAND\n")
        nutzerdatei_schuetzen()
        with open(nr.VORHER, "w", encoding="utf-8") as f:
            f.write("TESTMARKE\n")

        def klemmt(pfad, *a, **k):
            if os.path.abspath(pfad) == os.path.abspath(nr.VORHER):
                raise PermissionError(5, "Zugriff verweigert")
            return echt_remove(pfad, *a, **k)

        os.remove = klemmt
        try:
            nutzerdatei_zuruecklegen()
            geflogen = False
        except PermissionError:
            geflogen = True
        finally:
            os.remove = echt_remove

        netz_noch_scharf = (_SICHERUNG is not None) and not _ZURUECKGELEGT
    finally:
        os.remove = echt_remove
        if _SICHERUNG:
            shutil.rmtree(os.path.dirname(_SICHERUNG), ignore_errors=True)
        nr.ZIEL, nr.VORHER = alt_ziel, alt_vorher
        _SICHERUNG, _ZURUECKGELEGT = alt_sicherung, alt_zurueck
        shutil.rmtree(ordner, ignore_errors=True)

    ok = pruefe("eine klemmende Marke wird gemeldet statt geschluckt", geflogen)
    ok &= pruefe("und das atexit-Netz bleibt scharf, die Sicherung belegt",
                 netz_noch_scharf)
    return ok


def probe_strenger_sync_verhindert_den_tausch():
    """Scheitert der Sync der Marke, wird gar nicht erst getauscht.

    Die Marke muss haltbar sein, BEVOR der neue Name steht. Ueberlebt der neue
    Name einen Stromausfall, die Marke aber nicht, findet die Erholung nichts und
    der ungeprueft eingesetzte Stand bleibt liegen.

    Geprueft wird ueber den Vertrag, nicht ueber os.name: _verzeichnis_sync wird
    durch einen Spion ersetzt, der bei streng=True wirft. Unter Windows kehrt die
    echte Implementierung sofort zurueck, dort waere am Original nichts zu sehen.
    """
    nutzerdatei_schuetzen()
    nr.schreiben([GUTE_ZEILE])
    vorher_inhalt = open(nr.ZIEL, encoding="utf-8").read()
    echt_sync = nr._verzeichnis_sync
    rufe = []

    def sync_spion(ziel=None, streng=False):
        rufe.append(streng)
        if streng:
            raise OSError(28, "kein Platz mehr auf dem Geraet")
        return echt_sync(ziel if ziel is not None else nr.ZIEL)

    # Der Dienst wird mitgestellt, obwohl er hier gar nicht drankommen sollte.
    # Genau darum: faellt der strenge Sync weg, laeuft veroeffentlichen durch bis
    # zum Neuladen. Ohne Stellvertreter griffe es dann auf das echte Netz und die
    # Suite stuerzte mit einem URLError ab, statt diese Gruppe sauber zu melden.
    echt_laden = nr.dienst_neu_laden
    nr._verzeichnis_sync = sync_spion
    nr.dienst_neu_laden = lambda timeout=None: {"status": "ok"}
    try:
        nr.veroeffentlichen([dict(GUTE_ZEILE, nettoflaeche=66.0)])
        geflogen = False
    except Exception:
        geflogen = True
    finally:
        nr._verzeichnis_sync = echt_sync
        nr.dienst_neu_laden = echt_laden

    jetzt = open(nr.ZIEL, encoding="utf-8").read() if os.path.exists(nr.ZIEL) else None
    reste = [n for n in os.listdir(os.path.dirname(nr.ZIEL)) if n.startswith(".neu-")]

    ok = pruefe("der Sync wird ueberhaupt streng gerufen", True in rufe, str(rufe))
    ok &= pruefe("ein gescheiterter Sync bricht die Veroeffentlichung ab", geflogen)
    ok &= pruefe("und der alte Stand steht unveraendert am Ziel",
                 jetzt == vorher_inhalt,
                 "" if jetzt == vorher_inhalt else
                 ("Ziel fehlt" if jetzt is None else "Ziel wurde doch getauscht"))
    ok &= pruefe("die Marke bleibt nicht liegen", not os.path.exists(nr.VORHER))
    ok &= pruefe("und auch kein Kandidat", not reste, str(reste))
    return ok


def probe_chmod_fehler_laesst_keinen_deskriptor_offen():
    """Scheitert das chmod, darf der mkstemp-Deskriptor nicht offen bleiben.

    Lag das chmod vor dem os.fdopen, gehoerte der Deskriptor noch niemandem: der
    Fehlerzweig entfernte nur den Namen und liess ihn offen. Unter Windows laesst
    sich eine offene Datei nicht loeschen, der Kandidat bleibt dann liegen --
    genau daran ist das hier messbar.
    """
    nutzerdatei_schuetzen()
    ordner = os.path.dirname(nr.ZIEL)
    os.makedirs(ordner, exist_ok=True)
    vorher = {n for n in os.listdir(ordner) if n.startswith(".neu-")}
    echt_chmod = os.chmod

    def chmod_klemmt(pfad, modus, *a, **k):
        if os.path.basename(str(pfad)).startswith(".neu-"):
            raise PermissionError(5, "Zugriff verweigert")
        return echt_chmod(pfad, modus, *a, **k)

    os.chmod = chmod_klemmt
    try:
        nr._temp_schreiben([GUTE_ZEILE])
        geflogen = False
    except PermissionError:
        geflogen = True
    finally:
        os.chmod = echt_chmod

    nachher = {n for n in os.listdir(ordner) if n.startswith(".neu-")}
    neue = nachher - vorher
    for n in neue:                       # falls doch etwas liegen blieb
        try:
            os.remove(os.path.join(ordner, n))
        except OSError:
            pass

    ok = pruefe("der chmod-Fehler kommt durch", geflogen)
    ok &= pruefe("und der Kandidat ist weg, der Deskriptor also geschlossen",
                 not neue, str(sorted(neue)))
    return ok


def probe_sicherung_erst_nach_der_erholung():
    """Was die Suite als Ausgangszustand sichert, muss der erholte Stand sein.

    Startete die Suite auf einer liegengebliebenen Marke, sicherte sie zuerst die
    ungeprueft eingesetzte Datei und erholte sich erst danach. Am Ende legte
    nutzerdatei_zuruecklegen() genau den ungeprueften Stand wieder hin -- nur
    diesmal ohne Marke, also ohne jede Aussicht auf eine weitere Erholung.

    Laeuft gegen ein umgelenktes Verzeichnis, die echte Nutzerdatei wird nicht
    angefasst.
    """
    global _SICHERUNG, _ZURUECKGELEGT
    alt_ziel, alt_vorher = nr.ZIEL, nr.VORHER
    alt_sicherung, alt_zurueck = _SICHERUNG, _ZURUECKGELEGT
    ordner = tempfile.mkdtemp(prefix="erholung-")
    try:
        nr.ZIEL = os.path.join(ordner, "nutzer_aufbauten.csv")
        nr.VORHER = nr.ZIEL + ".vorher"
        _SICHERUNG, _ZURUECKGELEGT = None, False

        # Der Zustand nach einem Absturz mitten im Veroeffentlichen: am Ziel
        # steht der ungepruefte Kandidat, die Marke haelt den alten Stand.
        with open(nr.ZIEL, "w", encoding="utf-8") as f:
            f.write("UNGEPRUEFT\n")
        with open(nr.VORHER, "w", encoding="utf-8") as f:
            f.write("ALTER_STAND\n")

        sauber_anfangen()

        am_ziel = open(nr.ZIEL, encoding="utf-8").read().strip() if os.path.exists(nr.ZIEL) else None
        gesichert = open(_SICHERUNG, encoding="utf-8").read().strip() if _SICHERUNG else None
    finally:
        # Siehe probe_zuruecklegen_raeumt_die_testmarke: das mkdtemp aus
        # nutzerdatei_schuetzen muss mit weg, sonst bleibt es auch bei Erfolg da.
        if _SICHERUNG:
            shutil.rmtree(os.path.dirname(_SICHERUNG), ignore_errors=True)
        nr.ZIEL, nr.VORHER = alt_ziel, alt_vorher
        _SICHERUNG, _ZURUECKGELEGT = alt_sicherung, alt_zurueck
        shutil.rmtree(ordner, ignore_errors=True)

    ok = pruefe("die Erholung nimmt den ungeprueften Stand zurueck",
                am_ziel == "ALTER_STAND", repr(am_ziel))
    ok &= pruefe("und gesichert wird der erholte Stand, nicht der ungepruefte",
                 gesichert == "ALTER_STAND", repr(gesichert))
    return ok


def probe_versoehnen_prueft_die_antwort():
    """Nicht jede Antwort des Dienstes ist ein Erfolg.

    veroeffentlichen() prueft den Status, versoehnen_mit_dienst() tat es nicht:
    ein {"error": ...} ohne HTTP-Ausnahme galt als versoehnt und die Schleife war
    sofort zu Ende. Nach einer Erholung trug die Platte dann den geprueften
    Stand, der laufende Dienst aber weiter den alten -- stillschweigend.
    """
    echt_mono, echt_schlaf, echt_laden = nr.time.monotonic, nr.time.sleep, nr.dienst_neu_laden
    uhr = {"mono": 1000.0}
    grenze = int(nr.NEULADEN_FRIST_S / max(nr.NEULADEN_WARTEN_S, 0.001)) + 50

    class Endlos(BaseException):
        pass

    def schlaf(sek):
        uhr["mono"] += sek
        if uhr["mono"] - 1000.0 > nr.NEULADEN_FRIST_S * 10:
            raise Endlos("Frist wird nicht eingehalten")

    antworten = []

    def meckert(timeout=None):
        antworten.append(timeout)
        if len(antworten) > grenze:
            raise Endlos("kein Abbruch")
        return {"error": "abgelehnt"}

    def sagt_ok(timeout=None):
        antworten.append(timeout)
        return {"status": "ok"}

    try:
        nr.time.monotonic, nr.time.sleep = lambda: uhr["mono"], schlaf

        nr.dienst_neu_laden = meckert
        try:
            schlecht = nr.versoehnen_mit_dienst()
            gehangen = False
        except Endlos:
            schlecht, gehangen = "haengt", True

        versuche_schlecht = len(antworten)
        uhr["mono"] = 1000.0
        antworten.clear()
        nr.dienst_neu_laden = sagt_ok
        gut = nr.versoehnen_mit_dienst()
        versuche_gut = len(antworten)
    finally:
        nr.time.monotonic, nr.time.sleep = echt_mono, echt_schlaf
        nr.dienst_neu_laden = echt_laden

    if gehangen:
        return pruefe("eine Fehlerantwort fuehrt nicht in eine Endlosschleife",
                      False, "die Frist greift bei Fehlerantworten nicht")
    ok = pruefe("eine Fehlerantwort gilt nicht als versoehnt",
                schlecht is None, repr(schlecht))
    ok &= pruefe("sondern wird wiederholt, bis die Frist um ist",
                 versuche_schlecht >= 2, f"{versuche_schlecht} Versuch(e)")
    ok &= pruefe("eine gute Antwort kommt unveraendert zurueck",
                 gut == {"status": "ok"}, repr(gut))
    ok &= pruefe("und wird nicht unnoetig wiederholt",
                 versuche_gut == 1, f"{versuche_gut} Versuch(e)")
    return ok



if __name__ == "__main__":
    # Die Suite haelt dieselbe Sperre wie ein Nachtlauf. Sonst koennte sie, im
    # Container gegen das geteilte Volume gefahren, eine gerade veroeffentlichte
    # Produktionsdatei mit Testdaten ueberschreiben.
    with nr.alleine():
        # Erholung zuerst, erst dann sichern: sonst wird ein liegengebliebener
        # ungepruefter Stand als Ausgangszustand gesichert und am Ende ueber den
        # richtigen drueberkopiert. Siehe sauber_anfangen().
        nr.aufraeumen_nach_absturz()
        nutzerdatei_schuetzen()  # auch wenn die erste Gruppe gar nicht erst laeuft
        try:
            alle = alles()
        finally:
            # Noch unter der Sperre, nicht erst per atexit danach.
            nutzerdatei_zuruecklegen()
    print()
    for e in DURCHGEFALLEN:
        print(f"  durchgefallen: {e}")
    print(f"{sum(1 for x in alle if x)} von {len(alle)} Gruppen bestanden")
    sys.exit(0 if all(alle) else 1)
