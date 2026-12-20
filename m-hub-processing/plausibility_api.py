"""
plausibility_api.py — kleiner HTTP-Service fuer den Plausibilitaetscheck.

POST /check  {period, floor_type, part_type, materials:[...] | layers:[{material,..}]}
  -> {stufe, label, detail, umgekehrt, referenz_n, gelesen_als?}
GET  /health -> {status, vocab}
GET  /vocab  -> welche m-hub-Materialien der Katalog kennt, uebersetzt oder gar nicht

Nutzt material_markov.check() (Markov + Referenzbereich + Umkehr-Erkennung). Zero-deps
(nur stdlib), damit node-red ihn per http-request-Node aufrufen kann. Der erste Baustein
der Processing-Core; spaeter ggf. FastAPI, wenn Point-Cloud-Endpoints dazukommen.

Der Service spricht AUSSEN m-hubs Materialvokabular (MaterialType, 38 Werte) und
INNEN Wolfgangs Kategorie-Katalog (32 Begriffe). Seit der Kategorie-Umstellung tragen
beide fast dieselben Begriffe (Beton, Ziegel, Mineralwolle ...), die Uebersetzung ist
darum auf wenige Faelle geschrumpft. Frueher hiess die tragende Wand im Katalog "STB",
m-hub nur "Beton" -> Fehlalarm; mit dem neuen Katalog ist das weg.

Start:  cd m-hub-processing && python plausibility_api.py   (lauscht auf 127.0.0.1:8971)
"""
import itertools
import json
import base64
import importlib
import math
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import material_markov as mk

# --- Mapping Frontend-Enums -> Katalog (akzeptiert Kuerzel UND deutsche Enum-Werte) ---
ORT = {"KG": "KG", "Kellergeschoss": "KG",              # FloorType -> Katalog-Ort
       "RG": "RG", "Regelgeschoss": "RG",
       "D": "DG", "Dach": "DG", "DG": "DG"}
ART = {"IW": "IW", "Innenwand": "IW",                   # PartType -> Katalog-Art
       "AW": "AW", "Außenwand": "AW",
       "BW": "AW", "Brandwand": "AW",
       "BA": "FB", "Bodenaufbau": "FB",
       "DA": "D", "Dachaufbau": "D",
       "KS": "AW", "Kniestock": "AW",
       "A": "AW", "Attika": "AW"}
BP = {"unbekannt": "unbekannt", "vor 1919": "bis 1918", "bis 1918": "bis 1918",
      "1919-1944": "1919-1944", "1945-1979": "1945-1979", "1980-1999": "1980-1999",
      "nach 2000": "ab 2000", "ab 2000": "ab 2000"}

# --- m-hub MaterialType -> Katalogbegriffe (Kandidaten, bester gewinnt) ---
# Quelle links: m-hub-frontend/src/app/enums/material-type.enum.ts (38 Werte).
# Quelle rechts: mk.VOCAB aus Wolfgangs Kategorie-Katalog. Der traegt die m-hub-Begriffe
# fast direkt, darum bleiben nur die Faelle wo m-hub anders heisst als die Kategorie.
# Nicht gelistete gehen unveraendert durch; fehlt die Kategorie (Blei, Messing, Moertel,
# Papier), meldet der Check sie ehrlich als unbekannt.
from material_alias import ALIAS   # eigene Datei: Check und Nachtlauf uebersetzen gleich

# Nur fuer den /vocab-Report: m-hubs geschlossenes Materialvokabular.
MHUB_MATERIALS = [
    "Aluminium", "Asphalt", "Beton", "Bitumen", "Blähbeton", "Blei",
    "Diverse Kunststoffe", "Eternit", "Estrich", "Fliesen", "Fliesenkleber",
    "Glas", "Heraklith", "Holz", "Kautschuk", "Keramik", "Kupfer", "Laminat",
    "Linol", "Messing", "Mineralfaser", "Mineralwolle", "Mörtel", "Naturstein",
    "Papier", "Putz", "PVC", "Rigips", "Schlacke", "Schüttung", "Stahl",
    "Steinzeug", "Stroh", "Styropor", "Teppich", "Terrazzo", "Ytong", "Ziegel",
]


def translate(materials, bp, ort, art):
    """m-hub-Materialien -> die Katalog-Lesart, die das Modell am besten kennt.

    Bewertet wird vorwaerts UND rueckwaerts (max), sonst waehlt eine verkehrt
    eingegebene Wand eine beliebige Lesart und die Umkehr-Erkennung greift nicht
    mehr. Bei Gleichstand gewinnt der erste Kandidat, also die Hauptlesart.
    """
    lattice = [ALIAS.get(m, (m,)) for m in materials]
    best, best_score = None, -1.0
    for variant in itertools.product(*lattice):
        v = list(variant)
        score = max(mk.geomean(mk._step_probs(v, bp, ort, art)),
                    mk.geomean(mk._step_probs(v[::-1], bp, ort, art)))
        if score > best_score:
            best, best_score = v, score
    return best or list(materials)


def plausibility(period, floor_type, part_type, materials):
    bp = BP.get(period, period)
    ort = ORT.get(floor_type, floor_type)
    art = ART.get(part_type, part_type)
    gelesen = translate(list(materials), bp, ort, art)
    r = mk.check(gelesen, bp, ort, art)
    out = {
        "stufe": r["tier"],
        "label": r["label"],
        "detail": r["detail"],
        "umgekehrt": r["label"].startswith("vermutlich UMGEKEHRT"),
        "referenz_n": r["n_ref"],
    }
    if gelesen != list(materials):
        out["gelesen_als"] = gelesen
    return out


def vocab_report():
    """Welche m-hub-Materialien der Katalog direkt kennt, uebersetzt kennt, gar nicht."""
    direkt, uebersetzt, ohne = [], {}, []
    for m in MHUB_MATERIALS:
        treffer = [c for c in ALIAS.get(m, (m,)) if c in mk.VOCAB]
        if m in mk.VOCAB and m not in ALIAS:
            direkt.append(m)
        elif treffer:
            uebersetzt[m] = treffer
        else:
            ohne.append(m)
    return {"mhub": len(MHUB_MATERIALS), "katalog": len(mk.VOCAB),
            "direkt": direkt, "uebersetzt": uebersetzt, "ohne_entsprechung": ohne}


# --- Aufbauten-Katalog: typische Schichtfolgen je (Bauperiode, Ort, Art) ---------
# Das "errechnete Buch": pro Zelle die gemessenen typischen Aufbauten mit Anteil.
CAT_PERIOD_ORDER = ["bis 1918", "1919-1944", "1945-1979", "1980-1999", "ab 2000", "unbekannt"]
CAT_ORT_ORDER = ["KG", "RG", "DG"]
CAT_ART_ORDER = ["AW", "IW", "FB", "D"]
CAT_ORT_LABEL = {"KG": "Keller", "RG": "Regelgeschoss", "DG": "Dachgeschoss"}
CAT_ART_LABEL = {"AW": "Außenwand", "IW": "Innenwand", "FB": "Boden", "D": "Dach"}


def _cat_idx(order, v):
    return order.index(v) if v in order else len(order)


def _cat_grid():
    """Sinnvolle (Bauperiode, Ort, Art)-Zellen: KG/RG/DG mit AW/IW/FB, Dach nur DG."""
    for bp in CAT_PERIOD_ORDER:
        if bp == "unbekannt":
            continue  # keine Vorhersage ohne Periode
        for ort in CAT_ORT_ORDER:
            for art in ["AW", "IW", "FB"] + (["D"] if ort == "DG" else []):
                yield bp, ort, art


# Was in der Zelle wirklich steckt. "gemessen" ist dem Katalog aus den elf
# Vermessungen vorbehalten; die ab-2000-Referenz ist ein KI-Vorschlag und die
# Nutzerzeilen kommen aus dem Betrieb. Vorher trugen alle drei dasselbe Etikett.
QUELL_LABEL = {"vermessung": "gemessen", "nutzer": "nutzereingabe", "referenz": "referenz"}
QUELL_RANG = ["vermessung", "nutzer", "referenz"]


def _zellen_quellen(bp, ort, art):
    """Zeilenzahl je Quelle in dieser Zelle."""
    teil = mk.df[(mk.df.bauperiode == bp) & (mk.df.ort == ort) & (mk.df.art == art)]
    return {q: int(n) for q, n in teil.groupby("quelle").size().items()}


def _leitquelle(zellen_quellen):
    """Das Etikett der Zelle: die belastbarste Quelle, die sie tatsaechlich hat."""
    for q in QUELL_RANG:
        if zellen_quellen.get(q):
            return QUELL_LABEL[q]
    return "modell"


def catalog(k=3):
    """VOLLSTAENDIGER Aufbauten-Katalog: jede sinnvolle (Bauperiode, Ort, Art)-Zelle
    bekommt typische Aufbauten. Wo gemessen -> observed_top (quelle 'gemessen'),
    sonst fuellt das Markov-Modell per Backoff (quelle 'modell'). Das errechnete
    'Buch', das es als Referenz nirgends gibt. Basis fuer alle drei Ebenen (ganz
    Wien / eigener Bestand / einzelnes Gebaeude, gefiltert nach Bauperiode)."""
    # Vereinigung: das sinnvolle Grid PLUS jede tatsaechlich gemessene Zelle
    # (damit keine Messung verloren geht, z.B. seltene Ort/Art-Kombis).
    combos = set(_cat_grid())
    measured = mk.df.groupby(["bauperiode", "ort", "art"]).size().reset_index(name="n")
    for _, r in measured.iterrows():
        combos.add((r.bauperiode, r.ort, r.art))
    ordered = sorted(combos, key=lambda t: (_cat_idx(CAT_PERIOD_ORDER, t[0]),
                                            _cat_idx(CAT_ORT_ORDER, t[1]),
                                            _cat_idx(CAT_ART_ORDER, t[2])))
    cells = []
    for bp, ort, art in ordered:
        beobachtet = mk.observed_top_mit_quelle(bp, ort, art, k)
        zelle = _zellen_quellen(bp, ort, art)
        if beobachtet:
            tops = [(folge, anteil) for folge, anteil, _ in beobachtet]
            je_aufbau = [_leitquelle(q) for _, _, q in beobachtet]
            # Die Zelle traegt das Etikett dessen, was sie TATSAECHLICH ZEIGT.
            # Nach allen Zeilen der Zelle zu gehen hiesse: eine Vermessung
            # irgendwo darin macht auch einen Nutzeraufbau zu "gemessen".
            quelle = _leitquelle({q: 1 for _, _, qs in beobachtet for q in qs})
        else:
            tops = mk.predict(bp, ort, art, k)   # Modell fuellt die Luecke (Backoff)
            je_aufbau = ["modell"] * len(tops)
            quelle = "modell"
            zelle = {}
        if not tops:
            continue
        n_mess = int(sum(zelle.values()))
        cells.append({
            "bauperiode": bp, "ort": ort, "art": art,
            "ort_label": CAT_ORT_LABEL.get(ort, ort),
            "art_label": CAT_ART_LABEL.get(art, art),
            "quelle": quelle,
            "quellen": zelle,
            "n": n_mess,
            "aufbauten": [{"folge": mats, "anteil": round(float(share), 4), "quelle": q}
                          for (mats, share), q in zip(tops, je_aufbau)],
        })
    # _cat_grid liefert schon sortiert (Periode->Ort->Art)
    return {"cells": cells, "period_order": CAT_PERIOD_ORDER,
            "ort_order": CAT_ORT_ORDER, "art_order": CAT_ART_ORDER}


FILER = os.environ.get("SEAWEED_FILER_INTERNAL_URL", "http://seaweed-filer:8888")


def copy_filer(src, dst):
    """Datei im Filer kopieren, ohne sie ganz in den Speicher zu holen.

    Beim Inserieren wandern Medien als Kopie ans Inserat (Splats sind ein paar
    hundert MB). Ein Umweg ueber node-red wuerde die Datei komplett puffern,
    deshalb streamt der Processing-Dienst direkt von Filer zu Filer.
    """
    if not src.startswith("/") or not dst.startswith("/"):
        raise ValueError("src und dst muessen absolute Filer-Pfade sein")
    with urllib.request.urlopen(FILER + src, timeout=120) as quelle:
        laenge = quelle.headers.get("Content-Length")
        typ = quelle.headers.get("Content-Type") or "application/octet-stream"
        req = urllib.request.Request(FILER + dst, data=quelle, method="PUT")
        req.add_header("Content-Type", typ)
        if laenge:
            req.add_header("Content-Length", laenge)
        with urllib.request.urlopen(req, timeout=600) as antwort:
            antwort.read()
    return int(laenge) if laenge else None


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        pfad = self.path.rstrip("/")
        if pfad == "/reload":
            # Kontrollierter Neustand nach dem Nachtlauf: material_markov liest
            # beim Import, also laedt ein reload Katalog, Referenz und die frisch
            # geschriebenen Nutzerzeilen neu und baut die Uebergangstabellen auf.
            # Der HTTPServer bedient eine Anfrage nach der anderen, waehrend des
            # reloads liest also niemand mit.
            try:
                importlib.reload(mk)
                self._send(200, {"status": "ok", "zeilen": int(len(mk.df)),
                                 "quellen": {q: int(n) for q, n
                                             in mk.df.groupby("quelle").size().items()}})
            except Exception as e:
                self._send(500, {"error": str(e)})
            return
        if pfad == "/write":
            # Eine hochgeladene Datei (base64) in den Filer legen. Fuer Medien,
            # die erst am Inserat entstehen: Fotos und Zertifikate aus der
            # Wiederaufbereitung, die es am Gebaeude nie gab.
            try:
                n = int(self.headers.get("Content-Length", 0) or 0)
                data = json.loads(self.rfile.read(n) or b"{}")
                roh = data["data"]
                if "," in roh[:64] and roh[:5] == "data:":
                    roh = roh.split(",", 1)[1]
                inhalt = base64.b64decode(roh)
                ziel = data["dst"]
                if not ziel.startswith("/"):
                    raise ValueError("dst muss ein absoluter Filer-Pfad sein")
                req = urllib.request.Request(FILER + ziel, data=inhalt, method="PUT")
                req.add_header("Content-Type", data.get("mime") or "application/octet-stream")
                req.add_header("Content-Length", str(len(inhalt)))
                with urllib.request.urlopen(req, timeout=300) as antwort:
                    antwort.read()
                self._send(200, {"ok": True, "size": len(inhalt), "dst": ziel})
            except Exception as e:
                self._send(400, {"error": str(e)})
            return
        if pfad == "/copy-batch":
            # Mehrere Medien auf einmal, damit node-red keine Schleife braucht.
            try:
                n = int(self.headers.get("Content-Length", 0) or 0)
                data = json.loads(self.rfile.read(n) or b"{}")
                ergebnis = []
                for eintrag in data.get("items", []):
                    try:
                        groesse = copy_filer(eintrag["src"], eintrag["dst"])
                        ergebnis.append({"dst": eintrag["dst"], "ok": True, "size": groesse})
                    except Exception as e:
                        ergebnis.append({"dst": eintrag.get("dst"), "ok": False, "error": str(e)})
                self._send(200, {"results": ergebnis,
                                 "ok": all(r["ok"] for r in ergebnis) if ergebnis else True})
            except Exception as e:
                self._send(400, {"error": str(e)})
            return
        if pfad == "/copy":
            try:
                n = int(self.headers.get("Content-Length", 0) or 0)
                data = json.loads(self.rfile.read(n) or b"{}")
                groesse = copy_filer(data["src"], data["dst"])
                self._send(200, {"ok": True, "size": groesse})
            except Exception as e:
                self._send(400, {"error": str(e)})
            return
        if pfad != "/check":
            self._send(404, {"error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length", 0) or 0)
            data = json.loads(self.rfile.read(n) or b"{}")
            mats = data.get("materials")
            if not mats:
                mats = [l.get("material") for l in data.get("layers", []) if l.get("material")]
            self._send(200, plausibility(data.get("period", ""), data.get("floor_type", ""),
                                         data.get("part_type", ""), mats))
        except Exception as e:
            self._send(400, {"error": str(e)})

    def do_GET(self):
        p = self.path.rstrip("/")
        if p == "/health":
            # Nicht nur "der Prozess lebt". Ein gescheiterter /reload kann das
            # Modell halb geladen zuruecklassen; dann antwortet der Dienst zwar,
            # aber jeder Check scheitert. Das muss hier sichtbar werden, sonst
            # meldet compose stundenlang "healthy" auf einen toten Dienst.
            try:
                zeilen, vokabeln = int(len(mk.df)), len(mk.VOCAB)
                # Dass check() nicht wirft, belegt kein brauchbares Modell: auf
                # null Zeilen laeuft es anstandslos durch und antwortet Unsinn.
                # Also auf Substanz schauen.
                if zeilen == 0 or vokabeln == 0:
                    raise ValueError(f"Modell ist leer ({zeilen} Zeilen, {vokabeln} Materialien)")
                r = mk.check(["Putz", "Ziegel", "Putz"], "bis 1918", "RG", "AW")
                if r.get("tier") != 3 or not math.isfinite(r.get("fwd", float("nan"))):
                    raise ValueError(f"Referenzaufbau wird nicht mehr erkannt: {r}")
                self._send(200, {"status": "ok", "vocab": vokabeln, "zeilen": zeilen})
            except Exception as e:
                self._send(503, {"status": "modell nicht benutzbar", "error": str(e)})
            return
        if p == "/vocab":
            self._send(200, vocab_report())
            return
        if p == "/catalog":
            self._send(200, catalog())
            return
        self._send(404, {"error": "not found"})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    HOST = os.environ.get("PLAUSIBILITY_HOST", "127.0.0.1")   # Container setzt 0.0.0.0
    PORT = int(os.environ.get("PLAUSIBILITY_PORT", "8971"))
    v = vocab_report()
    print(f"plausibility-service on {HOST}:{PORT}  (POST /check, POST /copy, POST /reload, GET /health, GET /vocab, GET /catalog)")
    print(f"  Vokabular: {len(v['direkt'])} von {v['mhub']} m-hub-Materialien direkt im Katalog, "
          f"{len(v['uebersetzt'])} uebersetzt, {len(v['ohne_entsprechung'])} ohne Entsprechung")
    if v["ohne_entsprechung"]:
        print("  ohne Entsprechung: " + ", ".join(v["ohne_entsprechung"]))
    HTTPServer((HOST, PORT), Handler).serve_forever()
