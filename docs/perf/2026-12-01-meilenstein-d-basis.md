# Messung 2026-12-01 – Basis für Meilenstein D (Leistung)

Ausgangsmessung für `docs/modules/perf.md` „Plan Meilenstein D“: Wo steht Leonberg heute gegenüber der DoD
„Release-Build läuft stabil ≥ 60 FPS in der größten Welt auf Zielhardware“?

- **Build:** Preset `release` (RelWithDebInfo, ohne Zonen) für Bildzeiten, Ladezeit und Speicher; Preset `profile`
  (dasselbe mit `G7_PROFILING`, Tracy ohne Viewer) für die Zonen je System. Basis main `7d18407e`.
  Entwicklungs-Build mit `dev_mounts` (Modelle als `.glb` aus `assets/source`, nicht aus dem Paket).
- **Welt:** Leonberg aus dem Snapshot `leonberg-main/8612d763` (welt): Gelände 2500 × 2000 m (1280 Kacheln),
  9805 Vobs, davon 9228 gezeichnet, 685 Modelle (376 Häuser-Modelle), 223 Lichter, 9229 Kollisionskörper,
  42 NPCs. Dungeon-Ebene E7: `worlds/leonberg/dungeon/ebene_07.g7world` (138 Vobs, 28 Lichter, 10 Kreaturen).
- **Hardware:** NVIDIA GeForce RTX 3080 Laptop GPU (16 GB), 16 logische Kerne (Job-System 8 Threads), 32 GB RAM;
  1600 × 900, Fenster, VSync aus, Schatten an, Vorgabe-Einstellungen (`--no-user-config`).
- **Lauf:** `gothar --perf=<szenarien> --no-user-config --user-dir=<scratch> --perf-out=<ordner> --frames=40000`,
  je Uhrzeit 5 s Anlauf, dann 600 Bilder; Wetter fest mit `--weather=klar --exec=lock_weather(true)` bzw.
  `--weather=regen --exec=lock_weather(true)`. Zwei Läufe je Szenario (Werte unten: Lauf 1 / Lauf 2 bzw. Mittel),
  keine fremde GPU-Last (vorher 0 % Auslastung, P8). Parallel lief ein fremder CPU-Prozess des Projektinhabers
  (`reconstruct.py`).
- **Intel UHD:** *ausstehend.* Die Messung braucht eine Windows-GPU-Einstellung für eine Kopie von `gothar.exe`
  (Registry). Der Koordinator holt dafür die Zustimmung des Projektinhabers ein.

## Orte

| Ort | Szenario | Kamera | Hinweis |
|---|---|---|---|
| Marktplatz Tag | `markt` 10:00 | 10,8 / 1,8 / 7,7, Gier 30 | vorhanden |
| Marktplatz Nacht mit Regen | `markt` 21:00 mit `--weather=regen` (lokal als `markt_nacht`) | wie oben | Wetter per Startparameter (perf.toml kennt noch kein Wetter, MD0) |
| Burghof | `burghof` 10:00 und 21:00 | 702 / 95,6 / −121, Gier −90 | vorhanden |
| Wehrplatte des Bergfrieds, Blick ins Tal | `engelberg` 10:00 | 743 / 126 / −119, Gier 95 | vorhanden (Wehrplatte y 123,8) |
| Burgweg | `burgweg` 10:00 (**neu** in `perf.toml`) | 434,6 / 45,8 / −147,3 (WP_LEO_BURGWEG_050), Gier 124 | Blick hinab über Weinberge zur Stadt |
| Dungeon E7 | lokal `e7` mit `--world=…/ebene_07.g7world` | 61,5 / 1,6 / 43,5, Gier 180 | Seeufer, Kristalle, Wasser; perf.toml kennt noch keine Welt (MD0) |

## Bildzeit (Release, ms)

| Ort | Mittel | p99 | schlechtestes | GPU | Draws | Dreiecke | Lichter | NPCs sim./ges. |
|---|---|---|---|---|---|---|---|---|
| Marktplatz Tag | 4,57 / 4,56 | 6,87 / 6,62 | 9,3 | 3,9 | 992 | 1,60 M | 33 | 12 / 42 |
| Marktplatz Nacht, klar | 4,84 / 4,75 | 7,84 / 7,10 | 9,3 | 4,0 | 1012 | 1,71 M | 33 | 13 / 42 |
| Marktplatz Nacht, Regen | 4,70 / 4,39 | 7,07 / 6,06 | 7,8 | 4,2 / 4,0 (Regen 0,01) | 1004 | 1,72 M | 33 | 12 / 42 |
| Burghof 10:00 | 3,65 / 3,43 | 6,09 / 5,03 | 6,5 | 3,4 / 3,2 | 988 | 1,18 M | 37 | 12 / 42 |
| Burghof 21:00 | 3,53 / 3,41 | 5,61 / 5,17 | 6,8 | 3,4 / 3,1 | 958 | 1,18 M | 37 | 12 / 42 |
| Wehrplatte (Fernsicht) | 4,06 / 4,11 | 6,49 / 6,41 | **13,2** | 3,1 | **1343** | 1,02 M | 15 | 12 / 42 |
| Burgweg | 3,55 / 3,52 | 5,75 / 5,01 | 6,2 | 3,2 | 854 | 0,79 M | 0 | 0 / 42 |
| Dungeon E7 | 1,32 | 2,48 | 3,1 | 0,5 | 62 | 0,08 M | 17 | 10 / 10 |
| *Stress `markt_voll` (+60 NPCs)* | 4,73 | 7,29 | 11,4 | 4,5 | 2522 | 3,41 M | 33 | 32 / 102 |

GPU = Summe der Timer-Abfragen je Durchgang. Der Durchgang `scene` (Schattenkaskaden + Hauptpass) macht 85–95 %
davon aus (2,8–3,9 ms); Gras 0,23 ms (nur Burghof), Wasser 0,06–0,09, Bloom 0,10, Post 0,06, Regen 0,01 ms.

**Budget (16,6 ms bei 60 FPS) überall eingehalten:** schlechtestes p99 7,8 ms (Markt Nacht), schlechtestes
Einzelbild 13,2 ms (Wehrplatte, einmal in Lauf 1; Lauf 2 6,9 ms). Reserve gegenüber 60 FPS etwa Faktor 2 (p99) bis
3,5 (Mittel). Das GPU-Teilbudget (≤ 10 ms; Schatten ≤ 2,5, Hauptpass ≤ 5) hält ebenfalls.

## Teuerste Systeme (Profile-Build, ms je Bild, Mittel / p99)

| Zone | Markt 10:00 | Markt Nacht Regen | Burghof 10:00 | Wehrplatte | Burgweg | E7 |
|---|---|---|---|---|---|---|
| `Engine::frame` | 4,43 / 6,58 | 4,72 / 7,53 | 3,44 / 5,38 | 3,89 / 6,29 | 3,63 / 5,45 | 1,33 / 2,29 |
| `Engine::render` (inkl. Warten auf die GPU beim Tausch) | 4,06 | 4,31 | 3,18 | 3,61 | 3,44 | 1,28 |
| `render::scene` (Culling, Schatten, Hauptpass; CPU) | 2,19 / 3,18 | 2,32 / 3,62 | 0,76 / 1,16 | **1,95 / 2,67** | 1,39 / 1,93 | 0,13 |
| – `render::shadow cascade` (2,75 Kaskaden je Bild) | 0,63 / 1,33 | 0,71 / 1,64 | 0,31 | 0,22 | 0,18 | – |
| – `render::culling` | 0,10 | 0,11 | 0,02 | 0,09 | 0,09 | 0,00 |
| – `render::terrain` | 0,08 | 0,08 | 0,08 | 0,13 | 0,09 | – |
| `Engine::fixedUpdate` (je Bild; ~0,27 Schritte je Bild) | 0,19 / 1,10 | 0,22 / 1,10 | 0,13 / 0,90 | 0,14 / 0,94 | 0,04 | 0,02 |
| – `creatures (ai, animation)` | 0,11 | 0,14 | 0,08 | 0,09 | 0,00 | 0,01 |
| `render::figures` + `figure poses` | 0,16 | 0,15 | 0,19 | 0,12 | 0,00 | 0,03 |
| `audio`, `ui` | 0,05 | 0,05 | 0,04 | 0,04 | 0,04 | 0,02 |

- **Die GPU bestimmt die Bildzeit** (GPU 3,1–4,2 ms bei 3,4–4,8 ms Bild). Auf der CPU ist der größte Posten das
  Vorbereiten und Absenden des Szene-Durchgangs (`render::scene`), am meisten auf dem Markt (viele Häuser nah,
  Schatten) und auf der Wehrplatte (Fernsicht: 1343 Draws, Fern-Raster).
- Simulation ist klein: ein fester Schritt kostet je nach Ort 0,15–0,8 ms (p99 ~1,1 ms, KI und Animation mit dem
  Job-System). Skripte, Physik, KI-Wahrnehmung liegen unter 0,05 ms je Bild.
- **E7** (kleine Welt) ist mit 1,3 ms trivial; dort ist die Bildzeit fast nur fester Aufwand (Post, Tausch).

## Ladezeit Leonberg (Start bis erstes Bild, Release, ms)

| Phase | kalt (erster Lauf nach dem Bauen) | warm (Lauf 1 / 2 / 3) |
|---|---|---|
| assets (VFS, Asset-Manager) | 188 | 75 / 73 / 76 |
| scripts (fertig nach) | 659 | 443 / 469 / 502 |
| window, OpenGL | 320 | 282 / 299 / 350 |
| shaders | 61 | 24 / 23 / 22 |
| scene rendering | 83 | 33 / 34 / 33 |
| world file (read, parse; 2,4 MB JSON) | 137 | 141 / 165 / 156 |
| world (vobs, waynet, terrain) | 354 | 314 / 358 / 339 |
| **houses and models** (Instanzen, Kollision; 685 Modelle als `.glb`) | **2584** | 642 / 742 / 725 |
| **figures and clips** (`world_loaded`) | **1760** | 1110 / 1086 / 1243 |
| – davon Teile / Bilder / GPU-Upload / Zusammenbau / Rest | 670 / 285 / 216 / 62 / 505 | 184 / 257 / 212 / 61 / 378 |
| **erstes Bild** | **6608** | **3512 / 3720 / 4005** |
| models settled | = erstes Bild | = erstes Bild |

- Alles wird vor dem ersten Bild geladen (synchron); danach lädt nichts mehr nach (`models settled` = erstes Bild).
- Dungeon E7: erstes Bild nach 1,3 s (Welt 0,2 s).
- Kalt dominiert das Lesen der Häuser-Modelle (2,6 s), warm Figuren (1,1 s) und Häuser (0,7 s).
- **Nicht gemessen:** Ladezeit aus dem Paket (Preset `package`, `.g7pak` mit `.g7mesh`/`.g7skin`/`.g7anim`); der
  Wert für Spieler ist dieser (MD0).

## Speicher (Leonberg, Höchstwerte je Prozess)

| | Leonberg (alle Szenarien) | Dungeon E7 |
|---|---|---|
| Arbeitsspeicher (Working Set, Spitze) | 1,8–1,9 GB | 0,34 GB |
| Privater Speicher (Spitze) | 0,9–1,8 GB (je nach Lauf, Spitze beim Laden) | 0,8 GB |
| Grafikspeicher (Windows-Zähler „GPU Process Memory – Dedicated Usage“) | **1,0–1,1 GB** | 0,35 GB |

Gemessen alle 0,5 s von außen (PowerShell, Zähler `\GPU Process Memory(pid_*)\Dedicated Usage`). Leonberg belegt
damit etwa 6 % des Grafikspeichers der RTX 3080 Laptop (16 GB) und liegt auch für 4-GB-Karten im Rahmen; Intel UHD
teilt sich den Arbeitsspeicher.

## Bewertung

- **DoD auf der RTX 3080 Laptop heute erfüllt** – mit großer Reserve (p99 ≤ 7,8 ms, Einzelbilder ≤ 13,2 ms bei
  16,6 ms Budget), auch nachts mit Regen, auf der Fernsicht von der Wehrplatte und mit 60 zusätzlichen NPCs.
- **Offen für die DoD:** Intel UHD (Zielwert ≥ 30 FPS bei 1280 × 720 und niedrigen Einstellungen, Entscheidung 1
  von 2026-11-07); frühere Werte (Überblick 22–25 ms) liegen knapp darunter bzw. darüber; damals ohne Fernsicht,
  Gras, Wasser und Burg. **Ausstehend.**
- **Nicht gemessen, aber für „stabil“ wichtig:** Ruckler beim Bewegen (Laufen und Fliegen durch die Stadt, Weltwechsel
  in den Dungeon und zurück); mit allem vorab geladen gibt es heute kein Nachladen unterwegs, aber Schatten-Kadenz,
  LOD-Wechsel und Figuren, die in die KI-LOD kommen, können Spitzen erzeugen. Ein Pfad-Szenario folgt in MD0.
- **Ladezeit** 3,5–4,0 s warm und 6,6 s kalt im Entwicklungs-Build. Sie wächst linear mit der Welt (alle Häuser,
  Kollision und Figuren vor dem ersten Bild).

Rohdaten (JSON, Logs) lokal unter dem Scratchpad der Sitzung engine2; Bilder der neuen Kamerapunkte (Burgweg, E7)
wurden nur zur Kontrolle gemacht.
