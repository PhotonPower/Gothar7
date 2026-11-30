# ai

**Zweck:** Das „Eigenleben“ der Welt – das Herz von Gothic. Mechanik in C++, Verhalten in Skripten.

## 1. Wegnetz & Navigation (M9 Teil A, umgesetzt) – `ai/Waynet.hpp`, `runtime/EngineNpcs.cpp`
- **Wegpunkte (WP)** und **Freepoints (FP)** aus dem `waynet`-Block der Welt (world.md „Wegnetz“, Vertrag mit welt),
  `ai::Waynet::build`. Namen ohne Rücksicht auf Groß- und Kleinschreibung (`find`, `findFreepoint`); Freepoint-Typ
  = zweites Namensglied (`FP_SIT_…` → `SIT`). Belegung der Freepoints kommt mit Teil B.
- **A\*** über die ungerichteten Kanten (`path`), Heuristik euklidisch.
- **Route** (`route(von, ziel, gehbar)`): geradeaus, wenn die Linie gehbar ist; sonst zum nächsten von der Position
  aus gehbaren WP, über das Netz zum WP, von dem aus das Ziel gehbar ist, dann zum Ziel. **Glättung:** Von jedem Punkt
  aus geht es zum weitesten Folgepunkt, der noch in gerader Linie gehbar ist.
- **Gehbar** (Engine, `walkableLine`): Kugeln mit dem Radius der NPC-Kapsel (0,3 m) in 0,5 / 1,0 / 1,5 m Höhe
  treffen auf der Linie nichts – Zäune mit Lücken zwischen den Latten zählen als Hindernis, niedrige Stufen nicht.
  Dazu Bodenproben alle 0,5 m: kein Schritt steiler als 35° (wie welts Wegnetzprüfung), kein fehlender Boden
  (Abgrund). Der so abgegangene Boden muss am Ende auf der Höhe des Ziels liegen (±1,2 m): Eine Linie vom Boden
  unter einem Obergeschoss zu einem Punkt darauf ist nicht gehbar (welt #246). Linien über 50 m gelten nicht als
  gehbar (Aufwand); sie gehen über das Wegnetz (welt #171).
- **NPCs** (eingefügte `Npc`-Instanzen) haben eine eigene Kapsel wie der Held (`physics::CharacterController`):
  Schwerkraft, Stufen, Kollision mit der Welt. `npc_goto(npc, ziel, rennen)` bzw. `Engine::npcGoTo`: drehen sich zum
  nächsten Routenpunkt (6 rad/s), gehen (Geschwindigkeit aus den Blendpunkten des Menschen-Graphen) oder rennen, ein
  Punkt gilt in 0,35 m (waagerecht) und höchstens 1,2 m darüber bzw. darunter als erreicht – unter einem Punkt des
  Obergeschosses ist man nicht dort. **Blockiert**: Wird der Weg zum nächsten Routenpunkt 1,5 s lang nicht um 0,3 m
  kürzer (Hindernis, oder er rutscht am Hang ab – Bewegung allein zählt nicht), wird neu geplant, höchstens dreimal,
  dann `npc_blocked`. Vor dem Neuplanen wird die Kapsel an ihrer Stelle neu abgesetzt (das löst eine verkeilte
  Kapsel, welt #246: an einem Türpfosten), und der neue Weg folgt dem Wegnetz ohne Abkürzungen über 3 m. Ist er dabei schon näher als 1,2 m am Punkt (Kiste auf dem Ziel, Wegpunkt zu nah an einer
  Hausecke), gilt der Punkt als erreicht. Ankunft: Ereignis `npc_arrived(npc, ziel)`.
- **Debug** (F2): Kanten, Wegpunkte mit Namen (bis 40 m), Freepoints mit Blickrichtung, die Routen gehender NPCs.
- Testlager: Wegnetz mit 11 Punkten und 4 Freepoints (um das Südende des Zauns herum; das Tor ist zu).
- Später optional: Navmesh für freie Bewegung im Kampf (ADR, wenn nötig).

## 2. NPC-Zustandsautomat (M9 Teil B, umgesetzt) – `runtime/EngineAi.cpp`, Inhalt `game/scripts/ai/states.lua`
```lua
State "zs_sit_campfire" {
    begin  = function(npc, at) ... end,            -- füllt die Befehlsliste
    loop   = function(npc, seconds) ... end,       -- alle 0,5 s, solange die Liste leer ist; "done" beendet
    finish = function(npc) ... end,                -- räumt auf (optional)
}
```
- Ein NPC hat genau einen aktiven Zustand und eine **Befehlsliste**, die der Zustand füllt:
  `npc_goto` (Wegpunkt/Freepoint), `npc_goto_freepoint` (Typ, Umkreis), `npc_turn` (Richtung eines Punkts),
  `npc_play` (Tagesablauf-Animation, optional mit Gegenstand in der Hand), `npc_stop`, `npc_wait`, `npc_say`;
  `npc_clear` leert sie. Gehen oder eine andere Animation beendet eine laufende erst mit ihrem `_out`-Clip.
- **Animationen** (`npc_play(npc, "sit_ground")`): Zustände `amb_<x>_in` → `amb_<x>` → `amb_<x>_out` des
  Menschen-Graphen (figurens Set `amb`); ohne `_in`/`_out` direkt die Schleife; `idle_look`, `idle_scratch`,
  `react_warn` usw. heißen direkt so. Ein Gegenstand (`npc_play(npc, "sweep", "it_broom")`) erscheint beim
  Clip-Ereignis `item_to_hand` an `socket_hand_r` und verschwindet bei `item_from_hand` bzw. am Ende.
- Zustandswechsel: durch die Routine (Zeitfenster), Skript (`npc_start_state(npc, zustand, ort?)`), später die
  Wahrnehmung (Teil C). Eine Unterbrechung speichert den alten Zustand nicht – endet sie („done“), greift wieder
  die Routine (wie in Gothic).

## 3. Tagesabläufe (Routinen, M9 Teil B, umgesetzt)
```lua
Routine "rtn_farmer_woman" {
    { from = "06:00", to = "12:00", state = "zs_sweep", at = "wp_camp_center" },
    { from = "23:00", to = "06:00", state = "zs_sleep", at = "wp_camp_west" },   -- über Mitternacht
}
```
- Zeitfenster [from, to); einmal je Spielminute prüft die Engine den Eintrag, bei Wechsel endet der alte Zustand
  (finish) und der neue beginnt mit `at`.
- `routine` am `Npc`; `set_routine(npc, rtn)` wechselt (Kapitel), `""` schaltet ab. `insert_npc(npc, ort?)` setzt
  ein Npc ohne Ort an den Ort des aktuellen Eintrags.
- **Freepoints** werden belegt: `npc_goto_freepoint(npc, "SIT", 12)` nimmt den nächsten freien dieses Typs im
  Umkreis, reserviert ihn bis zum Ende des Zustands und dreht den NPC in seine Richtung; ist keiner frei, bleibt
  er stehen.
- **KI-LOD**: NPCs weiter als `[ai] simulation_distance` (80 m) vom Spieler (zurück 5 m näher) werden weder bewegt noch animiert und
  beginnen keinen Zustand; wechselt ihr Zeitfenster, stehen sie sofort am neuen Ort (ein besetzter Mob – Bank, Tisch,
  Bett – wird dabei ohne Aufstehen frei). Kommt der Spieler näher, beginnt der aktuelle Zustand dort.
  **Obergrenze nach Anzahl** (M17 Perf Teil D): höchstens `[ai] max_simulated` (32; 0 = ohne) NPCs werden voll
  simuliert, die nächsten zum Spieler (ohne Spieler: zur Kamera); bereits simulierte zählen 5 m näher (kein
  Flackern an der Grenze). NPCs im Dialog, beim Zaubern oder in einem Kampfzustand (`zs_attack`, `zs_mm_attack`,
  `zs_mm_hunt`) bleiben immer simuliert und belegen ihren Platz zuerst; nur wenn mehr als N beschäftigt sind, liegt
  die Zahl darüber. Wer herausfällt, verhält sich wie ein ferner NPC (geht er gerade, steht er sofort am Ziel).
  Ist er aber sichtbar (im Kamera-Frustum) und näher als `simulation_distance`, spielt er seine aktuelle Schleife
  bzw. Idle-Animation weiter, ohne KI, Wege und Wahrnehmung (keine Statuen). `npc_state(npc).simulated` und
  `.animated` zeigen den Stand.
- Testlager: `camp_people()` (Konsole oder `--exec=camp_people()`) setzt Torwache, Bäuerin, Holzfäller und den
  alten Mann an die Orte ihres Tagesablaufs (`routines/camp.lua`).

## 4. Wahrnehmung (M9 Teil C1, umgesetzt) – `runtime/EnginePerception.cpp`, Inhalt `ai/perceptions.lua`
| Sinn | Umsetzung |
|---|---|
| Sehen | Kegel (Vorgabe 100°) und Reichweite (25 m) je NPC, Strahl von Augenhöhe (1,6 m) zur Brust des Spielers gegen die Welt; schleicht er, halbe Reichweite, nachts (21–6 Uhr) 0,6 |
| Hören | Geräusche mit Ort und Radius (mal Gehör des NPCs), 2 s hörbar: die Engine meldet Rennen (`run`) und jeden Dietrich-Dreh (`lockpick`), Skripte rufen `noise(x, y, z, radius, art)` |
| Nähe | Besitzer im privaten Bereich: in `room_distance` (8 m) auch ohne Sicht |

- Werte in `data/perception.lua` (`Perception`: sight, angle, sneak_factor, night_factor, near_distance,
  forget_seconds, room_distance, noise.<art>); je Npc `senses = { sight, angle, hearing }`.
- **Takt:** nur simulierte NPCs (< 80 m, KI-LOD); unter 20 m fünfmal je Sekunde, sonst einmal, gestaffelt.
- **Ereignisse** an Lua, der NPC zuerst (Gothics B_Assess…):
  `assess_player(npc, abstand)` (neu gesehen bzw. nach 10 s wieder), `assess_fighter(npc, abstand, "weapon"|"fists")`
  (einmal je Ziehen), `assess_noise(npc, art, x, y, z)`, `assess_theft(npc, besitzer, item, anzahl)` (wer zusieht;
  beim misslungenen Taschendiebstahl immer das Opfer), `assess_use_mob(npc, besitzer, mob)` (fremder Mob benutzt
  bzw. Schloss geknackt), `assess_enter_room(npc, besitzer, bereich)` (Trigger mit `owner`, world.md).
- **Abfragen:** `npc_sees_player`, `npc_distance_to_player`, `player_weapon`, `player_inside(bereich)`.
- **Waffe ziehen** (Taste `draw_weapon`, Konsole `draw_weapon()`): die ausgerüstete Nahkampfwaffe in
  `socket_hand_r`, Bewegung im 1h-Set; ohne Waffe Fäuste. Schwimmen und Klettern stecken sie weg. Figurens
  `1h|fist/t_draw` und `t_sheath` spielen dabei; das Schwert erscheint bzw. verschwindet bei ihren Events `draw`
  und `sheath` (`Engine::weaponEvent`).
- **Reaktionen** (Inhalt, `ai/perceptions.lua`, Texte zentral in `data/shouts.lua`, eigene Formulierungen):
  Wachen warnen bei gezogener Waffe auf Sicht, andere ab 5 m; zweimal gewarnt, dann `npc_would_attack(npc, grund)`
  und Drohen (`zs_threaten`: dem Spieler 15 s folgen) bis zum Kampf in M11. Privater Bereich: hinauswerfen, nach 6 s
  drohen. Diebstahl bzw. fremder Mob gesehen: schimpfen und drohen. Geräusch: kurz umsehen. Schlafende nehmen nichts
  wahr.
- **Befehle dazu:** `npc_turn_to_player`, `npc_goto_player(npc, abstand, rennen)`, `npc_follow_player(npc, sekunden,
  abstand)`.
- Testlager: `TRG_PRIVAT_WACHE` (Schlafplatz der Wache mit Truhen hinter dem Tor) gehört `npc_gate_guard`.

## 5. Einstellungen & Gruppen (M9 Teil C2, umgesetzt) – Inhalt `ai/attitudes.lua`, `ai/perceptions.lua`
- **Einstellung NPC → Spieler** (`npc_attitude(npc)`: `friendly`, `neutral`, `angry`, `hostile`): vorübergehend
  (`set_temp_attitude(npc, a, sekunden)`, vergessen nach `AttitudeSettings.forget_seconds`, 300 s) vor dauerhaft
  (`set_attitude(npc, a)`, in `Story.attitudes`, wird gespeichert) vor der Gilden-Tabelle `Attitudes`
  (`data/guilds.lua`) gegen die Gilde des Helden. Ganz in Lua.
- **Verärgert** wird ein NPC, der angreifen würde, der den Spieler in seinem Bereich erwischt, und wer zu Hilfe kommt.
  **Feindlich** Gesinnte greifen auf Sicht in 10 m an (bis M11: drohen).
- **Kameraden:** Würde ein NPC angreifen, ruft er: NPCs in 15 m, deren Gilde der seinen freundlich gesinnt ist,
  bekommen `assess_call(helfer, rufer)` und drohen mit. Engine-Abfrage dazu `npcs_near(npc, radius)` (Liste
  `{npc, guild, distance}`, nach Abstand).
- **Fliehen:** Bauern und Ausgestoßene bis Stufe 3 laufen weg, wenn in 10 m jemand angreifen würde oder der Spieler
  ihnen mit gezogener Waffe näher als 4 m kommt (`zs_flee`: `npc_flee(npc, 8)` – zum Wegpunkt im Umkreis von 30 m, der
  am weitesten vom Spieler weg ist, alle 2 s neu gewählt). Fliehen bei wenig Leben kommt mit dem Kampf (M11).
- **Warnungen** vor dem Angriff: Abschnitt 4 (zweimal, dann `npc_would_attack`).
- `npc_shout(npc, text)` ruft sofort, ohne auf die Befehlsliste zu warten (Weglaufen).

## 6. Monster (M9 Teil D, umgesetzt) – Inhalt `ai/monsters.lua`, Werte `data/creatures.lua`
- **Tiere sind Npcs** (wie Gothics Monster): `species = "wolf" | "keiler" | "laufvogel"` wählt Figur und Graph
  (`characters/monsters/<art>`), die Kapsel steht in `assets/source/data/creatures.toml` (Wolf 0,35 / 0,9 m, Keiler
  0,45 / 1,0 m, Laufvogel 0,4 / 1,8 m). Tagesablauf, Zustände, Wahrnehmung (`senses.angle = 220`) wie bei Menschen.
- **Namen:** Mehrere NPCs derselben Instanz heißen `mon_wolf`, `mon_wolf#2` …; `insert_npc` gibt den Namen zurück,
  Instanz-Abfragen ignorieren das `#n`.
- **Revier:** Mitte = Wegpunkt des Tagesablaufs, Radius `territory`; `npc_roam(npc, mitte, radius)` geht zu einem
  zufälligen, von der Mitte gerade erreichbaren Punkt. Zwischendurch fressen (`eat_chance`).
- **Tagesablauf** (Entscheidung Projektinhaber): Wölfe streifen nachts und schlafen tags, Keiler und Laufvogel
  umgekehrt (`routines/animals.lua`).
- **Rudel:** `insert_pack(instanz, anzahl, ort)` – das erste Tier führt, die anderen folgen ihm
  (`npc_follow_npc`); droht eines, droht das ganze Rudel.
- **Spieler** (Entscheidung Projektinhaber, wie Gothic): Wolf und Keiler drohen ab 12 m (`threaten_distance`) 3 s lang
  (Knurren bzw. Scharren, Clip `threaten`), dann `npc_would_attack(npc, "animal")` und Angriff – bis M11 verfolgen
  sie den Spieler 20 s. Der Laufvogel ist neutral und greift erst unter 4 m an (`attack_distance`). Grundlage ist das
  Ereignis `observe_player(npc, abstand)` bei jedem Blick, solange der NPC den Spieler sieht. Schlafende nehmen nichts
  wahr.
- **Beute und Räuber:** einmal je Sekunde: ein Wolf jagt einen Laufvogel in 15 m (`npc_follow_npc`, rennend), ein
  Laufvogel flieht vor einem Wolf in 12 m (`npc_flee(npc, 8, wolf)`: 10 m gerade weg, sonst 45° seitlich, sonst zum
  fernsten Wegpunkt). Der Laufvogel (6,5 m/s) ist schneller als der Wolf (6,0 m/s) und entkommt im Freien.
- **Gangarten** (Projektinhaber: Tiere schneller als der Held mit 4 m/s; Clips figuren #200): Wolf gehen 1,19 / Trab
  2,99 / rennen 6,0 m/s, Keiler 0,99 / 4,98, Laufvogel 1,30 / 6,5. Die Engine liest sie aus den Blend-Punkten von
  `move` (erster Punkt > 0 gehen, letzter rennen, ein mittlerer Trab). Das `run`-Argument der NPC-Befehle nimmt
  `true` (rennen) oder `"trot"` (Trab; ohne Trab-Clip gehen). In `data/creatures.lua`: `pack_gait` (Rudel folgt
  dem Anführer) und `chase_gait` (Verfolgen; über 8 m rennt jedes Tier), beim Wolf `"trot"`.
- Fliehen bei wenig Leben kommt mit dem Kampf (M11).
- **Testlager:** Wegpunkte `WP_WOLF_DEN` (Wolfsbau im Westen), `WP_MEADOW_NORTH` (Keiler), `WP_MEADOW_SOUTH`
  (Laufvogel), mit Wegen zum Lager. Einsetzen z. B. `insert_pack('mon_wolf', 3, 'wp_wolf_den')`,
  `insert_animal('mon_laufvogel')`.
- **Einsetzen auf dem Boden:** `insert_npc` stellt auf den Boden unter bzw. über dem Wegpunkt, `insert` vor dem
  Spieler sucht den Boden notfalls von oben (Hang; welt).

## Geplante API
```cpp
namespace g7::ai {
class Waynet { public: std::optional<Path> findPath(Vec3 from, StringId toWp) const; ... };
struct Brain { StateRef current; RoutineRef routine; AiQueue queue; PerceptionSet active; ... }; // component
class AiSystem { public: void fixedUpdate(world::World&, script::ScriptVm&, f64 dt);
                 void emitNoise(Vec3 pos, f32 radius, NoiseType, entt::entity source); };
}
```

## Leonberg lebt (Inhalt nach M10)
- Neunzehn Bewohner mit Tagesabläufen auf welts Routinen-Orten (`docs/design/leonberg-routinen-orte.md`):
  Schmied, Wirt, Bäckerin und Marktfrau (handeln), zwei Torwachen (Tag- bzw. Nachtschicht), Bauer, Ratsdiener;
  `npcs/leonberg/residents.lua`, `routines/leonberg.lua`, `dialogs/leonberg.lua` (eigene Namen und Plauder-Dialoge,
  Entscheidungen L1–L3). Beim Laden von Leonberg setzt `leonberg_people()` sie ein (`startup.lua`, L2).
- **Handwerker und Händler** (welt Phase 1, begehbare Erdgeschosse; Figuren von figuren nach Rollen):
  - Konrad der Bäcker (am Ofen ab vier), Hans der Metzger, Lorenz der Schreiner, Michel der Töpfer, Ruprecht der
    Goldschmied, Elsbeth die Tuchhändlerin, Jörg der Gewandschneider, Mechthild die Kräuterfrau, Meister Wendel der
    Bader, dazu ein Kaufmann und eine Kaufmannsfrau (`figure_set` `merchant_m`/`merchant_f`).
  - Sie arbeiten an den Freepoints ihres Hauses (`…_INNEN`) und verkaufen, was ihr Inventar hat (Waren von figuren F6).
  - Der Bader heilt für 20 Gulden.
  - Bäckerin, Krämerin und die Wache am Unteren Tor arbeiten jetzt drinnen.
- Tätigkeiten an Freepoints: `zs_repair`, `zs_repair_saw` (Schreiner, `it_saw`), `zs_repair_shears` (Schneider,
  `it_shears`), `zs_harvest`, `zs_smalltalk`, `zs_drink` (mit Krug), `zs_lean`, `zs_sit`, `zs_stand_shop`,
  `zs_campfire` (am Ofen bzw. Herd).
- **Hausarbeit** (figurens `house.glb`, #468): `zs_read` (stehend am Pult lesen, `FP_READ`, Klang `page_turn`; das Buch
  gehört zum Pult) und `zs_cook` (am Herd im Kessel rühren, `FP_COOK`, `it_ladle` bei `item_to_hand` bzw.
  `item_from_hand`, Klang `cook_stir`). Im Schloss liest der Schreiber nachmittags und der Vogt abends in der
  Bibliothek, die Köchin rührt vor- und nachmittags am Herd.
- **Kirche, Bettler, Musik** (figurens `church.glb`/`music.glb`, Freepoint-Typen world.md „Wegnetz“):
  - Zustände `zs_pray` (kniend, `FP_PRAY`), `zs_pray_stand` (Mönche, `FP_PRAY`), `zs_preach` (`FP_PREACH`; Event
    `beat` ohne Wirkung), `zs_beg` (`FP_BEG`), `zs_play_lute` (`FP_MUSIC`, `it_lute` bei `item_to_hand` bzw.
    `item_from_hand`, Klang `lute_play`). Ohne Freepoint des Typs im Umkreis von 15 m spielen sie am Wegpunkt.
  - Pfarrer Johannes (`priest`), die Brüder Anselm und Kilian (Set `monk`), Lumpen-Hannes und die alte Grete
    (Sets `beggar_m`/`beggar_f`, Gilde `outcast`), Florian der Spielmann (`musician`; mittags am Markt, abends in der
    Krummen Gans). Ihre Orte sind welts Freepoints (#298): beten in einer Reihe vor dem Kirchenportal (die Kirche
    bleibt ohne Innenraum, Entscheidung Projektinhaber 2026-10-31), predigen am Portal und am Marktbrunnen, betteln
    an Kirche, Marktbrunnen und beiden Toren, Laute in der Stube der Krummen Gans.
  - Sitzend spielt er auf einer Bank (Entscheidung Projektinhaber 2026-10-31): `zs_play_lute_bench` =
    `npc_use_mob(npc, "bench", 15, "lute")`, ohne freie Bank stehend am `FP_MUSIC`. Abends wechselt er von stehend
    (17–21 Uhr) auf eine Bank der Gasthof-Stube (21–2 Uhr).
  - **Nachts** `zs_sleep` in der Kammer ihres Hauses: eigenes Bett, freies Bett oder der Boden (Abschnitt „NPCs benutzen
    Mobs“). Wer im Haus keinen Schlafplatz hat (Ratsdiener, Hauptmann am Oberen Tor), lehnt weiter am Haus.
- **Stimme:** `gender` (`"m"`/`"f"`, Vorgabe `"m"`) und `voice` (Stimmgruppe, Vorgabe die Gilde) wählen die Stimme der Zurufe (`data/voices.lua`, audio.md „Sprache“).
- **Figuren:** `figure` (eigenes Manifest) oder `figure_set` für Namenlose: eine Figur aus
  `data/figure_sets.toml` (`[sets] citizen = [...]`, figuren), stabil nach dem Namen gewählt. Fehlt die Figur, steht
  die Standardfigur ein (Warnung).
- `route_length(von, nach)`: Weglänge zwischen zwei Punkten bzw. `nil` (Prüfung der Routinen-Orte).
- Tests (`test_engine_leonberg_residents.cpp`, eigener ctest-Eintrag wegen der Laufzeit): Die Orte aller `rtn_leo_*`
  stehen in Leonbergs Wegnetz (auch in der CI); mit den erzeugten Daten (lokal) ein Spieltag mit allen 25, jeder
  zur rechten Zeit am rechten Ort.

## Wachgänge (`zs_patrol`, umgesetzt) – Inhalt `game/scripts/ai/patrol.lua`
- Vereinbart mit dem Koordinator (2026-11-28): reiner Lua-Zustand, kein Formatvertrag. Eine **Route** ist Inhalt,
  eine Folge von Wegpunkten: `Patrols.<name> = { "WP_…", "WP_…", …, wait = 3, loop = true }`. `wait` (Vorgabe 3 s)
  ist der Halt an jedem Punkt; dabei sieht er sich ab und zu um (`idle_look`), an den Enden einer offenen Runde immer.
  `loop = true` geht im Kreis, sonst hin und zurück.
- Der **Tagesablauf** nennt die Route im Eintrag: `{ from, to, state = "zs_patrol", at = "<Startpunkt>", patrol =
  "<name>" }`. `at` ist ein Punkt der Route (dort beginnt die Runde; sonst am ersten Punkt). Der Zustand findet den
  Eintrag über Zustand und Ort (bei mehreren mit demselben Ort über die Uhrzeit).
- Zwischen zwei Punkten geht `npc_goto` über das Wegnetz (Treppen, Pforten): Die Punkte müssen nicht benachbart sein.
  Ist ein Punkt versperrt (`npc_blocked`), geht es zum nächsten.
- Nach einer **Unterbrechung** (Warnung, Kampf, Dialog) geht der Wachgang am Punkt weiter, zu dem er unterwegs war.
  Fehlt die Route, steht er Wache am Ort (wie `zs_stand_guarding`).
- Lua: `patrol_state(npc)` (`{route, index, step, point}`), `patrol_next(route, index, step)`,
  `patrol_route_of(npc, at)`.
- Tests: `tests/runtime/test_engine_patrol.cpp` (Testlager: hin und zurück, im Kreis, Unterbrechung, ohne Route).

## Burg Engelberg (Inhalt) – `npcs/leonberg/engelberg.lua`, `routines/engelberg.lua`, `dialogs/engelberg.lua`, `mobs/engelberg.lua`
- **Bewohner** (eingesetzt mit `leonberg_people()`): Herr Konrad von Engelberg (`castle_lord`, Gilde `castle_guard`,
  Zweihänder), Frau Irmgard (`castle_lady`), sechs Burgwachen (Sets `castle_gate`/`castle_watch`, je Figur einer),
  die Köchin Gertrud (`castle_cook`), der Knecht Utz, die Magd Gisela und die Zofe Hiltrud (`castle_servant_m/_f`).
- **Gilde** `castle_guard` („Burgwache“): Kameraden der Stadtwache, Bürgern und Bauern freundlich, Ausgestoßenen
  feindlich; zum Helden neutral. Sie gelten als Wachen (`ai/perceptions.lua`: warnen bei gezogener Waffe auf Sicht)
  und rufen mit der Stimme `guard`.
- **Schichten** (Tag 06–18, Nacht 18–06): je eine Wache am Tor (`FP_STAND_BURG_TOR_01` bzw. nachts `_02`, unter
  dem Bogen mit Blick zum Burgweg), eine auf dem Wehrgang (`burg_ring`: `WP_BURG_PATROL_RING_00…23`, offen, hin und zurück, Halt 2 s;
  Sicht 35 m) und eine im Zwinger (`burg_zwinger`: `…_ZWINGER_00…04`, Halt 4 s). Die freie Schicht isst in der
  Wachstube, sitzt bzw. plaudert dort und schläft (Tagschicht 22–06, Nachtschicht 07–15): Tor- und Mauerwache in der
  Wachstube, die Zwingerwache im Bett des Türmergeschosses im Bergfried (das dritte Bett der Wachstube steht hinter den
  anderen und ist vom Wegpunkt des Raums aus nicht erreichbar; Hinweis an welt).
- **Tagesablauf** (Teil 2, Orte aus welts W9-3, `engelberg-burg.md` 5.4): Messe in der Kapelle um 6 (Konrad,
  Irmgard, Hiltrud; `zs_pray`), Mahlzeiten um 7, 12 und 18 Uhr an der Tafel im Rittersaal (`zs_sit_table`),
  Konrad geht vor- und nachmittags die Mauern ab (`burg_inspection`), steht im Rittersaal bzw. Hof, plaudert abends am
  Kamin und liest vor dem Schlafen in der Kemenate; Irmgard liest in der Kemenate, geht zweimal durch den Hof
  (`burg_yard`) und plaudert mit der Zofe in der Stube. Gertrud kocht am Herd (`zs_cook`), Utz hackt Holz im Zwinger
  (`FP_CHOP_BURG_ZWINGER_01`) und arbeitet nachmittags am Amboss der Schmiede, Gisela fegt Hof und Gesindestube.
  Nachts schlafen alle in Betten: `zs_sleep` nimmt das nächste freie Bett beim Schlafplatz (Kemenate 2, Stube 1,
  Wachstube 2, Türmer 1, Gesindekammer 1 für Köchin und Magd, Kammer 2 für den Knecht); eigene Bett-Instanzen braucht
  es nicht.
- **Verlies**: `Mob "mob_burg_door_verlies"` (Tür, Schloss `RLLRLR`, Schlüssel `it_key_burg_verlies`, Besitzer die
  Burgwache). Den Schlüssel tragen Konrad und die beiden Torwachen. welt verweist beim Vob `MOB_BURG_TUER_VERLIES`
  mit `components.mob.definition` darauf; bis dahin ist es eine einfache Tür.
- **Musik**: Thema `BURG` (`data/music.toml`, Platzhalter `music/burg_std_day|ngt.wav` aus `gothar-audio music`);
  die Musik-Zone `BURG` legt welt an.
- **Dialoge**: Konrad (Begrüßung beim ersten Treffen, wer er ist, die Burg, der Engel im Wappen, die Stadt) mit einem
  kleinen Botengang: sein Brief (`it_letter_engelberg`) an den Vogt Reinhard im Schloss (`quest_burg_letter`,
  40 Gulden, 100 EP); Irmgard zwei, Wachen und Gesinde je ein Satz.
- Tests: `tests/runtime/test_engine_engelberg.cpp` (Orte und Routen in Leonbergs Wegnetz, auch in der CI; mit den
  erzeugten Daten lokal: Orte am Morgen, eine Runde im Zwinger und auf dem ganzen Wehrgang, die Nachtschicht im Bett,
  das Abendmahl an der Tafel und die Nacht in den Betten).

## Türen (für welts begehbare Häuser)
- Unverschlossene Tür-Mobs sind für die Wegeplanung kein Hindernis (`walkableLine` geht am Türblatt vorbei weiter,
  höchstens zwei Türen je Linie; ein Türblatt ist kein Boden).
- Ein gehender NPC öffnet eine geschlossene Tür, deren Blatt näher als 1,6 m vor ihm ist (ohne Animation, bis NPCs
  mit M11 Mobs benutzen), wartet, während sie aufschwingt, und schließt sie wieder, sobald er auf der anderen Seite
  1,8 m von der Angel weg ist (oder 3,6 m weit weg). Verschlossene Türen öffnet nur der Besitzer (`owner` des Mobs:
  NPC oder Gilde); für die Planung sind sie Wände.
- Steht der NPC auf der Seite, zu der das Blatt aufschwingt (welt #227: aus einem Haus mit nach innen öffnender Tür
  hinaus), öffnet er sie schon aus 2,15 m Abstand zur Angel. Dann wartet er außerhalb des Schwenkbereichs (Blatt 1 m
  plus Kapsel plus 0,25 m) und tritt zurück, falls er drinsteht, bis sie offen steht. Sonst schiebt ihn das Blatt
  neben die Angel.
- Türen, die laut Weltdatei offen stehen (`components.mob.open`, world.md), stehen beim Laden offen.

## NPCs benutzen Mobs (umgesetzt; Plan freigegeben 2026-10-08, wie Gothics AI_UseMob) – `runtime/EngineNpcMobs.cpp`
- **Befehl** `npc_use_mob(npc, typ, umkreis = 10, schleife?)`.
  - Er nimmt den passendsten Mob des Typs mit freiem Platz im Umkreis: (0) eigener (`owner` der Mob-Definition =
    NPC oder seine Gilde), (1) einer im selben Haus wie der Ort seines Zustands (`stateAt`), (2) der nächste.
  - „Selbes Haus“ heißt: Die indoor-Zonen von Mob und Ort haben dasselbe `LEO_<NUTZUNG>_<KÜRZEL>` (world.md
    Raum-Tag); dafür braucht es keinen Vertrag.
  - Er geht übers Wegnetz bis 0,3 m vor den Slot (die Kapsel berührt sonst die Bank), wird auf den Slot gesetzt,
    dreht sich und spielt `<typ>_enter`, dann `<typ>_loop` oder die Schleife `<typ>_<schleife>` (`table_drink` mit
    `it_mug` bei `item_to_hand`, `table_talk`, `bench_talk`, `bench_lute`).
  - Eine Schleife kann sich eigens hinsetzen und aufstehen (`<typ>_<schleife>_enter`/`_leave`, z. B. `bench_lute_*`
    mit der Laute aus figurens `music.glb`).
  - Gegenstände in der Hand stehen in `mobs.toml`: `item` je Typ (Amboss: `it_hammer`), `variant_items` je Schleife
    (`drink` → `it_mug`, `lute` → `it_lute`). Er nimmt sie bei `item_to_hand` und legt sie bei `item_from_hand` weg.
  - Der Befehl endet, wenn er sitzt bzw. liegt. Ohne freien Platz endet er sofort.
- **Aufstehen:** `npc_leave_mob(npc)` spielt `<typ>_leave`. Gehen, andere Animationen oder ein anderes Mob reihen das
  selbst vorn ein, wie `Stop` bei Ambient-Animationen; Warten, Sagen und Drehen nicht, der NPC bleibt sitzen.
  - Der Becher verschwindet beim Aufstehen (figuren: `s_sit_drink` setzt ihn nur).
  - Danach steht der NPC frei am Slot (Variante A von figuren).
  - Tote geben ihren Platz sofort frei.
- **Plätze:** Held und NPCs teilen sie (`MobRuntime::occupants`).
  - Der Held setzt sich an einen freien Slot neben Sitzende (Entscheidung Projektinhaber).
  - Ist alles belegt: „Hier ist kein Platz.“, Ereignis `mob_full(mob)`.
- **Zustände** (`ai/states.lua`):
  - `zs_sit_table`, `zs_drink_table`, `zs_talk_table`, `zs_sit_bench`, `zs_smith_anvil`; ohne freien Mob die bisherige
    Freepoint-Tätigkeit.
  - `zs_sleep` (Entscheidung Projektinhaber): eigenes Bett → freies Bett in 12 m → am Boden.
  - Wer sitzt oder liegt, wird nicht alle 5 s neu gestartet.
- **Lua:** `npc_state(npc).mob` (Typ, solange er sitzt bzw. liegt).
- **Testlager:** Tisch `LAGER_TISCH` mit zwei Bänken als Modelle; Bank `LAGER_BANK`; das Bett der Torwache
  `LAGER_WACHE_BETT` (`mob_camp_guard_bed`, owner) neben dem bestehenden `LAGER_BETT`.
- **Tests:** `tests/runtime/test_engine_npc_mobs.cpp`.

## Debug (M9 Teil E, umgesetzt) – `runtime/EngineAiDebug.cpp`
- **Fenster „AI“** (Debug-UI, F1): je NPC Name, Zustand, Abstand zum Spieler, „sees you“, „(far)“ außerhalb der
  KI-LOD; aufgeklappt Tagesablauf und Ort, Animation (Graph-Zustand und Tagesablauf-Animation), Einstellung zum
  Spieler, die Befehlsliste (die erste läuft). Filter nach Namen; oben die Zahl der Skriptfehler seit dem Start
  (`ScriptVm::callErrors`).
- **Overlay** (F2): Ein Klick auf einen Namen zeigt dessen Sichtkegel (gelb, grün mit Linie zum Spieler, solange
  er ihn sieht) und die Hörweite fürs Rennen (blau); dazu Wegnetz und Routen (Abschnitt 1).
- Zustände, die ihre Tätigkeit nicht erreichen (Weg versperrt), beginnen nach 5 s neu (`retry` in
  `ai/states.lua`).

## Tests
- Je Teil: `tests/ai` (Wegnetz), `tests/runtime` „Engine NPCs“, „NPC routines“, „perception“, „attitudes“,
  „animals“, „weapon“.
- **M9-Szenario** (`test_engine_m9_scenario.cpp`, die DoD): vier Leute und sechs Tiere im Testlager einen Spieltag
  lang (Spielminute = 0,25 s) – der Spieler fern, sie springen an die Orte ihres Tagesablaufs: jede Stunde jeder im
  Zustand seines Eintrags am richtigen Wegpunkt; zwei Stunden mitten unter ihnen; keine Skriptfehler; die Wache
  warnt binnen 30 Ticks vor gezogener Waffe und bemerkt den Spieler in ihrem Bereich binnen 30 Ticks.
