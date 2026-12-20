"""Suite: stadtweite Materialbilanz (GET /api/material-passport/city).

Seit der Umstellung auf die Markov-Hochrechnung liefert der Endpoint die Summen aus
building_materials_model statt aus den m-dab-Spalten bmg1..bmg9. Geprueft wird, dass
die CSV den Kopfblock traegt (Quelle, Abgefragt, Hinweis), dass alle fuenf Bauperioden
ausgewiesen sind und dass kein Gebaeude unter den Tisch faellt.

Kern der Suite ist die UNABHAENGIGE Gegenrechnung: die ganze Matrix aus Bauperiode x
Materialgruppe wird direkt aus building_materials_model (plus m-dab-Rueckfall)
nachgerechnet, nicht nur in sich selbst auf Konsistenz geprueft. Zeilen- und
Spaltensummen allein genuegen nicht — eine Verschiebung, die beide erhaelt (Beton
+1000 t in einer Periode, -1000 t in der naechsten, bei Ziegel umgekehrt), bliebe
sonst unentdeckt. Ohne die Gegenrechnung bestuende die Suite auch bei verdoppelten
Massen, vertauschtem Beton und Ziegel, unterschlagenem "Sonstige" oder in eine
Periode zusammengelegten Gebaeuden.
"""
from harness import NODE, http, psql


GRUPPEN = ["Beton inkl. Estrich", "Ziegelmauerwerk", "Holz", "Stahl", "Glas",
           "Mineralwolle", "Polystyrol", "Gipsplatten, Gips", "Sand, Kies, Stein",
           "Sonstige"]
PERIODEN = ["bis 1918", "1919-1944", "1945-1979", "1980-1999", "ab 2000"]
LABEL_BP = dict([(name, i + 1) for i, name in enumerate(PERIODEN)] + [("unbekannt", 0)])
# Die CSV druckt Tonnen mit zwei Nachkommastellen, die DB summiert dieselben
# gespeicherten Werte: mehr als ein halbes Tonnen Unterschied kann keine Rundung sein.
TOLERANZ_T = 0.5

_NUR_VORHANDEN = ("WHERE EXISTS (SELECT 1 FROM buildings_details bd "
                  "WHERE bd.bw_geb_id = m.bw_geb_id)")
_OHNE_MODELL = ("WHERE NOT EXISTS (SELECT 1 FROM building_materials_model m "
                "WHERE m.bw_geb_id = bd.bw_geb_id)")


def _db_matrix():
    """{bp5: [gebaeudezahl, [10 Gruppenmassen]]} — unabhaengig aus der DB nachgerechnet.
    Modell (nur Gebaeude, die es in buildings_details noch gibt) plus m-dab-Rueckfall,
    in zwei getrennten Abfragen geholt und hier gemischt, nicht im SQL des Endpoints."""
    je = {}
    felder = ", ".join(["coalesce(sum(m.mmg%d),0)" % i for i in range(1, 10)]
                       + ["coalesce(sum(m.mmg_sonstige),0)"])
    for zeile in psql("SELECT m.bp5, count(*), " + felder
                      + " FROM building_materials_model m " + _NUR_VORHANDEN
                      + " GROUP BY m.bp5;").splitlines():
        if not zeile.strip():
            continue
        teile = zeile.split("|")
        je[int(teile[0])] = [int(teile[1]), [float(x) for x in teile[2:]]]

    # Der Rueckfall kennt nur die neun m-dab-Gruppen, kein "Sonstige" -> zehnter Wert 0.
    felder2 = ", ".join(["coalesce(sum(bd.bmg%d),0)" % i for i in range(1, 10)])
    for zeile in psql("SELECT coalesce(bd.bp_best_guess,0), count(*), " + felder2
                      + " FROM buildings_details bd " + _OHNE_MODELL
                      + " GROUP BY 1;").splitlines():
        if not zeile.strip():
            continue
        teile = zeile.split("|")
        eintrag = je.setdefault(int(teile[0]), [0, [0.0] * 10])
        eintrag[0] += int(teile[1])
        werte = [float(x) for x in teile[2:]] + [0.0]
        eintrag[1] = [a + b for a, b in zip(eintrag[1], werte)]
    return je


def _hole():
    sc, body = http("GET", NODE + "/api/material-passport/city")
    text = (body or b"").decode("utf-8-sig", "replace")
    return sc, [z for z in text.split("\r\n") if z.strip()]


def run(r):
    sc, zeilen = _hole()
    if not r.check("city-endpoint antwortet", sc == 200 and len(zeilen) > 3,
                   f"sc={sc} zeilen={len(zeilen)}"):
        return

    kopf = {z.split(";", 1)[0]: z.split(";", 1)[1] for z in zeilen if ";" in z}
    quelle = kopf.get("Quelle", "")
    r.check("kopfblock kennzeichnet modell, standardwerte UND vorlaeufige zuordnung",
            all(wort in quelle for wort in ("Markov-Modell", "Standardwerte", "vorl\u00e4ufig")),
            quelle or "(fehlt)")
    r.check("kopfblock traegt abfragezeitpunkt", bool(kopf.get("Abgefragt", "").strip()),
            kopf.get("Abgefragt", "(fehlt)"))
    r.check("kopfblock weist bekannt/geschaetzt und rueckfall aus",
            "bekannter" in kopf.get("Hinweis", "") and "Bauperiode" in kopf.get("Hinweis", ""),
            kopf.get("Hinweis", "(fehlt)"))

    kopf_i = next((i for i, z in enumerate(zeilen) if z.startswith("Bauperiode;")), -1)
    if not r.check("tabellenkopf vorhanden", kopf_i >= 0):
        return
    spalten = zeilen[kopf_i].split(";")
    if not r.check("alle zehn materialgruppen als spalte, in der richtigen reihenfolge",
                   [s.replace(" [t]", "") for s in spalten[2:]] == GRUPPEN,
                   ";".join(spalten[2:])):
        return

    daten = [z.split(";") for z in zeilen[kopf_i + 1:]]
    summe = next((z for z in daten if z[0] == "Summe"), None)
    perioden = [z for z in daten if z[0] != "Summe"]
    if not r.check("summenzeile vorhanden", summe is not None):
        return

    r.check("genau die fuenf bauperioden, keine zusammengelegt, keine 'unbekannt'",
            [z[0] for z in perioden] == PERIODEN, ", ".join(z[0] for z in perioden))

    n_summe = int(summe[1])
    r.check("gebaeudezahl der summenzeile passt zu den perioden",
            n_summe == sum(int(z[1]) for z in perioden),
            f"summe={n_summe} zeilen={sum(int(z[1]) for z in perioden)}")

    db = psql("SELECT count(*) FROM buildings_details;").strip()
    r.check("gebaeudezahl passt zu buildings_details",
            db.isdigit() and int(db) == n_summe, f"db={db} csv={n_summe}")

    # --- die eigentliche Gegenrechnung: jede Zelle der Matrix ---
    matrix = _db_matrix()
    unbekannt = [z[0] for z in perioden if z[0] not in LABEL_BP]
    if not r.check("alle periodennamen der tabelle sind bekannt", not unbekannt,
                   ", ".join(unbekannt)):
        return
    r.check("keine bauperiode der datenbank fehlt in der tabelle",
            set(matrix) == set(LABEL_BP[z[0]] for z in perioden),
            f"db={sorted(matrix)} csv={sorted(LABEL_BP[z[0]] for z in perioden)}")

    schief_n, schief_zelle = [], []
    for z in perioden:
        n_db, werte_db = matrix.get(LABEL_BP[z[0]], [0, [0.0] * 10])
        if n_db != int(z[1]):
            schief_n.append(f"{z[0]}: db={n_db} csv={z[1]}")
        for i, name in enumerate(GRUPPEN):
            if abs(werte_db[i] - float(z[i + 2])) > TOLERANZ_T:
                schief_zelle.append(f"{z[0]}/{name}: db={werte_db[i]:.2f} csv={float(z[i+2]):.2f}")
    r.check("gebaeudezahl je bauperiode stimmt mit der datenbank ueberein",
            not schief_n, "; ".join(schief_n[:3]))
    r.check("alle 50 zellen bauperiode x materialgruppe stimmen mit der datenbank ueberein",
            not schief_zelle, f"{len(schief_zelle)} abweichungen: " + "; ".join(schief_zelle[:3]))

    schief_spalte = []
    for i, name in enumerate(GRUPPEN):
        db_spalte = sum(werte[i] for _n, werte in matrix.values())
        if abs(db_spalte - float(summe[i + 2])) > TOLERANZ_T:
            schief_spalte.append(f"{name}: db={db_spalte:.2f} csv={float(summe[i+2]):.2f}")
    r.check("alle zehn gruppensummen stimmen mit der datenbank ueberein",
            not schief_spalte, "; ".join(schief_spalte[:3]))

    n_bek_db = psql("SELECT count(*) FROM building_materials_model m "
                    "WHERE m.bp_quelle='bekannt' AND EXISTS (SELECT 1 FROM buildings_details bd "
                    "WHERE bd.bw_geb_id = m.bw_geb_id);").strip()
    hinweis = kopf.get("Hinweis", "")
    n_bek_csv = int(hinweis.split("davon ")[1].split(" ")[0].replace(".", "")) \
        if "davon " in hinweis else -1
    r.check("zahl der bekannten bauperioden stimmt mit der datenbank ueberein",
            n_bek_db.isdigit() and int(n_bek_db) == n_bek_csv,
            f"db={n_bek_db} hinweis={n_bek_csv}")

    ges = sum(float(summe[i + 2]) for i in range(len(GRUPPEN)))
    r.check("gesamtmasse plausibel (100-900 Mio t)", 1e8 < ges < 9e8, f"{ges/1e6:.1f} Mio t")
