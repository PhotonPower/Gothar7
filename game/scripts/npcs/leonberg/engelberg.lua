-- Die Bewohner der Burg Engelberg (docs/design/engelberg-burg.md; eigene Namen und Werte, Platzhalter für den
-- Kampf): Herr Konrad von Engelberg und Frau Irmgard, sechs Burgwachen in zwei Schichten (Tor, Wehrgang,
-- Zwinger) und das Gesinde. Figuren von figuren (#539/#540/#542). Eingesetzt mit den übrigen Leonbergern
-- (leonberg_people, startup.lua); Tagesabläufe in routines/engelberg.lua.

Npc "npc_burg_konrad" {
    name = "Herr Konrad von Engelberg",
    guild = "castle_guard",
    voice = "guard",
    level = 20,
    figure = "characters/figures/castle_lord.figure.toml",
    attributes = { str = 60, dex = 40, hp = 280 },
    talents = { melee_2h = 2 },
    equipment = { "it_sword_2h" },
    inventory = { it_gulden = 300, it_key_burg_verlies = 1 },
    routine = "rtn_burg_konrad",
}

Npc "npc_burg_irmgard" {
    gender = "f",
    voice = "citizen",
    name = "Frau Irmgard von Engelberg",
    guild = "citizen",
    level = 4,
    figure = "characters/figures/castle_lady.figure.toml",
    attributes = { str = 10, hp = 70 },
    inventory = { it_gulden = 80 },
    routine = "rtn_burg_irmgard",
}

-- Torwachen (Set castle_gate): Tag- und Nachtschicht am Tor im Hof.
Npc "npc_burg_gate_day" {
    name = "Berthold, Torwache der Burg",
    guild = "castle_guard",
    voice = "guard",
    level = 12,
    figure = "characters/figures/castle_gate_m_1.figure.toml",
    attributes = { str = 40, dex = 25, hp = 180 },
    equipment = { "it_sword_old" },
    inventory = { it_key_burg_verlies = 1 }, -- der Schlüssel zum Verlies (mobs/engelberg.lua)
    routine = "rtn_burg_gate_day",
}

Npc "npc_burg_gate_night" {
    name = "Diether, Torwache der Burg",
    guild = "castle_guard",
    voice = "guard",
    level = 12,
    figure = "characters/figures/castle_gate_m_2.figure.toml",
    attributes = { str = 40, dex = 25, hp = 180 },
    equipment = { "it_sword_old" },
    inventory = { it_key_burg_verlies = 1 }, -- der Schlüssel zum Verlies (mobs/engelberg.lua)
    routine = "rtn_burg_gate_night",
}

-- Wachen auf dem Wehrgang und im Zwinger (Sets castle_watch, castle_gate): Wachgänge (ai/patrol.lua). Von oben
-- sehen sie weiter.
Npc "npc_burg_ring_day" {
    name = "Wolfram, Burgwache",
    guild = "castle_guard",
    voice = "guard",
    level = 10,
    figure = "characters/figures/castle_watch_m_1.figure.toml",
    attributes = { str = 35, dex = 25, hp = 160 },
    equipment = { "it_sword_old" },
    senses = { sight = 35 },
    routine = "rtn_burg_ring_day",
}

Npc "npc_burg_ring_night" {
    name = "Eberhard, Burgwache",
    guild = "castle_guard",
    voice = "guard",
    level = 10,
    figure = "characters/figures/castle_watch_m_2.figure.toml",
    attributes = { str = 35, dex = 25, hp = 160 },
    equipment = { "it_sword_old" },
    senses = { sight = 35 },
    routine = "rtn_burg_ring_night",
}

Npc "npc_burg_zwinger_day" {
    name = "Ortolf, Burgwache",
    guild = "castle_guard",
    voice = "guard",
    level = 10,
    figure = "characters/figures/castle_watch_m_3.figure.toml",
    attributes = { str = 35, dex = 25, hp = 160 },
    equipment = { "it_sword_old" },
    routine = "rtn_burg_zwinger_day",
}

Npc "npc_burg_zwinger_night" {
    name = "Gerung, Burgwache",
    guild = "castle_guard",
    voice = "guard",
    level = 10,
    figure = "characters/figures/castle_gate_m_3.figure.toml",
    attributes = { str = 35, dex = 25, hp = 160 },
    equipment = { "it_sword_old" },
    routine = "rtn_burg_zwinger_night",
}

-- Gesinde
Npc "npc_burg_cook" {
    gender = "f",
    voice = "craftsman",
    name = "Gertrud, Köchin auf der Burg",
    guild = "citizen",
    level = 3,
    figure = "characters/figures/castle_cook.figure.toml",
    attributes = { str = 14, hp = 60 },
    inventory = { it_bread = 3, it_apple = 3 },
    routine = "rtn_burg_cook",
}

Npc "npc_burg_servant_m" {
    name = "Utz, Knecht auf der Burg",
    guild = "citizen",
    level = 3,
    figure = "characters/figures/castle_servant_m_1.figure.toml",
    attributes = { str = 20, hp = 70 },
    routine = "rtn_burg_servant_m",
}

Npc "npc_burg_maid" {
    gender = "f",
    name = "Gisela, Magd auf der Burg",
    guild = "citizen",
    level = 2,
    figure = "characters/figures/castle_servant_f_1.figure.toml",
    attributes = { str = 10, hp = 55 },
    routine = "rtn_burg_maid",
}

Npc "npc_burg_lady_maid" {
    gender = "f",
    name = "Hiltrud, Zofe der Burgherrin",
    guild = "citizen",
    level = 2,
    figure = "characters/figures/castle_servant_f_2.figure.toml",
    attributes = { str = 8, hp = 50 },
    routine = "rtn_burg_lady_maid",
}
