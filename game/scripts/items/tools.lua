-- Werkzeug (Beispielinhalt M8).
Item "it_lockpick" {
    name = "Dietrich",
    mesh = "items/it_lockpick.glb",
    category = "misc",
    value = 10,
}

Item "it_key_hut_door" {
    name = "Hüttenschlüssel",
    mesh = "items/it_key.glb",
    category = "key",
    value = 0,
}

-- Ein Schlüssel ohne bestimmtes Schloss (Inhalte, Händler); jedes Schloss hat sonst seinen eigenen Schlüssel.
Item "it_key" {
    name = "Schlüssel",
    mesh = "items/it_key.glb",
    category = "key",
    value = 0,
}

-- Gegenstände der Tagesabläufe (M9): Die NPCs nehmen sie bei der Animation in die Hand (npc_play).
Item "it_broom" {
    name = "Besen",
    mesh = "items/it_broom.glb",
    category = "misc",
    value = 2,
}

Item "it_ladle" { -- die Köchin rührt damit im Kessel (zs_cook, FP_COOK)
    name = "Kelle",
    mesh = "items/it_ladle.glb",
    category = "misc",
    value = 2,
}

Item "it_mug" {
    name = "Krug",
    mesh = "items/it_mug.glb",
    category = "misc",
    value = 3,
}

Item "it_axe" {
    name = "Axt",
    mesh = "items/it_axe.glb",
    category = "misc",
    value = 15,
}

-- Die Währung (M10, Entscheidung des Projektinhabers E6): Gulden, im Handel und beim Lehrer.
Item "it_gulden" {
    name = "Gulden",
    mesh = "items/it_gulden.glb", -- figuren #321
    category = "misc",
    value = 1,
    tags = { "shiny" }, -- ein Mauerschlupfer schnappt sich eine Handvoll (Dungeon D6)
}

-- Die Fackel (Entscheidung Projektinhaber, wie Gothic 1): Benutzen zündet sie an bzw. steckt sie weg; sie brennt,
-- solange sie gehalten wird, Wasser löscht sie. Modell von figuren (#268, socket_flame an der Spitze).
Item "it_torch" {
    name = "Fackel",
    mesh = "items/it_torch.glb",
    category = "torch",
    value = 5,
    weight = 0.5,
}

-- Burg Engelberg: der Schlüssel zur Verliestür (mobs/engelberg.lua); Herr Konrad und die Torwachen tragen ihn.
Item "it_key_burg_verlies" {
    name = "Schlüssel zum Verlies",
    mesh = "items/it_key.glb",
    category = "key",
    value = 0,
}
