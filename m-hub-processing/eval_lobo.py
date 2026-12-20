#!/usr/bin/env python3
"""Leave-one-building-out fuer das Markov-Modell (material_markov.py).

Der Selbsttest in material_markov.py misst an den Trainingsdaten: wie oft trifft
die Vorhersage den haeufigsten gemessenen Aufbau derselben Zelle, die das Modell
gesehen hat. Das ist eine Aussage ueber die Anpassung, nicht ueber die
Vorhersagekraft. Hier wird fuer jedes vermessene Gebaeude das Modell ohne dieses
Gebaeude neu trainiert und dann gefragt, ob es dessen Aufbauten trifft.

Gemessen wird auf drei Ebenen:
  Aufbau       -- trifft die Vorhersage den haeufigsten Aufbau der Zelle (top-1/top-3)
  Flaeche      -- welcher Anteil der Nettoflaeche liegt unter den ersten drei
  Material     -- wie nah kommt die vorhergesagte Materialzusammensetzung des
                  Gebaeudes der gemessenen. Das ist die Groesse, auf die es beim
                  Urban Mining ankommt: ein falscher Aufbau mit richtigen
                  Materialien ist dort weit weniger schlimm als eine falsche
                  Materialbilanz.
Alle drei auch fuer die Basislinie, sonst sind die Zahlen nicht vergleichbar.

Das Modell selbst wird nicht veraendert. Trainiert wird mit denselben Parametern,
demselben Backoff und derselben Flaechengewichtung, aber ohne bp5-Referenz und
ohne Nutzerdaten, also nur auf dem vermessenen Katalog.

Datengrundlage: results_Result_<datum>.xlsx aus dem UMWANDELN-Lauf, der auch den
Katalog erzeugt hat. Das ist der Export je Objekt, vor der Materialgruppierung;
die Gruppierung steht in materials_used_<datum>.xlsx, Blatt "Materialliste".
Beides zusammen rekonstruiert den ausgelieferten Katalog bis auf Rundung
(nachgewiesen in pruefe_rekonstruktion()).

  python eval_lobo.py --extrahieren    # einmalig: CSV aus den Excel-Quellen
  python eval_lobo.py                  # Kreuzvalidierung rechnen
"""

import argparse
import os
import re
import sys
from collections import defaultdict

import pandas as pd

import material_markov as mm

HIER = os.path.dirname(os.path.abspath(__file__))
ZIEL_CSV = os.path.join(HIER, "data", "aufbauten_je_gebaeude.csv")

# Die Originalmappen liegen nicht im Repo. Pfad ueber --quelle ueberschreibbar.
QUELLE = os.path.join(
    os.path.expanduser("~"), "Nextcloud", "@E259-01-MHUB", "m-hub",
    "AP4-BACKEND", "attic", "Berechnungen")
RESULT_XLSX = "results_Result_2026-09-01_20.xlsx"
MATERIAL_XLSX = "materials_used_2026-09-01.xlsx"

# Wie viele Vorschlaege in die Materialbilanz eingehen. Mehr als die drei der
# Rangwertung, weil sich eine Zusammensetzung aus der ganzen vorhergesagten
# Verteilung ergibt und nicht nur aus deren Spitze.
K_BILANZ = 10


# ---------------------------------------------------------------- Extraktion

def _zahl(v):
    if pd.isna(v):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^0-9,.\-]", "", str(v)).replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _objekt(blattname):
    """'Use Case 8_Auswertung_2 Zwische' -> 'Use Case 8_Auswertung'."""
    return re.sub(r"_[0-9] (W|Zwisch?e?n?|Deck|D)\w*_?f?$", "", str(blattname)).strip()


def extrahieren(quelle=QUELLE, ziel=ZIEL_CSV):
    """Export je Objekt + Materialgruppierung -> eine flache CSV.

    Die Schichtstaerken bleiben erhalten. Das Modell ignoriert sie, die
    Materialbilanz braucht sie.
    """
    ml = pd.read_excel(os.path.join(quelle, MATERIAL_XLSX), sheet_name="Materialliste")
    kategorie = {str(a).strip(): str(b).strip()
                 for a, b in zip(ml.iloc[:, 0], ml.iloc[:, 2]) if pd.notna(a)}

    d = pd.read_excel(os.path.join(quelle, RESULT_XLSX), sheet_name="Ergebnis")
    d["obj"] = d["Gebäude"].map(_objekt)
    d["nettoflaeche"] = d["Nettofläche"].map(_zahl)
    d = d.rename(columns={"Bauperiode": "bauperiode", "Geschoß": "ort",
                          "Bezeichnung": "art", "Aufbau": "mat"})

    unbekannt, ohne_staerke, schichten = set(), 0, 0
    gruppiert = []
    for roh in d["mat"]:
        teile = []
        for schicht in str(roh).strip().strip("()").split(";"):
            stuecke = [p.strip() for p in schicht.split(",")]
            name, rest = stuecke[0], ",".join(stuecke[1:]).strip()
            if not name:
                continue
            if "x" in rest and "=" not in rest:      # Balkenzeile, wie im Modell
                continue
            try:
                dicke = float(rest)
            except ValueError:
                dicke = 0.0                          # Stueckelemente, Geometrieangaben
                ohne_staerke += 1
            schichten += 1
            for einzeln in name.split("+"):
                s = einzeln.strip()
                if not s:
                    continue
                k = kategorie.get(s)
                if k is None:
                    unbekannt.add(s)
                    k = re.sub(r"\s*\([^)]*\)", "", s).strip()
                teile.append(f"{k}, {dicke}")
        gruppiert.append("(" + "; ".join(teile) + ")")
    d["mat_gruppiert"] = gruppiert
    if unbekannt:
        print(f"[lobo] ohne Eintrag in der Materialliste: {sorted(unbekannt)}",
              file=sys.stderr)
    print(f"[lobo] Schichten ohne numerische Staerke: {ohne_staerke} von {schichten}")

    raus = d[["obj", "bauperiode", "ort", "art", "mat", "mat_gruppiert", "nettoflaeche"]]
    os.makedirs(os.path.dirname(ziel), exist_ok=True)
    raus.to_csv(ziel, index=False, encoding="utf-8")
    print(f"[lobo] {len(raus)} Zeilen, {raus.obj.nunique()} Objekte -> {ziel}")
    return raus


# ------------------------------------------------------------------ Training

def schichtliste(mat):
    """'(Putz, 0.015; Ziegel, 0.25)' -> [('Putz', 0.015), ('Ziegel', 0.25)].

    Dieselbe Auswahl der Schichten wie parse_materials, nur mit Staerke dabei.
    """
    raus = []
    for lay in str(mat).strip().strip("()").split(";"):
        teile = [p.strip() for p in lay.split(",")]
        name = teile[0]
        rest = ",".join(teile[1:])
        if not name or ("x" in rest and "=" not in rest):
            continue
        try:
            dicke = float(rest)
        except ValueError:
            dicke = 0.0
        for stueck in name.split("+"):
            m = re.sub(r"\s*\(stk\)\s*", " ", stueck, flags=re.I).strip()
            m = re.sub(r"\s+", " ", m)
            if m == "Stahl Verkleidung":
                m = "Stahl"
            if m:
                raus.append((m, dicke))
    return raus


def vorbereiten(t):
    """Materialfolge, Schichtstaerken und Gewicht, wie _laden() es tut."""
    t = t.dropna(subset=["mat_gruppiert"]).copy()
    t["seq"] = t["mat_gruppiert"].map(mm.parse_materials)
    t["schichten"] = t["mat_gruppiert"].map(schichtliste)
    t = t[t["seq"].map(len) > 0].copy()
    t["w"] = pd.to_numeric(t["nettoflaeche"], errors="coerce").fillna(0).clip(lower=0) + 0.01
    return t


def trainieren(t):
    """Uebergangstabellen bauen und in material_markov einsetzen.

    Dieselbe Rechnung wie in _laden(), nur auf einer uebergebenen Tabelle statt
    auf den Dateien. Das Modell wird nicht veraendert, nur sein Zustand gesetzt.
    """
    t2 = defaultdict(lambda: defaultdict(float))
    t1 = defaultdict(lambda: defaultdict(float))
    for _, r in t.iterrows():
        s2 = [mm.S, mm.S] + r["seq"] + [mm.E]
        s1 = [mm.S] + r["seq"] + [mm.E]
        for lvl in mm.levels(r.bauperiode, r.ort, r.art):
            for a, b, c in zip(s2, s2[1:], s2[2:]):
                t2[lvl][(a, b, c)] += r.w
            for a, b in zip(s1, s1[1:]):
                t1[lvl][(a, b)] += r.w
    mm.df, mm.t1, mm.t2 = t, t1, t2
    mm.VOCAB = {m for seq in t["seq"] for m in seq}


def folgen_nach_gewicht(t):
    """Flaechengewichtete Verteilung der Folgen einer Teilmenge, absteigend."""
    g = defaultdict(float)
    for _, r in t.iterrows():
        g[tuple(r["seq"])] += r.w
    return sorted(g.items(), key=lambda kv: kv[1], reverse=True)


def haeufigster(t):
    v = folgen_nach_gewicht(t)
    return v[0][0] if v else None


def basislinie(t):
    """'Der haeufigste Aufbau je Ort und Art', ohne Bauperiode.

    Liefert je (ort, art) die nach Flaeche sortierten Folgen mit Anteil, damit
    sich daraus top-1, top-3 UND eine Materialbilanz bilden lassen. Eine
    Basislinie, die nur top-1 kann, waere kein fairer Vergleich.
    """
    raus = {}
    for (ort, art), g in t.groupby(["ort", "art"]):
        v = folgen_nach_gewicht(g)
        tot = sum(w for _, w in v) or 1.0
        raus[(ort, art)] = [(f, w / tot) for f, w in v]
    return raus


# -------------------------------------------------------------- Materialmaß

def _staerken_je_folge(t):
    """Folge -> Schichtliste, aus den Trainingsdaten.

    Das Modell sagt eine Materialfolge voraus, keine Staerken. Fuer die
    Volumenbilanz werden die Staerken genommen, die diese Folge im Training
    hatte, flaechengewichtet gemittelt.
    """
    sammel = defaultdict(lambda: defaultdict(float))
    gewicht = defaultdict(float)
    for _, r in t.iterrows():
        f = tuple(r["seq"])
        gewicht[f] += r.w
        for i, (m, d) in enumerate(r["schichten"]):
            sammel[f][i] += d * r.w
    raus = {}
    for f, lagen in sammel.items():
        w = gewicht[f] or 1.0
        raus[f] = [lagen[i] / w for i in sorted(lagen)]
    return raus


def bilanz(folgen_mit_gewicht, staerken=None):
    """Material -> Flaeche (oder Volumen, wenn Staerken gegeben)."""
    raus = defaultdict(float)
    for folge, gew in folgen_mit_gewicht:
        dicken = staerken.get(folge) if staerken else None
        for i, m in enumerate(folge):
            if staerken is None:
                raus[m] += gew
            else:
                d = dicken[i] if dicken and i < len(dicken) else 0.0
                raus[m] += gew * d
    return raus


def uebereinstimmung(a, b):
    """Ueberlappung zweier Materialverteilungen in Prozent.

    1 - haelfte der Summe der Betragsdifferenzen der Anteile. Lesart: so viel
    Prozent der Materialbilanz sitzt beim richtigen Material.
    """
    sa, sb = sum(a.values()), sum(b.values())
    if sa <= 0 or sb <= 0:
        return None
    alle = set(a) | set(b)
    diff = sum(abs(a.get(m, 0.0) / sa - b.get(m, 0.0) / sb) for m in alle)
    return 100.0 * (1.0 - diff / 2.0)


# --------------------------------------------------------------- Auswertung

def ein_durchgang(alle, weg):
    """Modell ohne ein Gebaeude trainieren und an dessen Zellen pruefen."""
    train = alle[alle.obj != weg]
    test = alle[alle.obj == weg]
    trainieren(train)
    basis = basislinie(train)
    staerken = _staerken_je_folge(train)
    gesehen = set(zip(train.bauperiode, train.ort, train.art))

    z = dict(zellen=0, kalt=0, top1=0, top3=0, flaeche=0.0, flaeche_top3=0.0,
             b_top1=0, b_top3=0, b_flaeche_top3=0.0)
    ist_f, mod_f, bas_f = defaultdict(float), defaultdict(float), defaultdict(float)
    ist_v, mod_v, bas_v = defaultdict(float), defaultdict(float), defaultdict(float)

    for (bp, ort, art), g in test.groupby(["bauperiode", "ort", "art"]):
        wahr = haeufigster(g)
        if wahr is None:
            continue
        vorschlag = mm.predict(bp, ort, art, 3)
        if not vorschlag:
            continue
        rang = [tuple(m) for m, _ in vorschlag]
        b_rang = [f for f, _ in basis.get((ort, art), [])]
        kalt = (bp, ort, art) not in gesehen

        z["zellen"] += 1
        z["kalt"] += kalt
        z["top1"] += wahr == rang[0]
        z["top3"] += wahr in rang[:3]
        z["b_top1"] += bool(b_rang) and wahr == b_rang[0]
        z["b_top3"] += wahr in b_rang[:3]
        for _, r in g.iterrows():
            z["flaeche"] += r.w
            if tuple(r["seq"]) in rang[:3]:
                z["flaeche_top3"] += r.w
            if tuple(r["seq"]) in b_rang[:3]:
                z["b_flaeche_top3"] += r.w

        # Materialbilanz dieser Zelle: gemessen, Modell, Basislinie
        flaeche = float(g.w.sum())
        ist = [(tuple(r["seq"]), float(r.w)) for _, r in g.iterrows()]
        ist_schichten = {tuple(r["seq"]): [d for _, d in r["schichten"]]
                         for _, r in g.iterrows()}
        voll = mm.predict(bp, ort, art, K_BILANZ)
        mod = [(tuple(m), p * flaeche) for m, p in voll]
        bas = [(f, p * flaeche) for f, p in basis.get((ort, art), [])[:K_BILANZ]]
        for ziel, quelle, st in ((ist_f, ist, None), (mod_f, mod, None), (bas_f, bas, None)):
            for m, v in bilanz(quelle, st).items():
                ziel[m] += v
        for m, v in bilanz(ist, ist_schichten).items():
            ist_v[m] += v
        for m, v in bilanz(mod, staerken).items():
            mod_v[m] += v
        for m, v in bilanz(bas, staerken).items():
            bas_v[m] += v

    z["mat_flaeche"] = uebereinstimmung(mod_f, ist_f)
    z["mat_volumen"] = uebereinstimmung(mod_v, ist_v)
    z["b_mat_flaeche"] = uebereinstimmung(bas_f, ist_f)
    z["b_mat_volumen"] = uebereinstimmung(bas_v, ist_v)
    z["_bilanzen"] = (ist_f, mod_f, bas_f, ist_v, mod_v, bas_v)
    return z


def pruefe_rekonstruktion(alle):
    """Ergibt die Zerlegung je Gebaeude wieder den ausgelieferten Katalog?

    Ohne diesen Nachweis sagt die Kreuzvalidierung nichts ueber das Modell, das
    wirklich laeuft, sondern nur ueber irgendeinen aehnlichen Datensatz.
    """
    kat = pd.read_excel(mm.SRC, sheet_name="Ergebnis")
    kat.columns = mm.SPALTEN
    kat = kat.dropna(subset=["mat"]).copy()
    kat["folge"] = kat["mat"].map(lambda m: tuple(mm.parse_materials(m)))
    kat["w"] = pd.to_numeric(kat["nettoflaeche"], errors="coerce").fillna(0).clip(lower=0)
    kat = kat[kat["folge"].map(len) > 0]

    mein = alle.copy()
    mein["folge"] = mein["seq"].map(tuple)
    a = mein.groupby(["bauperiode", "ort", "art", "folge"], as_index=False)["nettoflaeche"].sum()
    b = kat.groupby(["bauperiode", "ort", "art", "folge"], as_index=False)["w"].sum()
    v = a.merge(b, on=["bauperiode", "ort", "art", "folge"], how="outer", indicator=True)
    beide = v[v._merge == "both"]
    abw = (beide.nettoflaeche - beide.w).abs().max() if len(beide) else 0.0
    return dict(gemeinsam=len(beide),
                nur_katalog=int((v._merge == "right_only").sum()),
                nur_zerlegung=int((v._merge == "left_only").sum()),
                max_abweichung=float(abw),
                flaeche_zerlegung=float(mein.nettoflaeche.sum()),
                flaeche_katalog=float(kat.w.sum()))


def tabelle(zeilen, kopf):
    breite = [max(len(str(r[i])) for r in ([kopf] + zeilen)) for i in range(len(kopf))]
    def zeile(r):
        return "  ".join(str(v).ljust(breite[i]) if i == 0 else str(v).rjust(breite[i])
                         for i, v in enumerate(r))
    return "\n".join([zeile(kopf), "  ".join("-" * b for b in breite)]
                     + [zeile(r) for r in zeilen])


def pz(v):
    return "-" if v is None else f"{v:.0f}%"


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")   # Umlaute in Gebaeudenamen
    except (AttributeError, OSError):
        pass
    p = argparse.ArgumentParser(description="Leave-one-building-out fuer material_markov")
    p.add_argument("--extrahieren", action="store_true", help="CSV aus den Excel-Quellen bauen")
    p.add_argument("--quelle", default=QUELLE, help="Ordner mit den UMWANDELN-Exporten")
    p.add_argument("--csv", default=ZIEL_CSV)
    p.add_argument("--ohne", action="append", default=[], metavar="OBJEKT",
                   help="Objekt ganz weglassen, aus Training und Test. Mehrfach moeglich. "
                        "Teilstring genuegt, z.B. --ohne Schwarzspanier")
    a = p.parse_args()

    if a.extrahieren:
        extrahieren(a.quelle, a.csv)
        return 0
    if not os.path.exists(a.csv):
        print(f"[lobo] {a.csv} fehlt. Einmal mit --extrahieren laufen lassen.", file=sys.stderr)
        return 2

    alle = vorbereiten(pd.read_csv(a.csv))

    if a.ohne:
        weg = [o for o in alle.obj.unique() if any(m.lower() in o.lower() for m in a.ohne)]
        if not weg:
            print(f"[lobo] kein Objekt passt auf {a.ohne}", file=sys.stderr)
            return 2
        alle = alle[~alle.obj.isin(weg)].copy()
        print("Weggelassen (aus Training UND Test): " + ", ".join(sorted(weg)) + "\n")

    print(f"Datengrundlage: {len(alle)} Zeilen, {alle.obj.nunique()} Gebaeude, "
          f"{alle.nettoflaeche.sum():.0f} m2\n")

    if a.ohne:
        print("Rekonstruktionspruefung uebersprungen: mit weggelassenen Objekten kann\n"
              "die Zerlegung den ausgelieferten Katalog nicht mehr ergeben.\n")
    else:
        r = pruefe_rekonstruktion(alle)
        print("Rekonstruktion des ausgelieferten Katalogs aus der Zerlegung je Gebaeude:")
        print(f"  Materialfolgen deckungsgleich : {r['gemeinsam']}")
        print(f"  nur im Katalog / nur hier     : {r['nur_katalog']} / {r['nur_zerlegung']}")
        print(f"  groesste Flaechenabweichung   : {r['max_abweichung']:.4f} m2")
        print(f"  Flaeche Zerlegung / Katalog   : {r['flaeche_zerlegung']:.0f} / "
              f"{r['flaeche_katalog']:.0f} m2\n")

    # Welche Objekte das ueberhaupt sind
    ob = []
    for obj, g in alle.groupby("obj"):
        ob.append([obj, g.bauperiode.iloc[0], len(g),
                   f"{g.nettoflaeche.sum():.0f}",
                   g.groupby(['bauperiode', 'ort', 'art']).ngroups,
                   ", ".join(sorted(g.art.unique()))])
    print("Die Objekte:")
    print(tabelle(ob, ["Objekt", "Bauperiode", "Zeilen", "m2", "Zellen", "Arten"]))
    print()

    zeilen = []
    summe = defaultdict(float)
    je_bp = defaultdict(lambda: defaultdict(float))
    ges = [defaultdict(float) for _ in range(6)]
    makro = defaultdict(list)
    for obj in sorted(alle.obj.unique()):
        z = ein_durchgang(alle, obj)
        for i, b in enumerate(z.pop("_bilanzen")):
            for m, v in b.items():
                ges[i][m] += v
        bp = alle[alle.obj == obj].bauperiode.iloc[0]
        for k, v in z.items():
            if v is None:
                continue
            if not k.startswith("mat") and not k.startswith("b_mat"):
                summe[k] += v
                je_bp[bp][k] += v
        je_bp[bp]["gebaeude"] += 1
        n = max(z["zellen"], 1)
        fl = max(z["flaeche"], 1e-9)
        makro["top1"].append(100*z["top1"]/n);      makro["b_top1"].append(100*z["b_top1"]/n)
        makro["top3"].append(100*z["top3"]/n);      makro["b_top3"].append(100*z["b_top3"]/n)
        makro["fl"].append(100*z["flaeche_top3"]/fl)
        makro["b_fl"].append(100*z["b_flaeche_top3"]/fl)
        for k in ("mat_flaeche", "mat_volumen", "b_mat_flaeche", "b_mat_volumen"):
            if z[k] is not None:
                makro[k].append(z[k])
        zeilen.append([
            obj, z["zellen"], z["kalt"],
            f"{100*z['top1']/n:.0f}%", f"{100*z['b_top1']/n:.0f}%",
            f"{100*z['top3']/n:.0f}%", f"{100*z['b_top3']/n:.0f}%",
            f"{100*z['flaeche_top3']/fl:.0f}%", f"{100*z['b_flaeche_top3']/fl:.0f}%",
            pz(z["mat_flaeche"]), pz(z["b_mat_flaeche"]),
            pz(z["mat_volumen"]), pz(z["b_mat_volumen"]),
        ])
    kopf = ["Objekt", "Zellen", "kalt", "top1", "Bas", "top3", "Bas",
            "Fl.top3", "Bas", "Mat-Fl", "Bas", "Mat-Vol", "Bas"]
    print("Modell gegen Basislinie, jede Spalte 'Bas' ist die Basislinie daneben:")
    print(tabelle(zeilen, kopf))

    n = max(summe["zellen"], 1)
    fl = max(summe["flaeche"], 1e-9)
    print(f"\nGesamt: {int(summe['zellen'])} Zellen aus {alle.obj.nunique()} Durchgaengen, "
          f"davon {int(summe['kalt'])} ohne Entsprechung im Training\n")
    verg = [
        ["top-1 Aufbau", f"{100*summe['top1']/n:.0f}%", f"{100*summe['b_top1']/n:.0f}%"],
        ["top-3 Aufbau", f"{100*summe['top3']/n:.0f}%", f"{100*summe['b_top3']/n:.0f}%"],
        ["Nettoflaeche in top-3", f"{100*summe['flaeche_top3']/fl:.0f}%",
         f"{100*summe['b_flaeche_top3']/fl:.0f}%"],
        ["Materialbilanz, Flaeche", pz(uebereinstimmung(ges[1], ges[0])),
         pz(uebereinstimmung(ges[2], ges[0]))],
        ["Materialbilanz, Volumen", pz(uebereinstimmung(ges[4], ges[3])),
         pz(uebereinstimmung(ges[5], ges[3]))],
    ]
    print(tabelle(verg, ["Mass", "Modell", "Basislinie"]))

    # Gepoolt dominieren die grossen Gebaeude. Beim Mittel ueber die Durchgaenge
    # zaehlt jedes Gebaeude als ein Fall, und darum geht es bei LOBO.
    def mw(k):
        v = makro[k]
        return f"{sum(v)/len(v):.0f}%" if v else "-"
    print(f"\nMittel ueber die {alle.obj.nunique()} Durchgaenge "
          f"(jedes Gebaeude zaehlt gleich viel):")
    print(tabelle([
        ["top-1 Aufbau", mw("top1"), mw("b_top1")],
        ["top-3 Aufbau", mw("top3"), mw("b_top3")],
        ["Nettoflaeche in top-3", mw("fl"), mw("b_fl")],
        ["Materialbilanz, Flaeche", mw("mat_flaeche"), mw("b_mat_flaeche")],
        ["Materialbilanz, Volumen", mw("mat_volumen"), mw("b_mat_volumen")],
    ], ["Mass", "Modell", "Basislinie"]))

    print("\nNach Bauperiode (die Gebaeudezahl begrenzt, was hier messbar ist):")
    bz = []
    for bp in sorted(je_bp):
        z = je_bp[bp]
        n = max(z["zellen"], 1)
        bz.append([bp, int(z["gebaeude"]), int(z["zellen"]), int(z["kalt"]),
                   f"{100*z['top1']/n:.0f}%", f"{100*z['b_top1']/n:.0f}%",
                   f"{100*z['top3']/n:.0f}%", f"{100*z['b_top3']/n:.0f}%",
                   f"{100*z['flaeche_top3']/max(z['flaeche'],1e-9):.0f}%"])
    print(tabelle(bz, ["Bauperiode", "Geb", "Zellen", "kalt",
                       "top1", "Bas", "top3", "Bas", "Fl.top3"]))

    # Woran die Materialbilanz haengt: die groessten Abweichungen
    ist, mod = ges[3], ges[4]
    si, sm = sum(ist.values()) or 1.0, sum(mod.values()) or 1.0
    ab = sorted(((m, 100*mod.get(m, 0)/sm - 100*ist.get(m, 0)/si)
                 for m in set(ist) | set(mod)), key=lambda x: abs(x[1]), reverse=True)
    print("\nGroesste Abweichungen der Volumenbilanz (Modell minus gemessen, Prozentpunkte):")
    for m, v in ab[:8]:
        print(f"   {m:22s} {v:+6.1f}   gemessen {100*ist.get(m,0)/si:5.1f}%  "
              f"Modell {100*mod.get(m,0)/sm:5.1f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
