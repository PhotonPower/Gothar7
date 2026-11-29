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
| **W9-2** | Burg außen: Ringmauer (wie `citywall`), Zwinger, Tor mit Fallgatter (Mover `gate`), Bergfried 9 × 9 m mit Hocheingang, Palas-Hülle, Nebengebäude (`burg.py`) | welt |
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
- (Ohne Burg, bis W9-1:) Wo das Gelände außen mehr als `wallMinM` (0,4 m) tiefer liegt, trägt eine gemörtelte Stützmauer die Kante
  (Brüstung 0,6 m); wo es höher liegt, hält eine Mauer den Hang. Die Mauern kommen in
  `generated/retaining_walls.json` zu denen der Altstadt; `streetworks` baut sie (Muster der Stützmauern aus W6).
  Am Tor (`gate`, Westseite, ±3 m) bleibt die Lücke für den Burgweg. Seit W9-2 steht dort die Ringmauer (4.1).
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
- Rebzeilen seit W9-2 (Abschnitt 4.6); Zugänge (Staffeln) folgen später.

## 4. W9-2 Burg außen

Mechanik: `gothar_worldgen/burg.py`, Werte: `engelberg.json` „castle“. `streetworks` baut die Burg auf dem fertigen
Höhenfeld nach `generated/burg/` (eine `.glb` je Teil, Index `generated/burg_index.json`); `assemble` setzt die Teile
in die Gruppe `WORLDGEN_BURG` (Vobs `BURG_<TEIL>`), `waynet` übernimmt die Wegpunkte. Jedes Teil hat bis zu drei
Detailstufen (`_lod1`, `_lod2`, asset.md) und `COL_HULL_`-Kollision; die Texturkoordinaten kommen aus Weltmetern
(benachbarte Teile laufen durch). Alles eigene Arbeit (ADR 0008).

### 4.1 Plateaukante und Graben (Review W9-1)
- Statt der Stützmauern mit Brüstung steht die **Ringmauer** auf der Plateaukante, 0,15 m über die Kante hinaus; ihr
  Fuß reicht bis unter das Gelände davor. Die Stützmauern des Plateaus entfallen, sobald `castle` gesetzt ist.
- **Graben** (`plateau.ditch`): außen vor den Mauern liegt das Gelände an der Kante mindestens `dropM` (2,5 m) unter
  dem Hof und kommt über `widthM` (12 m) zum Hang zurück; am Grat im Osten wird daraus ein Halsgraben. Neben der
  Rampe des Burgwegs läuft der Graben über `roadFadeM` (5 m) aus: der Weg erreicht das Tor eben.
- **Wege über das Plateau** (`trimWays`): die OSM-Wege, die quer über die Kuppe liefen (Feldweg w13872828, Fußweg
  w22408136), enden `trimM` (6 m) vor dem Plateau bzw. neben dem Burgweg (nur bis `nearM`, 40 m, vor dem Plateau); Stücke unter `minPieceM` (15 m) fallen weg,
  ein Ende bis `joinM` (10 m) vom Burgweg schließt an ihn an. Der Weg von Westen führt so über den Burgweg durch das
  Tor in den Burghof.

### 4.2 Kehre (Review W9-1)
- Zwischen den Schenkeln der Kehre (`road.kehre.polygon`) wird die steile Böschung (etwa 30°) zur **Berme**: der
  untere Schenkel bekommt an seiner Bergseite eine Mauer, die die Berme hält (`share` 35 % des Höhenunterschieds
  über dem Weg), der obere an seiner Talseite eine Mauer mit Brüstung (0,6 m), die den Weg trägt; dazwischen fällt
  die Berme sanft (unter 15°) und läuft an den übrigen Seiten über `fadeM` in den Hang aus. Die Kronen sind über
  fünf Punkte geglättet. Die beiden Mauern kommen zu den Stützmauern (`kehre_*`, gemörtelt).

### 4.3 Ringmauer, Torhaus, Zwinger
- Ringmauer (`ring`, `ringWall` über `cityWall` aus `building_rules.json`): die Mechanik der Stadtmauer, 9 m über dem
  Hof, 2 m stark, Wehrgang 1,4 m hinter einer Brüstung von 1,1 m mit Zinnen (3 % fehlen), Bruchstein; **keine
  Flankentürme** (wie auf einer Stauferburg). Die Mauerstücke haben eine Stufe ohne Zinnen (`_lod1`).
- **Torhaus** im Westen (`gate`, x 693,85 / z −120): 8 × 8 m, 15 m hoch, Spitzbogen-Durchgang 3,6 m breit, Zeltdach,
  Buckelquader; innen die geöffneten Torflügel. Zu beiden Seiten führt eine Steintreppe innen an der Mauer auf den
  Wehrgang.
- **Fallgatter** (`portcullis`): eichene Stäbe mit Eisenspitzen und Querriegeln an der Feldseite des Durchgangs,
  Mover `gate` (`GATE_LEO_BURG_TOR`, offen); geöffnet hängen die Spitzen noch `showM` (1,2 m) in den Bogen, darunter
  bleiben 3,9 m frei. Hebel oder Winde folgen mit den Wachen (W9-4).
- **Zwinger** (`zwinger`): 6 m breit östlich der Kernburg, Mauer 4,5 m hoch und 1 m stark auf der Plateaukante; die
  **Zwingerpforte** (`posterns`, 1,6 × 2,4 m) in der Ostmauer der Kernburg nördlich des Bergfrieds.

### 4.4 Bergfried, Palas, Nebengebäude
- **Bergfried** (`keep`): 9 × 9 m, 32 m bis zur Oberkante der Zinnen, Mitte x 742,5 / z −119 (0,5 m westlich der
  Turmstelle, die Ostseite an der Innenkante der Ringmauer: der Wehrgang läuft dahinter frei durch). Buckelquader
  (eigene Textur `bossage`: große Quader mit Randschlag und rauem Buckel) auf einem geböschten Sockel, Schießscharten,
  Wehrplatte mit Zinnen. **Hocheingang** 9 m über dem Hof auf der Hofseite (Westen) mit hölzernem Austritt auf zwei
  Balken mit Streben und Geländer; der Weg hinauf und das Innere folgen in W9-3.
- **Palas** (`halls.palas`) an der Nordmauer: 32 × 12 m, Traufe 10 m, Satteldach 45°, Bruchstein, Erdgeschoss 4,5 m
  mit kleinen Fenstern und der Tür zum Hof, darüber Zwillingsfenster, Kamin. Auf der Mauerseite ohne Dachüberstand
  (der Wehrgang darunter bleibt frei).
- **Nebengebäude** an der Südmauer (je 8 m tief, Erdgeschoss Bruchstein, Obergeschoss Fachwerk mit Putz):
  **Wachstube** neben dem Tor, **Gesindehaus**, **Küche** (Kamin); **Kapelle** aus Bruchstein mit Apsis im Osten und
  Dachreiter. Alle sind geschlossene Hüllen mit Türen und Fenstern; die Räume folgen in W9-3.
- Der **Burghof** dazwischen (etwa 40 × 16 m) bleibt frei; der Punkt `WP_LEO_BURGWEG_PLATEAU` liegt in seiner Mitte.

### 4.5 Banner
- Textur von figuren (`assets/source/items/textures/heraldry/engelberg_banner.png`, #536): ein Tuch mit `alphaMode`
  MASK (Schwalbenschwanz), beidseitig, ohne Normal-Map, an einer Eisenstange mit zwei Haltern 0,4 m vor der Wand;
  Wind `hanging` (Stärke 0,15, Drehpunkt oben).
- Zwei Größen (`banners.sizes`: 2,0 × 4,0 und 1,2 × 2,4 m), fünf Stellen: über dem Tor (feldseitig), Bergfried West-
  und Südseite unter den Zinnen (aus der Stadt zu sehen), zwei an der Hofseite des Palas.

### 4.6 Rebzeilen (Review W9-1)
- Auf jeder Terrasse laufen Rebzeilen parallel zu der Trockenmauer, die sie hält: die erste `firstM` (1 m) hinter der
  Mauer, dann alle `rowM` (1,6 m), solange das Gelände auf der Höhe der Terrasse bleibt und `clearM` (0,8 m) vor der
  nächsten Mauer; je `stockM` (1,1 m) ein Rebstock mit Pfahl, dazwischen die Laubwand (0,45 … 1,35 m hoch,
  0,4 m breit). Etwa 70 Zeilen, 3,2 km, in Stücken von 32 m (`reben_<x>_<z>`, Deko ohne Kollision; Stufe 1 ohne
  Pfähle, Stufe 2 nur jeder dritte Stock).
- Keine Laub- oder Nadelbäume auf den Terrassen: der Umriss des Weinbergs gehört zur Rodung der Vegetation.

### 4.7 Wegpunkte (Vertrag mit engine für die Wachgänge)
- `WP_BURG_PATROL_RING_NN`: auf dem Wehrgang in der Mitte des Gangs, etwa alle 8 m und an jeder Ecke, von der einen
  Seite des Torhauses rundum bis zur anderen (das Torhaus selbst hat keinen Durchgang auf Wehrganghöhe), der Reihe
  nach verbunden; Blickrichtung entlang des Gangs.
- `WP_BURG_PATROL_ZWINGER_NN`: im Zwinger von Nord nach Süd.
- Verbindungen: je Treppe `WP_BURG_TREPPE_<1|2>_OBEN` (oberste Stufe) – `…_UNTEN` (am Fuß) – `…_HOF` (daneben im Hof)
  – `WP_BURG_HOF_TOR` (innen vor dem Torhaus) – `WP_LEO_BURGWEG_PLATEAU`; `WP_BURG_PFORTE_1_INNEN`/`_AUSSEN` von der
  Hofmitte durch die Zwingerpforte zum nächsten Zwinger-Punkt.
- Ein Autopilot (Hof – Treppe 1 – ganzer Wehrgang – Treppe 2 – Hof – Pforte – Zwinger und zurück) erreicht alle Punkte
  ohne Hänger und ohne Sturz.

## 5. Offene Punkte
- Weinberg-Staffeln (Zugänge zwischen den Terrassen).
- Zugang zum Hocheingang, Inneres (W9-3); Winde des Fallgatters (W9-4).
- Name der Burg und des Burgherrn: Burg Engelberg, Herr Konrad von Engelberg (Projektinhaber, Auftrag Burgbewohner
  2026-11-29); die Bewohner Teil 1 (ohne Innenräume) stehen in `docs/modules/ai.md` „Burg Engelberg“.
