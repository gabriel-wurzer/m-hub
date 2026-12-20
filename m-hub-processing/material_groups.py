"""
material_groups.py — Katalogmaterial -> MDAB-Materialgruppe (bmg1..bmg9).

ZUORDNUNG VORLAEUFIG. Die neun MDAB-Gruppen stammen aus den m-dab-Basisdaten und
decken Wolfgangs Katalogvokabular nicht vollstaendig ab. Was keiner Gruppe
zugeordnet werden kann, faellt in Gruppe 0 ("Sonstige") und wird NICHT still auf
eine der neun verteilt. Die strittigen Faelle stehen unten in STRITTIG, je einer
mit Begruendung; sie werden vor Projektabschluss nicht mehr fachlich geprueft.

  python material_groups.py   gibt die strittigen Faelle als Liste aus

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

# Strittige Zuordnungen, einzeln begruendet. Diese Liste geht so in den Bericht:
# sie ist eine Entwurfsentscheidung von m-hub, keine fachliche Festlegung, und sie
# wird vor Projektabschluss NICHT mehr fachlich geprueft (Entscheidung Gabriel,
# 2026-12-20). Wer die Zahlen weiterverwendet, muss sie kennen.
STRITTIG = [
    ("Putz", 1, "Putz zaehlt zu Beton inkl. Estrich, weil Putz und Estrich dieselbe "
                "Bindemittelfamilie sind (Zement-/Kalkmoertel) und Estrich in den "
                "m-dab-Daten ausdruecklich in dieser Gruppe steht; es ist zugleich die "
                "massenstaerkste strittige Zuordnung."),
    ("Heraklith", 3, "Heraklith zaehlt zu Holz und nicht zu Mineralwolle, weil es eine "
                     "Holzwolle-Leichtbauplatte ist; das Bindemittel ist zwar mineralisch, "
                     "die Masse traegt aber die Holzwolle."),
    ("Ytong", 1, "Ytong zaehlt zu Beton inkl. Estrich, weil Porenbeton zementgebunden ist, "
                 "auch wenn er als Mauerwerk verbaut wird und damit ebenso gut zu "
                 "Ziegelmauerwerk passen koennte."),
    ("Blähbeton", 1, "Blaehbeton zaehlt zu Beton inkl. Estrich, weil Leichtbeton "
                     "zementgebunden ist."),
    ("Fliesenkleber", 1, "Fliesenkleber zaehlt zu Beton inkl. Estrich, weil es ein "
                         "Zementkleber ist."),
    ("Laminat", 3, "Laminat zaehlt zu Holz, weil die Traegerplatte ein Holzwerkstoff (HDF) "
                   "ist; die Deckschicht ist Kunstharz, traegt aber kaum Masse."),
    ("Kunststein", 9, "Kunststein zaehlt zu Sand, Kies, Stein, weil die Masse fast "
                      "vollstaendig Gesteinskoernung ist; das Zementbindemittel wuerde "
                      "auch Gruppe 1 rechtfertigen."),
    ("Schlacke", 9, "Schlacke zaehlt zu Sand, Kies, Stein, weil sie als mineralische "
                    "Schuettung verbaut ist, obwohl sie als Huettenprodukt kein "
                    "Naturgestein ist."),
    ("Schüttung", 9, "Schuettung zaehlt zu Sand, Kies, Stein, weil darunter im Katalog "
                     "mineralische Fuellungen zusammengefasst sind."),
    ("Aluminium", 0, "Aluminium bleibt in Sonstige, weil Gruppe 4 ausdruecklich 'Stahl' "
                     "heisst und nicht 'Metall'."),
    ("Kupfer", 0, "Kupfer bleibt aus demselben Grund in Sonstige wie Aluminium."),
    ("PVC", 0, "PVC bleibt in Sonstige, weil Gruppe 7 ausdruecklich 'Polystyrol' heisst; "
               "andere Polymere dort einzuordnen waere falsch."),
    ("Linoleum", 0, "Linoleum bleibt aus demselben Grund in Sonstige wie PVC; es ist "
                    "zudem ueberwiegend biogen (Leinoel, Korkmehl)."),
    ("Kautschuk", 0, "Kautschuk bleibt aus demselben Grund in Sonstige wie PVC."),
    ("Teppich", 0, "Teppich bleibt aus demselben Grund in Sonstige wie PVC."),
    ("Diverse Kunststoffe", 0, "Diverse Kunststoffe bleibt aus demselben Grund in "
                               "Sonstige wie PVC."),
    ("Bitumen", 0, "Bitumen bleibt in Sonstige, weil die neun m-dab-Gruppen keine "
                   "Abdichtungs- oder Bitumengruppe kennen."),
    ("Asphalt", 0, "Asphalt bleibt in Sonstige; seine Masse ist zwar ueberwiegend "
                   "Gesteinskoernung, das Bindemittel ist aber Bitumen."),
    ("Fliesen", 0, "Fliesen bleibt in Sonstige, weil es fuer Keramik keine m-dab-Gruppe "
                   "gibt."),
    ("Steinzeug", 0, "Steinzeug bleibt aus demselben Grund in Sonstige wie Fliesen."),
    ("Eternit", 0, "Eternit bleibt in Sonstige; Faserzement ist zementgebunden, die "
                   "Faserbewehrung macht die Zuordnung zu Gruppe 1 aber zweifelhaft."),
    ("Stroh", 0, "Stroh bleibt in Sonstige, weil die neun m-dab-Gruppen keine biogene "
                 "Daemmgruppe kennen."),
]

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


def _strittige_liste():
    """Die strittigen Zuordnungen als Liste, ein Satz je Fall — fuer den Bericht."""
    zeilen = ["Vorlaeufige Zuordnung Material -> MDAB-Materialgruppe: strittige Faelle",
              ""]
    for material, grp in [(m, g) for m, g, _ in STRITTIG]:
        assert GRUPPE.get(material, 0) == grp, \
            f"STRITTIG und GRUPPE widersprechen sich bei {material}"
    for i, (material, grp, satz) in enumerate(STRITTIG, 1):
        zeilen.append(f"{i:2}. {material} -> Gruppe {grp} ({GRUPPEN_NAME[grp]})")
        zeilen.append(f"    {satz}")
    return "\n".join(zeilen)


if __name__ == "__main__":
    print(_strittige_liste())
