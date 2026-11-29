-- Tagesabläufe der Burg Engelberg, Teil 1: nur Orte im Freien (welts Wegpunkte aus W9-2, engelberg-burg.md 4.7).
-- Die Innenräume (Palas, Kemenate, Wachstube, Küche, Gesindehaus, Kapelle) kommen mit W9-3; bis dahin stehen,
-- sitzen und schlafen die Leute im Burghof. Jede Stelle mit "TODO W9-3" zieht dann nach drinnen um.
--
-- Wachen in zwei Schichten (Tag 06-18, Nacht 18-06): je eine am Tor im Hof, eine auf dem Wehrgang (offene Runde
-- vom einen Ende am Torhaus zum anderen und zurück) und eine im Zwinger (Nord - Süd und zurück).
-- Plätze im Hof (je Zeit höchstens einer): Tor WP_BURG_HOF_TOR, Hofmitte WP_LEO_BURGWEG_PLATEAU, an den Treppen
-- WP_BURG_TREPPE_<1|2>_HOF/_UNTEN, an der Pforte WP_BURG_PFORTE_1_INNEN/_AUSSEN, im Tordurchgang
-- WP_LEO_BURGWEG_103, vor dem Tor WP_LEO_BURGWEG_102.

-- Wachgänge (ai/patrol.lua)
Patrols.burg_ring = { -- der ganze Wehrgang, hin und zurück
    "WP_BURG_PATROL_RING_00", "WP_BURG_PATROL_RING_01", "WP_BURG_PATROL_RING_02", "WP_BURG_PATROL_RING_03",
    "WP_BURG_PATROL_RING_04", "WP_BURG_PATROL_RING_05", "WP_BURG_PATROL_RING_06", "WP_BURG_PATROL_RING_07",
    "WP_BURG_PATROL_RING_08", "WP_BURG_PATROL_RING_09", "WP_BURG_PATROL_RING_10", "WP_BURG_PATROL_RING_11",
    "WP_BURG_PATROL_RING_12", "WP_BURG_PATROL_RING_13", "WP_BURG_PATROL_RING_14", "WP_BURG_PATROL_RING_15",
    "WP_BURG_PATROL_RING_16", "WP_BURG_PATROL_RING_17", "WP_BURG_PATROL_RING_18", "WP_BURG_PATROL_RING_19",
    "WP_BURG_PATROL_RING_20", "WP_BURG_PATROL_RING_21", "WP_BURG_PATROL_RING_22", "WP_BURG_PATROL_RING_23",
    wait = 2,
}

Patrols.burg_zwinger = { -- der Zwinger von Nord nach Süd und zurück
    "WP_BURG_PATROL_ZWINGER_00", "WP_BURG_PATROL_ZWINGER_01", "WP_BURG_PATROL_ZWINGER_02",
    "WP_BURG_PATROL_ZWINGER_03", "WP_BURG_PATROL_ZWINGER_04",
    wait = 4,
}

Patrols.burg_inspection = { -- der Burgherr sieht nach seinen Mauern: Ecken und Mitten des Wehrgangs
    "WP_BURG_PATROL_RING_00", "WP_BURG_PATROL_RING_02", "WP_BURG_PATROL_RING_06", "WP_BURG_PATROL_RING_09",
    "WP_BURG_PATROL_RING_12", "WP_BURG_PATROL_RING_14", "WP_BURG_PATROL_RING_17", "WP_BURG_PATROL_RING_21",
    "WP_BURG_PATROL_RING_23",
    wait = 6,
}

Patrols.burg_yard = { -- ein Gang durch den Hof (Burgherrin)
    "WP_BURG_TREPPE_1_HOF", "WP_LEO_BURGWEG_PLATEAU", "WP_BURG_PFORTE_1_INNEN",
    wait = 8,
}

Routine "rtn_burg_konrad" {
    { from = "06:00", to = "08:00", state = "zs_stand", at = "wp_leo_burgweg_plateau" },
    { from = "08:00", to = "11:00", state = "zs_patrol", at = "wp_burg_patrol_ring_23", patrol = "burg_inspection" },
    { from = "11:00", to = "14:00", state = "zs_stand", at = "wp_leo_burgweg_plateau" }, -- TODO W9-3: Tafel im Palas
    { from = "14:00", to = "16:00", state = "zs_patrol", at = "wp_burg_patrol_ring_23", patrol = "burg_inspection" },
    { from = "16:00", to = "06:00", state = "zs_stand", at = "wp_leo_burgweg_plateau" }, -- TODO W9-3: Palas, Bett
}

Routine "rtn_burg_irmgard" {
    { from = "07:00", to = "10:00", state = "zs_stand", at = "wp_burg_treppe_1_hof" }, -- TODO W9-3: Kapelle (zs_pray)
    { from = "10:00", to = "11:00", state = "zs_patrol", at = "wp_burg_treppe_1_hof", patrol = "burg_yard" },
    { from = "11:00", to = "15:00", state = "zs_stand", at = "wp_burg_treppe_1_hof" }, -- TODO W9-3: Kemenate
    { from = "15:00", to = "16:00", state = "zs_patrol", at = "wp_burg_treppe_1_hof", patrol = "burg_yard" },
    { from = "16:00", to = "07:00", state = "zs_stand", at = "wp_burg_treppe_1_hof" }, -- TODO W9-3: Kemenate, Bett
}

Routine "rtn_burg_gate_day" {
    { from = "06:00", to = "18:00", state = "zs_stand_guarding", at = "wp_burg_hof_tor" },
    { from = "18:00", to = "06:00", state = "zs_sit", at = "wp_burg_treppe_2_unten" }, -- TODO W9-3: Wachstube, Bett
}

Routine "rtn_burg_gate_night" {
    { from = "18:00", to = "06:00", state = "zs_stand_guarding", at = "wp_burg_hof_tor" },
    { from = "06:00", to = "18:00", state = "zs_sit", at = "wp_burg_treppe_2_unten" }, -- TODO W9-3: Wachstube, Bett
}

Routine "rtn_burg_ring_day" {
    { from = "06:00", to = "18:00", state = "zs_patrol", at = "wp_burg_patrol_ring_00", patrol = "burg_ring" },
    { from = "18:00", to = "06:00", state = "zs_sit", at = "wp_burg_treppe_2_hof" }, -- TODO W9-3: Wachstube, Bett
}

Routine "rtn_burg_ring_night" {
    { from = "18:00", to = "06:00", state = "zs_patrol", at = "wp_burg_patrol_ring_00", patrol = "burg_ring" },
    { from = "06:00", to = "18:00", state = "zs_sit", at = "wp_burg_treppe_2_hof" }, -- TODO W9-3: Wachstube, Bett
}

Routine "rtn_burg_zwinger_day" {
    { from = "06:00", to = "18:00", state = "zs_patrol", at = "wp_burg_patrol_zwinger_00", patrol = "burg_zwinger" },
    { from = "18:00", to = "06:00", state = "zs_stand", at = "wp_leo_burgweg_102" }, -- TODO W9-3: Wachstube, Bett
}

Routine "rtn_burg_zwinger_night" {
    { from = "18:00", to = "06:00", state = "zs_patrol", at = "wp_burg_patrol_zwinger_00", patrol = "burg_zwinger" },
    { from = "06:00", to = "18:00", state = "zs_stand", at = "wp_leo_burgweg_102" }, -- TODO W9-3: Wachstube, Bett
}

Routine "rtn_burg_cook" { -- TODO W9-3: am Herd der Küche (zs_cook, FP_COOK), essen am Tisch
    { from = "05:00", to = "10:00", state = "zs_stand", at = "wp_burg_pforte_1_innen" },
    { from = "10:00", to = "12:00", state = "zs_sweep", at = "wp_burg_pforte_1_innen" },
    { from = "12:00", to = "21:00", state = "zs_stand", at = "wp_burg_pforte_1_innen" },
    { from = "21:00", to = "05:00", state = "zs_sleep", at = "wp_burg_pforte_1_innen" }, -- TODO W9-3: Bett
}

Routine "rtn_burg_servant_m" { -- Holz hacken im Zwinger; TODO W9-3: Hackplatz (FP_CHOP), Gesindehaus
    { from = "06:00", to = "12:00", state = "zs_chop_wood", at = "wp_burg_pforte_1_aussen" },
    { from = "12:00", to = "13:00", state = "zs_stand", at = "wp_burg_pforte_1_aussen" },
    { from = "13:00", to = "20:00", state = "zs_chop_wood", at = "wp_burg_pforte_1_aussen" },
    { from = "20:00", to = "06:00", state = "zs_sleep", at = "wp_burg_pforte_1_aussen" }, -- TODO W9-3: Bett
}

Routine "rtn_burg_maid" { -- fegt den Tordurchgang und, solange der Herr auf der Mauer ist, den Hof
    { from = "06:00", to = "08:00", state = "zs_sweep", at = "wp_leo_burgweg_103" },
    { from = "08:00", to = "11:00", state = "zs_sweep", at = "wp_leo_burgweg_plateau" },
    { from = "11:00", to = "14:00", state = "zs_stand", at = "wp_leo_burgweg_103" }, -- TODO W9-3: Küche
    { from = "14:00", to = "16:00", state = "zs_sweep", at = "wp_leo_burgweg_plateau" },
    { from = "16:00", to = "21:00", state = "zs_stand", at = "wp_leo_burgweg_103" }, -- TODO W9-3: Küche
    { from = "21:00", to = "06:00", state = "zs_sleep", at = "wp_leo_burgweg_103" }, -- TODO W9-3: Gesindehaus
}

Routine "rtn_burg_lady_maid" { -- an der Seite der Burgherrin
    { from = "07:00", to = "22:00", state = "zs_smalltalk", at = "wp_burg_treppe_1_unten" }, -- TODO W9-3: Kemenate
    { from = "22:00", to = "07:00", state = "zs_sleep", at = "wp_burg_treppe_1_unten" }, -- TODO W9-3: Gesindehaus
}
