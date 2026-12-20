"""
run_vienna_materials.py — Apply-Stage ueber ALLE Wiener Gebaeude.

parametric_input.gpkg (164k) -> parametric_model -> apply_materials -> Materialbilanz
(Volumen + Masse) des Wiener Gebaeudebestands, gesamt und nach Bauperiode.

Die Bauperiode kommt aus building_period_prediction.csv.gz, demselben Schnappschuss,
den deploy.sh in die Datenbank laedt: bekannte Perioden der Stadt Wien haben darin
Vorrang (source=known_bp), der Rest ist geschaetzt (source=predicted / known_coarse).

STANDARDWERTE, NICHT GEEICHT: Geometriekonstanten und Rohdichten sind Richtwerte,
an keinem Wiener Bestand kalibriert. Das Ergebnis ist eine Groessenordnung.

  python run_vienna_materials.py              nur Bericht
  python run_vienna_materials.py --schreiben  zusaetzlich die beiden CSV fuer die DB
"""
import csv
import gzip
import os
import sys
import time
from collections import defaultdict

import geopandas as gpd
import pandas as pd

import apply_materials as am
import material_groups as mg
import parametric_model as pm

SRC = "../data/parametric_input.gpkg"
PRED = "../m-hub-db/building_period_prediction.csv.gz"
OUT_GEB = "../m-hub-db/building_materials_model.csv.gz"
OUT_BP = "../m-hub-db/material_model_by_period.csv.gz"

# known_coarse heisst: die Grobklasse der Stadt Wien ist bekannt, die Feinklasse
# hat das Modell gesetzt. Das ist weder ganz bekannt noch ganz geschaetzt und
# wird deshalb eigens ausgewiesen statt in einen der beiden Toepfe gefaltet.
QUELLE = {"known_bp": "bekannt", "known_coarse": "grob bekannt", "predicted": "geschaetzt"}

schreiben = "--schreiben" in sys.argv

t0 = time.time()
gdf = gpd.read_file(SRC)
print(f"gelesen: {len(gdf):,} Gebaeude in {time.time()-t0:.1f}s")

# --- Bauperiode aus dem Vorhersage-Schnappschuss ---------------------------
pred = pd.read_csv(PRED, dtype={"bw_geb_id": str})
pred = pred[["bw_geb_id", "bp5_final", "source"]].rename(columns={"bp5_final": "bp5"})
gdf["bw_geb_id"] = gdf["bw_geb_id"].astype(str)
vorher = len(gdf)
gdf = gdf.merge(pred, on="bw_geb_id", how="left")
ohne = int(gdf["bp5"].isna().sum())
if ohne:
    raise SystemExit(f"{ohne} Gebaeude ohne Bauperiode-Vorhersage — Schnappschuss passt "
                     f"nicht zum GeoPackage, bitte zuerst rollout_hier.py neu laufen lassen.")
assert len(gdf) == vorher, "Vorhersage-Schnappschuss hat doppelte bw_geb_id"
gdf["bp_code"] = gdf["bp5"].astype(int)
gdf["bp_quelle"] = gdf["source"].map(QUELLE)
assert gdf["bp_quelle"].notna().all(), "unbekannter source-Wert im Schnappschuss"

# Gegenprobe: wo die Stadt Wien eine Periode kennt, muss die Vorhersage sie uebernehmen.
alt = gdf["bp"].map(pm.collapse_bp).astype(int)
bekannt = gdf["source"] == "known_bp"
abweichung = int((alt[bekannt] != gdf.loc[bekannt, "bp_code"]).sum())
print(f"Bauperiode: {gdf['bp_quelle'].value_counts().to_dict()}"
      f" | Abweichung bei bekannten: {abweichung}")

t1 = time.time()
para = pm.compute_parametric(gdf, group_col="bw_geb_id",
                             period_col="bp_code", height_col="maxhoehe")
print(f"parametrik: {len(para):,} Zeilen in {time.time()-t1:.1f}s")

quelle_je_geb = dict(zip(gdf["bw_geb_id"], gdf["bp_quelle"]))
code_je_geb = dict(zip(gdf["bw_geb_id"], gdf["bp_code"]))

t2 = time.time()
total_vol = defaultdict(float)
period_mass = defaultdict(float)             # Masse [kg] je Bauperiode
elem_mass = defaultdict(float)               # Masse [kg] je (Ort, Art) — Diagnose
bp_mat = defaultdict(lambda: [0.0, 0.0])     # (bp5, material) -> [m3, kg]
zeilen = []                                  # je Gebaeude: eine Zeile fuer die DB
DENS = am.DENSITY
n = 0
for row in para.itertuples(index=False):
    r = row._asdict()
    n += 1
    bp = r["bauperiode"]
    geb = r["group_id"]
    code = code_je_geb[geb]
    vol = am.apply_building(r)
    gruppen = [0.0] * 10
    v_ges = 0.0
    for material, v in vol.items():
        kg = v * DENS.get(material, am.DENSITY_DEFAULT)
        total_vol[material] += v
        period_mass[bp] += kg
        gruppen[mg.gruppe(material)] += kg / 1000.0     # Tonnen
        v_ges += v
        e = bp_mat[(code, material)]
        e[0] += v
        e[1] += kg
    if schreiben:
        zeilen.append([geb, code, quelle_je_geb[geb], round(v_ges, 3)]
                      + [round(gruppen[i], 3) for i in range(1, 10)]
                      + [round(gruppen[0], 3)])
    for ort, art, area in am.ort_split(r):              # nur noch Bauteil-Diagnose
        if area <= 0:
            continue
        T = r["wall_thickness_m"] if art == "AW" else am.catalog_T(bp, ort, art)
        for material, t in am.element_profile(bp, ort, art, float(T)):
            elem_mass[(ort, art)] += t * area * DENS.get(material, am.DENSITY_DEFAULT)
    for typ, material, dicke, area in am.iw_split(r):
        if area > 0:
            elem_mass[("IW", typ)] += dicke * area * DENS.get(material, am.DENSITY_DEFAULT)
print(f"apply: {n:,} Gebaeude in {time.time()-t2:.1f}s "
      f"({len(am._profile_cache)} gecachte Element-Profile)")

total_mass = am.mass(total_vol)
tot_kg = sum(total_mass.values())
tot_m3 = sum(total_vol.values())

print("\n" + "=" * 66)
print("MATERIALBILANZ WIENER GEBAEUDEBESTAND  (Modell, Standardwerte, nicht geeicht)")
print("=" * 66)
print(f"Gesamt: {tot_kg/1e9:.1f} Mio t   /   {tot_m3/1e6:.1f} Mio m3")

print("\nMaterialien nach Masse:")
for mat, kg in sorted(total_mass.items(), key=lambda x: x[1], reverse=True):
    print(f"  {kg/1e9:7.2f} Mio t  {100*kg/tot_kg:4.1f}%  {mat}"
          f"  [{mg.GRUPPEN_NAME[mg.gruppe(mat)]}]")

print("\nMasse nach Materialgruppe (MDAB):")
gr_kg = defaultdict(float)
for mat, kg in total_mass.items():
    gr_kg[mg.gruppe(mat)] += kg
for grp in list(range(1, 10)) + [0]:
    kg = gr_kg.get(grp, 0.0)
    print(f"  {grp}  {kg/1e9:7.2f} Mio t  {100*kg/tot_kg:4.1f}%  {mg.GRUPPEN_NAME[grp]}")

print("\nMasse nach Bauperiode:")
for bp, kg in sorted(period_mass.items(), key=lambda x: x[1], reverse=True):
    print(f"  {kg/1e9:7.2f} Mio t  {100*kg/tot_kg:4.1f}%  {bp}")

print("\nMasse nach Bauteil (Ort, Art) — Diagnose Aufblaehung:")
for (ort, art), kg in sorted(elem_mass.items(), key=lambda x: x[1], reverse=True):
    print(f"  {kg/1e9:7.2f} Mio t  {100*kg/tot_kg:4.1f}%  {ort} {art}")

deflt_kg = sum(kg for mat, kg in total_mass.items() if mat not in am.DENSITY)
print(f"\nMasse aus Dichte-Default (Abdeckungscheck): {100*deflt_kg/tot_kg:.1f}%")

if not schreiben:
    print("\n(ohne --schreiben: nichts in die CSV geschrieben)")
    raise SystemExit(0)


def _gz_schreiben(pfad, kopf, daten):
    """Atomar: erst .tmp, dann os.replace — ein halber Export laedt sonst halb."""
    vor = pfad + ".tmp"
    with gzip.open(vor, "wt", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(kopf)
        w.writerows(daten)
    os.replace(vor, pfad)
    print(f"geschrieben: {pfad}  ({len(daten):,} Zeilen, "
          f"{os.path.getsize(pfad)/1e6:.1f} MB)")


_gz_schreiben(OUT_GEB,
              ["bw_geb_id", "bp5", "bp_quelle", "volumen_m3"]
              + [f"mmg{i}" for i in range(1, 10)] + ["mmg_sonstige"],
              zeilen)

_gz_schreiben(OUT_BP, ["bp5", "material", "gruppe", "volumen_m3", "masse_t"],
              [[code, material, mg.gruppe(material), round(v, 3), round(kg / 1000.0, 3)]
               for (code, material), (v, kg) in sorted(bp_mat.items())])
