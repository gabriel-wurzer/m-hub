# Wie gut ist die Bauperiode gedeckt? Eine Einschätzung

Stand 02.10.2026. Anlass: zwei Zahlen stehen gegeneinander. Auf dem Workshop-Poster waren
es 70+ Prozent Deckung, auf der Statistikseite der laufenden Plattform stehen 123.016
Gebäude unter "unbekannt". Beide stimmen, sie messen nur nicht dasselbe.

Alle Zahlen unten sind aus `data/mhub_wien.gpkg` (Stand 31.07.2026, 165.375 Gebäude) und
aus `m-hub-db/building_period_prediction.csv.gz` nachgerechnet, nicht aus der Oberfläche
abgelesen.

## Was bekannt ist

`bp_best_guess` ist das bekannte Label, Stefans deterministische Kollabierung des
`bp`-Felds. Der Wert 0 heißt: für dieses Gebäude ist keine Periode dokumentiert.

| Zählweise | bekannt | Anteil |
|---|---|---|
| nach Gebäuden | 42.359 von 165.375 | 25,6 % |
| nach Bruttogeschossfläche | 99,4 von 185,0 Mio m² | 53,7 % |
| nach umbautem Raum | 346,3 von 678,5 Mio m³ | 51,0 % |
| Gebäude über 2.000 m³ | 34.592 von 54.870 | 63,0 % |
| Gebäude über 5.000 m³ | 21.905 von 32.743 | 66,9 % |

Das ist der Kern: ein Viertel der Gebäude, aber die Hälfte der Substanz. Die bekannten
Perioden hängen an den großen Häusern, die unbekannten an Garagen, Schuppen und
Nebengebäuden. Für eine Materialbilanz ist die Zahl nach Volumen die ehrlichere, für eine
Aussage über einzelne Adressen die nach Gebäuden.

Dazu kommen 4.477 Gebäude (2,7 %), die sich über die Stadt-Wien-Typologie GEBAEUDETYPOGD
grob zuordnen lassen. Vorhergesagt werden die restlichen 118.539, also 71,7 Prozent.

## Woher die 70+ Prozent kommen

Drei Lesarten, und zwei davon ergeben eine Zahl über siebzig:

**Anteil, der vorhergesagt wird: 71,7 Prozent.** Das ist der Gegenwert zur Deckung, nicht
die Deckung. Wer die Zahl aus dem Zusammenhang nimmt, liest sie leicht falsch herum.

**Treffergenauigkeit des Modells: 72 Prozent bei drei Klassen** (balanced 53 %), so steht
es in `docs/bauperioden-vorhersage.md`. Nach der Vorhersage liegt für jedes Gebäude eine
Periode vor, und auf der Grobstufe stimmt sie in etwa drei von vier Fällen.

**Deckung nach Volumen: 51 bis 54 Prozent.** Die höchste Zahl, die man ehrlich als
"Deckung" bezeichnen kann, ohne zu filtern.

Siebzig Prozent Deckung nach Gebäuden gibt der Datensatz nicht her. Ich habe es mit
Größenschwellen und nach Nutzung durchgerechnet, der höchste Wert ist 67 Prozent bei
Gebäuden über 5.000 m³.

## Warum die Statistikseite "unbekannt" zeigt

Die Seite gruppiert nach `bp_best_guess` und beschriftet die 0 mit "unbekannt". Sie zieht
die Tabelle `building_period_prediction` nicht heran. Deshalb stehen dort 123.016 Gebäude
ohne Periode, obwohl für alle eine Vorhersage vorliegt, und deshalb sieht die Verteilung
unten im Bestand falsch aus: 12.147 Gebäude für 1945 bis 1979 kann für Wien nicht stimmen.

Das ist kein Rechenfehler, sondern eine fehlende Verknüpfung in der Auswertung. Es ist
derselbe offene Punkt, der in `project_bp_prediction` als nächster Schritt steht: eine
einzige Perioden-Geschichte, bekannt aus `bp_best_guess`, vorhergesagt aus `bp5`.

## Was davon nach außen darf

Nach außen taugt nur, was man in einem Satz verteidigen kann:

Für ein Viertel der Wiener Gebäude ist die Bauperiode dokumentiert, nach umbautem Raum ist
es die Hälfte. Für den Rest schätzt ein Modell, auf der Grobstufe bis 1918, Zwischenkrieg,
Nachkrieg, mit etwa drei Vierteln Treffern. Ab 1980 trägt die Feinstufe nicht, dafür fehlen
die Beispiele: 153 Gebäude mit Label 1980-1999 und acht ab 2000.

Was nicht nach außen darf: "70 Prozent Deckung" ohne Angabe der Zählweise, und jede Zahl
von der Statistikseite, solange sie die Vorhersage nicht einbezieht.
