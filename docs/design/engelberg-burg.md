# Engelberg und Burg (W9)

Status: **Plan freigegeben 2026-11-28** (Projektinhaber über den Koordinator). Entscheidungen:
- Auf dem Engelberg östlich der Altstadt steht eine **Stauferburg**, **bewohnt** (Burgherr, Wachen, Gesinde).
- Der **Engelbergturm** wird der **Bergfried** der Burg, an seiner echten Stelle.
- **Keine Zugbrücke** (Tor mit Fallgatter).
- Das Wappen der Burg ist ein **Engel** (macht figuren an den Wappenröcken der Wachen).

Alles ist eigener Inhalt (ADR 0008); Lage und Gelände kommen aus den LGL-/OSM-Daten wie bei der Altstadt
(`leonberg-pipeline.md`), die Burg selbst ist frei gestaltet.

## 1. Lage

| | x (Ost) | z (Süd) | Höhe |
|---|---|---|---|
| Gipfel (481 m NHN) | +693 | −118 | +93,4 … +94,9 im Spiel |
| Engelbergturm (LoD2 `DEBW_001000623VB`, 49,6 m², 31,7 m) | +743 | −119 | Fuß +93,85 |
| Oberes Tor (Altstadt) | +94 | +54 | −3,5 |

Bisher endete das Gelände bei x = +1000, die Burg stand also nahe am Rand. Darum wächst das Gelände nach
Osten bis **x = +1500** (`config/leonberg.toml`: Grenzen je Seite statt `half_extent_m`; Höhenfeld 2500 × 2000 m
statt 2000 × 2000 m, ≈ 10 MB `.r16`). Die DGM1-/DOP-/LoD2-Kacheln reichen bis E 503000 (x = +1885); es war kein
Download nötig. Die Altstadt (`area.core`, ±350 m) bleibt gleich.

Im Umkreis von 50 m um den Gipfel sind 80 % des Geländes flacher als 8°, die Höhen liegen zwischen 89,4 und 94,9:
genug Platz für eine Kernburg von etwa 55 × 40 m mit einem Zwinger nach Osten, zum Grat hin.

## 2. Aufteilung in PRs

| PR | Inhalt | Sitzung |
|---|---|---|
| **W9-1** | Gelände nach Osten, Burgplateau mit Stützmauern, Burgweg mit Wegnetz, Rodung im Gipfelwald, Weinbergterrassen | welt |
| W9-2 | Burg außen: Ringmauer (wie `citywall`), Zwinger, Tor mit Fallgatter (Mover `gate`), Bergfried 9 × 9 m mit Hocheingang, Palas-Hülle (wie `schloss_geometry` `Wing`), Nebengebäude | welt |
| W9-3 | Burg innen: Palas mit 2 Geschossen, Bergfried mit Verlies und Wehrplatte, Wachstube, Küche, Kapelle, Gesindehaus | welt |
| W9-4 | Leben: Freepoints (SIT, READ, COOK, SLEEP, SWEEP, REPAIR, PRAY, STAND), Wachgänge, Zonen | welt |
| – | Fernsicht (lod2-Häuser über 400 m hinaus; `view_distance` 400 m < 750 m bis zur Burg) | engine |
| – | NPC-Skripte: Burgherr, 6–8 Wachen, etwa 6 Gesinde; Patrouillen-Routinen prüfen | engine |
| – | Figuren: Burgherr, Wachen mit Wappenrock (Engel), Gesinde | figuren |

## 3. W9-1 im Einzelnen

Daten: `tools/worldgen/data/leonberg/engelberg.json`, Mechanik: `gothar_worldgen/engelberg.py`. Alles läuft in den
bekannten Schritten mit (`export-terrain`, `streetworks`, `assemble`, `waynet`); es gibt keinen eigenen Befehl.

### 3.1 Burgplateau
- Rechteck x 693 … 756, z −140 … −100: Kernburg 55 × 40 m (x 693 … 748) und Zwinger 8 m nach Osten (x 748 … 756).
- Das Gelände darin wird auf die mittlere Höhe (`y`: leer = Mittel) eingeebnet.
- Wo das Gelände außen mehr als `wallMinM` (0,4 m) tiefer liegt, trägt eine gemörtelte Stützmauer die Kante
  (Brüstung 0,6 m); wo es höher liegt, hält eine Mauer den Hang. Die Mauern kommen in
  `generated/retaining_walls.json` zu denen der Altstadt; `streetworks` baut sie (Muster der Stützmauern aus W6).
  Am Tor (`gate`, Westseite, ±3 m) bleibt die Lücke für den Burgweg. Die Ringmauer von W9-2 setzt auf diese Kante.
- Der Platz des Bergfrieds (9 × 9 m um x 743 / z −119) bleibt frei. Das LoD2-Modell des Engelbergturms fällt weg
  (`data/leonberg/buildings/DEBW_001000623VB.json`, `keep: false`).

### 3.2 Burgweg
- Vom Oberen Tor in einem Bogen über die Burghalde zum Nordhang, dort schräg hinauf, in einer **Kehre**
  (x 700, z −195) zurück und im Bogen zum Tor im Westen des Plateaus; etwa 0,83 km, 3,5 m breit, Kies (ein Landweg
  wie die Landstraßen vor der Mauer).
- Der untere Teil stammt aus einer Suche geringster Kosten auf dem Gelände (2-m-Raster; Steigung höchstens 11°,
  Querneigung und Kurven kosten, die stehenbleibenden Häuser vor dem Tor bleiben frei), geglättet; er folgt
  ungefähr der heutigen Unteren/Mittleren/Oberen Burghalde. Der obere Teil mit der Kehre ist von Hand gelegt
  (die Suche fand dort zwei enge Kehren dicht hintereinander). Die Punkte stehen fest in `engelberg.json`.
- Der Weg liegt quer eben, sein Längsprofil ist das über 20 m geglättete Gelände, begrenzt auf `maxDeg` (11°);
  daneben läuft das Gelände über `fadeM` (4 m) in den Hang aus. Spielfigur: Hang höchstens 50°, Stufe 0,4 m.
- Wegnetz: alle 8 m ein Punkt `WP_LEO_BURGWEG_NNN`, am Ende `WP_LEO_BURGWEG_PLATEAU` in der Mitte des Plateaus;
  der erste Punkt hängt am nächsten Punkt des Stadt-Wegnetzes vor dem Oberen Tor. Die Achsen des Burgwegs erzeugen
  keine eigenen Wegpunkte (`waynet: false`).
- Startpunkte: `START_LEO_BURGWEG` (vor dem Oberen Tor, Blick zum Engelberg), `START_LEO_BURGPLATEAU` (auf dem
  Plateau, Blick über die Stadt).

### 3.3 Gipfelwald und Rodung
- Der Gipfel liegt im OSM-Wald (r34231). Im Umkreis von `forestM` (150 m) um das Plateau pflanzt die Vegetation
  einzelne Bäume und Büsche (Schichten der Klasse `wald` für die Nähe), nicht die fernen Baumgruppen – auch jenseits
  von `umland.reachM`.
- **Rodung**: im Umkreis von `clearingM` (30 m) um das Plateau und entlang des Burgwegs steht nichts.

### 3.4 Weinbergterrassen
- Am Südwesthang (x 490 … 582, z −55 … 50; eigener Umriss – im OSM-Auszug gibt es am Engelberg keine Fläche
  `landuse=vineyard`) wird das Gelände in Stufen geschnitten: das über `smoothM` geglättete Gelände, gestuft alle
  `riseM` (2,0 m) entlang seiner Höhenlinien.
- Jede Stufe hält eine Trockenmauer (Stütze „hoch“, Gesicht zur unteren Terrasse). Außerhalb des Umrisses läuft das
  Gelände über `fadeM` aus; der Burgweg behält seinen Grund.
- Rebzeilen und Zugänge (Staffeln) folgen später.

## 4. Offene Punkte
- Rebzeilen-Modell und Weinberg-Staffeln (W9-1 nur Terrassen und Mauern).
- Fernsicht der Burg aus der Stadt (engine, parallel).
- Name der Burg und des Burgherrn (Projektinhaber).
