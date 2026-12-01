# perf – Plan M17 (Profiling, Budgets, Job-System)

Stand: **Plan freigegeben** (Projektinhaber, 2026-11-07; alle Vorschläge übernommen). **Teil A umgesetzt:** Tracy 0.14 im Preset `profile` (ADR 0024 angenommen), Zonen je System (Spieler, Kreaturen, KI, Wahrnehmung, Wege, Animation, Kampf, Mobs, Skripte, Physik, Audio, UI, Culling, Schatten je Kaskade, Gelände, Figuren, Post, Welt laden), GPU-Zonen je Durchgang über `PassTimes`, Thread-Name der Asset-Arbeiter. Benutzen: `cmake --preset profile && cmake --build --preset profile`, `build/profile/game/gothar`, dann den Tracy-Viewer 0.14 (separat, nicht im Repo) verbinden; ohne Viewer misst Tracy nicht (on-demand). **Teil B umgesetzt:** `gothar --perf=<namen>|all` mit `assets/source/data/perf.toml` (markt, gasse, stube um 10:00 und 21:00; Stress `markt_voll` mit 60 NPCs mehr), Bericht `perf_<name>.json`, Ladephasen; erste Werte in `docs/perf/2026-11-07-erste-messung.md`. **Teil C umgesetzt: C1 Job-System (`core/Jobs.hpp`), C2 Animation parallel (C3/C4 entfallen); Teil D: KI-LOD-Obergrenze nach Anzahl umgesetzt.** **Meilenstein D:** Basis-Messung `docs/perf/2026-12-01-meilenstein-d-basis.md`, Plan (Teile MD0–MD6) im Abschnitt „Plan Meilenstein D“, freigegeben 2026-12-01 (Abnahme = MD0 + MD1 + MD6, Streaming danach); **MD0 umgesetzt** (`docs/perf/2026-12-01-md0-messung.md`).
Ziel (Meilenstein D): Release-Build stabil ≥ 60 FPS in der größten Welt (Leonberg) auf Zielhardware. Erst messen, dann
parallelisieren. Die Entscheidungen des Projektinhabers stehen am Ende, nummeriert.

## Ausgangslage
- **Hauptschleife** (`docs/02-architecture.md`) läuft auf einem Thread: fester Zeitschritt (Physik, Spieler, KI mit
  Wahrnehmung, Kreaturen und deren Animation, Skripte), dann Rendern (Culling, Schattenkaskaden, Gelände, Figuren,
  Post). Nebenläufig sind nur die Lade-Threads des `AssetManager`.
- **Profiling:** `G7_PROFILE_SCOPE` (`core/Profiler.hpp`) mit eingebautem Sammler je Frame, aus (`G7_PROFILING=OFF`).
  Es gibt nur 4 Zonen (frame, fixedUpdate, render, frameCap). Tracy ist in `05-build.md` für M17 vorgemerkt, ohne ADR.
- **Messen:** `--benchmark` (Testszene) und Kamerapositionen mit `--fly --cam` (Leonberg: Markt, Gasse, Kirche, Stube
  im Gasthaus, Überblick). Bekannte Zahlen: Leonberg-Überblick 23,5 ms (Debug), Marktplatz 2,05 ms GPU-Hauptpass
  (RTX 3080 Laptop, Release), Intel UHD Überblick 22–25 ms; Budgets für Inhalte in `render.md` „Leistungsbudgets“.
- **Schon vorhanden:** KI-LOD (`[ai] simulation_distance` 80 m), Figuren-Culling (`figure_distance` 150 m),
  Sichtbarkeits-Raster mit Multi-Draw, Lichtauswahl je Bild (E1), LOD statischer Modelle.

## Teil A – Tracy (ADR 0024 „Vorgeschlagen“)
- **Neue Abhängigkeit:** Tracy (BSD-3), vcpkg `tracy`. Sie braucht eine ADR; ADR 0024 entsteht mit Status
  „Vorgeschlagen“ im Teil-A-PR und wird vor der Umsetzung bestätigt.
- **Nur mit `G7_PROFILING=ON`** (eigenes Preset `profile`: Release mit Symbolen und Tracy). Normale Builds und das Paket
  bleiben ohne Tracy; die Makros sind dort leer wie heute (Entscheidung 2).
- **Abbildung:** `G7_PROFILE_SCOPE` → `ZoneNamedN`, `G7_PROFILE_FRAME` → `FrameMark`, Thread-Namen für
  Job-Arbeiter. GPU-Zonen (`TracyOpenGL`) in `render` für Schatten, Hauptpass, Post. Speicher-Zonen nur auf Wunsch.
- **Eingebauter Sammler bleibt** für das Overlay (F1) und für Tests ohne Tracy.
- **Zonen ergänzen** (je System eine bis drei): Physik-Schritt, Spieler, KI (Routinen, Wahrnehmung, Wege), Animation
  (Abtasten, Blenden, Skinning-Matrizen), Skripte, Audio, Culling, Schatten je Kaskade, Gelände, Figuren, UI, Post,
  Laden.

## Teil B – Budget je System und Messung in Leonberg
- **Budget bei 60 FPS (16,6 ms)**, festgelegt (Entscheidungen 1, 5):

  | System | CPU Hauptthread | Hinweis |
  |---|---|---|
  | Simulation gesamt | ≤ 4,0 ms | fester Schritt 60 Hz |
  | – Physik (Jolt) | ≤ 1,0 ms | |
  | – KI inkl. Wahrnehmung und Wege | ≤ 1,5 ms | 60 NPCs in Leonberg, davon ≤ 25 simuliert |
  | – Animation (alle Figuren) | ≤ 1,5 ms | nach Teil C parallel |
  | Skripte (Lua) | ≤ 0,5 ms | |
  | Culling und Draw-Listen | ≤ 1,0 ms | |
  | Audio, UI, Rest | ≤ 1,0 ms | |
  | GPU gesamt | ≤ 10 ms | Schatten ≤ 2,5, Hauptpass ≤ 5, Post ≤ 1 |

- **Mess-Szenarien** `gothar --perf=<name>` (Datei `assets/source/data/perf.toml`, eigene Szenen, keine Weltänderung):
  - **Markt:** Held am Marktbrunnen (`--cam=10.8,1.8,7.7`, Blick über den Platz), 10:00 Uhr, Händler aktiv.
  - **Gasse:** enge Gasse am Hang (`--cam=-76.8,-0.4,-135.3`), viele Häuser in der Nähe, Schatten.
  - **Stube:** im Gasthaus (`--cam=-89.7,1.4,27.0`), Innenraum, Fensterlichter, Herdfeuer, NPCs am Tisch.

  Je Szenario: 5 s Anlauf, dann 600 Bilder mit dem Helden an fester Stelle (gleiche Zufallszahlen). Ausgegeben werden
  p50/p95/p99 der Bildzeit und je Zone, GPU-Zeiten aus Timer-Abfragen, Draws, Dreiecke, Lichter, simulierte NPCs.
  Ergebnis als JSON (`perf_<szenario>.json`) und eine Zeile im Log.
- **Wo gemessen wird:** Release-Build, 1600×900, Schatten an, auf RTX 3080 Laptop und Intel UHD (Entscheidung 1).
  Ein CI-Lauf ist nicht vorgesehen (GPU-Zeiten in CI sind nicht vergleichbar). Ein Bericht je Messung kommt in
  `docs/perf/` (Datum, Hash, Hardware, Tabelle).
- **Ladezeit:** Start bis erstes Bild in Leonberg, aufgeteilt in Welt, Häuser, Figuren und Clips, Skripte. Diese
  Zahl entscheidet über `.g7skin`/`.g7anim` (siehe `release.md`, Teil D).
- **Umsetzung (Teil B):** `tools/perf` (EngineTool, siehe `tools.md`). Bericht `perf_<name>.json`: `scenario`,
  `build`, `renderer`, `resolution`, `profiling`, je Uhrzeit ein Eintrag in `runs` mit `frame` (average/p50/p95/p99/
  worst in ms), `zones` (Zeit je Bild als p50/p95/p99, Aufrufe je Bild; nur mit `G7_PROFILING`), `gpu_passes` (Mittel
  der geglätteten Timer-Abfragen), `gpu_total_ms`, `stats` (Draws, Dreiecke, Lichter je Bild, NPCs, simulierte NPCs im
  Mittel und maximal), dazu `load_phases` (Name, Dauer, Ende seit Start: assets, scripts, window/OpenGL, shaders,
  scene rendering, world file, world, houses and models, figures and clips, first frame, models settled).
  Abweichung vom Plan: Die Uhrzeiten eines Szenarios laufen im selben Prozess nacheinander (Zeitsprung, dann erneut
  Anlauf). Die Welt kommt aus `--world` (Standard Leonberg), nicht aus perf.toml.
- **Erweiterung MD0 (Meilenstein D, 2026-12-01):**
  - `weather` je Szenario: Wetterlage aus `data/weather.toml`, sofort gesetzt wie `--weather` (nasse Flächen) und
    gesperrt (`Engine::setWeatherSettled`); Vorgabe `"klar"`, `""` lässt das Wetter, wie es ist. Vorher lief der
    Wetterablauf mit festem Zufall – die Werte bis 2026-12-01 sind damit vergleichbar, aber nicht byte-gleich.
  - `world` je Szenario (VFS-Pfad): eine andere Welt als die gestartete ist ein **Weltwechsel** vor dem Szenario
    (`Engine::requestWorldChange`, erster Startpunkt), dessen Dauer im Bericht steht (`world_change_ms`, vom Auftrag
    bis zum fertigen Wechsel); Szenarien ohne `world` wechseln in die gestartete Welt zurück (ebenfalls gemessen).
    Perf-Läufe speichern dabei nicht automatisch (`game.autosave` aus).
  - **Pfad-Szenarien:** `path = [[x, y, z], …]` (mindestens zwei Punkte) und `speed` (m/s, Vorgabe 10): die freie
    Kamera fliegt die Punkte in Echtzeit ab und schaut entlang des Weges (`pitch` wie sonst, `yaw` und `cam` aus dem
    ersten Abschnitt bzw. Punkt; `Engine::placeFreeCamera`); ein Lauf je Uhrzeit vom ersten bis zum letzten Punkt,
    `frames` gilt dort nicht. Der Held bleibt am Start (`player`).
  - **Bericht:** `world`, `world_change_ms`, je Lauf `frames_over_budget` (Bilder über 16,7 ms), `path_m`, `memory`
    (`ram_mb` Working Set, `ram_peak_mb`, `ram_private_mb` aus `platform::processMemory()`; `vram_used_mb`/
    `vram_total_mb` der ganzen GPU aus `GL_NVX_gpu_memory_info`, `Device::memory()`, sonst `null`) und
    `large_models_without_lod2` (Modelle großer Instanzen ab `far_view_radius` ohne Stufe 2, nach Anzahl).
  - `--perf-size=WxH` (Vorgabe 1600x900) misst bei anderer Fenstergröße, z. B. 1920x1080 (Entscheidung D4).
  - Neue Szenarien: `markt_regen` (21:00, Regen), `e7` (Dungeon-Ebene 7), `flug_stadt` (Flug mit 30 m/s vom Westen
    über den Markt und den Burgweg zur Burg, ~1 km), `lauf_burgweg` (den Burgweg hinauf mit 7 m/s, ~830 m).

## Teil C – Job-System (Animation, KI, Culling)
**Wieder aufgenommen** (Projektinhaber 2026-11-25). Basis-Messung C0: `docs/perf/2026-11-26-jobs-basis.md`. Danach
kommen nur **C1** (Job-System) und **C2** (Animation: Abtasten je Schritt und Pose/Skinning-Palette je Bild). C3
(Culling, zusammen 0,2 ms) und C4 (Wahrnehmung, 0,035 ms je Schritt) entfallen, weil sich das Verteilen nicht lohnt.
Neu bewertet wird bei deutlich größerer Welt.

**Zurückgestellt** (Koordinator nach der ersten Messung, 2026-11-07): Alle Szenarien liegen weit im Budget (Markt p99
6,5 ms, Stress p99 10 ms bei 16,7 ms), das Job-System ist im Moment nicht nötig. Es kommt erst, wenn ein Szenario das
Budget reißt. Ebenso bleibt `.g7skin`/`.g7anim` nach Entscheidung 9 zurückgestellt (3,85 s Ladezeit sind in Ordnung).

- **C1 umgesetzt – eigenes, kleines System in `core`** (`g7/core/Jobs.hpp`, Einzelheiten in `core.md`): fester Pool
  aus `std::jthread` mit einer Warteschlange (Mutex + Bedingungsvariable). Keine Aufgaben-Graphen, kein Work-Stealing.
  Fremdbibliotheken (enkiTS, Taskflow) wären eine neue Abhängigkeit mit ADR; der Bedarf ist klein (Entscheidung 6).
  - `JobSystem(threads)`: Threads einschließlich des Aufrufers; 0 = automatisch (`autoThreads()`: Kerne − 1, höchstens
    8), 1 = alles seriell auf dem Aufrufer.
  - `parallelFor(count, chunk, fn(begin, end))`: jeder Index genau einmal in Stücken der Größe `chunk` (0 = etwa 4 je
    Thread); der Aufrufer rechnet mit; ein verschachtelter Aufruf (aus einem Job) läuft seriell; die erste Ausnahme
    eines Stücks wird nach dem Ende aller Stücke auf dem Aufrufer neu geworfen.
  - `JobGroup(jobs)` mit `run(fn)` und `wait()` (arbeitet mit, wirft die erste Ausnahme neu).
  - Tracy-Threadnamen `job worker 1` … `8`, Zone `job` je Job eines Arbeiters.
  - Die `Engine` besitzt eine Instanz (`Engine::jobs()`), Log-Zeile `jobs: N thread(s)` beim Start.
  - **Datenrennen:** Preset `tsan` (clang, `-fsanitize=thread`; nur unser Code ist instrumentiert, `tests/tsan.supp`
    unterdrückt nur Meldungen aus Jolt und SDL) und der Workflow `.github/workflows/tsan.yml` mit allen Tests außer den
    GPU-Tests. **Kein Pflichtcheck:** Er läuft nur nach einem Push auf `main` und auf Wunsch (`workflow_dispatch`),
    nicht bei Pull Requests.
- **Regeln:**
  - **Lua nur auf dem Hauptthread** (sol2 ist nicht thread-sicher). KI-Zustände und alles, was Skripte ruft, bleibt
    seriell. Parallel laufen nur reine Berechnungen.
  - **Determinismus:** Ergebnisse werden in fester Reihenfolge (nach ID) übernommen. Szenario-Tests mit festen
    Zufallszahlen müssen byte-gleich bleiben (heute: M9-, M11-, M15-Szenarien).
  - **Kein Schreiben in geteilte Daten** aus Jobs: jeder Job schreibt in sein eigenes Ergebnis-Feld, der Hauptthread
    verteilt.
- **C2 umgesetzt – Animation parallel** (`EngineCreatures.cpp`; Messung `docs/perf/2026-11-26-jobs-animation.md`:
  markt_voll Kreaturen 2,1 → 1,1 ms je Schritt, Pose/Palette 0,49 → 0,19 ms je Bild, zusammen etwa −1,3 ms je Bild):
  - `fixedUpdateCreatures` in drei Phasen: **1. seriell** je Kreatur KI, Befehle, Wege, Bewegungsabsicht und die
    Parameter des Animators (Lua, Physik); **2. parallel** je Figur `Animator::update` (Abtasten, Blenden), Pose,
    Look-At, Gesicht – nur in die eigenen Felder der Figur, die Clip-Events in `Creature::pendingEvents`;
    **3. seriell** in Kreatur-Reihenfolge die gesammelten Clip-Events (`creatureClipEvent`: Hand, Klang, Fußschritt,
    Zauber, Kampf, Skript) und danach die Root-Motion (mit Bodenstrahl).
  - **Geänderte Reihenfolge:** Clip-Events einer Kreatur kommen jetzt nach der KI *aller* Kreaturen dieses Schritts
    (vorher direkt nach ihrer eigenen); Look-At zielt von der Position vor der Root-Motion (nur bei Figuren ohne
    Kapsel ein Unterschied). Kein bestehender Szenario-Test hing daran.
  - **Pose je Bild:** `prepareCreaturePoses` vor den Schattenkaskaden – für jede Figur in der Hauptsicht oder in
    Schattenreichweite (eine Obermenge dessen, was `drawCreatures` zeichnet) parallel `computeFigurePose` (Pose
    zwischen den Schritten, Model-Space, Skinning-Palette), danach seriell die Morph-Gewichte an die GPU. Andere
    Figuren (Geist des Editors) holen ihre Pose wie bisher beim ersten Zeichnen.
  - **Der Held** (Spielfigur) bleibt ganz seriell.
  - Keine Zufallszahlen der Engine im parallelen Teil; das Gesicht blinzelt mit seinem eigenen Zufallsgenerator je
    Figur (xorshift, kein geteilter Zustand).
  - **Determinismus:** `tests/runtime/test_engine_jobs.cpp` – Lager mit Bewohnern, Kampf, Wolfsrudel und
    nur animierten Tieren, mit 1 und 4 Threads; `Engine::creatureDigest()` (Position, Drehung, Animationszustand,
    Posen, Gesicht, Kampf, LP, letzte Clip-Events) alle 30 Schritte byte-gleich.
- **Erste Kandidaten** (nach der Messung in Teil B, das Budget entscheidet):
  1. **Animation:** Abtasten und Blenden je Figur (Animator, Look-At, Gesicht) parallel. Clip-Events werden
     gesammelt und nach der Parallel-Phase in ID-Reihenfolge ausgelöst.
  2. **Wahrnehmung der KI:** Sicht-Strahlen und Hören je simuliertem NPC parallel; Jolt-Abfragen sind lesend
     thread-sicher. Die Ereignisse an Lua gehen danach seriell raus.
  3. **Culling:** Sichtbarkeits-Raster und Draw-Listen je Zelle parallel, Kaskaden der Schatten getrennt.
  4. Später: Pfadsuche (A*) je Anfrage, Partikel.
- **Anzahl Threads:** Kerne − 1, höchstens 8; `[jobs] threads` in `engine.toml` (Vorgabe 0 = automatisch, 1 = alles
  seriell für die Fehlersuche).
- **Tests:** `tests/core/test_jobs.cpp` (jeder Index genau einmal, Stückgrenzen, Ergebnisse in Index-Reihenfolge,
  1 Thread = seriell auf dem Aufrufer, verschachtelt, Ausnahmen, Gruppen, Belastung), `tests/runtime/test_engine.cpp`
  (`[jobs] threads`), `tests/runtime/test_engine_jobs.cpp` (C2: 1 und 4 Threads byte-gleich).

## Teil D – Optimieren nach Messung
**Umgesetzt:** KI-LOD mit Obergrenze nach Anzahl (`[ai] max_simulated`, 32; die nächsten zum Spieler bzw. zur Kamera,
NPCs im Kampf oder Dialog immer; `ai.md`). Messung vorher und nachher: `docs/perf/2026-11-07-ki-lod-obergrenze.md`.

Erst nach A–C, gezielt nach den Zahlen: Animations-LOD (ferne Figuren seltener abtasten, ADR 0019 sieht es vor),
Schattenkaskaden seltener für ferne Kacheln, Draw-Bündel, Ladezeit. Jede Änderung mit Messung vorher und nachher in
`docs/perf/`.

## Reihenfolge und Umfang
| Teil | Inhalt | Umfang |
|---|---|---|
| A | ADR 0024 Tracy, Preset `profile`, Zonen in allen Systemen | klein bis mittel |
| B | Budgets, `--perf`-Szenarien Markt/Gasse/Stube, Bericht, Ladezeit | mittel |
| C | Job-System in `core`, Animation, Wahrnehmung, Culling parallel | groß |
| D | Optimierungen nach Messung | offen |

A und B zuerst: Sie liefern die Zahlen, nach denen C priorisiert wird.

## Plan Meilenstein D (Plan freigegeben, Projektinhaber 2026-12-01; Entscheidungen am Ende des Abschnitts)
Auftrag des Projektinhabers (2026-12-01, über den Koordinator): Meilenstein D „Leistung“. DoD: **Release-Build läuft
stabil ≥ 60 FPS in der größten Welt auf Zielhardware.** Offener M17-Punkt: „Welt-Streaming in Zellen,
Ladezeiten-Optimierung“. Größte Welt: Leonberg (2500 × 2000 m Gelände, ~1400 Häuser, Burg auf dem Engelberg,
Fernsicht bis 1500 m, ~9800 Vobs). Phase 1 = messen und planen; Basis: `docs/perf/2026-12-01-meilenstein-d-basis.md`.

### Ausgangslage (Basis-Messung)
- **RTX 3080 Laptop, 1600 × 900, Release:** alle sechs Orte weit im Budget. Mittel 3,4–4,8 ms, p99 ≤ 7,8 ms
  (Marktplatz Nacht), schlechtestes Einzelbild 13,2 ms (Wehrplatte, einmal); Stress `markt_voll` p99 7,3 ms. Die GPU
  bestimmt die Bildzeit (3,1–4,2 ms, davon 85–95 % Schatten + Hauptpass). Auf der CPU sind `render::scene` (0,8–2,3 ms,
  Fernsicht 1,95 ms) und ein fester Schritt (0,15–0,8 ms, p99 ~1,1 ms) die größten Posten.
- **Speicher:** 1,8–1,9 GB Arbeitsspeicher, ~1,0 GB Grafikspeicher (6 % der Karte). Kein Engpass.
- **Ladezeit:** 3,5–4,0 s warm, 6,6 s kalt bis zum ersten Bild (Entwicklungs-Build mit `.glb`); alles wird vor dem
  ersten Bild synchron geladen: Häuser und Modelle 0,7 s (kalt 2,6 s), Figuren 1,1 s (kalt 1,8 s), Welt 0,5 s,
  Fenster/OpenGL 0,3 s.
- **Intel UHD:** nicht gemessen und **kein Ziel mehr** (Projektinhaber 2026-12-01, Entscheidung D4: Mindest-Hardware
  ist die RTX-Klasse; die Registry-Einstellung für die Messung wurde abgelehnt). Entscheidung 1 von 2026-11-07 gilt
  damit nur noch für die RTX 3080 Laptop.

### Wo das Budget gerissen wird
- **Bildzeit RTX 3080: nirgends.** Reserve etwa Faktor 2 (p99) bis 3,5 (Mittel). Die DoD ist dort heute schon
  erfüllt – für die gemessenen festen Orte.
- **Unbekannt und Risiko:**
  1. **1920 × 1080** (Entscheidung D4): nicht gemessen; die GPU bestimmt die Bildzeit, mit 44 % mehr Pixeln wird
     sie steigen, aber die Reserve ist groß.
  2. **Ruckler in Bewegung** („stabil“): nicht gemessen. Heute lädt unterwegs nichts nach, aber LOD-Wechsel,
     Schatten-Kadenz, NPCs, die in die KI-LOD kommen, und der Weltwechsel (Dungeon ↔ Leonberg, 3–4 s) können Spitzen
     über 16,6 ms erzeugen.
  3. **Ladezeit** hat kein Budget; sie wächst mit jedem Haus, jedem NPC und jeder Welt-Erweiterung linear, weil alles
     vor dem ersten Bild geladen wird. Budget (Entscheidung D3): Paket, warmer Start ≤ 2 s, kalter ≤ 4 s bis zum ersten
     Bild; Weltwechsel ≤ 1,5 s.
- Folgerung: **Streaming ist für Leonberg heute kein FPS-Thema, sondern eines der Ladezeit und des Wachstums.** Der
  Plan setzt deshalb zuerst die Messlücken (MD0) und die Ladezeit (MD1) um; die Abnahme von D ist MD0 + MD1 + MD6
  (Entscheidung D1). Streaming (MD2–MD4) folgt nach der Abnahme, wenn die Welt wächst, und ist so angelegt, dass
  Spielstand, KI, Skripte und das Weltformat unverändert bleiben. Die Abschnitte zum Streaming unten sind die Vorlage
  dafür.

### Grundsatz: Szene vollständig, Ressourcen in Zellen
- **Die Szene bleibt ganz geladen:** alle Vobs (EnTT), Wegnetz, Zonen, Trigger, Mobs, Lichter, Klänge, NPC-Zustände.
  Das sind Daten von wenigen MB, und an ihnen hängen Spielstand (Delta gegen die Datei, `VobId`), Skripte (Namen,
  `VobId`), KI-Routinen (Sprünge nicht simulierter NPCs, Mobs) und Trigger. Nichts davon muss „Zellen“ kennen.
- **Gestreamt werden nur Ressourcen der Darstellung und Kollision:** Render-Modelle in Detailstufe 0/1 (Geometrie
  und ihre Texturen), Figuren-Ressourcen (Teile, Bilder, Zusammenbau) und – nur falls MD1 es nötig macht – statische
  Kollisionskörper.
- **Immer geladen:** Gelände (Höhen 9,6 MB R16, Splat, Löcher; 1280 Kacheln mit Frustum-Culling – Streaming lohnt erst
  ab Welten über etwa 4096² Proben), die **Fern-Stufe** (LOD 2 aller großen Objekte ab `far_view_radius`, die die
  Fernsicht bis 1500 m ohnehin zeigt), Wasser, Lichter, Gras-Daten. Damit entstehen beim Nachladen **keine Löcher**:
  eine Zelle verfeinert sich von LOD 2 auf LOD 0/1; nur kleine Deko (unter 4 m) erscheint neu, und die liegt jenseits
  von 400 m ohnehin im Dunst bzw. unter `size_cull`. Was neu oder feiner erscheint, wird **weich eingeblendet**
  (Entscheidung D2; z. B. Dither-Überblendung über ~0,3 s im Shader), kein hartes Aufploppen.
- **Zellen:** 128 m über x/z (wie das Fern-Raster; Leonberg 20 × 16 = 320 Zellen, der Kern etwa 6 × 6). Zugeordnet
  wird nach der Mitte der Bounds; der Index entsteht zur Laufzeit aus der Szene (kein Feld im Weltformat). Ein Vob, der
  bewegt wird (Editor, Mover), wechselt die Zelle beim Neuaufbau des Rasters wie heute.
- **Ringe um die Kamera** (und den Helden, wenn die Kamera frei fliegt): Detail-Ring bis `view_distance` + 64 m
  (≈ 464 m, ~45 Zellen) laden, erst ab + 160 m entladen (Hysterese); Figuren-Ring `figure_distance` (150 m) + 30 m.
  Innen (Innenzone) reicht der Detail-Ring über die Hauszelle hinaus wie draußen, damit der Blick aus der Tür nichts
  vermisst.
- **Speicher-Obergrenze** statt fester Ringe als Rückfall: über `[stream] budget_mb` (Vorgabe 0 = unbegrenzt) wird
  zuerst das Fernste entladen. Auf der RTX 3080 wird das bei Leonberg nie greifen.

### Laden im Hintergrund
- **Lesen und Dekodieren** (`.g7mesh`/`.glb`, KTX2) auf den Arbeitern des `AssetManager` (heute 2) bzw. als Jobs
  (`core/Jobs.hpp`); kein Lua, keine Registry-Zugriffe (Regeln aus Teil C).
- **GPU-Upload auf dem Hauptthread mit Budget je Bild** (`[stream] upload_ms`, Vorschlag 1,5 ms bzw. 8 MB je Bild);
  Reihenfolge nach Abstand, im Sichtkegel zuerst; verlässt eine Zelle den Ring, bevor sie fertig ist, wird abgebrochen.
- **Kollision** (nur falls MD4 kommt): Formen als Jobs bauen, Körper gebündelt einfügen
  (`BodyInterface::AddBodiesPrepare/Finalize`, Jolt ist dafür gebaut); Kollisions-Ring um den Helden **und um jede
  simulierte Kreatur und jedes Geschoss** (≥ `simulation_distance` + 40 m), damit nichts durch den Boden einer
  ungeladenen Zelle fällt. Teleport, Weltwechsel und Laden eines Spielstands warten auf den Ring um das Ziel
  (synchron, hinter der Schwarzblende, die es schon gibt).
- **Erstes Bild:** synchron nur der Ring um den Startpunkt (etwa 150 m) und die Fern-Stufe, der Rest strömt nach.

### Zusammenspiel
- **Spielstand (ADR 0021):** unverändert. Der Delta-Vergleich arbeitet auf der vollständigen Szene; ob ein Modell
  geladen ist, wird nicht gespeichert. Speichern während des Nachladens ist erlaubt.
- **KI-LOD und NPC-Simulation:** bleibt wie heute nach Abstand (`simulation_distance` 80 m, `max_simulated` 32);
  nicht simulierte NPCs springen weiter nach ihrer Routine (wie Gothic 1). Neu nur: die Figur eines NPCs wird erst
  zusammengebaut, wenn er in den Figuren-Ring kommt (bis dahin ist er unsichtbar und braucht sie nicht); ein
  simulierter NPC hat immer Kollision (Ring-Regel oben). Kein „Einfrieren“ ganzer Zellen.
- **Wegnetz:** unverändert und global (Pfadsuche über das ganze Netz, wenige tausend Punkte); Reflexions-Proben
  entlang des Wegnetzes bleiben, wie sie sind.
- **Weltformat (`world_format`, Vertrag mit welt):** **keine Pflichtänderung.** Vorschläge (alle optional, nur nach
  Absprache):
  1. Ein **gekochtes Weltformat** aus `g7-cook` (Binärfassung mit Zellen-Index; spart das JSON-Lesen, heute 0,15 s)
     – gehört dem Cooker (engine), die Quelle bleibt `.g7world` v1; welt merkt davon nichts. Erst wenn MD1 zeigt,
     dass es lohnt.
  2. **LOD 2 für jedes große Modell** (Begrenzungsradius ≥ 4 m): Der LOD-Vertrag erlaubt Modelle ohne Stufen; die
     zeichnet die Fernsicht dann ganz und das Streaming müsste sie immer laden. MD0 zählt, welche das sind; welt
     ergänzt die Stufen dort, wo es sich lohnt.
  3. Das Zusammenfassen ferner Häuser je Zelle (HLOD) wäre ein neues Ausgabeformat; erst, wenn die Fernsicht zu
     viele Draws hat – dann zuerst im Cooker (engine), nicht im Generator.
- **ADR:** Ja – **ADR 0026 „Welt-Streaming: vollständige Szene, Ressourcen in Zellen“** (Status „Vorgeschlagen“, erst
  mit dem MD2-PR nach der Abnahme, vor der Umsetzung zu bestätigen; Entscheidung D1): Residenz-Zustände, Ringe,
  Upload-Budget, was nie gestreamt wird, Regeln für Kollision/KI und Spielstand. Keine neue Abhängigkeit.

### Ladezeiten-Optimierung (ohne Streaming)
1. **Paket messen** (Preset `package`, `.g7pak` mit `.g7mesh`, `.g7skin`/`.g7anim`): Das ist die Zahl für Spieler;
   der Entwicklungs-Build liest `.glb`.
2. **Modelle parallel lesen:** die 685 Modelle (376 Häuser) über die Asset-Arbeiter bzw. Jobs statt nacheinander;
   GPU-Upload danach gebündelt. Erwartung warm 0,7 → ~0,25 s, kalt 2,6 → ~1 s (SSD, paralleles Lesen).
3. **Figuren erst bei Bedarf** (Figuren-Ring): beim Start nur die NPCs in 180 m um den Startpunkt; 1,1 s → ~0,3 s.
   Teile und Bilder werden schon geteilt (`asset.md`).
4. **Kollision parallel bauen, gebündelt einfügen** (heute 0,37 s für 9229 Körper).
5. **Fenster/OpenGL (0,3 s) überlappen** mit dem Lesen der Weltdatei und der Skripte (die brauchen keinen Kontext).
6. Gekochtes Weltformat (Vorschlag 1 oben), nur bei Bedarf.

### Teile
| Teil | Inhalt | Tests | Messpunkte |
|---|---|---|---|
| **MD0** Messung vervollständigen | `perf.toml`: `weather` (Lage + Sperre) und `world` je Szenario, die Orte dieser Messung fest (`markt_regen`, `e7`); Szenario-Art **Pfad** (Kamera/Held entlang Wegpunkten in fester Geschwindigkeit, z. B. Markt → Burgweg → Burghof und F3-Flug 30 m/s über die Stadt; Bilder über 16,6 ms zählen); Bericht mit RAM (Working Set, privat) und VRAM (`GL_NVX_gpu_memory_info`, sonst leer); Zählung großer Modelle ohne LOD 2 (Liste geht an welt); Läufe bei 1920 × 1080; Paket-Ladezeit; Weltwechsel-Zeit | `test_perf.cpp`: neue Schlüssel, Fehler, Pfad-Szenario, JSON-Felder | alle sechs Orte + Pfad + Weltwechsel; RTX 3080 bei 1600 × 900 und 1920 × 1080; Entwicklungs-Build und Paket |
| **MD1** Ladezeit | Punkte 2–5 oben; Ladephasen feiner (Lesen/Dekodieren/Upload/Kollision); Figuren, die erst beim Annähern entstehen, weich einblenden (D2) | gleiche Instanzen, Lichter, Körper wie vorher (Welt-Digest); Figuren erscheinen beim Annähern (runtime-Test); Szenario-Tests byte-gleich | Ladephasen kalt/warm/Paket vorher und nachher; Ziel Paket warm ≤ 2 s, kalt ≤ 4 s, Weltwechsel ≤ 1,5 s (D3) |
| **MD2** Zellen und Residenz (ADR 0026) – *nach der Abnahme* | Zellen-Index (128 m) zur Laufzeit, Ringe mit Hysterese, Zustände ungeladen/lädt/geladen, Fern-Stufe immer geladen, weiches Einblenden (D2); zunächst nur Render-Modelle LOD 0/1; Fenster „Streaming“ (F1) und F2-Zellgrenzen | Einheitentests (Zuordnung, Ringe, Hysterese, Budget-Reihenfolge); GPU-Test: Kamera fährt – Ferne zeigt LOD 2, Nähe lädt LOD 0, Entladen nach Hysterese, nichts fehlt | VRAM, erstes Bild, Pfad-Szenario p99/schlechtestes, Nachladungen je Sekunde |
| **MD3** Hintergrund-Laden – *nach der Abnahme* | Dekodieren auf Arbeitern/Jobs, Upload-Budget je Bild, Priorität, Abbruch; erstes Bild nur mit Start-Ring | Budget eingehalten (Lader-Attrappe), Reihenfolge, Abbruch; TSan-Workflow ohne Meldung | Pfad und F3-Flug: kein Bild > 16,6 ms durch Nachladen; erstes Bild |
| **MD4** Kollision in Zellen (optional) – *nach der Abnahme* | nur, wenn MD1/MD3 zeigen, dass Kollision Ladezeit oder Speicher kostet: Ring um Held, simulierte Kreaturen, Geschosse; synchrones Laden bei Teleport/Weltwechsel/Spielstand | NPC am Ringrand fällt nicht; Teleport in ungeladene Zelle; Spielstand laden; Szenario-Tests byte-gleich | Ladezeit, Speicher, Pfad |
| ~~MD5~~ Stufe „niedrig“ / Intel UHD | **entfällt** (Entscheidung D4: keine Stufe „niedrig“, Mindest-Hardware RTX-Klasse) | – | – |
| **MD6** Abnahme | alle Orte + Pfad + Weltwechsel auf der RTX 3080 bei 1600 × 900 und 1920 × 1080, Paket; Bericht `docs/perf/…-meilenstein-d-abnahme.md`; Roadmap-Punkt | – | DoD |

**Reihenfolge:** MD0 → MD1 → MD6 (= Abnahme von Meilenstein D). Danach, wenn die Welt wächst: MD2 → MD3 → (MD4 nur
bei Bedarf), mit ADR 0026.

**Stand MD0 (2026-12-01): umgesetzt.** Perf-Szenarien mit `weather`, `world` (Weltwechsel gemessen), Pfaden
(`flug_stadt`, `lauf_burgweg`), Speicher im Bericht (`platform::processMemory`, `Device::memory`), Liste großer Modelle
ohne LOD 2, `--perf-size`/`--fullscreen`, langsame Bilder im Log (Teil B, „Erweiterung MD0“). Messung
`docs/perf/2026-12-01-md0-messung.md`: Bildrate bei 1600 × 900 und 1920 × 1080 überall im Budget (p99 ≤ 9 ms);
offen für MD1: Ladezeit im Paket 3,6–4,2 s (Ziel 2 s; Figuren-Bilder 0,7 s, Fenster/OpenGL 0,6–1,2 s), Rückkehr
E7 → Leonberg 2,3–2,5 s (Ziel 1,5 s), ein Ruckler von 36–54 ms etwa 30 s nach jedem Start (ortsunabhängig).

### Entscheidungen des Projektinhabers (2026-12-01, über den Koordinator)
- **D1 – Umfang der Abnahme:** MD0 + MD1 + MD6. Streaming (MD2/MD3/MD4) kommt **nach** der Abnahme, wenn die Welt
  wächst; ADR 0026 bleibt bis dahin „Vorgeschlagen“ und wird jetzt nicht gebraucht.
- **D2 – Nachladen:** weich einblenden, kein hartes Aufploppen (gilt für späteres Streaming und für Figuren, die erst
  beim Annähern entstehen).
- **D3 – Ladezeit:** Paket warm ≤ 2 s, kalt ≤ 4 s bis zum ersten Bild, Weltwechsel ≤ 1,5 s; Übergang schwarz wie
  heute, kein Ladebildschirm.
- **D4 – Mindest-Hardware:** nur die RTX-Klasse. 60 FPS auf der RTX 3080 Laptop, auch bei 1920 × 1080. Intel UHD wird
  nicht gemessen (Registry-Einstellung abgelehnt), es gibt jetzt keine Stufe „niedrig“; MD5 entfällt.
- **D5 – NPCs außer Sicht** (Entscheidung des Koordinators): wie Gothic 1 und wie heute – Routinen springen, keine
  Simulation in der Ferne.
- Frage 2 (Fernsicht oder FPS auf schwacher Hardware) entfällt mit D4.

### Antworten an welt (Koordinator, 2026-12-01)
1. Leonberg wächst vorerst nicht nennenswert.
2. Die Liste großer Modelle ohne `_lod2` aus MD0 geht später an welt.
3. Ein optionales gekochtes Weltformat aus `g7-cook` ist als Vorschlag in Ordnung, wird aber jetzt nicht gebraucht.
4. Die Dungeon-Ebenen bleiben eigene Welten mit Weltwechsel.

## Entscheidungen des Projektinhabers (2026-11-07, alle wie vorgeschlagen)
1. **Zielhardware für die 60 FPS?** **Entschieden:** RTX 3080 Laptop bei 1600×900 und hohen Einstellungen muss 60 FPS
   sicher halten; Intel UHD bei 1280×720 und niedrigen Einstellungen (Schatten kürzer, weniger Lichter) ≥ 30 FPS.
   **Geändert 2026-12-01 (Plan Meilenstein D, D4):** nur noch RTX-Klasse, 60 FPS auch bei 1920 × 1080; Intel UHD entfällt.
2. **Tracy im Paket?** **Entschieden:** nein, nur im Preset `profile`. Das ausgelieferte Spiel öffnet keinen Port.
3. **Mess-Zeitpunkt in Leonberg?** **Entschieden:** 10:00 Uhr (Händler und Handwerker aktiv) und 21:00 Uhr (Fensterlichter,
   Fackeln); beide in jedem Szenario.
4. **Wie viele NPCs gleichzeitig?** **Entschieden:** die Leonberger aus den Routinen (heute 19 Bewohner plus Lager) als
   Grundlast, ein Stress-Szenario „Markt voll“ mit 60 NPCs um den Brunnen.
5. **Budget-Tabelle (Teil B) so festlegen?** **Entschieden:** ja, als Richtwert für die Systeme; verbindlich wird sie wie die
   Inhalts-Budgets in `render.md`, nach der ersten Messung.
6. **Eigenes Job-System statt Bibliothek?** **Entschieden:** ja, eigenes kleines in `core` (Pool und `parallelFor`). Eine
   Bibliothek erst, wenn Aufgaben-Graphen nötig werden, dann mit ADR.
