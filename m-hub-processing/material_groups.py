"""
material_groups.py — Katalogmaterial -> MDAB-Materialgruppe (bmg1..bmg9).

ACHTUNG, ENTWURF: die neun MDAB-Gruppen stammen aus den m-dab-Basisdaten und
decken Wolfgangs Katalogvokabular nicht vollstaendig ab. Was keiner Gruppe
zugeordnet werden kann, faellt in Gruppe 0 ("Sonstige") und wird NICHT still auf
eine der neun verteilt. Die strittigen Zuordnungen sind unten einzeln begruendet
und gehoeren Wolfgang vorgelegt, bevor die Zahlen als geeicht gelten.

Gruppennamen (identisch zu MdabMaterialGroup im Frontend):
  1 Beton inkl. Estrich   2 Ziegelmauerwerk   3 Holz   4 Stahl   5 Glas
  6 Mineralwolle          7 Polystyrol        8 Gipsplatten, Gips
  9 Sand, Kies, Stein     0 Sonstige (nicht in den neun MDAB-Gruppen)
"""

GRUPPEN_NAME = {
    1: "Beton inkl. Estrich",
    2: "Ziegelmauerwerk",
    3: "Holz",
    4: "Stahl",
    5: "Glas",
    6: "Mineralwolle",
    7: "Polystyrol",
    8: "Gipsplatten, Gips",
    9: "Sand, Kies, Stein",
    0: "Sonstige",
}

# Materialien, die Wolfgangs Katalog und das Innenwand-Modell in apply_materials
# erzeugen koennen. Bewusste Entscheidungen, nicht Automatik:
#   Putz -> 1: derselbe Bindemittelfamilie wie Estrich (Zement-/Kalkmoertel);
#              Estrich steht in den MDAB-Daten ausdruecklich in Gruppe 1.
#   Ytong, Blaehbeton -> 1: Porenbeton bzw. Leichtbeton, Bindemittel Zement.
#   Fliesenkleber -> 1: Zementkleber.
#   Heraklith -> 3: Holzwolle-Leichtbauplatte, also Holz, nicht Mineralwolle.
#   Laminat -> 3: HDF-Traegerplatte, Holzwerkstoff.
#   Kunststein, Schlacke, Schuettung -> 9: mineralische Schuettungen/Kunststein,
#              Massenanteil ist Gesteinskoernung.
#   Aluminium, Kupfer -> 0: Metall, aber Gruppe 4 heisst ausdruecklich "Stahl".
#   PVC, Linoleum, Kautschuk, Teppich, Diverse Kunststoffe -> 0: Gruppe 7 heisst
#              ausdruecklich "Polystyrol", andere Polymere gehoeren nicht hinein.
#   Bitumen, Asphalt, Fliesen, Steinzeug, Eternit, Stroh -> 0: keine passende
#              MDAB-Gruppe. Lieber ausgewiesen als falsch einsortiert.
GRUPPE = {
    # 1 — Beton inkl. Estrich
    "Beton": 1, "STB": 1, "Leichtbeton": 1, "Betonfertigteil": 1, "Blähbeton": 1,
    "Ytong": 1, "Estrich": 1, "Putz": 1, "Putzträger": 1, "Fliesenkleber": 1,
    "Betonträger/Untezug": 1, "Unterzug": 1, "Stiegen": 1, "Stiegenhaus": 1,
    # 2 — Ziegelmauerwerk
    "Ziegel": 2, "Vollziegel": 2, "Wand": 2,
    # 3 — Holz
    "Holz": 3, "Holzschalung": 3, "Holztram": 3, "Holzträger": 3, "Sparren": 3,
    "Latten": 3, "Ziegellatten": 3, "Pfetten": 3, "Querpfetten": 3, "Längspfetten": 3,
    "Querbalken": 3, "Längsbalken": 3, "Bodensparren": 3, "Bodenbretter": 3,
    "Pfosten": 3, "Säulen": 3, "Dippelbaum": 3, "Dippelboden": 3, "Tramdecke": 3,
    "Wandverkleidung": 3, "Unterkonstruktion": 3, "Ausfachung": 3, "Ausspreizung": 3,
    "Aussteifung": 3, "Heraklith": 3, "Heraklith/Holz": 3, "Laminat": 3,
    # 4 — Stahl
    "Stahl": 4, "Stahlträger": 4, "IPE": 4, "IPE 140": 4, "IPE Träger": 4,
    "Rundeisen": 4, "Träger": 4, "Gitterträger": 4, "Metall": 4, "Blech": 4,
    "Blechdach": 4, "Trockenbauprofil": 4, "Blitzableiter": 4, "Dachrinne": 4,
    "Geländer": 4, "Geländersteher": 4, "Lawinengitter": 4,
    # 5 — Glas
    "Glas": 5, "Dachfenster": 5, "Dachlucke": 5,
    # 6 — Mineralwolle
    "Mineralwolle": 6, "Dämmung-weich": 6,
    # 7 — Polystyrol
    "Styropor": 7, "Dämmung-hart": 7,
    # 8 — Gipsplatten, Gips
    "Gips": 8, "Rigips": 8, "Rigipswand": 8,
    # 9 — Sand, Kies, Stein
    "Naturstein": 9, "Stein": 9, "Kunststein": 9, "Schüttung": 9, "Schlacke": 9,
}


def gruppe(material):
    """MDAB-Gruppennummer 1..9, sonst 0 (Sonstige)."""
    return GRUPPE.get(material, 0)
