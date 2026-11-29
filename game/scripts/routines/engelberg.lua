-- Tagesabläufe der Burg Engelberg (W9-4): Wachgänge im Freien, dazu welts Innenräume aus W9-3
-- (engelberg-burg.md 5.4): Messe in der Kapelle am Morgen, Mahlzeiten an der Tafel im Rittersaal (Herrschaft), in der
-- Wachstube (Wachen) bzw. in der Gesindestube und Küche (Gesinde), die Nacht in den Betten (zs_sleep nimmt das
-- nächste freie Bett beim Schlafplatz: Kemenate 2, Stube 1, Gesindekammern 2 + 2; von der schlafenden Schicht Tor-
-- und Mauerwache in der Wachstube, die Zwingerwache im Türmergeschoss des Bergfrieds - das dritte Bett der Wachstube
-- ist vom einzigen Wegpunkt des Raums aus nicht erreichbar, welt W9-4).
--
-- Wachen in zwei Schichten (Tag 06-18, Nacht 18-06): je eine am Tor (unter dem Bogen, Blick zum Burgweg), eine
-- auf dem Wehrgang (offene Runde vom einen Ende am Torhaus zum anderen und zurück) und eine im Zwinger.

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
    { from = "06:00", to = "07:00", state = "zs_pray", at = "wp_burg_kapelle" },              -- Messe
    { from = "07:00", to = "08:00", state = "zs_sit_table", at = "wp_burg_rittersaal" },      -- Morgenmahl
    { from = "08:00", to = "11:00", state = "zs_patrol", at = "wp_burg_patrol_ring_23", patrol = "burg_inspection" },
    { from = "11:00", to = "12:00", state = "zs_stand", at = "fp_stand_burg_rittersaal_01" },
    { from = "12:00", to = "13:00", state = "zs_sit_table", at = "wp_burg_rittersaal" },      -- Mittagsmahl
    { from = "13:00", to = "14:00", state = "zs_stand", at = "fp_stand_burg_hof_01" },
    { from = "14:00", to = "16:00", state = "zs_patrol", at = "wp_burg_patrol_ring_23", patrol = "burg_inspection" },
    { from = "16:00", to = "18:00", state = "zs_stand", at = "fp_stand_burg_hof_01" },
    { from = "18:00", to = "19:00", state = "zs_sit_table", at = "wp_burg_rittersaal" },      -- Abendmahl
    { from = "19:00", to = "21:00", state = "zs_smalltalk", at = "fp_smalltalk_burg_rittersaal_01" },
    { from = "21:00", to = "22:00", state = "zs_read", at = "fp_read_burg_kemenate_01" },
    { from = "22:00", to = "06:00", state = "zs_sleep", at = "wp_burg_kemenate" },
}

Routine "rtn_burg_irmgard" {
    { from = "06:00", to = "07:00", state = "zs_pray", at = "wp_burg_kapelle" },
    { from = "07:00", to = "08:00", state = "zs_sit_table", at = "wp_burg_rittersaal" },
    { from = "08:00", to = "10:00", state = "zs_read", at = "fp_read_burg_kemenate_02" },
    { from = "10:00", to = "11:00", state = "zs_patrol", at = "wp_burg_treppe_1_hof", patrol = "burg_yard" },
    { from = "11:00", to = "12:00", state = "zs_smalltalk", at = "fp_smalltalk_burg_stube_01" },
    { from = "12:00", to = "13:00", state = "zs_sit_table", at = "wp_burg_rittersaal" },
    { from = "13:00", to = "15:00", state = "zs_read", at = "fp_read_burg_kemenate_02" },
    { from = "15:00", to = "16:00", state = "zs_patrol", at = "wp_burg_treppe_1_hof", patrol = "burg_yard" },
    { from = "16:00", to = "18:00", state = "zs_smalltalk", at = "fp_smalltalk_burg_stube_01" },
    { from = "18:00", to = "19:00", state = "zs_sit_table", at = "wp_burg_rittersaal" },
    { from = "19:00", to = "21:00", state = "zs_smalltalk", at = "fp_smalltalk_burg_rittersaal_02" },
    { from = "21:00", to = "06:00", state = "zs_sleep", at = "wp_burg_kemenate" },
}

Routine "rtn_burg_lady_maid" { -- an der Seite der Burgherrin; isst mit der Köchin in der Küche
    { from = "06:00", to = "07:00", state = "zs_pray", at = "wp_burg_kapelle_2" },
    { from = "07:00", to = "08:00", state = "zs_sit_table", at = "wp_burg_kueche" },
    { from = "08:00", to = "11:00", state = "zs_stand", at = "fp_stand_burg_vorraum_01" },
    { from = "11:00", to = "12:00", state = "zs_smalltalk", at = "fp_smalltalk_burg_stube_02" },
    { from = "12:00", to = "13:00", state = "zs_sit_table", at = "wp_burg_kueche" },
    { from = "13:00", to = "16:00", state = "zs_stand", at = "fp_stand_burg_vorraum_01" },
    { from = "16:00", to = "18:00", state = "zs_smalltalk", at = "fp_smalltalk_burg_stube_02" },
    { from = "18:00", to = "19:00", state = "zs_sit_table", at = "wp_burg_kueche" },
    { from = "19:00", to = "22:00", state = "zs_stand", at = "fp_stand_burg_vorraum_01" },
    { from = "22:00", to = "06:00", state = "zs_sleep", at = "wp_burg_stube" },
}

-- Die Wachen: die Torwache unter dem Bogen, Blick zum Burgweg; die schlafende Schicht (Tagschicht 22-06,
-- Nachtschicht 07-15) in den Betten der Wachstube bzw. die Zwingerwache im Türmergeschoss.
Routine "rtn_burg_gate_day" {
    { from = "06:00", to = "18:00", state = "zs_stand_guarding", at = "fp_stand_burg_tor_01" },
    { from = "18:00", to = "19:00", state = "zs_sit_table", at = "wp_burg_wachstube" },
    { from = "19:00", to = "22:00", state = "zs_smalltalk", at = "fp_smalltalk_burg_wachstube_01" },
    { from = "22:00", to = "06:00", state = "zs_sleep", at = "fp_smalltalk_burg_wachstube_01" },
}

Routine "rtn_burg_gate_night" {
    { from = "18:00", to = "06:00", state = "zs_stand_guarding", at = "fp_stand_burg_tor_02" },
    { from = "06:00", to = "07:00", state = "zs_sit_table", at = "wp_burg_wachstube" },
    { from = "07:00", to = "15:00", state = "zs_sleep", at = "fp_smalltalk_burg_wachstube_01" },
    { from = "15:00", to = "18:00", state = "zs_smalltalk", at = "fp_smalltalk_burg_wachstube_01" },
}

Routine "rtn_burg_ring_day" {
    { from = "06:00", to = "18:00", state = "zs_patrol", at = "wp_burg_patrol_ring_00", patrol = "burg_ring" },
    { from = "18:00", to = "19:00", state = "zs_sit_table", at = "wp_burg_wachstube" },
    { from = "19:00", to = "22:00", state = "zs_sit", at = "fp_sit_burg_wachstube_01" },
    { from = "22:00", to = "06:00", state = "zs_sleep", at = "fp_sit_burg_wachstube_01" },
}

Routine "rtn_burg_ring_night" {
    { from = "18:00", to = "06:00", state = "zs_patrol", at = "wp_burg_patrol_ring_00", patrol = "burg_ring" },
    { from = "06:00", to = "07:00", state = "zs_sit_table", at = "wp_burg_wachstube" },
    { from = "07:00", to = "15:00", state = "zs_sleep", at = "fp_sit_burg_wachstube_01" },
    { from = "15:00", to = "18:00", state = "zs_sit", at = "fp_sit_burg_wachstube_01" },
}

Routine "rtn_burg_zwinger_day" {
    { from = "06:00", to = "18:00", state = "zs_patrol", at = "wp_burg_patrol_zwinger_00", patrol = "burg_zwinger" },
    { from = "18:00", to = "19:00", state = "zs_sit_table", at = "wp_burg_wachstube" },
    { from = "19:00", to = "22:00", state = "zs_smalltalk", at = "fp_smalltalk_burg_wachstube_02" },
    { from = "22:00", to = "06:00", state = "zs_sleep", at = "wp_burg_bergfried_tuermer" },
}

Routine "rtn_burg_zwinger_night" {
    { from = "18:00", to = "06:00", state = "zs_patrol", at = "wp_burg_patrol_zwinger_00", patrol = "burg_zwinger" },
    { from = "06:00", to = "07:00", state = "zs_sit_table", at = "wp_burg_wachstube" },
    { from = "07:00", to = "15:00", state = "zs_sleep", at = "wp_burg_bergfried_tuermer" },
    { from = "15:00", to = "18:00", state = "zs_smalltalk", at = "fp_smalltalk_burg_wachstube_02" },
}

-- Das Gesinde: die Frauen schlafen in Kammer 1, der Knecht in Kammer 2.
Routine "rtn_burg_cook" {
    { from = "05:00", to = "12:00", state = "zs_cook", at = "fp_cook_burg_kueche_01" },
    { from = "12:00", to = "13:00", state = "zs_sit_table", at = "wp_burg_kueche" },
    { from = "13:00", to = "19:00", state = "zs_cook", at = "fp_cook_burg_kueche_01" },
    { from = "19:00", to = "21:00", state = "zs_sit_table", at = "wp_burg_gesindestube" },
    { from = "21:00", to = "05:00", state = "zs_sleep", at = "wp_burg_gesinde_kammer_1" },
}

Routine "rtn_burg_servant_m" { -- Holz hacken im Zwinger, nachmittags in der Schmiede
    { from = "06:00", to = "07:00", state = "zs_sit_table", at = "wp_burg_gesindestube" },
    { from = "07:00", to = "12:00", state = "zs_chop_wood", at = "fp_chop_burg_zwinger_01" },
    { from = "12:00", to = "13:00", state = "zs_sit_table", at = "wp_burg_gesindestube" },
    { from = "13:00", to = "16:00", state = "zs_smith_anvil", at = "wp_burg_schmiede" },
    { from = "16:00", to = "19:00", state = "zs_chop_wood", at = "fp_chop_burg_zwinger_01" },
    { from = "19:00", to = "21:00", state = "zs_drink_table", at = "wp_burg_gesindestube" },
    { from = "21:00", to = "06:00", state = "zs_sleep", at = "wp_burg_gesinde_kammer_2" },
}

Routine "rtn_burg_maid" { -- fegt den Hof und die Gesindestube, hilft in der Küche
    { from = "06:00", to = "07:00", state = "zs_sit_table", at = "wp_burg_gesindestube" },
    { from = "07:00", to = "09:00", state = "zs_sweep", at = "fp_sweep_burg_hof_01" },
    { from = "09:00", to = "11:00", state = "zs_sweep", at = "fp_sweep_burg_gesindestube_01" },
    { from = "11:00", to = "12:00", state = "zs_stand", at = "wp_burg_kueche" },
    { from = "12:00", to = "13:00", state = "zs_sit_table", at = "wp_burg_gesindestube" },
    { from = "13:00", to = "16:00", state = "zs_sweep", at = "fp_sweep_burg_hof_01" },
    { from = "16:00", to = "18:00", state = "zs_sweep", at = "fp_sweep_burg_gesindestube_01" },
    { from = "18:00", to = "21:00", state = "zs_sit_table", at = "wp_burg_gesindestube" },
    { from = "21:00", to = "06:00", state = "zs_sleep", at = "wp_burg_gesinde_kammer_1" },
}
